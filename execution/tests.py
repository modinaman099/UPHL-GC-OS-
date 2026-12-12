import datetime
import io
from core.testdata import load
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Notification, Project, User
from core.workflow import set_phases
from files.models import StoredFile
from procurement.models import POLine, PurchaseOrder, Vendor

from .models import DeliveryScheduleItem, MaterialReceipt, SiteUpdate, Task, WorkPhase, WorkPhaseTemplate
from .services import flag_overdue, generate_tasks


def U(name):
    return User.objects.get(username=name)


def photo(obj, name="site.jpg"):
    return StoredFile.objects.create(parent=obj, project=obj.project, name=name, created_by=U("execution"))


class ExecutionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.store = Project.objects.get(name__startswith="Retail")  # phase 7, execution = "execution"
        cls.office = Project.objects.get(name__startswith="Corporate")  # phase 3

    def as_(self, name):
        self.client.force_login(U(name))

    def test_recurring_tasks_once_per_period(self):
        generate_tasks()
        generate_tasks()
        mine = Task.objects.filter(assignee=U("execution"), project=self.store)
        self.assertEqual(sorted(mine.values_list("kind", flat=True)), ["site_photos", "weekly_video"])
        self.assertFalse(Task.objects.filter(project=self.office, handoff_key="").exists())  # templates only; handoff tasks are separate

    def test_overdue_is_flagged_to_admin(self):
        generate_tasks()
        t = Task.objects.get(kind="site_photos")
        t.due_at = timezone.now() - timedelta(hours=1)
        t.save()
        flag_overdue()
        flag_overdue()
        t.refresh_from_db()
        self.assertTrue(t.flagged)
        self.assertEqual(Notification.objects.filter(user=U("admin"), text__startswith="Issue").count(), 1)
        self.as_("admin")
        self.assertContains(self.client.get(reverse("issues")), t.title)

    def test_site_update_completes_photo_task(self):
        generate_tasks()
        t = Task.objects.get(kind="site_photos")
        self.as_("execution")
        self.client.post(reverse("update_create", args=[self.store.pk]) + f"?task={t.pk}", {"kind": "daily_photos", "notes": "Ceiling grid"})
        up = SiteUpdate.objects.get()
        self.client.post(up.get_absolute_url())
        up.refresh_from_db()
        self.assertFalse(up.submitted)  # no photo yet
        photo(up)
        self.client.post(up.get_absolute_url())
        t.refresh_from_db()
        self.assertEqual(t.status, "done")
        self.assertEqual(self.client.post(t.get_absolute_url(), {}).status_code, 403)  # done by the update, not a button

    def test_delivery_proof_updates_order_and_task(self):
        v = Vendor.objects.create(name="Lights Co", state="27")
        po = PurchaseOrder.objects.create(project=self.store, vendor=v, created_by=U("priya"), status="confirmed")
        line = POLine.objects.create(po=po, description="LED panel", unit="nos", quantity=10, rate=900)
        s = DeliveryScheduleItem.objects.create(project=self.store, po_line=line, description="LED panel", quantity=10,
                                                unit="nos", due_date=timezone.localdate(), created_by=U("priya"))
        generate_tasks()
        task = Task.objects.get(kind="material_proof")
        self.as_("priya")
        self.assertEqual(self.client.get(reverse("receipt_create", args=[self.store.pk])).status_code, 403)
        self.as_("execution")
        self.client.post(reverse("receipt_create", args=[self.store.pk]), {
            "schedule_item": s.pk, "po_line": line.pk, "description": "LED panel", "quantity": "6",
            "received_on": timezone.localdate().isoformat(), "condition": "ok"})
        r = MaterialReceipt.objects.get()
        photo(r)
        self.client.post(r.get_absolute_url())
        po.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual((po.status, task.status), ("part_delivered", "done"))
        self.assertTrue(Notification.objects.filter(user=U("priya"), text__contains="received").exists())

    def test_work_phases_from_template(self):
        tpl = WorkPhaseTemplate.objects.get()
        self.as_("execution")
        self.assertEqual(self.client.post(reverse("apply_phase_template", args=[self.store.pk]), {"template": tpl.pk}).status_code, 403)
        self.as_("pm")
        self.client.post(reverse("apply_phase_template", args=[self.store.pk]), {"template": tpl.pk, "start": "2026-11-02"})
        phases = list(WorkPhase.objects.filter(project=self.store))
        self.assertEqual([ph.letter for ph in phases], list("ABCDEF"))
        self.assertEqual((phases[0].planned_end, phases[1].planned_start), (datetime.date(2026, 11, 15), datetime.date(2026, 11, 16)))
        self.as_("execution")
        self.client.post(reverse("workphase_edit", args=[phases[0].pk]), {"status": "in_progress", "progress": "40"})
        phases[0].refresh_from_db()
        self.assertEqual((phases[0].progress, phases[0].actual_start), (40, timezone.localdate()))

    def test_client_payment_task_needs_proof_and_stops_when_paid(self):
        set_phases(self.store, done=(7,), active=(8,))
        generate_tasks()
        t = Task.objects.get(kind="client_payment")
        self.as_("closeout")
        self.client.post(t.get_absolute_url(), {"note": "asked"})
        t.refresh_from_db()
        self.assertEqual(t.status, "open")  # proof missing
        StoredFile.objects.create(parent=t, project=self.store, name="statement.pdf", created_by=U("closeout"))
        self.client.post(t.get_absolute_url(), {"note": "received", "paid_in_full": "1"})
        t.refresh_from_db()
        self.store.refresh_from_db()
        self.assertEqual((t.status, self.store.client_paid_in_full), ("done", True))
        Task.objects.filter(kind="client_payment").delete()
        generate_tasks(timezone.localdate() + timedelta(days=7))
        self.assertFalse(Task.objects.filter(kind="client_payment").exists())

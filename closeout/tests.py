import io
from core.testdata import load
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import Notification, Project, User
from execution.models import Task
from execution.services import generate_tasks
from files.models import StoredFile
from files.tests import storage_up
from procurement.models import POLine, PurchaseOrder, Vendor

from .models import CareItem, HandoffReport


def U(name):
    return User.objects.get(username=name)


@override_settings(S3_BUCKET="fitout-test")
class HandoffTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.p = Project.objects.get(name__startswith="Retail")  # phase 7
        v = Vendor.objects.create(name="Glass House", state="27", found_by=U("priya"))
        po = PurchaseOrder.objects.create(project=cls.p, vendor=v, created_by=U("priya"), status="delivered")
        POLine.objects.create(po=po, description="Toughened glass partition", unit="sq ft", quantity=300, rate=450)

    def as_(self, name):
        self.client.force_login(U(name))

    def act(self, action, comment=""):
        return self.client.post(reverse("handoff_action", args=[self.p.pk]), {"action": action, "comment": comment})

    def test_full_handoff(self):
        self.as_("closeout")
        self.assertEqual(self.client.post(reverse("handoff_start", args=[self.p.pk])).status_code, 403)
        self.as_("execution")
        self.client.post(reverse("handoff_start", args=[self.p.pk]))
        r = HandoffReport.objects.get(project=self.p)
        self.assertEqual(r.data["purchases"][0]["vendor"], "Glass House")
        self.assertIn("Vikram Singh", [t["name"] for t in r.data["team"]])
        self.act("submit", "All rooms handed over. Spare tiles in store room.")
        r.refresh_from_db()
        phases = {ph.number: ph.status for ph in self.p.phases.all()}
        self.assertEqual((r.status, phases[7], phases[8]), ("submitted", "done", "active"))
        self.assertTrue(Notification.objects.filter(user=U("closeout"), text__contains="waiting for verification").exists())
        generate_tasks()
        task = Task.objects.get(kind="verify_handoff")
        self.as_("closeout")
        self.act("return", "")  # sending back needs a reason
        r.refresh_from_db()
        self.assertEqual(r.status, "submitted")
        self.act("verify", "Checked on site with the client.")
        r.refresh_from_db()
        task.refresh_from_db()
        self.assertEqual((r.status, task.status), ("verified", "done"))
        self.assertEqual(self.act("approve").status_code, 403)  # client care cannot approve
        self.as_("pm")
        self.act("approve", "Good.")
        r.refresh_from_db()
        self.assertEqual(r.status, "approved")
        self.assertTrue(Notification.objects.filter(user=U("admin"), text__contains="Final report received").exists())
        self.assertEqual(self.client.get(reverse("handoff_excel", args=[self.p.pk])).status_code, 200)
        self.assertContains(self.client.get(reverse("handoff_print", args=[self.p.pk])), "Toughened glass partition")
        if storage_up() and Path(settings.SOFFICE_PATH).exists():
            self.assertTrue(StoredFile.on(r, tag="final").filter(name__endswith=".pdf").exists())
        self.client.post(reverse("project_close", args=[self.p.pk]))
        self.p.refresh_from_db()
        self.assertEqual(self.p.status, "closed")

    def test_care_items_only_by_client_care(self):
        self.as_("execution")
        self.assertEqual(self.client.get(reverse("care_create", args=[self.p.pk])).status_code, 403)
        self.as_("closeout")
        self.client.post(reverse("care_create", args=[self.p.pk]), {"kind": "warranty", "title": "Door closer leaking",
                                                                    "reported_on": "2026-12-01", "status": "open"})
        c = CareItem.objects.get()
        self.client.post(c.get_absolute_url(), {"kind": "warranty", "title": "Door closer leaking",
                                                "reported_on": "2026-12-01", "status": "resolved", "resolution": "Replaced"})
        c.refresh_from_db()
        self.assertEqual(c.status, "resolved")
        self.assertIsNotNone(c.resolved_on)

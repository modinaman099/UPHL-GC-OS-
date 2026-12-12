"""Assigning tasks, and each step handing the next person their task automatically."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Notification, Project, ProjectAssignment, User
from core.testdata import load
from planning.models import Drawing, MaterialItem
from procurement.models import BOQ, BOQLine, Vendor
from tenders.models import Tender

from . import handoff
from .models import Task


def U(name):
    return User.objects.get(username=name)


def open_keys(user, project=None):
    qs = Task.objects.filter(assignee=user, status="open").exclude(handoff_key="")
    if project is not None:
        qs = qs.filter(project=project)
    return sorted(t.handoff_key.split(":")[0] for t in qs)


class HandoffTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.p = Project.objects.get(name__startswith="Corporate")  # phase 3, full team

    def as_(self, name):
        self.client.force_login(U(name))

    def issue(self, user, kind, number):
        self.as_(user)
        self.client.post(reverse("drawing_create", args=[self.p.pk, kind]), {"title": "Plan", "number": number})
        self.client.post(reverse("drawing_issue", args=[Drawing.objects.get(number=number).pk]))

    def test_whole_chain_from_drawings_to_boq_approval(self):
        handoff.sync_project(self.p)
        self.assertEqual(open_keys(U("architect"), self.p), ["architect_drawings"])
        self.assertEqual(open_keys(U("designer"), self.p), ["interior_drawings"])
        self.assertEqual(open_keys(U("estimator"), self.p), [])  # waiting for the drawings
        handoff.sync_project(self.p)  # running again changes nothing
        self.assertEqual(Task.objects.filter(assignee=U("architect"), handoff_key__startswith="architect").count(), 1)

        self.issue("architect", "architectural", "A-1")
        arch = Task.objects.get(assignee=U("architect"), handoff_key="architect_drawings")
        self.assertEqual(arch.status, "done")  # closed by itself, nobody pressed a button
        self.assertEqual(open_keys(U("estimator"), self.p), [])  # interior is still outstanding
        self.issue("designer", "interior", "I-1")
        self.assertEqual(open_keys(U("estimator"), self.p), ["material_list"])
        self.assertTrue(Notification.objects.filter(user=U("estimator"), text__startswith="Your turn").exists())

        self.as_("estimator")
        MaterialItem.objects.create(project=self.p, description="Ply 18mm", unit="sheet", quantity=100)
        self.client.post(reverse("materials_submit", args=[self.p.pk]))
        self.assertEqual(open_keys(U("estimator"), self.p), [])
        self.assertEqual(open_keys(U("priya"), self.p), ["pricing_boq"])  # procurement is next

        item = MaterialItem.objects.get()
        boq = BOQ.objects.create(project=self.p, created_by=U("priya"))
        BOQLine.objects.create(boq=boq, item=item, vendor=Vendor.objects.create(name="Ply Co", state="27"),
                               description="Ply", unit="sheet", quantity=100, rate=Decimal("500"))
        self.as_("priya")
        self.client.post(reverse("boq_submit", args=[boq.pk]))
        self.assertEqual(open_keys(U("priya"), self.p), [])
        self.assertEqual(open_keys(U("pm"), self.p), ["boq_approval"])  # then the PM

        self.as_("pm")
        self.client.post(reverse("boq_decide", args=[boq.pk]), {"action": "approve"})
        self.assertEqual(open_keys(U("pm"), self.p), ["work_phases"])  # BOQ done; now the site needs planning
        self.assertEqual(open_keys(U("priya"), self.p), ["place_orders"])  # and procurement can order

    def test_manual_done_is_not_possible_on_a_next_step_task(self):
        handoff.sync_project(self.p)
        t = Task.objects.get(assignee=U("architect"), handoff_key="architect_drawings")
        self.as_("architect")
        self.assertEqual(self.client.post(t.get_absolute_url(), {"note": "done"}).status_code, 403)
        self.assertContains(self.client.get(t.get_absolute_url()), "Open the work")

    def test_nobody_in_the_role_goes_to_the_admin(self):
        ProjectAssignment.objects.filter(project=self.p, role="architect").update(end_date=timezone.localdate())
        handoff.sync_project(self.p)
        self.assertNotIn("architect_drawings", open_keys(U("admin")))  # no architect on the team: step not needed
        ProjectAssignment.objects.filter(project=self.p, role="procurement").update(end_date=timezone.localdate())
        ProjectAssignment.objects.filter(project=self.p, role="finance").update(end_date=timezone.localdate())
        from core.workflow import set_phases
        set_phases(self.p, done=(3,), active=(4,))
        self.assertEqual(open_keys(U("admin")), ["pricing_boq"])  # nobody holds procurement: the admin sees it
        ProjectAssignment.objects.create(project=self.p, user=U("priya"), role="procurement", assigned_by=U("admin"))
        self.assertEqual(open_keys(U("admin")), [])  # a real holder arrived; the admin's copy is withdrawn
        self.assertEqual(open_keys(U("priya"), self.p), ["pricing_boq"])

    def test_tender_steps_before_a_project_exists(self):
        t = Tender.objects.create(title="Court fit-out", organisation="PWD", state="27",
                                  closing_at=timezone.now() + timedelta(days=20), created_by=U("scout"))
        self.as_("scout")
        self.client.post(reverse("tender_send", args=[t.pk]))
        review = Task.objects.get(assignee=U("bidofficer"), handoff_key=f"tender_review:{t.pk}")
        self.assertIsNone(review.project)
        self.assertEqual(review.link, t.get_absolute_url())
        self.as_("bidofficer")
        self.assertEqual(self.client.get(reverse("my_tasks")).status_code, 200)
        self.assertEqual(self.client.get(review.get_absolute_url()).status_code, 200)
        self.client.post(reverse("tender_decide", args=[t.pk]), {"action": "approve"})
        review.refresh_from_db()
        self.assertEqual(review.status, "done")
        new_project = Project.objects.get(name="Court fit-out")
        self.assertEqual(open_keys(U("admin"), new_project), ["project_team"])  # next: put a team on it
        self.as_("scout")  # someone else cannot open the officer's task
        self.assertEqual(self.client.get(review.get_absolute_url()).status_code, 404)


class AssignTaskTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.p = Project.objects.get(name__startswith="Corporate")
        cls.store = Project.objects.get(name__startswith="Retail")

    def as_(self, name):
        self.client.force_login(U(name))

    def assign(self, who="pm", assignee="designer", project=None, **extra):
        self.as_(who)
        data = {"assignee": U(assignee).pk, "title": "Measure the boardroom", "description": "Both rooms",
                "due_at": (timezone.localtime() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M")}
        data.update(extra)
        return self.client.post(reverse("task_assign", args=[(project or self.p).pk]), data)

    def test_pm_and_admin_assign_others_cannot(self):
        r = self.assign("pm")
        t = Task.objects.get(title="Measure the boardroom")
        self.assertRedirects(r, t.get_absolute_url())
        self.assertEqual((t.assignee, t.assigned_by, t.project, t.role), (U("designer"), U("pm"), self.p, "interior_designer"))
        self.assertTrue(Notification.objects.filter(user=U("designer"), text__contains="gave you a task").exists())
        self.assertEqual(self.assign("admin", "architect").status_code, 302)
        self.assertEqual(Task.objects.filter(assigned_by=U("admin")).count(), 1)
        self.assertEqual(self.assign("architect", "designer").status_code, 403)
        self.as_("architect")
        self.assertEqual(self.client.get(reverse("task_assign", args=[self.p.pk])).status_code, 403)

    def test_only_people_on_that_project_team(self):
        before = Task.objects.count()
        self.assign("admin", "architect", project=self.store)  # the architect is not on the Pune store
        self.assertEqual(Task.objects.count(), before)
        pm_of_store_only = U("pm")  # pm is on both, but the architect is not a valid choice on the store
        self.assertTrue(pm_of_store_only)

    def test_assignee_completes_and_assigner_is_told(self):
        self.assign("pm")
        t = Task.objects.get(title="Measure the boardroom")
        self.as_("designer")
        self.assertContains(self.client.get(reverse("my_tasks")), "Measure the boardroom")
        self.assertContains(self.client.get(reverse("my_tasks")), "Assigned by Rahul Verma")
        self.client.post(t.get_absolute_url(), {"note": "Measured, 12.4 x 8.1 m"})
        t.refresh_from_db()
        self.assertEqual((t.status, t.done_by), ("done", U("designer")))
        self.assertTrue(Notification.objects.filter(user=U("pm"), text__startswith="Done: Measure").exists())
        self.as_("architect")  # not theirs
        self.client.post(t.get_absolute_url(), {"note": "x"})
        self.assertEqual(Task.objects.get(pk=t.pk).done_by, U("designer"))

    def test_overdue_manual_task_is_flagged_to_admin_and_assigner(self):
        from .services import flag_overdue

        self.assign("pm")
        Task.objects.filter(title="Measure the boardroom").update(due_at=timezone.now() - timedelta(hours=1))
        flag_overdue()
        self.assertTrue(Notification.objects.filter(user=U("admin"), text__startswith="Issue").exists())
        self.assertTrue(Notification.objects.filter(user=U("pm"), text__startswith="Issue").exists())

    def test_project_tasks_tab_and_cancel(self):
        self.assign("pm")
        t = Task.objects.get(title="Measure the boardroom")
        self.as_("pm")
        self.assertContains(self.client.get(reverse("project_tasks", args=[self.p.pk])), "Measure the boardroom")
        self.as_("architect")
        self.assertNotContains(self.client.get(reverse("project_tasks", args=[self.p.pk])), "Measure the boardroom")
        self.as_("designer")
        self.assertEqual(self.client.post(t.get_absolute_url(), {"action": "cancel"}).status_code, 403)
        self.as_("pm")
        self.client.post(t.get_absolute_url(), {"action": "cancel"})
        t.refresh_from_db()
        self.assertEqual(t.status, "cancelled")

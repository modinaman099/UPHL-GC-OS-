import io
from core.testdata import load
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import Notification, Project, User
from files.models import StoredFile
from snags.models import Snag
from snags.views import team_choices

from .models import Provider, ProviderUser, Service, WorkRequest


def U(name):
    return User.objects.get(username=name)


class SnagAndRequestTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.p = Project.objects.get(name__startswith="Corporate")
        cls.us = Provider.objects.create(name="AI-Native Services")
        cls.other = Provider.objects.create(name="Other Studio")
        for name, prov in (("vendor_us", cls.us), ("vendor_other", cls.other)):
            u = User.objects.create_user(name, password="x")
            ProviderUser.objects.create(user=u, provider=prov)

    def as_(self, name):
        self.client.force_login(U(name))

    # ---------- snags ----------

    def test_snag_lifecycle(self):
        self.as_("architect")
        self.assertEqual(self.client.get(reverse("snag_create", args=[self.p.pk])).status_code, 403)
        self.as_("pm")
        due = (timezone.localdate() + timedelta(days=2)).isoformat()
        self.client.post(reverse("snag_create", args=[self.p.pk]), {"title": "Skirting gap near pantry", "priority": "high",
                                                                    "due_date": due, "assigned_to": U("execution").pk})
        s = Snag.objects.get()
        upd = reverse("snag_update", args=[s.pk])
        self.client.post(upd, {"status": "verified"})  # pm cannot verify before it is fixed
        self.assertEqual(Snag.objects.get().status, "raised")
        self.as_("execution")
        self.client.post(upd, {"status": "in_progress"})
        self.client.post(upd, {"status": "fixed"})
        self.assertEqual(Snag.objects.get().status, "in_progress")  # needs proof
        StoredFile.objects.create(parent=s, project=self.p, name="fixed.jpg", tag="fix", created_by=U("execution"))
        self.client.post(upd, {"status": "fixed"})
        self.as_("pm")
        self.client.post(upd, {"status": "in_progress"})  # sending back needs a comment
        self.assertEqual(Snag.objects.get().status, "fixed")
        self.client.post(upd, {"status": "verified"})
        self.client.post(upd, {"status": "closed"})
        s.refresh_from_db()
        self.assertEqual(s.status, "closed")
        self.assertEqual(s.events.count(), 5)

    def test_snags_never_go_to_provider_or_outsiders(self):
        people = set(team_choices(self.p).values_list("username", flat=True))
        self.assertIn("execution", people)
        self.assertNotIn("vendor_us", people)
        self.assertNotIn("scout", people)  # not on this project's team
        self.as_("pm")
        r = self.client.post(reverse("snag_create", args=[self.p.pk]), {"title": "x", "priority": "low",
                                                                        "due_date": "2026-12-01", "assigned_to": U("vendor_us").pk})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Snag.objects.exists())

    def test_overdue_snag_flags_admin_once(self):
        from core.registries import JOBS

        Snag.objects.create(project=self.p, title="Late", due_date=timezone.localdate() - timedelta(days=1),
                            raised_by=U("pm"), assigned_to=U("execution"))
        job = dict((n, fn) for n, _, fn in JOBS)["snag_overdue"]
        job()
        job()
        self.assertEqual(Notification.objects.filter(user=U("admin"), text__startswith="Overdue snag").count(), 1)

    # ---------- request work ----------

    def test_request_cycle_and_provider_fence(self):
        svc = Service.objects.get(name="Complete BOQ")
        self.as_("priya")
        self.client.post(reverse("request_new"), {"role": "procurement", "service": svc.pk, "phase": 4, "project": self.p.pk,
                                                  "title": "BOQ for BKC office", "deadline": "2026-12-20"})
        r = WorkRequest.objects.get()
        self.assertEqual(r.provider, self.us)  # first active provider
        self.assertTrue(Notification.objects.filter(user=U("vendor_us"), text__contains="New request").exists())

        self.as_("vendor_other")
        self.assertEqual(self.client.get(reverse("provider_request", args=[r.pk])).status_code, 404)
        self.as_("vendor_us")
        self.assertRedirects(self.client.get(reverse("dashboard")), reverse("provider_home"))
        self.assertRedirects(self.client.get(self.p.get_absolute_url()), reverse("provider_home"))
        self.assertRedirects(self.client.get(reverse("vendor_list")), reverse("provider_home"))
        self.assertContains(self.client.get(reverse("provider_home")), "BOQ for BKC office")
        project_file = StoredFile.objects.create(parent=self.p, project=self.p, name="secret.pdf", created_by=U("pm"))
        self.assertEqual(self.client.get(project_file.get_absolute_url()).status_code, 404)

        upd = reverse("provider_request_update", args=[r.pk])
        self.client.post(upd, {"status": "accepted"})
        self.client.post(upd, {"status": "in_progress"})
        self.client.post(upd, {"status": "delivered"})
        self.assertEqual(WorkRequest.objects.get().status, "in_progress")  # nothing uploaded yet
        StoredFile.objects.create(parent=r, project=self.p, name="BOQ.xlsx", tag="delivery", created_by=U("vendor_us"))
        self.client.post(upd, {"status": "delivered"})
        self.as_("priya")
        self.client.post(reverse("request_update", args=[r.pk]), {"status": "change_requested"})
        self.assertEqual(WorkRequest.objects.get().status, "delivered")  # change needs a description
        self.client.post(reverse("request_update", args=[r.pk]), {"status": "change_requested", "text": "Add GST column"})
        self.as_("vendor_us")
        self.client.post(upd, {"status": "in_progress"})
        self.client.post(upd, {"status": "delivered"})
        self.as_("priya")
        self.client.post(reverse("request_update", args=[r.pk]), {"status": "closed"})
        self.assertEqual(WorkRequest.objects.get().status, "closed")
        self.as_("architect")  # on the project: can see it, cannot act
        self.assertEqual(self.client.get(r.get_absolute_url()).status_code, 200)
        self.assertEqual(self.client.post(reverse("request_update", args=[r.pk]), {"status": "closed"}).status_code, 403)

    def test_tender_stage_request_without_project(self):
        svc = Service.objects.get(name="Tender finding")
        self.as_("scout")
        self.client.post(reverse("request_new"), {"role": "bid_scout", "service": svc.pk, "phase": 1,
                                                  "title": "Find Maharashtra tenders", "deadline": "2026-12-20"})
        self.assertTrue(WorkRequest.objects.filter(project__isnull=True).exists())
        self.as_("priya")
        r = self.client.post(reverse("request_new"), {"role": "procurement", "service": Service.objects.get(name="Complete BOQ").pk,
                                                      "phase": 4, "title": "x", "deadline": "2026-12-20"})
        self.assertContains(r, "Choose the project")

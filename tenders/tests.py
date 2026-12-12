import io
from core.testdata import load
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.constants import Role
from core.models import Notification, ProjectAssignment, User
from core.registries import JOBS
from files.models import StoredFile

from .models import Tender, TenderChecklistItem, VaultDocument


def U(name):
    return User.objects.get(username=name)


class TenderFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)

    def as_(self, name):
        self.client.force_login(U(name))

    def new_tender(self, **kw):
        data = dict(title="Interior works, Pune office", organisation="ABC Bank", state="27",
                    closing_at=timezone.now() + timedelta(days=20), created_by=U("scout"))
        data.update(kw)
        return Tender.objects.create(**data)

    def test_scout_adds_and_sends_for_review(self):
        self.as_("scout")
        r = self.client.post(reverse("tender_create"), {
            "title": "Fit-out of district court", "organisation": "PWD", "state": "27",
            "closing_at": "2026-12-15T15:00", "estimated_value": "25000000",
        })
        t = Tender.objects.get(title="Fit-out of district court")
        self.assertRedirects(r, t.get_absolute_url())
        self.client.post(reverse("tender_send", args=[t.pk]))
        t.refresh_from_db()
        self.assertEqual(t.status, "in_review")
        self.assertTrue(Notification.objects.filter(user=U("bidofficer"), text__contains="review").exists())
        self.assertEqual(self.client.get(reverse("tender_edit", args=[t.pk])).status_code, 403)

    def test_other_managers_do_not_see_tenders(self):
        t = self.new_tender()
        self.as_("architect")
        self.assertIn(self.client.get(t.get_absolute_url()).status_code, (403, 404))  # 403: no tenders tick
        r = self.client.get(reverse("tender_list"))
        self.assertTrue(r.status_code == 403 or t.title not in r.content.decode())

    def test_officer_approves_and_project_is_created(self):
        t = self.new_tender(status="in_review")
        self.as_("bidofficer")
        self.client.post(reverse("tender_decide", args=[t.pk]), {"action": "reject", "comment": ""})
        t.refresh_from_db()
        self.assertEqual(t.status, "in_review")  # rejecting needs a reason
        self.client.post(reverse("tender_decide", args=[t.pk]), {"action": "approve"})
        t.refresh_from_db()
        self.assertEqual(t.status, "approved")
        p = t.project
        self.assertEqual([ph.status for ph in p.phases.all()][:3], ["done", "done", "active"])
        self.assertTrue(Notification.objects.filter(user=U("admin"), text__contains="Assign a project manager").exists())
        from core.models import Approval
        self.assertEqual(Approval.for_object(t).get().by, U("bidofficer"))

    def test_scout_cannot_decide(self):
        t = self.new_tender(status="in_review")
        self.as_("scout")
        self.assertEqual(self.client.post(reverse("tender_decide", args=[t.pk]), {"action": "approve"}).status_code, 403)

    def approved_tender(self):
        t = self.new_tender(status="in_review")
        self.as_("bidofficer")
        self.client.post(reverse("tender_decide", args=[t.pk]), {"action": "approve"})
        t.refresh_from_db()
        return t

    def test_checklist_submit_and_win(self):
        t = self.approved_tender()
        ProjectAssignment.objects.create(project=t.project, user=U("pm"), role=Role.PROJECT_MANAGER, assigned_by=U("admin"))
        ProjectAssignment.objects.create(project=t.project, user=U("priya"), role=Role.PROCUREMENT, assigned_by=U("admin"))
        self.client.post(reverse("checklist_add", args=[t.pk]), {"name": "GST certificate", "required": "on"})
        item = TenderChecklistItem.objects.get(tender=t)
        url = reverse("checklist_update", args=[t.pk, item.pk])
        self.client.post(url, {"action": "tick"})
        item.refresh_from_db()
        self.assertIsNone(item.ticked_at)  # nothing linked yet
        doc = VaultDocument.objects.create(title="GST registration", category="Registration", created_by=U("bidofficer"))
        self.client.post(url, {"action": "link", "vault_document": doc.pk})
        submit = {"submitted_at": "2026-11-20T11:00", "submission_ref": "GEM/123"}
        self.client.post(reverse("checklist_add", args=[t.pk]), {"name": "Turnover proof", "required": "on"})
        self.client.post(url, {"action": "tick"})
        self.client.post(reverse("tender_submit", args=[t.pk]), submit)
        t.refresh_from_db()
        self.assertEqual(t.status, "filing")  # turnover proof still missing
        TenderChecklistItem.objects.filter(name="Turnover proof").delete()
        self.client.post(reverse("tender_submit", args=[t.pk]), submit)
        t.refresh_from_db()
        self.assertEqual(t.status, "submitted")
        # won needs the LOA file
        self.client.post(reverse("tender_outcome", args=[t.pk]), {"action": "won", "loa_date": "2026-12-01"})
        t.refresh_from_db()
        self.assertEqual(t.status, "submitted")
        StoredFile.objects.create(parent=t, project=t.project, name="LOA.pdf", tag="loa", created_by=U("bidofficer"))
        self.client.post(reverse("tender_outcome", args=[t.pk]), {"action": "won", "loa_date": "2026-12-01"})
        t.refresh_from_db()
        self.assertEqual(t.status, "won")
        statuses = {ph.number: ph.status for ph in t.project.phases.all()}
        self.assertEqual((statuses[5], statuses[6], statuses[7]), ("done", "active", "active"))
        self.assertTrue(Notification.objects.filter(user=U("priya"), text__contains="LOA received").exists())

    def test_vault_only_admin_and_officer(self):
        d = VaultDocument.objects.create(title="Audited financials", category="Financials", year="2024-25",
                                         created_by=U("bidofficer"), expiry_date=timezone.localdate() + timedelta(days=10))
        for name, code in [("pm", 403), ("scout", 403), ("bidofficer", 200), ("admin", 200)]:
            self.as_(name)
            self.assertEqual(self.client.get(reverse("vault_list")).status_code, code, name)
        self.as_("bidofficer")
        self.assertContains(self.client.get(reverse("vault_list"), {"q": "financials 2024"}), "Audited financials")
        dict((n, fn) for n, _, fn in JOBS)["vault_expiry"]()
        dict((n, fn) for n, _, fn in JOBS)["vault_expiry"]()
        self.assertEqual(Notification.objects.filter(text__contains="Audited financials").count(), 1)
        self.assertEqual(self.client.get(d.get_absolute_url()).status_code, 200)

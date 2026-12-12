import io
import zipfile

import openpyxl
from core.testdata import load
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import User

from .builders import REPORTS


@override_settings(S3_BUCKET="fitout-test")
class ReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load()  # the full demo: every module has data

    def as_(self, name):
        self.client.force_login(User.objects.get(username=name))

    def test_every_report_renders_and_exports(self):
        for who in ("admin", "architect", "priya", "scout"):
            self.as_(who)
            for slug in REPORTS:
                r = self.client.get(reverse("report", args=[slug]), {"date_from": "2020-01-01"})
                self.assertEqual(r.status_code, 200, (who, slug))
                x = self.client.get(reverse("report", args=[slug]), {"export": "xlsx"})
                self.assertEqual(x["Content-Type"].split(";")[0], "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                openpyxl.load_workbook(io.BytesIO(x.content))

    def test_managers_only_see_their_projects(self):
        self.as_("architect")  # on the office project only; all bills are on the store project
        self.assertNotContains(self.client.get(reverse("report", args=["spend"])), "Retail store")
        self.as_("admin")
        r = self.client.get(reverse("report", args=["spend"]))
        self.assertContains(r, "Retail store")
        self.assertContains(self.client.get(reverse("report", args=["spend"]), {"group": "vendor"}), "Bengaluru LED Systems")

    def test_report_numbers(self):
        self.as_("admin")
        t = self.client.get(reverse("report", args=["tenders"])).context["t"]
        pipeline = dict(t["summary"][0][1])
        self.assertEqual((pipeline["Found"], pipeline["In review"], pipeline["Won"], pipeline["Lost"]), (1, 1, 1, 1))
        overdue = self.client.get(reverse("report", args=["overdue"])).context["t"]
        self.assertGreaterEqual(dict(overdue["summary"][0][1])["Flagged as issues"], 1)
        approvals = self.client.get(reverse("report", args=["approvals"])).context["t"]
        self.assertEqual(sorted(dict(approvals["summary"][0][1])), ["BOQ", "Login request"])
        person = User.objects.get(username="execution").pk
        self.assertContains(self.client.get(reverse("report", args=["workload"]), {"person": person}), "Upload site photos")

    def test_data_export_admin_only(self):
        self.as_("pm")
        self.assertEqual(self.client.post(reverse("data_export")).status_code, 403)
        self.as_("provider")
        self.assertRedirects(self.client.get(reverse("reports")), reverse("provider_home"))
        self.as_("admin")
        r = self.client.post(reverse("data_export"))
        z = zipfile.ZipFile(io.BytesIO(b"".join(r.streaming_content)))
        self.assertIn("core.xlsx", z.namelist())
        users = openpyxl.load_workbook(io.BytesIO(z.read("core.xlsx")))["user"]
        self.assertNotIn("password", [c.value for c in users[1]])
        self.assertGreater(users.max_row, 10)

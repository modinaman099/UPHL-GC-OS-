import io
from core.testdata import load
from decimal import Decimal

import openpyxl
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from core.models import Notification, Project, User
from planning.models import Drawing, MaterialItem

from .models import BOQ, Quote, Vendor


def U(name):
    return User.objects.get(username=name)


def xlsx(rows):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = "list.xlsx"
    return buf


class DesignAndProcurementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.p = Project.objects.get(name__startswith="Corporate")  # phase 3, full team

    def as_(self, name):
        self.client.force_login(U(name))

    def test_drawings_by_role(self):
        self.as_("designer")
        self.assertEqual(self.client.get(reverse("drawing_create", args=[self.p.pk, "architectural"])).status_code, 403)
        self.as_("architect")
        self.client.post(reverse("drawing_create", args=[self.p.pk, "architectural"]), {"title": "Ground floor plan", "number": "A-101"})
        d = Drawing.objects.get()
        self.client.post(reverse("drawing_issue", args=[d.pk]))
        d.refresh_from_db()
        self.assertEqual(d.status, "issued")
        self.assertTrue(Notification.objects.filter(user=U("estimator"), text__contains="drawing issued").exists())

    def test_import_submit_reopen(self):
        self.as_("estimator")
        url = reverse("materials_import", args=[self.p.pk])
        bad = xlsx([["Description", "Unit", "Quantity"], ["Tiles", "sq ft", "abc"]])
        self.client.post(url, {"file": bad})
        self.assertFalse(MaterialItem.objects.exists())  # all or nothing
        good = xlsx([["Code", "Description", "Unit", "Quantity", "Kind"],
                     ["FL-1", "Vitrified tiles 600x600", "sq ft", 1200, "standard"],
                     ["FU-1", "Sofa three seater fabric", "nos", 4, ""]])
        self.client.post(url, {"file": good})
        self.assertEqual(MaterialItem.objects.count(), 2)
        self.assertEqual(MaterialItem.objects.get(code="FU-1").kind, "variable")
        self.client.post(reverse("materials_submit", args=[self.p.pk]))
        phases = {ph.number: ph.status for ph in self.p.phases.all()}
        self.assertEqual((phases[3], phases[4]), ("done", "active"))
        self.assertTrue(Notification.objects.filter(user=U("priya"), text__contains="ready for pricing").exists())
        self.assertEqual(self.client.get(reverse("item_create", args=[self.p.pk])).status_code, 403)
        self.as_("pm")
        self.client.post(reverse("materials_reopen", args=[self.p.pk]))
        self.as_("estimator")
        self.assertEqual(self.client.get(reverse("item_create", args=[self.p.pk])).status_code, 200)

    def item(self, project=None, **kw):
        data = dict(project=project or self.p, description="Vitrified tiles 600x600 matt", unit="sq ft",
                    quantity=Decimal("1000"))
        data.update(kw)
        return MaterialItem.objects.create(**data)

    def test_quotes_compare_and_boq_approval(self):
        item = self.item()
        unpriced = self.item(description="Custom reception desk", unit="nos", quantity=1)
        v = Vendor.objects.create(name="Shree Tiles", state="27")
        self.as_("priya")
        self.client.post(item.get_absolute_url(), {"source": "vendor", "vendor": v.pk, "unit_price": "59",
                                                   "price_includes_gst": "on", "gst_rate": "18", "delivery_charge": "2000",
                                                   "quoted_on": "2026-11-01"})
        self.client.post(item.get_absolute_url(), {"source": "online", "seller_name": "BuildMart", "unit_price": "52",
                                                   "gst_rate": "18", "delivery_charge": "0", "quoted_on": "2026-11-02"})
        a, b = Quote.objects.get(vendor=v), Quote.objects.get(seller_name="BuildMart")
        self.assertEqual(a.unit_price_ex_gst, Decimal("50.00"))
        self.assertEqual(a.landed_total, Decimal("61000.00"))  # 50*1000*1.18 + 2000
        self.assertEqual(b.landed_total, Decimal("61360.00"))
        self.client.post(reverse("quote_select", args=[a.pk]))
        self.client.post(reverse("boq_build", args=[self.p.pk]), {"markup": "10"})
        boq = BOQ.objects.get()
        line = boq.lines.get(item=item)
        self.assertEqual(line.rate, Decimal("57.20"))  # (50 + 2000/1000) * 1.10
        self.client.post(reverse("boq_submit", args=[boq.pk]))
        boq.refresh_from_db()
        self.assertEqual(boq.status, "draft")  # the desk has no rate
        boq.lines.filter(item=unpriced).update(rate=45000)
        self.client.post(reverse("boq_submit", args=[boq.pk]))
        boq.refresh_from_db()
        self.assertEqual(boq.status, "pending_approval")
        self.assertEqual(self.client.post(reverse("boq_decide", args=[boq.pk]), {"action": "approve"}).status_code, 403)
        self.as_("pm")
        self.client.post(reverse("boq_decide", args=[boq.pk]), {"action": "approve"})
        boq.refresh_from_db()
        self.assertEqual(boq.status, "approved")
        phases = {ph.number: ph.status for ph in self.p.phases.all()}
        self.assertEqual((phases[5], phases[6], phases[7]), ("skipped", "active", "active"))  # no tender
        self.assertEqual(self.client.get(reverse("boq_export", args=[boq.pk])).status_code, 200)

    def test_past_prices_from_other_projects(self):
        other = Project.objects.get(name__startswith="Retail")
        old = self.item(project=other, description="Vitrified tiles 600x600 glossy")
        Quote.objects.create(item=old, seller_name="Old supplier", unit_price=48, created_by=U("priya"))
        self.as_("priya")
        r = self.client.get(self.item().get_absolute_url())
        self.assertContains(r, "Old supplier")
        self.assertContains(r, "approx.")

    def test_vendor_database_access(self):
        self.as_("architect")
        self.assertEqual(self.client.get(reverse("vendor_list")).status_code, 403)
        self.as_("priya")
        r = self.client.post(reverse("vendor_create"), {"name": "Bad GST", "vendor_type": "dealer", "status": "new",
                                                       "found_on": "2026-11-01", "gstin": "27AAPFU0939F1ZX"})
        self.assertContains(r, "check digit")

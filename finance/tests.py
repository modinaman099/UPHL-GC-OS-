import io
from core.testdata import load
from decimal import Decimal

from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from core.models import Notification, Project, User
from planning.models import MaterialItem
from procurement.models import BOQ, BOQLine, MaterialRequest, PurchaseOrder, Vendor

from .models import BillLine, ClientPayment, VendorBill


def U(name):
    return User.objects.get(username=name)


def bill_post(vendor, number, lines, pos="27"):
    data = {"vendor": vendor.pk, "bill_number": number, "bill_date": "2026-11-05", "place_of_supply": pos,
            "lines-TOTAL_FORMS": str(len(lines)), "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "1",
            "lines-MAX_NUM_FORMS": "1000"}
    for n, (desc, qty, rate, gst) in enumerate(lines):
        data.update({f"lines-{n}-description": desc, f"lines-{n}-hsn_sac": "6907", f"lines-{n}-quantity": qty,
                     f"lines-{n}-unit": "nos", f"lines-{n}-rate": rate, f"lines-{n}-gst_rate": gst,
                     f"lines-{n}-split": "auto"})
    return data


class AfterAwardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        load(no_files=True)
        cls.p = Project.objects.get(name__startswith="Corporate")  # priya = procurement + finance here
        cls.local = Vendor.objects.create(name="Mumbai Ply", state="27")
        cls.outside = Vendor.objects.create(name="Bengaluru Lights", gstin="29AAPFU0939F1ZV")

    def as_(self, name):
        self.client.force_login(U(name))

    def test_gst_split_intra_inter_and_paise(self):
        self.as_("priya")
        self.client.post(reverse("bill_create", args=[self.p.pk]), bill_post(self.local, "MP/1", [("Ply", "10", "100", "18")]))
        self.client.post(reverse("bill_create", args=[self.p.pk]), bill_post(self.outside, "BL/1", [("Lights", "10", "100", "18")]))
        intra, inter = VendorBill.objects.get(bill_number="MP/1"), VendorBill.objects.get(bill_number="BL/1")
        self.assertEqual((intra.totals()["cgst"], intra.totals()["sgst"], intra.totals()["igst"]), (Decimal("90.00"),) * 2 + (Decimal("0.00"),))
        self.assertEqual((inter.totals()["cgst"], inter.totals()["igst"], inter.totals()["total"]), (Decimal("0.00"), Decimal("180.00"), Decimal("1180.00")))
        odd = BillLine.objects.create(bill=intra, description="x", hsn_sac="1", quantity=1, rate=Decimal("10.05"), gst_rate=18)
        self.assertEqual(odd.cgst + odd.sgst, Decimal("1.81"))
        # duplicate bill number for the same vendor is refused
        r = self.client.post(reverse("bill_create", args=[self.p.pk]), bill_post(self.local, "mp/1", [("Ply", "1", "1", "18")]))
        self.assertContains(r, "already recorded")

    def test_bill_payment_flow(self):
        self.as_("priya")
        self.client.post(reverse("bill_create", args=[self.p.pk]), bill_post(self.local, "MP/9", [("Ply", "10", "1000", "18")]))
        b = VendorBill.objects.get(bill_number="MP/9")  # total 11,800
        self.client.post(reverse("bill_action", args=[b.pk]), {"action": "verify"})
        self.client.post(reverse("bill_action", args=[b.pk]), {"action": "request"})
        b.refresh_from_db()
        self.assertEqual(b.status, "payment_requested")
        self.client.post(reverse("bill_pay", args=[b.pk]), {"paid_on": "2026-11-08", "amount": "20000", "mode": "neft"})
        self.assertEqual(b.payments.count(), 0)  # more than the balance
        self.client.post(reverse("bill_pay", args=[b.pk]), {"paid_on": "2026-11-08", "amount": "5000", "mode": "neft", "reference": "UTR1"})
        b.refresh_from_db()
        self.assertEqual((b.status, b.totals()["balance"]), ("part_paid", Decimal("6800.00")))
        self.client.post(reverse("bill_pay", args=[b.pk]), {"paid_on": "2026-11-09", "amount": "6800", "mode": "upi"})
        b.refresh_from_db()
        self.assertEqual(b.status, "paid")
        self.assertContains(self.client.get(reverse("ledger")), "UTR1")
        self.as_("architect")
        self.assertIn(self.client.get(b.get_absolute_url()).status_code, (403, 404))  # 403: no bills tick

    def test_procurement_cannot_pay_without_finance_role(self):
        store = Project.objects.get(name__startswith="Retail")  # priya is procurement only here
        self.as_("priya")
        self.client.post(reverse("bill_create", args=[store.pk]), bill_post(self.local, "MP/77", [("Ply", "1", "100", "18")]))
        b = VendorBill.objects.get(bill_number="MP/77")
        self.client.post(reverse("bill_action", args=[b.pk]), {"action": "verify"})
        self.assertEqual(self.client.post(reverse("bill_pay", args=[b.pk]), {"paid_on": "2026-11-08", "amount": "10", "mode": "neft"}).status_code, 403)

    def test_po_prefilled_from_boq(self):
        item = MaterialItem.objects.create(project=self.p, description="Ply 18mm", unit="sheet", quantity=100)
        boq = BOQ.objects.create(project=self.p, status="approved", created_by=U("priya"))
        BOQLine.objects.create(boq=boq, item=item, vendor=self.local, description="Ply 18mm", unit="sheet", quantity=100, rate=2000)
        self.as_("priya")
        r = self.client.get(reverse("po_create", args=[self.p.pk]), {"vendor": self.local.pk})
        self.assertContains(r, 'value="Ply 18mm"')
        data = {"vendor": self.local.pk, "order_date": "2026-11-10", "form-TOTAL_FORMS": "1", "form-INITIAL_FORMS": "0",
                "form-0-description": "Ply 18mm", "form-0-unit": "sheet", "form-0-quantity": "60", "form-0-rate": "2000",
                "form-0-gst_rate": "18", "form-0-hsn": "4412"}
        self.client.post(reverse("po_create", args=[self.p.pk]), data)
        po = PurchaseOrder.objects.get()
        self.assertTrue(po.number.startswith("PO-"))
        self.assertEqual(po.lines.get().item, item)
        self.local.refresh_from_db()
        self.assertEqual(self.local.status, "active")
        r = self.client.get(reverse("po_create", args=[self.p.pk]), {"vendor": self.local.pk})
        self.assertContains(r, 'value="40.000"')  # only what is left to order

    def test_material_request_cycle(self):
        self.as_("architect")
        self.assertEqual(self.client.get(reverse("mreq_create", args=[self.p.pk])).status_code, 403)
        self.as_("execution")
        self.client.post(reverse("mreq_create", args=[self.p.pk]), {"description": "Tiles broken in unloading", "quantity": "20",
                                                                   "unit": "nos", "reason": "broken", "needed_by": "2026-11-15"})
        mr = MaterialRequest.objects.get()
        self.assertTrue(Notification.objects.filter(user=U("priya"), text__contains="material needed").exists())
        self.as_("priya")
        for st in ("accepted", "ordered", "delivered"):
            self.client.post(reverse("mreq_update", args=[mr.pk]), {"status": st})
        self.as_("execution")
        self.client.post(reverse("mreq_update", args=[mr.pk]), {"status": "closed"})
        mr.refresh_from_db()
        self.assertEqual(mr.status, "closed")

    def test_client_payment_received_notifies_closeout(self):
        self.as_("priya")
        self.client.post(reverse("client_payment_create", args=[self.p.pk]), {"description": "Mobilisation advance", "amount": "500000"})
        cp = ClientPayment.objects.get()
        self.client.post(cp.get_absolute_url(), {"description": "Mobilisation advance", "amount": "500000",
                                                 "received_amount": "500000", "received_on": "2026-11-09", "mode": "rtgs"})
        cp.refresh_from_db()
        self.assertEqual(cp.status, "received")
        self.assertTrue(Notification.objects.filter(user=U("closeout"), text__contains="client payment received").exists())
        self.as_("closeout")
        self.client.post(cp.get_absolute_url(), {"description": "changed", "amount": "1"})
        cp.refresh_from_db()
        self.assertEqual(cp.description, "Mobilisation advance")  # client care can see, not change

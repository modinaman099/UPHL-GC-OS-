from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.urls import reverse
from django.utils import timezone

from core.constants import STATE_CHOICES
from core.models import Project
from core.workflow import money
from procurement.models import GST_RATES, PurchaseOrder, Vendor

User = settings.AUTH_USER_MODEL


class PaymentMode(models.TextChoices):
    NEFT = "neft", "NEFT"
    RTGS = "rtgs", "RTGS"
    IMPS = "imps", "IMPS"
    UPI = "upi", "UPI"
    CHEQUE = "cheque", "Cheque"
    CASH = "cash", "Cash"
    OTHER = "other", "Other"


class VendorBill(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        VERIFIED = "verified", "Verified"
        PAYMENT_REQUESTED = "payment_requested", "Payment requested"
        PART_PAID = "part_paid", "Partly paid"
        PAID = "paid", "Paid"
        DISPUTED = "disputed", "Disputed"

    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="vendor_bills")
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="bills")
    po = models.ForeignKey(PurchaseOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name="bills",
                           verbose_name="Purchase order")
    bill_number = models.CharField(max_length=50)
    bill_date = models.DateField()
    due_date = models.DateField(null=True, blank=True)
    place_of_supply = models.CharField(max_length=2, choices=STATE_CHOICES,
                                       help_text="Usually the state of the site. Decides CGST+SGST or IGST.")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RECEIVED)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    payment_requested_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-bill_date", "-pk"]
        constraints = [models.UniqueConstraint(fields=["vendor", "bill_number"], name="uniq_vendor_bill_no")]

    def __str__(self):
        return f"{self.vendor} bill {self.bill_number}"

    def get_absolute_url(self):
        return reverse("bill_detail", args=[self.pk])

    @property
    def supplier_state(self):
        return self.vendor.state or (self.vendor.gstin[:2] if self.vendor.gstin else "")

    @property
    def is_interstate(self):
        return bool(self.supplier_state) and self.supplier_state != self.place_of_supply

    def totals(self):
        agg = self.lines.aggregate(t=Sum("taxable"), c=Sum("cgst"), s=Sum("sgst"), i=Sum("igst"))
        taxable, cgst, sgst, igst = (money(agg[k]) for k in "tcsi")
        total = taxable + cgst + sgst + igst
        paid = money(self.payments.aggregate(p=Sum("amount"))["p"])
        return {"taxable": taxable, "cgst": cgst, "sgst": sgst, "igst": igst, "gst": cgst + sgst + igst,
                "total": total, "paid": paid, "balance": total - paid}

    def refresh_payment_status(self):
        t = self.totals()
        if t["paid"] and t["paid"] >= t["total"]:
            self.status = self.Status.PAID
        elif t["paid"]:
            self.status = self.Status.PART_PAID
        self.save(update_fields=["status"])

    def recompute_lines(self):
        for ln in self.lines.all():
            ln.save()


class BillLine(models.Model):
    class Split(models.TextChoices):
        AUTO = "auto", "Automatic"
        INTRA = "intra", "CGST + SGST"
        INTER = "inter", "IGST"

    bill = models.ForeignKey(VendorBill, on_delete=models.CASCADE, related_name="lines")
    description = models.CharField(max_length=300)
    hsn_sac = models.CharField("HSN/SAC", max_length=10)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit = models.CharField(max_length=20, blank=True)
    rate = models.DecimalField("Rate (excl. GST)", max_digits=14, decimal_places=2)
    gst_rate = models.DecimalField("GST %", max_digits=5, decimal_places=2, choices=GST_RATES, default=Decimal("18"))
    split = models.CharField("Tax split", max_length=10, choices=Split.choices, default=Split.AUTO)
    taxable = models.DecimalField(max_digits=14, decimal_places=2, editable=False, default=0)
    cgst = models.DecimalField("CGST", max_digits=14, decimal_places=2, editable=False, default=0)
    sgst = models.DecimalField("SGST", max_digits=14, decimal_places=2, editable=False, default=0)
    igst = models.DecimalField("IGST", max_digits=14, decimal_places=2, editable=False, default=0)

    def __str__(self):
        return self.description

    def save(self, *args, **kwargs):
        self.taxable = money(self.quantity * self.rate)
        tax = money(self.taxable * self.gst_rate / 100)
        inter = self.split == self.Split.INTER or (self.split == self.Split.AUTO and self.bill.is_interstate)
        if inter:
            self.cgst = self.sgst = Decimal("0.00")
            self.igst = tax
        else:
            self.cgst = money(tax / 2)
            self.sgst = tax - self.cgst  # odd paise go to SGST so the parts add up exactly
            self.igst = Decimal("0.00")
        super().save(*args, **kwargs)

    @property
    def total(self):
        return self.taxable + self.cgst + self.sgst + self.igst


class Payment(models.Model):
    """Money paid to a vendor against a bill."""

    bill = models.ForeignKey(VendorBill, on_delete=models.PROTECT, related_name="payments")
    paid_on = models.DateField(default=timezone.localdate)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
    mode = models.CharField(max_length=10, choices=PaymentMode.choices, default=PaymentMode.NEFT)
    reference = models.CharField("UTR / cheque no.", max_length=100, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-paid_on", "-pk"]

    def __str__(self):
        return f"Payment {self.amount} to {self.bill.vendor} on {self.paid_on:%d/%m/%Y}"

    @property
    def project(self):
        return self.bill.project

    def get_absolute_url(self):
        return self.bill.get_absolute_url()


class ClientPayment(models.Model):
    """Money the client owes the firm (milestones, invoices) and what was received."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PARTLY = "partly", "Partly received"
        RECEIVED = "received", "Received"

    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="client_payments")
    description = models.CharField("Milestone / invoice", max_length=200)
    invoice_number = models.CharField(max_length=50, blank=True)
    amount = models.DecimalField("Amount due (incl. GST)", max_digits=14, decimal_places=2)
    due_date = models.DateField(null=True, blank=True)
    received_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    received_on = models.DateField(null=True, blank=True)
    mode = models.CharField(max_length=10, choices=PaymentMode.choices, blank=True)
    reference = models.CharField("UTR / cheque no.", max_length=100, blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING, editable=False)
    recorded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_date", "pk"]

    def __str__(self):
        return f"{self.description} ({self.project.code})"

    def get_absolute_url(self):
        return reverse("client_payment_edit", args=[self.pk])

    def save(self, *args, **kwargs):
        self.status = (self.Status.RECEIVED if self.received_amount >= self.amount else
                       self.Status.PARTLY if self.received_amount > 0 else self.Status.PENDING)
        super().save(*args, **kwargs)

    @property
    def balance(self):
        return self.amount - self.received_amount

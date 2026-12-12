from decimal import Decimal

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.constants import STATE_CHOICES
from core.models import Project, UpperCharField
from core.validators import validate_gstin, validate_pan
from core.workflow import money
from planning.models import MaterialItem

User = settings.AUTH_USER_MODEL
GST_RATES = [(Decimal(r), f"{r}%") for r in ("0", "0.25", "3", "5", "12", "18", "28")]


class Vendor(models.Model):
    class Type(models.TextChoices):
        MANUFACTURER = "manufacturer", "Manufacturer"
        DEALER = "dealer", "Dealer / distributor"
        CONTRACTOR = "contractor", "Contractor / fabricator"
        SERVICE = "service", "Service provider"
        ONLINE = "online", "Online seller"

    class Status(models.TextChoices):
        NEW = "new", "New (not yet used)"
        ACTIVE = "active", "Active"
        PAST = "past", "Past vendor"
        BLOCKED = "blocked", "Do not use"

    name = models.CharField(max_length=200)
    vendor_type = models.CharField(max_length=20, choices=Type.choices, default=Type.DEALER)
    supplies = models.CharField("What they supply", max_length=300, blank=True)
    contact_person = models.CharField(max_length=100, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    city = models.CharField(max_length=100, blank=True)
    state = models.CharField(max_length=2, choices=STATE_CHOICES, blank=True)
    gstin = UpperCharField("GSTIN", max_length=15, blank=True, validators=[validate_gstin])
    pan = UpperCharField("PAN", max_length=10, blank=True, validators=[validate_pan])
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW)
    found_on = models.DateField(default=timezone.localdate)
    found_for = models.ForeignKey(MaterialItem, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                  help_text="The item this vendor was found for, if any.")
    found_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    why_suits = models.TextField("Why they suit", blank=True)
    notes = models.TextField(blank=True)
    extra = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("vendor_detail", args=[self.pk])

    def clean(self):
        from core.validators import gstin_consistency_errors

        if errors := gstin_consistency_errors(self.gstin, self.pan, self.state):
            from django.core.exceptions import ValidationError

            raise ValidationError(errors)


class Quote(models.Model):
    class Source(models.TextChoices):
        ONLINE = "online", "Lowest online price"
        PAST_ORDER = "past_order", "Past order price"
        VENDOR = "vendor", "Vendor quotation"
        WEB = "web", "Web lookup"

    item = models.ForeignKey(MaterialItem, on_delete=models.CASCADE, related_name="quotes")
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.VENDOR)
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, null=True, blank=True, related_name="quotes")
    seller_name = models.CharField("Seller (if not in vendor list)", max_length=200, blank=True)
    unit_price = models.DecimalField(max_digits=14, decimal_places=2)
    price_includes_gst = models.BooleanField("Price includes GST", default=False)
    gst_rate = models.DecimalField("GST %", max_digits=5, decimal_places=2, default=Decimal("18"))
    delivery_included = models.BooleanField(default=False)
    delivery_charge = models.DecimalField("Delivery charge (total)", max_digits=12, decimal_places=2, default=0)
    lead_time_days = models.PositiveIntegerField("Delivery time (days)", null=True, blank=True)
    quoted_on = models.DateField(default=timezone.localdate)
    source_link = models.URLField(max_length=500, blank=True)
    approximate = models.BooleanField(default=False, help_text="A close match, not the exact item.")
    notes = models.TextField(blank=True)
    selected = models.BooleanField(default=False)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["unit_price"]
        constraints = [models.UniqueConstraint(fields=["item"], condition=models.Q(selected=True), name="one_selected_quote")]

    def __str__(self):
        return f"{self.seller} {self.unit_price}"

    @property
    def project(self):
        return self.item.project

    def get_absolute_url(self):
        return self.item.get_absolute_url()

    @property
    def seller(self):
        return self.vendor.name if self.vendor else self.seller_name or "Unknown seller"

    @property
    def unit_price_ex_gst(self):
        if self.price_includes_gst:
            return money(self.unit_price / (1 + self.gst_rate / 100))
        return money(self.unit_price)

    @property
    def landed_total(self):
        """What the whole quantity costs including GST and delivery: the number to compare."""
        qty = self.item.quantity
        return money(self.unit_price_ex_gst * qty * (1 + self.gst_rate / 100) + self.delivery_charge)


class BOQ(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending_approval", "Waiting for approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        SUPERSEDED = "superseded", "Replaced by a newer revision"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="boqs")
    revision = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    markup_percent = models.DecimalField("Markup %", max_digits=5, decimal_places=2, default=0)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    submitted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    submitted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-revision"]
        constraints = [models.UniqueConstraint(fields=["project", "revision"], name="uniq_boq_revision")]

    def __str__(self):
        return f"BOQ rev {self.revision}, {self.project.code}"

    def get_absolute_url(self):
        return reverse("boq_detail", args=[self.pk])

    def totals(self):
        lines = list(self.lines.all())
        sub = sum((ln.amount for ln in lines), Decimal(0))
        gst = sum((ln.gst_amount for ln in lines), Decimal(0))
        return {"subtotal": money(sub), "gst": money(gst), "total": money(sub + gst), "count": len(lines),
                "unpriced": sum(1 for ln in lines if not ln.rate)}


class BOQLine(models.Model):
    boq = models.ForeignKey(BOQ, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(MaterialItem, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    vendor = models.ForeignKey(Vendor, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    description = models.CharField(max_length=300)
    unit = models.CharField(max_length=20)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    rate = models.DecimalField("Rate (excl. GST)", max_digits=14, decimal_places=2, default=0)
    gst_rate = models.DecimalField("GST %", max_digits=5, decimal_places=2, default=Decimal("18"))
    hsn = models.CharField("HSN/SAC", max_length=10, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.description

    @property
    def amount(self):
        return money(self.quantity * self.rate)

    @property
    def gst_amount(self):
        return money(self.amount * self.gst_rate / 100)


class PurchaseOrder(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent to vendor"
        CONFIRMED = "confirmed", "Confirmed by vendor"
        PART_DELIVERED = "part_delivered", "Partly delivered"
        DELIVERED = "delivered", "Delivered"
        CANCELLED = "cancelled", "Cancelled"

    project = models.ForeignKey(Project, on_delete=models.PROTECT, related_name="purchase_orders")
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="purchase_orders")
    number = models.CharField(max_length=30, unique=True, editable=False)
    order_date = models.DateField(default=timezone.localdate)
    expected_date = models.DateField("Expected delivery", null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-order_date", "-pk"]

    def __str__(self):
        return f"{self.number} · {self.vendor}"

    def get_absolute_url(self):
        return reverse("po_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        if not self.number:
            prefix = f"PO-{timezone.localdate().year}-"
            used = PurchaseOrder.objects.filter(number__startswith=prefix).values_list("number", flat=True)
            self.number = f"{prefix}{max((int(n.rsplit('-', 1)[1]) for n in used), default=0) + 1:04d}"
        super().save(*args, **kwargs)

    def totals(self):
        lines = list(self.lines.all())
        sub = sum((ln.amount for ln in lines), Decimal(0))
        gst = sum((ln.gst_amount for ln in lines), Decimal(0))
        return {"subtotal": money(sub), "gst": money(gst), "total": money(sub + gst)}


class POLine(models.Model):
    po = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(MaterialItem, on_delete=models.SET_NULL, null=True, blank=True, related_name="po_lines")
    description = models.CharField(max_length=300)
    unit = models.CharField(max_length=20)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    rate = models.DecimalField("Rate (excl. GST)", max_digits=14, decimal_places=2)
    gst_rate = models.DecimalField("GST %", max_digits=5, decimal_places=2, default=Decimal("18"))
    hsn = models.CharField("HSN/SAC", max_length=10, blank=True)

    def __str__(self):
        return self.description

    @property
    def amount(self):
        return money(self.quantity * self.rate)

    @property
    def gst_amount(self):
        return money(self.amount * self.gst_rate / 100)


class MaterialRequest(models.Model):
    """Broken or extra material asked for by the site (execution) or client care, handled by procurement."""

    class Reason(models.TextChoices):
        BROKEN = "broken", "Broken / damaged"
        EXTRA = "extra", "More needed"
        REPAIR = "repair", "For a repair after handoff"

    class Status(models.TextChoices):
        RAISED = "raised", "Raised"
        ACCEPTED = "accepted", "Accepted"
        ORDERED = "ordered", "Ordered"
        DELIVERED = "delivered", "Delivered"
        CLOSED = "closed", "Closed"
        REJECTED = "rejected", "Rejected"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="material_requests")
    item = models.ForeignKey(MaterialItem, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    description = models.CharField("What is needed", max_length=300)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit = models.CharField(max_length=20)
    reason = models.CharField(max_length=20, choices=Reason.choices)
    needed_by = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RAISED)
    po = models.ForeignKey(PurchaseOrder, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    notes = models.TextField(blank=True)
    response = models.TextField("Procurement's reply", blank=True)
    raised_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.description} ({self.get_reason_display().lower()})"

    def get_absolute_url(self):
        return reverse("mreq_detail", args=[self.pk])

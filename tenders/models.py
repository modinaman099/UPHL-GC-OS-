from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.constants import STATE_CHOICES
from core.models import Project

User = settings.AUTH_USER_MODEL


class Tender(models.Model):
    class Status(models.TextChoices):
        FOUND = "found", "Found"
        IN_REVIEW = "in_review", "In review"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        FILING = "filing", "Filing"
        SUBMITTED = "submitted", "Submitted"
        WON = "won", "Won"
        LOST = "lost", "Lost"

    title = models.CharField(max_length=300)
    organisation = models.CharField(max_length=200)
    reference_no = models.CharField("Tender ID / reference", max_length=100, blank=True)
    state = models.CharField("State / region", max_length=2, choices=STATE_CHOICES)
    location = models.CharField(max_length=200, blank=True)
    estimated_value = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    scope = models.TextField("Scope of work", blank=True)
    tender_fee = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    emd = models.DecimalField("EMD", max_digits=12, decimal_places=2, null=True, blank=True)
    security_deposit = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    closing_at = models.DateTimeField("Closing date and time")
    duration = models.CharField("Project duration", max_length=100, blank=True)
    eligibility = models.TextField("Eligibility requirements", blank=True)
    link = models.URLField("Official tender link", max_length=500, blank=True)
    why_suits = models.TextField("Why it suits the firm", blank=True)
    extra = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.FOUND)
    analysis = models.TextField(blank=True, help_text="Bid officer's review notes.")
    project = models.OneToOneField(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="tender")
    sent_for_review_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    submission_ref = models.CharField("Submission reference", max_length=100, blank=True)
    loa_date = models.DateField("LOA date", null=True, blank=True)
    lost_reason = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["closing_at"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("tender_detail", args=[self.pk])

    @property
    def is_closing_soon(self):
        return self.status in (self.Status.FOUND, self.Status.IN_REVIEW, self.Status.APPROVED, self.Status.FILING) \
            and self.closing_at - timezone.now() < timezone.timedelta(days=7)

    @property
    def is_past_closing(self):
        return self.closing_at < timezone.now()


class VaultDocument(models.Model):
    """A firm document used in tenders (certificates, financials, registrations)."""

    title = models.CharField(max_length=200)
    category = models.CharField(max_length=100, help_text="e.g. Financials, Registration, Experience")
    year = models.CharField(max_length=20, blank=True, help_text="e.g. 2024 or 2024-25")
    expiry_date = models.DateField(null=True, blank=True)
    tags = models.CharField(max_length=300, blank=True, help_text="Words to find it by, separated by commas")
    notes = models.TextField(blank=True)
    expiry_notified = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["category", "title"]

    def __str__(self):
        return f"{self.title}{f' ({self.year})' if self.year else ''}"

    def get_absolute_url(self):
        return reverse("vault_detail", args=[self.pk])

    @property
    def expiry_state(self):
        if not self.expiry_date:
            return ""
        days = (self.expiry_date - timezone.localdate()).days
        return "expired" if days < 0 else "soon" if days <= 30 else ""


class ChecklistTemplate(models.Model):
    """A reusable list of documents tenders usually ask for. Editable in Settings."""

    name = models.CharField(max_length=100)
    items = models.TextField(help_text="One document per line. Start a line with * if it is optional.")
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    def lines(self):
        for line in self.items.splitlines():
            line = line.strip()
            if line:
                yield (line[1:].strip(), False) if line.startswith("*") else (line, True)


class TenderChecklistItem(models.Model):
    tender = models.ForeignKey(Tender, on_delete=models.CASCADE, related_name="checklist")
    name = models.CharField(max_length=200)
    required = models.BooleanField(default=True)
    vault_document = models.ForeignKey(VaultDocument, on_delete=models.SET_NULL, null=True, blank=True)
    ticked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    ticked_at = models.DateTimeField(null=True, blank=True)
    order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["order", "pk"]

    def __str__(self):
        return self.name

    @property
    def project(self):
        return self.tender.project

    def get_absolute_url(self):
        return self.tender.get_absolute_url() + "#filing"


class TenderSearchProfile(models.Model):
    """The firm's tender search criteria, for bid scouts to follow (blueprint Phase 1 form)."""

    name = models.CharField(max_length=100)
    states = models.CharField("States or regions", max_length=300, blank=True)
    min_value = models.DecimalField("Minimum tender value", max_digits=15, decimal_places=2, null=True, blank=True)
    max_value = models.DecimalField("Maximum tender value", max_digits=15, decimal_places=2, null=True, blank=True)
    max_security_deposit = models.DecimalField(max_digits=15, decimal_places=2, null=True, blank=True)
    deadline_requirements = models.CharField(max_length=200, blank=True)
    project_duration = models.CharField(max_length=200, blank=True)
    preferred_organisations = models.TextField(blank=True)
    eligibility_limit = models.TextField(blank=True)
    tender_preference = models.TextField(blank=True)
    exclude = models.TextField("Tenders to exclude", blank=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

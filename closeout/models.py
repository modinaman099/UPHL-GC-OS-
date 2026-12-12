from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.models import Project

User = settings.AUTH_USER_MODEL


class HandoffReport(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft (execution manager)"
        SUBMITTED = "submitted", "Waiting for verification"
        VERIFIED = "verified", "Verified, waiting for approval"
        APPROVED = "approved", "Approved (final)"

    project = models.OneToOneField(Project, on_delete=models.CASCADE, related_name="handoff")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    data = models.JSONField(default=dict)
    generated_at = models.DateTimeField(default=timezone.now)
    exec_notes = models.TextField("Execution manager's notes", blank=True)
    ccm_notes = models.TextField("Verification notes", blank=True)
    return_comment = models.TextField(blank=True)
    submitted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    submitted_at = models.DateTimeField(null=True, blank=True)
    verified_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    approved_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Handoff report, {self.project.code}"

    def get_absolute_url(self):
        return reverse("handoff", args=[self.project_id])


class CareItem(models.Model):
    """Everything after handoff: warranty, maintenance, payment catch-ups, changes."""

    class Kind(models.TextChoices):
        WARRANTY = "warranty", "Warranty issue"
        MAINTENANCE = "maintenance", "Maintenance"
        PAYMENT = "payment", "Payment catch-up"
        CHANGE = "change", "Change request"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In progress"
        RESOLVED = "resolved", "Resolved"
        CLOSED = "closed", "Closed"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="care_items")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    reported_on = models.DateField(default=timezone.localdate)
    due_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    resolution = models.TextField(blank=True)
    resolved_on = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["status", "-reported_on"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("care_edit", args=[self.pk])

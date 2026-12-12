from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.models import Project

User = settings.AUTH_USER_MODEL


class Snag(models.Model):
    class Priority(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    class Status(models.TextChoices):
        RAISED = "raised", "Raised"
        ACKNOWLEDGED = "acknowledged", "Acknowledged"
        IN_PROGRESS = "in_progress", "In progress"
        FIXED = "fixed", "Fixed (to verify)"
        VERIFIED = "verified", "Verified"
        CLOSED = "closed", "Closed"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="snags")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.MEDIUM)
    due_date = models.DateField()
    raised_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="snags_raised")
    assigned_to = models.ForeignKey(User, on_delete=models.PROTECT, related_name="snags_assigned")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RAISED)
    overdue_notified = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_date", "-pk"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("snag_detail", args=[self.pk])

    OPEN = ("raised", "acknowledged", "in_progress")

    @property
    def is_overdue(self):
        return self.status in self.OPEN and self.due_date < timezone.localdate()


class SnagEvent(models.Model):
    """One line of the snag's history: a status change or a comment."""

    snag = models.ForeignKey(Snag, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    from_status = models.CharField(max_length=20, blank=True)
    to_status = models.CharField(max_length=20, blank=True)
    text = models.TextField(blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]

    def __str__(self):
        return f"{self.actor}: {self.from_status}→{self.to_status} {self.text[:40]}"

    @property
    def to_label(self):
        return Snag.Status(self.to_status).label if self.to_status else ""

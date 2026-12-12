from django.conf import settings
from django.db import models
from django.urls import reverse

from core.constants import PHASES
from core.models import Project

User = settings.AUTH_USER_MODEL


class Provider(models.Model):
    """An outside company the firm can send work requests to (us, or any other provider)."""

    name = models.CharField(max_length=200)
    contact_person = models.CharField(max_length=100, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name


class ProviderUser(models.Model):
    """A login that belongs to a provider. It sees only that provider's requests."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="provider_link")
    provider = models.ForeignKey(Provider, on_delete=models.CASCADE, related_name="logins")

    def __str__(self):
        return f"{self.user} @ {self.provider}"


class Service(models.Model):
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    phases = models.CharField("Offered in phases", max_length=50, help_text="Phase numbers, e.g. 3 or 4,6")
    provider = models.ForeignKey(Provider, on_delete=models.SET_NULL, null=True, blank=True,
                                 help_text="Who does it. Empty = the first active provider.")
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def phase_numbers(self):
        return {int(x) for x in self.phases.replace(" ", "").split(",") if x.isdigit()}


class WorkRequest(models.Model):
    class Status(models.TextChoices):
        SENT = "sent", "Sent"
        ACCEPTED = "accepted", "Accepted"
        IN_PROGRESS = "in_progress", "In progress"
        DELIVERED = "delivered", "Delivered"
        CHANGE_REQUESTED = "change_requested", "Change requested"
        CLOSED = "closed", "Closed"

    project = models.ForeignKey(Project, on_delete=models.PROTECT, null=True, blank=True, related_name="work_requests",
                                help_text="Empty only for tender-stage work (phases 1 and 2) before a project exists.")
    phase = models.PositiveSmallIntegerField(choices=PHASES)
    service = models.ForeignKey(Service, on_delete=models.PROTECT, related_name="requests")
    provider = models.ForeignKey(Provider, on_delete=models.PROTECT, related_name="requests")
    title = models.CharField("What is needed", max_length=200)
    details = models.TextField(blank=True)
    deadline = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SENT)
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    requested_role = models.CharField(max_length=30, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("request_detail", args=[self.pk])

    def get_provider_url(self):
        return reverse("provider_request", args=[self.pk])


class WorkRequestEvent(models.Model):
    request = models.ForeignKey(WorkRequest, on_delete=models.CASCADE, related_name="events")
    actor = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    to_status = models.CharField(max_length=20, blank=True)
    text = models.TextField(blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["at"]

    @property
    def to_label(self):
        return WorkRequest.Status(self.to_status).label if self.to_status else ""

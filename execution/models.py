import datetime

from django.conf import settings
from django.db import models
from django.db.models import Sum
from django.urls import reverse

from core.constants import PHASES, Role
from core.models import Employee, Project
from planning.models import MaterialItem
from procurement.models import POLine

User = settings.AUTH_USER_MODEL


class WorkPhaseTemplate(models.Model):
    name = models.CharField(max_length=100)
    phases = models.TextField(help_text="One work phase per line: Name | weeks. Letters A, B, C… are given in order.")
    active = models.BooleanField(default=True)

    def __str__(self):
        return self.name

    def lines(self):
        for line in self.phases.splitlines():
            if line.strip():
                name, _, weeks = line.partition("|")
                try:
                    w = max(1, int(weeks.strip() or 1))
                except ValueError:
                    w = 1
                yield name.strip(), w


class WorkPhase(models.Model):
    class Status(models.TextChoices):
        PLANNED = "planned", "Planned"
        IN_PROGRESS = "in_progress", "In progress"
        DONE = "done", "Done"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="work_phases")
    letter = models.CharField(max_length=3)
    name = models.CharField(max_length=150)
    planned_start = models.DateField(null=True, blank=True)
    planned_end = models.DateField("Target date", null=True, blank=True)
    actual_start = models.DateField(null=True, blank=True)
    actual_end = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PLANNED)
    progress = models.PositiveSmallIntegerField("Progress %", default=0)
    weekly_target = models.TextField(blank=True, help_text="What should be finished each week.")
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["letter"]
        constraints = [models.UniqueConstraint(fields=["project", "letter"], name="uniq_work_phase_letter")]

    def __str__(self):
        return f"Phase {self.letter}: {self.name}"

    @property
    def is_late(self):
        return self.status != self.Status.DONE and self.planned_end and self.planned_end < datetime.date.today()


class DeliveryScheduleItem(models.Model):
    """'For phase A, these are the items you should be receiving' with a due date."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="delivery_schedule")
    work_phase = models.ForeignKey(WorkPhase, on_delete=models.SET_NULL, null=True, blank=True, related_name="deliveries")
    item = models.ForeignKey(MaterialItem, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    po_line = models.ForeignKey(POLine, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                verbose_name="Order line")
    description = models.CharField(max_length=300)
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    unit = models.CharField(max_length=20)
    due_date = models.DateField()
    fabrication = models.BooleanField("Custom / needs fabrication time", default=False)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["due_date", "pk"]

    def __str__(self):
        return f"{self.description} by {self.due_date:%d/%m/%Y}"

    @property
    def received(self):
        return self.receipts.filter(confirmed=True).aggregate(q=Sum("quantity"))["q"] or 0

    @property
    def is_due(self):
        return self.due_date <= datetime.date.today() and self.received < self.quantity


class MaterialReceipt(models.Model):
    class Condition(models.TextChoices):
        OK = "ok", "Good"
        DAMAGED = "damaged", "Some damaged"
        SHORT = "short", "Short supply"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="material_receipts")
    schedule_item = models.ForeignKey(DeliveryScheduleItem, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name="receipts", verbose_name="Scheduled delivery")
    po_line = models.ForeignKey(POLine, on_delete=models.SET_NULL, null=True, blank=True, related_name="receipts",
                                verbose_name="Order line")
    description = models.CharField(max_length=300)
    quantity = models.DecimalField("Quantity received", max_digits=14, decimal_places=3)
    received_on = models.DateField()
    condition = models.CharField(max_length=10, choices=Condition.choices, default=Condition.OK)
    reported_by = models.ForeignKey(Employee, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                    verbose_name="On-site manager who reported it")
    notes = models.TextField(blank=True)
    confirmed = models.BooleanField(default=False, help_text="Proof photos attached and submitted.")
    logged_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-received_on", "-pk"]

    def __str__(self):
        return f"{self.quantity:g} × {self.description} on {self.received_on:%d/%m/%Y}"

    def get_absolute_url(self):
        return reverse("receipt_detail", args=[self.pk])


class SiteUpdate(models.Model):
    class Kind(models.TextChoices):
        DAILY_PHOTOS = "daily_photos", "Daily site photos"
        WEEKLY_VIDEO = "weekly_video", "Weekly progress video"
        PROGRESS = "progress", "Progress note"
        ISSUE = "issue", "Problem on site"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="site_updates")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.DAILY_PHOTOS)
    work_phase = models.ForeignKey(WorkPhase, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reported_by = models.ForeignKey(Employee, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                    verbose_name="On-site manager who sent it")
    notes = models.TextField(blank=True)
    submitted = models.BooleanField(default=False)
    task = models.ForeignKey("Task", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()}, {self.created_at:%d/%m/%Y}"

    def get_absolute_url(self):
        return reverse("update_detail", args=[self.pk])


class TaskTemplate(models.Model):
    class Frequency(models.TextChoices):
        DAILY = "daily", "Every day"
        WEEKLY = "weekly", "Every week"
        ONCE = "once", "Once per project"

    class Kind(models.TextChoices):
        GENERIC = "generic", "General task (mark done)"
        SITE_PHOTOS = "site_photos", "Site photos (done by a photo update)"
        WEEKLY_VIDEO = "weekly_video", "Progress video (done by a video update)"
        MATERIAL_PROOF = "material_proof", "Proof of delivery (one per due delivery)"
        CLIENT_PAYMENT = "client_payment", "Confirm client payment (repeats until paid in full)"
        VERIFY_HANDOFF = "verify_handoff", "Verify the handoff report (while waiting)"
        CARE_REVIEW = "care_review", "Review client care (until maintenance ends)"

    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    role = models.CharField("Given to", max_length=30, choices=Role.choices)
    project_phase = models.PositiveSmallIntegerField("While project is in phase", choices=PHASES)
    frequency = models.CharField(max_length=10, choices=Frequency.choices)
    weekday = models.PositiveSmallIntegerField("Due on (weekly)", choices=[(i, d) for i, d in enumerate(
        ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"])], default=4)
    due_time = models.TimeField(default=datetime.time(19, 0))
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.GENERIC)
    requires_proof = models.BooleanField("Needs a file to complete", default=False)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["project_phase", "name"]

    def __str__(self):
        return self.name


class Task(models.Model):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        DONE = "done", "Done"
        CANCELLED = "cancelled", "Cancelled"

    template = models.ForeignKey(TaskTemplate, on_delete=models.SET_NULL, null=True, blank=True, related_name="tasks")
    # Empty only for tender-stage steps (the project does not exist yet).
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True, related_name="tasks")
    assignee = models.ForeignKey(User, on_delete=models.PROTECT, related_name="tasks")
    assigned_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                    help_text="Set when the admin or the project manager gave this task by hand.")
    handoff_key = models.CharField(max_length=60, blank=True, help_text="Set on tasks made by the handoff engine.")
    link = models.CharField(max_length=300, blank=True, help_text="Where the work is done.")
    role = models.CharField(max_length=30, choices=Role.choices)
    kind = models.CharField(max_length=20, choices=TaskTemplate.Kind.choices, default=TaskTemplate.Kind.GENERIC)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    period_key = models.CharField(max_length=30, blank=True)
    schedule_item = models.ForeignKey(DeliveryScheduleItem, on_delete=models.CASCADE, null=True, blank=True, related_name="tasks")
    due_at = models.DateTimeField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    note = models.TextField(blank=True)
    flagged = models.BooleanField("Flagged as issue", default=False)
    flagged_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["due_at"]
        constraints = [
            models.UniqueConstraint(fields=["template", "project", "assignee", "period_key"],
                                    condition=models.Q(template__isnull=False), name="uniq_task_period"),
            models.UniqueConstraint(fields=["project", "assignee", "handoff_key"],
                                    condition=models.Q(status="open") & ~models.Q(handoff_key=""),
                                    name="uniq_open_handoff_task"),
        ]
        indexes = [models.Index(fields=["status", "due_at"])]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("task_detail", args=[self.pk])

    @property
    def is_overdue(self):
        from django.utils import timezone

        return self.status == self.Status.OPEN and self.due_at < timezone.now()

    @property
    def where(self):
        return self.project.code if self.project_id else "Tender"

    @property
    def source(self):
        if self.assigned_by_id:
            return f"Assigned by {self.assigned_by}"
        return "Next step" if self.handoff_key else "Recurring"

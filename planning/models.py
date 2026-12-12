from django.conf import settings
from django.db import models
from django.urls import reverse

from core.models import Project

User = settings.AUTH_USER_MODEL


class Drawing(models.Model):
    class Kind(models.TextChoices):
        ARCHITECTURAL = "architectural", "Architectural"
        INTERIOR = "interior", "Interior design"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="drawings")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    title = models.CharField(max_length=200)
    number = models.CharField("Drawing number", max_length=50, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    issued_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["kind", "number", "title"]

    def __str__(self):
        return f"{self.number} {self.title}".strip()

    def get_absolute_url(self):
        return reverse("drawing_detail", args=[self.pk])


class MaterialList(models.Model):
    """The project's list of quantity. Draft while the estimator works; submitted to procurement."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted to procurement"

    project = models.OneToOneField(Project, on_delete=models.CASCADE, related_name="material_list")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    submitted_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    submitted_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"List of quantity, {self.project.code}"


class MaterialItem(models.Model):
    class Kind(models.TextChoices):
        STANDARD = "standard", "Standard"
        VARIABLE = "variable", "Variable"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="material_items")
    code = models.CharField("Item code", max_length=30, blank=True)
    category = models.CharField(max_length=100, blank=True, help_text="e.g. Flooring, Electrical, Furniture")
    description = models.CharField(max_length=300)
    specification = models.TextField(blank=True, help_text="Size, material, finish, model")
    brand = models.CharField(max_length=100, blank=True)
    unit = models.CharField(max_length=20, help_text="e.g. nos, sq ft, rft, sheet, kg")
    quantity = models.DecimalField(max_digits=14, decimal_places=3)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.VARIABLE,
                            help_text="Standard: fixed brand/model. Variable: depends on size, material or quality.")
    work_phase = models.CharField("Work phase", max_length=5, blank=True, help_text="A, B, C… if known")
    hsn = models.CharField("HSN/SAC", max_length=10, blank=True)
    notes = models.TextField(blank=True)
    extra = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["category", "code", "pk"]

    def __str__(self):
        return self.description

    def get_absolute_url(self):
        return reverse("item_detail", args=[self.pk])

    @property
    def selected_quote(self):
        return next((q for q in self.quotes.all() if q.selected), None)

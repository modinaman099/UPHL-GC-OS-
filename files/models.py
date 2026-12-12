from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.urls import reverse

from core.models import Project

from . import kinds


class StoredFile(models.Model):
    """A named file on a record (tender, phase, bill, snag…). Content lives in its versions."""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    parent = GenericForeignKey("content_type", "object_id")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True, related_name="files")
    name = models.CharField(max_length=255)
    tag = models.SlugField(max_length=30, blank=True, help_text="Purpose on the record, e.g. loa, proof, delivery")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    is_deleted = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse("file_detail", args=[self.pk])

    @property
    def kind(self):
        return kinds.kind_of(self.name)

    @property
    def icon(self):
        return kinds.ICONS[self.kind]

    @property
    def latest(self):
        # Uses prefetched versions when the caller prefetched them.
        return max(self.versions.all(), key=lambda v: v.number, default=None)

    @classmethod
    def on(cls, obj, tag=None):
        qs = cls.objects.filter(
            content_type=ContentType.objects.get_for_model(obj), object_id=obj.pk, is_deleted=False
        )
        return qs if tag is None else qs.filter(tag=tag)


class FileVersion(models.Model):
    class Preview(models.TextChoices):
        ORIGINAL = "original", "Shown from the file itself"
        PENDING = "pending", "Preparing"
        READY = "ready", "Ready"
        FAILED = "failed", "Could not be made"
        NONE = "none", "Download only"

    file = models.ForeignKey(StoredFile, on_delete=models.CASCADE, related_name="versions")
    number = models.PositiveIntegerField()
    key = models.CharField(max_length=500, unique=True)
    original_name = models.CharField(max_length=255)
    size = models.BigIntegerField()
    mime = models.CharField(max_length=150)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    uploaded_at = models.DateTimeField(auto_now_add=True)
    preview = models.CharField(max_length=20, choices=Preview.choices)
    preview_key = models.CharField(max_length=500, blank=True)
    preview_mime = models.CharField(max_length=150, blank=True)
    preview_error = models.TextField(blank=True)

    class Meta:
        ordering = ["-number"]
        constraints = [models.UniqueConstraint(fields=["file", "number"], name="uniq_file_version")]

    def __str__(self):
        return f"{self.file} v{self.number}"

    @property
    def kind(self):
        return kinds.kind_of(self.original_name)

    @staticmethod
    def preview_for(name):
        k = kinds.kind_of(name)
        if k in kinds.CONVERTED:
            return FileVersion.Preview.PENDING
        return FileVersion.Preview.NONE if k in (kinds.OTHER, kinds.DESIGN) else FileVersion.Preview.ORIGINAL


class PendingUpload(models.Model):
    """An upload in progress. Ties an S3 key to the user and record it was started for."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=500, unique=True)
    upload_id = models.CharField(max_length=300)
    filename = models.CharField(max_length=255)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    parent = GenericForeignKey("content_type", "object_id")
    target_file = models.ForeignKey(StoredFile, on_delete=models.CASCADE, null=True, blank=True)
    tag = models.SlugField(max_length=30, blank=True)
    uploaded = models.BooleanField(default=False)  # bytes are in storage, not yet registered
    size = models.BigIntegerField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

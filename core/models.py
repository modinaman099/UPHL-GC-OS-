from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import cached_property

from .constants import PHASES, STATE_CHOICES, Role
from .validators import gstin_consistency_errors, validate_gstin, validate_pan


class UpperCharField(models.CharField):
    """Stores trimmed upper-case text (GSTIN, PAN), so validators see the clean value."""

    def to_python(self, value):
        value = super().to_python(value)
        return value.strip().upper() if isinstance(value, str) else value


class Firm(models.Model):
    """The firm's own details. There is one row (pk=1)."""

    name = models.CharField(max_length=200)
    legal_name = models.CharField(max_length=200, blank=True)
    gstin = UpperCharField("GSTIN", max_length=15, blank=True, validators=[validate_gstin])
    pan = UpperCharField("PAN", max_length=10, blank=True, validators=[validate_pan])
    state = models.CharField(max_length=2, choices=STATE_CHOICES, blank=True)
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)

    def __str__(self):
        return self.name

    def clean(self):
        if errors := gstin_consistency_errors(self.gstin, self.pan, self.state):
            from django.core.exceptions import ValidationError

            raise ValidationError(errors)

    @classmethod
    def get(cls):
        return cls.objects.get_or_create(pk=1, defaults={"name": "My Firm"})[0]


class Position(models.Model):
    """A job in the firm (Bid officer, Architect...). The admin edits these on Positions and access.

    `role` is the dashboard the position opens to; it also decides which workflow steps (approve a BOQ,
    verify a handoff...) the person can take. `permissions` are the ticks: "area.action" strings.
    """

    class Scope(models.TextChoices):
        ALL = "all", "All projects"
        ASSIGNED = "assigned", "Assigned projects only"
        OWN = "own", "Own work only"

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    role = models.CharField("Dashboard it opens to", max_length=30, choices=Role.choices)
    scope = models.CharField(max_length=20, choices=Scope.choices, default=Scope.ASSIGNED)
    permissions = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)
    is_system = models.BooleanField(default=False, help_text="The Admin position: full access, fixed.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-is_system", "pk"]

    def __str__(self):
        return self.name

    @property
    def dashboard_label(self):
        return f"{Role(self.role).label} dashboard"

    @classmethod
    def default_for(cls, role):
        """The position a plain role maps to (the seeded one), used where code still speaks in roles."""
        return cls.objects.filter(role=role, is_active=True).order_by("-is_system", "pk").first()


class User(AbstractUser):
    phone = models.CharField(max_length=30, blank=True)

    def __str__(self):
        return self.get_full_name() or self.username

    def _active_role_rows(self):
        return self.user_roles.filter(models.Q(position__isnull=True) | models.Q(position__is_active=True))

    @cached_property
    def roles(self):
        return set(self._active_role_rows().values_list("role", flat=True))

    @cached_property
    def positions(self):
        """Active positions; a role row without a position counts as that role's default position."""
        out = {}
        for row in self._active_role_rows().select_related("position"):
            pos = row.position or Position.default_for(row.role)
            if pos:
                out[pos.pk] = pos
        return list(out.values())

    @cached_property
    def perms(self):
        """Set of "area.action" this person may do. Admin: everything."""
        from .access import ALL_PERMS

        if self.is_firm_admin:
            return set(ALL_PERMS)
        return {p for pos in self.positions for p in pos.permissions}

    def can_do(self, perm):
        return perm in self.perms

    @cached_property
    def scope_all_roles(self):
        """Roles this person holds through a position whose scope is all projects."""
        return {p.role for p in self.positions if p.scope == Position.Scope.ALL}

    @cached_property
    def own_work_only(self):
        return bool(self.positions) and all(p.scope == Position.Scope.OWN for p in self.positions)

    def has_role(self, role):
        return role in self.roles

    @cached_property
    def is_provider(self):
        """A provider login (outside company). It is fenced into the provider pages only."""
        return hasattr(self, "provider_link")

    @property
    def is_firm_admin(self):
        # createsuperuser accounts count as admin so the first login works without seeding.
        return self.is_superuser or Role.ADMIN in self.roles

    def role_labels(self):
        return [Role(r).label for r in sorted(self.roles, key=list(Role).index)]

    def get_absolute_url(self):
        return reverse("user_detail", args=[self.pk])


class UserRole(models.Model):
    """A person holding a position. `role` copies position.role so role checks stay one query."""

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="user_roles")
    position = models.ForeignKey(Position, on_delete=models.PROTECT, null=True, blank=True, related_name="holders")
    role = models.CharField(max_length=30, choices=Role.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "position"], name="uniq_user_position")]

    def __str__(self):
        return f"{self.user} - {self.get_role_display()}"


class Employee(models.Model):
    """A person in a manager's team. Only some get logins (via LoginRequest)."""

    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    designation = models.CharField(max_length=100, blank=True)
    team_owner = models.ForeignKey(User, on_delete=models.PROTECT, related_name="team_members")
    team_role = models.CharField("Team", max_length=30, choices=Role.choices)
    on_site = models.BooleanField(
        "On-site manager or worker", default=False, help_text="On-site staff never get a login."
    )
    user = models.OneToOneField(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="employee"
    )
    positions = models.ManyToManyField(Position, blank=True, related_name="employees")
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    @property
    def pending_login_request(self):
        return self.login_requests.filter(status=LoginRequest.Status.PENDING).first()


class LoginRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="login_requests")
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    roles = models.JSONField(default=list)
    note = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_user = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Login for {self.employee}"

    def role_labels(self):
        return [Role(r).label for r in self.roles]

    @property
    def approval(self):
        return Approval.for_object(self).first()


class Approval(models.Model):
    """Who approved or rejected what, and when. Shared by every approvable record."""

    class Decision(models.TextChoices):
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveBigIntegerField()
    target = GenericForeignKey("content_type", "object_id")
    decision = models.CharField(max_length=20, choices=Decision.choices)
    by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="approvals")
    comment = models.TextField(blank=True)
    at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-at"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    @classmethod
    def for_object(cls, obj):
        return cls.objects.filter(
            content_type=ContentType.objects.get_for_model(obj), object_id=obj.pk
        )


class Project(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        ON_HOLD = "on_hold", "On hold"
        CLOSED = "closed", "Closed"
        LOST = "lost", "Lost"

    code = models.CharField(max_length=20, unique=True, editable=False)
    name = models.CharField(max_length=200)
    client_name = models.CharField(max_length=200, blank=True)
    client_gstin = UpperCharField(
        "Client GSTIN", max_length=15, blank=True, validators=[validate_gstin]
    )
    client_pan = UpperCharField("Client PAN", max_length=10, blank=True, validators=[validate_pan])
    client_contact = models.CharField(max_length=200, blank=True)
    site_address = models.TextField(blank=True)
    state = models.CharField(max_length=2, choices=STATE_CHOICES, blank=True)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    drawings_from_tender = models.BooleanField(
        default=False, help_text="The tender already includes architectural drawings."
    )
    maintenance_until = models.DateField(
        null=True, blank=True, help_text="End of the maintenance/warranty period after handoff."
    )
    client_paid_in_full = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.code} {self.name}"

    def get_absolute_url(self):
        return reverse("project_detail", args=[self.pk])

    def clean(self):
        if errors := gstin_consistency_errors(
            self.client_gstin, self.client_pan, None, prefix="client_"
        ):
            from django.core.exceptions import ValidationError

            raise ValidationError(errors)

    def save(self, *args, **kwargs):
        if not self.code:
            prefix = f"P-{timezone.localdate().year}-"
            used = Project.objects.filter(code__startswith=prefix).values_list("code", flat=True)
            n = max((int(c.rsplit("-", 1)[1]) for c in used), default=0) + 1
            self.code = f"{prefix}{n:03d}"
        super().save(*args, **kwargs)

    def init_phases(self, start_phase):
        """Phases before the start are skipped, the start phase is active, later ones wait."""
        S = ProjectPhase.Status
        now = timezone.now()
        ProjectPhase.objects.bulk_create(
            ProjectPhase(
                project=self,
                number=n,
                status=S.SKIPPED if n < start_phase else S.ACTIVE if n == start_phase else S.NOT_STARTED,
                started_at=now if n == start_phase else None,
            )
            for n, _ in PHASES
        )

    def active_phases(self):
        return [p for p in self.phases.all() if p.status == ProjectPhase.Status.ACTIVE]

    def active_team(self):
        return self.assignments.filter(end_date__isnull=True).select_related("user")


class ProjectPhase(models.Model):
    class Status(models.TextChoices):
        NOT_STARTED = "not_started", "Not started"
        ACTIVE = "active", "Active"
        DONE = "done", "Done"
        SKIPPED = "skipped", "Skipped"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="phases")
    number = models.PositiveSmallIntegerField(choices=PHASES)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NOT_STARTED)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["number"]
        constraints = [
            models.UniqueConstraint(fields=["project", "number"], name="uniq_project_phase")
        ]

    def __str__(self):
        return f"Phase {self.number}: {self.get_number_display()}"

    def set_status(self, status):
        if status == self.Status.ACTIVE and not self.started_at:
            self.started_at = timezone.now()
        self.completed_at = timezone.now() if status == self.Status.DONE else None
        self.status = status
        self.save()


class ProjectAssignment(models.Model):
    """A person working on a project in one role. end_date set = no longer on the team."""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="assignments")
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name="assignments")
    role = models.CharField(max_length=30, choices=Role.choices)
    start_date = models.DateField(default=timezone.localdate)
    end_date = models.DateField(null=True, blank=True)
    assigned_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["role", "start_date"]
        constraints = [
            models.UniqueConstraint(
                fields=["project", "user", "role"],
                condition=models.Q(end_date__isnull=True),
                name="uniq_active_assignment",
            )
        ]

    def __str__(self):
        return f"{self.user} as {self.get_role_display()} on {self.project.code}"

    @property
    def is_active(self):
        return self.end_date is None


class ActivityLog(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+"
    )
    verb = models.CharField(max_length=300)
    content_type = models.ForeignKey(ContentType, on_delete=models.SET_NULL, null=True)
    object_id = models.PositiveBigIntegerField(null=True)
    object_repr = models.CharField(max_length=200, blank=True)
    project = models.ForeignKey(
        Project, on_delete=models.SET_NULL, null=True, blank=True, related_name="activity"
    )
    changes = models.JSONField(default=dict, blank=True)
    category = models.CharField(max_length=20, blank=True, db_index=True, help_text="'access' = permission change")
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at"]

    def __str__(self):
        return f"{self.actor} {self.verb} {self.object_repr}"


class LoginEvent(models.Model):
    class Kind(models.TextChoices):
        LOGIN = "login", "Logged in"
        LOGOUT = "logout", "Logged out"
        FAILED = "failed", "Wrong password"
        TWO_STEP_FAILED = "2fa_failed", "Wrong two-step code"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="login_events")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-at"]


class Notification(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications"
    )
    text = models.CharField(max_length=300)
    url = models.CharField(max_length=300, blank=True)
    project = models.ForeignKey(Project, on_delete=models.CASCADE, null=True, blank=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "is_read"])]

    def __str__(self):
        return self.text


class CustomField(models.Model):
    """Extra form fields the admin adds without code. Values are stored in the record's `extra`."""

    class Entity(models.TextChoices):
        TENDER = "tender", "Tender"
        VENDOR = "vendor", "Vendor"
        MATERIAL_ITEM = "material_item", "Material item"

    class Type(models.TextChoices):
        TEXT = "text", "Text"
        LONG_TEXT = "long_text", "Long text"
        NUMBER = "number", "Number"
        DATE = "date", "Date"
        CHOICE = "choice", "Choice"
        YES_NO = "yes_no", "Yes / no"

    entity = models.CharField(max_length=30, choices=Entity.choices)
    key = models.SlugField(max_length=50, help_text="Short internal name, e.g. site_area")
    label = models.CharField(max_length=100)
    field_type = models.CharField(max_length=20, choices=Type.choices, default=Type.TEXT)
    choices = models.TextField(blank=True, help_text="For Choice: one option per line.")
    required = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["entity", "order", "label"]
        constraints = [models.UniqueConstraint(fields=["entity", "key"], name="uniq_custom_field")]

    def __str__(self):
        return f"{self.get_entity_display()}: {self.label}"


class JobRun(models.Model):
    """Last time each background job ran (shown to the admin; makes daily jobs run once a day)."""

    name = models.CharField(max_length=50, unique=True)
    last_run = models.DateTimeField()
    last_result = models.CharField(max_length=300, blank=True)

    def __str__(self):
        return self.name

from django import forms
from django.contrib.auth.forms import PasswordChangeForm

from .constants import PHASES, Role
from .models import Employee, Firm, Project, ProjectAssignment, User


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class BootstrapMixin:
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            w = field.widget
            if isinstance(w, forms.CheckboxSelectMultiple):
                continue
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")
            if isinstance(w, forms.Textarea):
                w.attrs.setdefault("rows", 3)


ASSIGNABLE_ROLE_CHOICES = [(r.value, r.label) for r in Role if r != Role.ADMIN]


def role_field(choices=Role.choices, **kwargs):
    return forms.MultipleChoiceField(
        choices=choices, widget=forms.CheckboxSelectMultiple, **kwargs
    )


class FirmForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Firm
        fields = ["name", "legal_name", "gstin", "pan", "state", "address", "phone", "email"]


class ProjectForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Project
        fields = [
            "name", "client_name", "client_gstin", "client_pan", "client_contact",
            "site_address", "state", "description", "status",
        ]


class ProjectCreateForm(ProjectForm):
    start_phase = forms.TypedChoiceField(
        choices=PHASES, coerce=int, initial=3,
        help_text="Earlier phases are marked skipped. Projects from tenders will start "
        "automatically once the tender module is built.",
    )

    class Meta(ProjectForm.Meta):
        fields = [f for f in ProjectForm.Meta.fields if f != "status"]


class AssignmentForm(BootstrapMixin, forms.Form):
    role = forms.ChoiceField()
    user = forms.ModelChoiceField(queryset=User.objects.filter(is_active=True).order_by("first_name"))
    start_date = forms.DateField(widget=DateInput(), required=False)

    def __init__(self, *args, roles, project, **kwargs):
        super().__init__(*args, **kwargs)
        self.project = project
        self.fields["role"].choices = [(r.value, r.label) for r in roles]
        self.fields["user"].label_from_instance = lambda u: f"{u} ({', '.join(u.role_labels())})"

    def clean(self):
        data = super().clean()
        user, role = data.get("user"), data.get("role")
        if user and role:
            if not user.has_role(role):
                raise forms.ValidationError(f"{user} does not hold the role {Role(role).label}.")
            if ProjectAssignment.objects.filter(
                project=self.project, user=user, role=role, end_date__isnull=True
            ).exists():
                raise forms.ValidationError(f"{user} is already on this project in that role.")
        return data


class EmployeeForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Employee
        fields = ["name", "phone", "email", "designation", "team_role", "positions", "on_site", "is_active", "notes"]
        widgets = {"positions": forms.CheckboxSelectMultiple}
        help_texts = {"positions": "What this person is allowed to do once they have a login."}

    def __init__(self, *args, owner, actor=None, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import Position

        if actor is not None and actor.is_firm_admin:
            self.fields["positions"].queryset = Position.objects.filter(is_active=True)
        else:
            del self.fields["positions"]  # only the admin gives positions
        roles = [r for r in Role if r != Role.ADMIN] if owner.is_firm_admin else [
            r for r in Role if r in owner.roles
        ]
        self.fields["team_role"].choices = [(r.value, r.label) for r in roles]
        if self.instance.user_id:
            self.fields["on_site"].disabled = True


class LoginRequestForm(BootstrapMixin, forms.Form):
    roles = role_field(ASSIGNABLE_ROLE_CHOICES, label="Roles this person needs")
    note = forms.CharField(widget=forms.Textarea, required=False)


def password_field(label="Password"):
    """The admin types the password and tells the person; they can change it later. Shown as typed."""
    return forms.CharField(
        label=label, min_length=6, widget=forms.TextInput(attrs={"autocomplete": "off"}),
        help_text="At least 6 characters. Tell the person what you typed; they can change it themselves later.")


class SetPasswordForm(BootstrapMixin, forms.Form):
    password = password_field("New password")


def position_field(required=True, **kwargs):
    from .models import Position

    return forms.ModelMultipleChoiceField(
        queryset=Position.objects.filter(is_active=True), widget=forms.CheckboxSelectMultiple,
        required=required, **kwargs)


class ApproveLoginForm(BootstrapMixin, forms.Form):
    username = forms.SlugField(max_length=150, help_text="Letters, numbers, - and _ only.")
    positions = position_field()
    password = password_field()

    def clean_username(self):
        u = self.cleaned_data["username"].lower()
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError("This username is taken.")
        return u


class CreateLoginForm(BootstrapMixin, forms.Form):
    username = forms.SlugField(max_length=150, help_text="Letters, numbers, - and _ only.")
    positions = position_field()
    password = password_field()

    def clean_username(self):
        u = self.cleaned_data["username"].lower()
        if User.objects.filter(username__iexact=u).exists():
            raise forms.ValidationError("This username is taken.")
        return u


class RejectForm(BootstrapMixin, forms.Form):
    reason = forms.CharField(widget=forms.Textarea)


class UserCreateForm(BootstrapMixin, forms.ModelForm):
    positions = position_field(required=False)
    password = password_field()

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "phone"]


class UserEditForm(BootstrapMixin, forms.ModelForm):
    positions = position_field(required=False)

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone", "is_active"]
        labels = {"is_active": "Can log in"}


class OwnPasswordChangeForm(BootstrapMixin, PasswordChangeForm):
    pass


class ExtraFieldsMixin:
    """Adds the admin's CustomFields for `extra_entity` to a ModelForm; values go to instance.extra."""

    extra_entity = None

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import CustomField

        self._custom = list(CustomField.objects.filter(entity=self.extra_entity, active=True))
        saved = getattr(self.instance, "extra", None) or {}
        T = CustomField.Type
        for cf in self._custom:
            common = {"label": cf.label, "required": cf.required and cf.field_type != T.YES_NO,
                      "initial": saved.get(cf.key)}
            if cf.field_type == T.NUMBER:
                f = forms.DecimalField(**common)
            elif cf.field_type == T.DATE:
                f = forms.DateField(widget=DateInput(), **common)
            elif cf.field_type == T.CHOICE:
                opts = [c.strip() for c in cf.choices.splitlines() if c.strip()]
                f = forms.ChoiceField(choices=[("", "---")] + [(o, o) for o in opts], **common)
            elif cf.field_type == T.YES_NO:
                f = forms.BooleanField(**common)
            elif cf.field_type == T.LONG_TEXT:
                f = forms.CharField(widget=forms.Textarea(attrs={"rows": 3, "class": "form-control"}), **common)
            else:
                f = forms.CharField(max_length=500, **common)
            w = f.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs.setdefault("class", "form-check-input")
            elif isinstance(w, forms.Select):
                w.attrs.setdefault("class", "form-select")
            else:
                w.attrs.setdefault("class", "form-control")
            self.fields[f"x_{cf.key}"] = f

    def save(self, commit=True):
        extra = dict(getattr(self.instance, "extra", None) or {})
        for cf in self._custom:
            v = self.cleaned_data.get(f"x_{cf.key}")
            extra[cf.key] = v.isoformat() if hasattr(v, "isoformat") else (str(v) if v is not None else "")
        self.instance.extra = extra
        return super().save(commit)


def extra_values(obj, entity):
    """[(label, value)] of an object's custom field values, for detail pages."""
    from .models import CustomField

    saved = getattr(obj, "extra", None) or {}
    return [(cf.label, saved.get(cf.key, "")) for cf in CustomField.objects.filter(entity=entity, active=True)
            if saved.get(cf.key) not in (None, "")]

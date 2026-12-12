from django import forms

from core.forms import BootstrapMixin, DateInput
from core.models import Employee, User

from .models import DeliveryScheduleItem, MaterialReceipt, SiteUpdate, WorkPhase


class WorkPhaseForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = WorkPhase
        fields = ["letter", "name", "planned_start", "planned_end", "weekly_target", "status", "progress",
                  "actual_start", "actual_end", "notes"]
        widgets = {f: DateInput() for f in ["planned_start", "planned_end", "actual_start", "actual_end"]}


class ProgressForm(BootstrapMixin, forms.ModelForm):
    """What the execution manager may change on a work phase."""

    class Meta:
        model = WorkPhase
        fields = ["status", "progress", "actual_start", "actual_end", "notes"]
        widgets = {"actual_start": DateInput(), "actual_end": DateInput()}

    def clean_progress(self):
        v = self.cleaned_data["progress"]
        if v > 100:
            raise forms.ValidationError("At most 100%.")
        return v


class ScheduleForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = DeliveryScheduleItem
        fields = ["work_phase", "item", "po_line", "description", "quantity", "unit", "due_date", "fabrication", "notes"]
        widgets = {"due_date": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, project, **kw):
        super().__init__(*a, **kw)
        self.fields["work_phase"].queryset = project.work_phases.all()
        self.fields["item"].queryset = project.material_items.all()
        from procurement.models import POLine

        self.fields["po_line"].queryset = POLine.objects.filter(po__project=project).select_related("po")
        self.fields["po_line"].label_from_instance = lambda ln: f"{ln.po.number}: {ln.description}"
        for name in ("item", "po_line", "work_phase"):
            self.fields[name].required = False


def _onsite(owner):
    return Employee.objects.filter(team_owner=owner, on_site=True, is_active=True)


class ReceiptForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = MaterialReceipt
        fields = ["schedule_item", "po_line", "description", "quantity", "received_on", "condition", "reported_by", "notes"]
        widgets = {"received_on": DateInput(), "notes": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, project, user, **kw):
        super().__init__(*a, **kw)
        from procurement.models import POLine

        self.fields["schedule_item"].queryset = project.delivery_schedule.all()
        self.fields["po_line"].queryset = POLine.objects.filter(po__project=project).select_related("po")
        self.fields["po_line"].label_from_instance = lambda ln: f"{ln.po.number}: {ln.description}"
        self.fields["reported_by"].queryset = _onsite(user)
        for name in ("schedule_item", "po_line", "reported_by"):
            self.fields[name].required = False


class UpdateForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = SiteUpdate
        fields = ["kind", "work_phase", "reported_by", "notes"]

    def __init__(self, *a, project, user, **kw):
        super().__init__(*a, **kw)
        self.fields["work_phase"].queryset = project.work_phases.all()
        self.fields["work_phase"].required = False
        self.fields["reported_by"].queryset = _onsite(user)
        self.fields["reported_by"].required = False
        self.fields["reported_by"].help_text = "Add on-site managers under My team."


class TaskAssignForm(BootstrapMixin, forms.Form):
    """The admin or a project manager gives a task to someone on the project team."""

    assignee = forms.ModelChoiceField(queryset=User.objects.none(), label="Give it to")
    title = forms.CharField(max_length=200, label="What needs doing")
    description = forms.CharField(widget=forms.Textarea(attrs={"rows": 3}), required=False, label="Details")
    due_at = forms.DateTimeField(
        label="Due", input_formats=["%Y-%m-%dT%H:%M"],
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"))

    def __init__(self, *args, project, **kwargs):
        super().__init__(*args, **kwargs)
        self.project = project
        team = User.objects.filter(is_active=True, assignments__project=project,
                                   assignments__end_date__isnull=True).distinct().order_by("first_name")
        self.fields["assignee"].queryset = team
        self.fields["assignee"].label_from_instance = lambda u: f"{u} ({', '.join(u.role_labels()) or u.username})"
        self.fields["assignee"].empty_label = "Choose someone on the project team"

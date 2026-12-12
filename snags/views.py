from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import log, notify
from core.constants import Role
from core.forms import BootstrapMixin, DateInput
from core.models import User
from core.perms import visible_projects
from core.workflow import acts_as, get_project
from files.models import StoredFile

from .models import Snag, SnagEvent

S = Snag.Status


def can_raise(user, project):
    """Admin on any project; a project manager on their own project. Nobody else."""
    return user.is_firm_admin or acts_as(user, project, Role.PROJECT_MANAGER)


def team_choices(project):
    """Snags go to managers on this project's team, never to a provider login."""
    return User.objects.filter(assignments__project=project, assignments__end_date__isnull=True, is_active=True,
                               provider_link__isnull=True).distinct().order_by("first_name")


class SnagForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Snag
        fields = ["title", "description", "priority", "due_date", "assigned_to"]
        widgets = {"due_date": DateInput()}

    def __init__(self, *a, project, **kw):
        super().__init__(*a, **kw)
        self.fields["assigned_to"].queryset = team_choices(project)
        self.fields["assigned_to"].label_from_instance = lambda u: f"{u} ({', '.join(u.role_labels())})"


@login_required
def snags(request, pk):
    p = get_project(request.user, pk)
    status = request.GET.get("status", "")
    qs = p.snags.select_related("raised_by", "assigned_to")
    if status == "open":
        qs = qs.filter(status__in=Snag.OPEN)
    elif status:
        qs = qs.filter(status=status)
    return render(request, "snags/list.html", {"p": p, "nav": "snags", "snags": qs, "status": status,
                                               "statuses": S.choices, "can_raise": can_raise(request.user, p)})


@login_required
def my_snags(request):
    u = request.user
    qs = Snag.objects.filter(Q(assigned_to=u) | Q(raised_by=u), project__in=visible_projects(u)).select_related("project", "assigned_to")
    if u.is_firm_admin and request.GET.get("all"):
        qs = Snag.objects.select_related("project", "assigned_to")
    return render(request, "snags/mine.html", {"snags": qs.exclude(status="closed"), "show_all": bool(request.GET.get("all"))})


@login_required
def snag_create(request, project_pk):
    u = request.user
    p = get_project(u, project_pk)
    if not can_raise(u, p):
        raise PermissionDenied
    form = SnagForm(request.POST or None, project=p, initial={"due_date": timezone.localdate() + timezone.timedelta(days=3)})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            s = form.save(commit=False)
            s.project, s.raised_by = p, u
            s.save()
            SnagEvent.objects.create(snag=s, actor=u, to_status=S.RAISED, text="Snag raised")
            log(u, f"raised snag for {s.assigned_to}", s, project=p)
        notify([s.assigned_to], f"{p.code}: snag assigned to you: {s} (due {s.due_date:%d/%m/%Y})", s.get_absolute_url(), p, u)
        messages.success(request, "Snag raised. Add photos or videos below.")
        return redirect(s)
    from core.views import form_page

    return form_page(request, form, f"Raise a snag on {p.code}", reverse("snags", args=[p.pk]), "Raise snag")


def _snag(request, pk):
    return get_object_or_404(Snag.objects.select_related("project", "raised_by", "assigned_to"), pk=pk,
                             project__in=visible_projects(request.user))


@login_required
def snag_detail(request, pk):
    s = _snag(request, pk)
    u = request.user
    raiser = u.pk == s.raised_by_id or u.is_firm_admin
    return render(request, "snags/detail.html", {
        "s": s, "p": s.project, "nav": "snags", "events": s.events.select_related("actor"),
        "assignee": u.pk == s.assigned_to_id, "raiser": raiser,
        "has_fix_proof": StoredFile.on(s, tag="fix").exists(),
    })


# who may move a snag from -> to
FLOW = {
    "assignee": {S.RAISED: [S.ACKNOWLEDGED, S.IN_PROGRESS], S.ACKNOWLEDGED: [S.IN_PROGRESS], S.IN_PROGRESS: [S.FIXED]},
    "raiser": {S.FIXED: [S.VERIFIED, S.IN_PROGRESS], S.VERIFIED: [S.CLOSED]},
}


@login_required
@require_POST
def snag_update(request, pk):
    u = request.user
    s = _snag(request, pk)
    to, text = request.POST.get("status", ""), request.POST.get("text", "").strip()
    if not to:  # a comment only
        if not text:
            return redirect(s)
        SnagEvent.objects.create(snag=s, actor=u, text=text)
        notify({s.raised_by, s.assigned_to} - {u}, f"{s.project.code}: comment on snag {s}: {text[:80]}", s.get_absolute_url(), s.project, u)
        return redirect(s)
    allowed = []
    if u.pk == s.assigned_to_id:
        allowed += FLOW["assignee"].get(s.status, [])
    if u.pk == s.raised_by_id or u.is_firm_admin:
        allowed += FLOW["raiser"].get(s.status, [])
    if to not in allowed:
        raise PermissionDenied
    if to == S.FIXED and not StoredFile.on(s, tag="fix").exists():
        messages.error(request, "Upload a photo or video of the fix first.")
        return redirect(s)
    if s.status == S.FIXED and to == S.IN_PROGRESS and not text:
        messages.error(request, "Say what is still wrong when sending it back.")
        return redirect(s)
    with transaction.atomic():
        SnagEvent.objects.create(snag=s, actor=u, from_status=s.status, to_status=to, text=text)
        s.status = to
        s.save()
        log(u, f"snag {s.get_status_display().lower()}", s, project=s.project)
    other = s.raised_by if u.pk == s.assigned_to_id else s.assigned_to
    notify([other], f"{s.project.code}: snag {s.get_status_display().lower()}: {s}", s.get_absolute_url(), s.project, u)
    return redirect(s)

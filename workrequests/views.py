
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import log, notify
from core.constants import PHASES, ROLE_PHASE_NUMBERS, Role
from core.forms import BootstrapMixin, DateInput, password_field
from core.models import Project, User
from core.perms import admin_required, visible_projects
from core.workflow import get_project, members
from files.models import StoredFile

from . import rules
from .models import Provider, ProviderUser, Service, WorkRequest, WorkRequestEvent

S = WorkRequest.Status


class RequestForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = WorkRequest
        fields = ["service", "phase", "project", "title", "details", "deadline"]
        widgets = {"deadline": DateInput(), "details": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *a, user, role, **kw):
        super().__init__(*a, **kw)
        phases = set(ROLE_PHASE_NUMBERS[role])
        self.fields["phase"].choices = [(n, f"{n}. {name}") for n, name in PHASES if n in phases]
        self.fields["service"].queryset = Service.objects.filter(active=True)
        self.services = [s for s in self.fields["service"].queryset if s.phase_numbers() & phases]
        self.fields["service"].queryset = Service.objects.filter(pk__in=[s.pk for s in self.services])
        projects = Project.objects.filter(status__in=["active", "on_hold"])
        if not user.is_firm_admin:
            projects = projects.filter(assignments__user=user, assignments__role=role, assignments__end_date__isnull=True)
        self.fields["project"].queryset = projects.distinct()
        self.fields["project"].required = False

    def clean(self):
        d = super().clean()
        svc, phase, project = d.get("service"), d.get("phase"), d.get("project")
        if svc and phase and phase not in svc.phase_numbers():
            self.add_error("service", "This service is not offered in that phase.")
        if not project and phase and phase > 2:
            self.add_error("project", "Choose the project this work is for.")
        if d.get("deadline") and d["deadline"] < timezone.localdate():
            self.add_error("deadline", "The deadline is in the past.")
        return d


def _request(request, pk):
    r = get_object_or_404(WorkRequest.objects.select_related("project", "service", "provider", "requested_by"), pk=pk)
    if not rules.can_view(request.user, r):
        raise Http404
    return r


@login_required
def request_new(request):
    u = request.user
    role = request.GET.get("role") or request.POST.get("role") or ""
    if role not in Role.values or not (u.is_firm_admin or role in u.roles):
        role = next(iter(sorted(u.roles)), Role.ADMIN if u.is_firm_admin else None)
    if role is None:
        raise PermissionDenied
    form = RequestForm(request.POST or None, user=u, role=role, initial={
        "project": request.GET.get("project"), "deadline": timezone.localdate() + timezone.timedelta(days=7),
        "phase": next(iter(ROLE_PHASE_NUMBERS[role]))})
    if request.method == "POST" and form.is_valid():
        svc = form.cleaned_data["service"]
        provider = svc.provider or Provider.objects.filter(active=True).first()
        if provider is None:
            messages.error(request, "No service provider is set up yet. Ask the admin (Settings › Service providers).")
        else:
            with transaction.atomic():
                r = form.save(commit=False)
                r.provider, r.requested_by, r.requested_role = provider, u, role
                r.save()
                WorkRequestEvent.objects.create(request=r, actor=u, to_status=S.SENT, text="Request sent")
                log(u, f"requested work from {provider}: {r}", r, project=r.project)
            notify(User.objects.filter(provider_link__provider=provider, is_active=True),
                   f"New request from {request.user} ({r.service}): {r}", r.get_provider_url())
            messages.success(request, "Request sent. Attach any files the provider needs below.")
            return redirect(r)
    return render(request, "workrequests/new.html", {"form": form, "role": role, "role_label": Role(role).label,
                                                     "services": form.services})


@login_required
def request_list(request):
    qs = rules.visible_requests(request.user).select_related("project", "service", "provider", "requested_by")
    st = request.GET.get("status", "")
    if st == "open":
        qs = qs.exclude(status__in=[S.DELIVERED, S.CLOSED])
    elif st:
        qs = qs.filter(status=st)
    return render(request, "workrequests/list.html", {"reqs": qs, "status": st, "statuses": S.choices})


@login_required
def project_requests(request, pk):
    p = get_project(request.user, pk)
    return render(request, "workrequests/project.html", {
        "p": p, "nav": "requests", "reqs": p.work_requests.select_related("service", "requested_by")})


def _detail_context(request, r):
    return {"r": r, "p": r.project, "nav": "requests", "events": r.events.select_related("actor"),
            "has_delivery": StoredFile.on(r, tag="delivery").exists()}


@login_required
def request_detail(request, pk):
    r = _request(request, pk)
    return render(request, "workrequests/detail.html", {**_detail_context(request, r),
                                                        "firm_can_act": rules.firm_can_act(request.user, r)})


@login_required
@require_POST
def request_update(request, pk):
    u = request.user
    r = _request(request, pk)
    to, text = request.POST.get("status", ""), request.POST.get("text", "").strip()
    provider_side = u.is_provider
    flow = ({S.SENT: [S.ACCEPTED], S.ACCEPTED: [S.IN_PROGRESS], S.CHANGE_REQUESTED: [S.IN_PROGRESS],
             S.IN_PROGRESS: [S.DELIVERED]} if provider_side else
            {S.DELIVERED: [S.CHANGE_REQUESTED, S.CLOSED], S.SENT: [S.CLOSED], S.ACCEPTED: [S.CLOSED],
             S.IN_PROGRESS: [S.CLOSED], S.CHANGE_REQUESTED: [S.CLOSED]})
    back = r.get_provider_url() if provider_side else r.get_absolute_url()
    if to:
        if to not in flow.get(r.status, []) or (not provider_side and not rules.firm_can_act(u, r)):
            raise PermissionDenied
        if to == S.DELIVERED and not StoredFile.on(r, tag="delivery").exists():
            messages.error(request, "Upload the delivery files first.")
            return redirect(back)
        if to == S.CHANGE_REQUESTED and not text:
            messages.error(request, "Describe the change you need.")
            return redirect(back)
    elif not text:
        return redirect(back)
    with transaction.atomic():
        WorkRequestEvent.objects.create(request=r, actor=u, to_status=to, text=text)
        if to:
            r.status = to
            r.save()
        log(u, f"request {r.get_status_display().lower()}" if to else "commented on request", r, project=r.project)
    what = f"{r.get_status_display().lower()}" if to else "new comment"
    if provider_side:
        notify([r.requested_by], f"Request {what}: {r}", r.get_absolute_url(), r.project, u)
    else:
        notify(User.objects.filter(provider_link__provider=r.provider, is_active=True), f"Request {what}: {r}",
               r.get_provider_url(), actor=u)
    return redirect(back)


# ---------- the provider's own pages ----------

def _provider_only(request):
    if not request.user.is_provider:
        raise PermissionDenied


@login_required
def provider_home(request):
    _provider_only(request)
    qs = rules.visible_requests(request.user).select_related("service", "requested_by", "project")
    st = request.GET.get("status", "")
    if st:
        qs = qs.filter(status=st)
    return render(request, "workrequests/provider_home.html", {"reqs": qs, "status": st, "statuses": S.choices,
                                                               "provider": request.user.provider_link.provider})


@login_required
def provider_request(request, pk):
    _provider_only(request)
    r = _request(request, pk)
    return render(request, "workrequests/provider_detail.html", _detail_context(request, r))


# ---------- admin: provider logins ----------

class ProviderLoginForm(BootstrapMixin, forms.Form):
    provider = forms.ModelChoiceField(Provider.objects.filter(active=True))
    username = forms.SlugField(max_length=150)
    first_name = forms.CharField(max_length=150)
    last_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField(required=False)
    password = password_field()

    def clean_username(self):
        name = self.cleaned_data["username"].lower()
        if User.objects.filter(username__iexact=name).exists():
            raise forms.ValidationError("This username is taken.")
        return name


@admin_required
def provider_logins(request):
    form = ProviderLoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            u = User(username=d["username"], first_name=d["first_name"], last_name=d["last_name"], email=d["email"])
            u.set_password(d["password"])
            u.save()
            ProviderUser.objects.create(user=u, provider=d["provider"])
            log(request.user, f"created provider login for {d['provider']}", u)
        messages.success(request, f"Provider login created. Username: {u.username}. Give them the password you typed.")
        return redirect("provider_logins")
    return render(request, "workrequests/provider_logins.html", {
        "form": form, "logins": ProviderUser.objects.select_related("user", "provider")})

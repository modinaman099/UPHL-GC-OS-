from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import forms as f
from .activity import form_changes, log, notify
from .constants import PHASES, ROLE_ORDER, ROLE_PHASES, Role
from .models import (
    ActivityLog, Approval, Employee, Firm, LoginRequest, Notification, Project,
    ProjectAssignment, ProjectPhase, User, UserRole,
)
from .people import ACCESS, grant, set_positions, set_roles, would_leave_no_admin  # noqa: F401
from .perms import admin_required, assignable_roles, can, firm_admins, visible_projects


def form_page(request, form, title, cancel_url, submit="Save", intro=""):
    return render(request, "core/form_page.html", {
        "form": form, "title": title, "cancel_url": cancel_url, "submit": submit, "intro": intro,
    })


# ---------- Dashboard ----------

@login_required
def dashboard(request):
    if request.user.is_provider:
        return redirect("provider_home")
    return _dashboard(request)


def _dashboard(request):
    from datetime import timedelta

    from django.db.models import Count, Sum

    from files.models import FileVersion, StoredFile

    u = request.user
    roles = sorted(u.roles, key=ROLE_ORDER.index)
    if u.is_firm_admin and Role.ADMIN not in roles:
        roles.insert(0, Role.ADMIN)
    open_statuses = [Project.Status.ACTIVE, Project.Status.ON_HOLD]
    mine = visible_projects(u).filter(status__in=open_statuses)
    week = timezone.now() - timedelta(days=7)
    recent_versions = FileVersion.objects.filter(uploaded_at__gte=week, file__is_deleted=False)
    if not u.is_firm_admin:
        recent_versions = recent_versions.filter(uploaded_by=u)
    week_files = recent_versions.aggregate(n=Count("id"), size=Sum("size"))

    if u.is_firm_admin:
        pending = LoginRequest.objects.filter(status=LoginRequest.Status.PENDING).count()
        kpis = [
            {"label": "Active projects", "value": mine.filter(status=Project.Status.ACTIVE).count(),
             "sub": f"{mine.filter(status=Project.Status.ON_HOLD).count()} on hold", "style": "dark", "url": reverse("project_list")},
            {"label": "Waiting for your approval", "value": pending, "sub": "Login requests",
             "style": "warn", "url": reverse("login_request_list")},
            {"label": "People with logins", "value": User.objects.filter(is_active=True).count(),
             "sub": f"{Employee.objects.filter(is_active=True).count()} employee records", "url": reverse("user_list")},
            {"label": "Files this week", "value": week_files["n"], "sub": "uploaded in the last 7 days"},
            {"label": "Unread alerts", "value": u.notifications.filter(is_read=False).count(),
             "sub": "in your inbox", "style": "warn", "url": reverse("notifications")},
        ]
    else:
        kpis = [
            {"label": "My projects", "value": mine.count(), "sub": f"across {len(roles)} role(s)", "style": "dark",
             "url": reverse("project_list")},
            {"label": "Unread alerts", "value": u.notifications.filter(is_read=False).count(),
             "sub": "in your inbox", "url": reverse("notifications")},
            {"label": "My team", "value": Employee.objects.filter(team_owner=u, is_active=True).count(),
             "sub": "employee records", "url": reverse("employee_list")},
            {"label": "My uploads this week", "value": week_files["n"], "sub": "files and versions"},
        ]
    if u.is_firm_admin:
        from .registries import ADMIN_KPIS

        kpis += [k for fn in ADMIN_KPIS if (k := fn(request))]
    if week_files["size"]:
        from django.template.defaultfilters import filesizeformat

        kpis[3]["sub"] = f"{filesizeformat(week_files['size'])} in the last 7 days"

    # Filters (dates and project) drive the chart and the right-hand panel; the KPI cards always show "now".
    from datetime import date

    from .registries import DASHBOARD_MONEY, DASHBOARD_STATUS

    today = timezone.localdate()

    def day(key, default):
        try:
            return date.fromisoformat(request.GET.get(key, ""))
        except ValueError:
            return default

    start, end = sorted([day("from", today.replace(day=1)), day("to", today)])
    start = max(start, end - timedelta(days=365))  # shortcut: one point per day, so the range is capped at a year
    visible = visible_projects(u)
    pid = request.GET.get("project", "")
    project = visible.filter(pk=pid).first() if pid.isdigit() else None
    scope = visible.filter(pk=project.pk) if project else visible

    money = None
    for fn in DASHBOARD_MONEY:
        if (r := fn(u, scope, start, end)):
            money = _money_chart(start, end, *r)
    status_rows = [row for fn in DASHBOARD_STATUS for row in fn(scope, start, end)]

    phase_counts = dict(
        ProjectPhase.objects.filter(project__in=scope.filter(status__in=open_statuses), status=ProjectPhase.Status.ACTIVE)
        .values_list("number").annotate(n=Count("id"))
    )
    by_phase = _bars([(f"{n}. {name}", phase_counts.get(n, 0), n) for n, name in PHASES])

    sections = []
    for code in roles:
        if code == Role.ADMIN:
            projects = Project.objects.filter(status__in=open_statuses)
        else:
            projects = Project.objects.filter(
                status__in=open_statuses, assignments__user=u,
                assignments__role=code, assignments__end_date__isnull=True,
            ).distinct()
        from .registries import DASHBOARD_SECTIONS

        sections.append({"role": code, "label": Role(code).label, "phases": ROLE_PHASES[code],
                         "projects": projects.prefetch_related("phases")[:8],
                         "extras": [x for fn in DASHBOARD_SECTIONS[code] if (x := fn(request))]})

    return render(request, "core/dashboard.html", {
        "kpis": kpis, "by_phase": by_phase, "sections": sections,
        "start": start, "end": end, "project": project, "money": money, "page_section": "",
        "status_rows": _bars([(label, n, None) for label, n in status_rows]),
        "project_choices": visible.order_by("code").only("pk", "code", "name"),
        "recent_files": StoredFile.objects.filter(project__in=visible_projects(u), is_deleted=False)
        .select_related("project").prefetch_related("versions__uploaded_by").order_by("-created_at")[:6],
    })


def _bars(rows):
    """[(name, count, key)] -> bar rows sized against the biggest count."""
    top = max((n for _, n, _ in rows), default=0) or 1
    return [{"name": name, "count": n, "key": key, "pct": round(100 * n / top)} for name, n, key in rows]


def _money_chart(start, end, got, paid):
    """Money in (area) and money out (line) per day, as SVG points in a 1000 x 260 box."""
    from datetime import timedelta

    from .formatting import inr, inr_short

    days = [start + timedelta(i) for i in range((end - start).days + 1)]
    ins, outs = [got.get(d, 0) for d in days], [paid.get(d, 0) for d in days]
    top = max(ins + outs)
    w, h = 1000, 260

    def points(vals):
        vals = vals * 2 if len(vals) == 1 else vals  # one day still draws a flat line
        step = w / (len(vals) - 1)
        return " ".join(f"{i * step:.1f},{h - float(v) / float(top or 1) * (h - 10):.1f}" for i, v in enumerate(vals))

    line_in = points(ins)
    return {"empty": not top, "in_total": inr(sum(ins)), "out_total": inr(sum(outs)),
            "in_line": line_in, "in_area": f"0,{h} {line_in} {w},{h}", "out_line": points(outs),
            "top": inr_short(top), "mid": inr_short(top / 2), "ticks": [days[0], days[len(days) // 2], days[-1]]}


# ---------- Projects ----------

@login_required
def project_list(request):
    qs = visible_projects(request.user).prefetch_related("phases")
    status, phase, q = (request.GET.get(k, "").strip() for k in ("status", "phase", "q"))
    if status:
        qs = qs.filter(status=status)
    if phase.isdigit():
        qs = qs.filter(phases__number=int(phase), phases__status=ProjectPhase.Status.ACTIVE)
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(code__icontains=q) | Q(client_name__icontains=q))
    return render(request, "core/project_list.html", {
        "projects": qs.distinct(), "statuses": Project.Status.choices,
        "phases": ProjectPhase._meta.get_field("number").choices,
        "f": {"status": status, "phase": phase, "q": q},
    })


@admin_required
def project_create(request):
    form = f.ProjectCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            p = form.save(commit=False)
            p.created_by = request.user
            p.save()
            p.init_phases(form.cleaned_data["start_phase"])
            log(request.user, "created project", p)
        messages.success(request, f"Project {p.code} created. Now assign a project manager.")
        return redirect(p)
    return form_page(request, form, "New project", reverse("project_list"), "Create project")


@login_required
def project_detail(request, pk):
    u = request.user
    p = get_object_or_404(visible_projects(u), pk=pk)
    roles = assignable_roles(u, p)
    return render(request, "core/project_detail.html", {
        "p": p,
        "sub_tabs": [("overview", "Overview"), ("team", "Team"), ("files", "Files"), ("activity", "Activity")],
        "phases": p.phases.all(),
        "team": p.assignments.select_related("user").order_by("end_date", "role"),
        "activity": p.activity.select_related("actor")[:50],
        "can_edit": can(u, "project.edit", p),
        "can_phase": can(u, "project.set_phase", p),
        "assign_roles": {r.value for r in roles},
        "assign_form": f.AssignmentForm(roles=roles, project=p) if roles else None,
        "phase_statuses": ProjectPhase.Status.choices,
    })


@login_required
def project_edit(request, pk):
    p = get_object_or_404(visible_projects(request.user), pk=pk)
    if not can(request.user, "project.edit", p):
        raise PermissionDenied
    form = f.ProjectForm(request.POST or None, instance=p)
    if request.method == "POST" and form.is_valid():
        form.save()
        log(request.user, "edited project", p, changes=form_changes(form))
        messages.success(request, "Project saved.")
        return redirect(p)
    return form_page(request, form, f"Edit {p.code}", p.get_absolute_url())


@login_required
@require_POST
def project_assign(request, pk):
    u = request.user
    p = get_object_or_404(visible_projects(u), pk=pk)
    roles = assignable_roles(u, p)
    if not roles:
        raise PermissionDenied
    form = f.AssignmentForm(request.POST, roles=roles, project=p)
    if form.is_valid():
        d = form.cleaned_data
        a = ProjectAssignment.objects.create(
            project=p, user=d["user"], role=d["role"], assigned_by=u,
            start_date=d["start_date"] or timezone.localdate(),
        )
        log(u, f"assigned {a.user} as {a.get_role_display()}", a)
        notify([a.user], f"You were added to {p} as {a.get_role_display()}.", p.get_absolute_url(), p, u)
        messages.success(request, f"{a.user} added as {a.get_role_display()}.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect(p.get_absolute_url() + "?tab=team")


@login_required
@require_POST
def assignment_end(request, pk):
    a = get_object_or_404(ProjectAssignment, pk=pk, end_date__isnull=True)
    if not can(request.user, "assignment.end", a):
        raise PermissionDenied
    a.end_date = timezone.localdate()
    a.save()
    log(request.user, f"removed {a.user} as {a.get_role_display()}", a)
    notify([a.user], f"You were removed from {a.project} as {a.get_role_display()}.", "", a.project, request.user)
    messages.success(request, f"{a.user} removed from the team.")
    return redirect(a.project.get_absolute_url() + "?tab=team")


@login_required
@require_POST
def phase_set(request, pk, number):
    p = get_object_or_404(visible_projects(request.user), pk=pk)
    if not can(request.user, "project.set_phase", p):
        raise PermissionDenied
    status = request.POST.get("status")
    if status not in ProjectPhase.Status.values:
        messages.error(request, "Unknown phase status.")
        return redirect(p)
    phase = get_object_or_404(p.phases, number=number)
    old = phase.get_status_display()
    phase.set_status(status)
    log(request.user, f"set {phase} to {phase.get_status_display()}", p, changes={"status": [old, phase.get_status_display()]})
    if status == ProjectPhase.Status.ACTIVE:
        notify([a.user for a in p.active_team()], f"{p.code}: {phase} has started.", p.get_absolute_url(), p, request.user)
    return redirect(p)


# ---------- Employees and login requests ----------

@login_required
def employee_list(request):
    """Admin: the whole firm with filters (the 'All employees' tab). Managers: their own team."""
    from .models import Position

    u = request.user
    qs = Employee.objects.select_related("team_owner", "user").prefetch_related("positions", "login_requests")
    g = request.GET
    if not u.is_firm_admin:
        qs = qs.filter(team_owner=u)
    else:
        if q := g.get("q", "").strip():
            qs = qs.filter(Q(name__icontains=q) | Q(phone__icontains=q) | Q(email__icontains=q)
                           | Q(designation__icontains=q) | Q(user__username__icontains=q))
        if g.get("position"):
            qs = qs.filter(positions=g["position"])
        if g.get("project"):
            qs = qs.filter(user__assignments__project=g["project"], user__assignments__end_date__isnull=True)
        match g.get("status"):
            case "active": qs = qs.filter(is_active=True)
            case "inactive": qs = qs.filter(is_active=False)
            case "login": qs = qs.filter(user__is_active=True)
            case "disabled": qs = qs.filter(user__is_active=False)
            case "no_login": qs = qs.filter(user__isnull=True, on_site=False)
            case "on_site": qs = qs.filter(on_site=True)
        qs = qs.distinct()
    return render(request, "core/employee_list.html", {
        "employees": qs, "g": g,
        "positions": Position.objects.all() if u.is_firm_admin else [],
        "projects": Project.objects.all() if u.is_firm_admin else [],
        "statuses": [("active", "Active"), ("inactive", "Left the firm"), ("login", "Has a login"),
                     ("disabled", "Login disabled"), ("no_login", "No login yet"), ("on_site", "On-site staff")],
        "pending_requests": LoginRequest.objects.filter(status=LoginRequest.Status.PENDING)
        .select_related("employee", "requested_by") if u.is_firm_admin else [],
    })


@login_required
def employee_form(request, pk=None):
    u = request.user
    emp = get_object_or_404(Employee, pk=pk) if pk else None
    if emp and not can(u, "employee.manage", emp):
        raise PermissionDenied
    owner = emp.team_owner if emp else u
    form = f.EmployeeForm(request.POST or None, instance=emp, owner=owner, actor=u)
    if request.method == "POST" and form.is_valid():
        new_pos = list(form.cleaned_data.get("positions") or [])
        if emp and emp.user_id and "positions" in form.fields and would_leave_no_admin(emp.user, new_pos):
            form.add_error("positions", "There must always be at least one active admin.")
        else:
            with transaction.atomic():
                e = form.save(commit=False)
                e.team_owner = owner
                e.save()
                if "positions" in form.fields:
                    if e.user_id:
                        set_positions(e.user, new_pos, u)  # also sets e.positions
                    else:
                        e.positions.set(new_pos)
                log(u, "edited employee" if emp else "added employee", e,
                    changes=form_changes(form) if emp else None)
            messages.success(request, f"{e} saved.")
            return redirect("employee_list")
    return form_page(request, form, f"Edit {emp}" if emp else "Add employee", reverse("employee_list"))


@admin_required
def employee_create_login(request, pk):
    emp = get_object_or_404(Employee, pk=pk)
    if emp.on_site:
        messages.error(request, "On-site managers and workers do not get logins.")
        return redirect("employee_list")
    if emp.user_id:
        messages.error(request, "This employee already has a login.")
        return redirect("employee_list")
    first = emp.name.split()[0].lower() if emp.name.split() else "user"
    form = f.CreateLoginForm(request.POST or None, initial={"username": first, "positions": emp.positions.all()})
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            first_name, _, last_name = emp.name.partition(" ")
            new = User(username=form.cleaned_data["username"], first_name=first_name, last_name=last_name,
                       email=emp.email, phone=emp.phone)
            new.set_password(form.cleaned_data["password"])
            new.save()
            grant(new, form.cleaned_data["positions"])
            emp.user = new
            emp.save()
            emp.positions.set(form.cleaned_data["positions"])
            for lr in emp.login_requests.filter(status=LoginRequest.Status.PENDING):
                lr.status, lr.created_user = LoginRequest.Status.APPROVED, new
                lr.save()
                Approval.objects.create(target=lr, decision=Approval.Decision.APPROVED, by=request.user)
                notify([lr.requested_by], f"Login approved for {emp}. Username: {new.username}.", actor=request.user)
            log(request.user, f"created login {new.username} with positions "
                + ", ".join(p.name for p in form.cleaned_data["positions"]), new, category=ACCESS)
        messages.success(request, f"Login created for {emp}. Username: {new.username}. Give them the password you typed.")
        return redirect("employee_list")
    return form_page(request, form, f"Create a login for {emp}", reverse("employee_list"), "Create login",
                     "You choose the password and tell the person. They can change it later.")


@admin_required
@require_POST
def employee_login_toggle(request, pk):
    """Disable or re-enable a login. Logins are never deleted, so their history stays."""
    emp = get_object_or_404(Employee.objects.select_related("user"), pk=pk)
    target = emp.user
    if target is None:
        raise PermissionDenied
    enable = not target.is_active
    if not enable and target.pk == request.user.pk:
        messages.error(request, "You cannot disable your own login.")
    elif not enable and would_leave_no_admin(target, active=False):
        messages.error(request, "There must always be at least one active admin.")
    else:
        target.is_active = enable
        target.save(update_fields=["is_active"])
        log(request.user, "enabled login" if enable else "disabled login", target, category=ACCESS)
        messages.success(request, f"Login {'enabled' if enable else 'disabled'} for {emp}.")
    return redirect(request.POST.get("next") or "employee_list")


@login_required
def employee_request_login(request, pk):
    u = request.user
    emp = get_object_or_404(Employee, pk=pk)
    if not can(u, "employee.manage", emp):
        raise PermissionDenied
    problem = (
        "On-site managers and workers do not get logins." if emp.on_site
        else "This employee already has a login." if emp.user_id
        else "A login request for this employee is already waiting for the admin." if emp.pending_login_request
        else None
    )
    if problem:
        messages.error(request, problem)
        return redirect("employee_list")
    form = f.LoginRequestForm(request.POST or None, initial={"roles": [emp.team_role]})
    if request.method == "POST" and form.is_valid():
        lr = LoginRequest.objects.create(
            employee=emp, requested_by=u, roles=form.cleaned_data["roles"], note=form.cleaned_data["note"]
        )
        log(u, "requested a login", lr)
        notify(firm_admins(), f"{u} requested a login for {emp}.", reverse("login_request_decide", args=[lr.pk]), actor=u)
        messages.success(request, "Request sent to the admin.")
        return redirect("employee_list")
    return form_page(request, form, f"Request a login for {emp}", reverse("employee_list"), "Send request",
                     "The admin will approve or reject this request.")


@admin_required
def login_request_list(request):
    qs = LoginRequest.objects.select_related("employee", "requested_by", "created_user")
    return render(request, "core/login_request_list.html", {
        "pending": qs.filter(status=LoginRequest.Status.PENDING),
        "decided": qs.exclude(status=LoginRequest.Status.PENDING)[:100],
    })


@admin_required
def login_request_decide(request, pk):
    lr = get_object_or_404(LoginRequest.objects.select_related("employee"), pk=pk)
    emp = lr.employee
    pending = lr.status == LoginRequest.Status.PENDING
    first = emp.name.split()[0].lower() if emp.name.split() else "user"
    from .models import Position

    approve = f.ApproveLoginForm(initial={"username": first, "positions": [
        p.pk for r in lr.roles if (p := Position.default_for(r))]})
    reject = f.RejectForm()
    if request.method == "POST" and pending:
        u = request.user
        if request.POST.get("action") == "approve":
            approve = f.ApproveLoginForm(request.POST)
            if approve.is_valid():
                with transaction.atomic():
                    first_name, _, last_name = emp.name.partition(" ")
                    new = User(
                        username=approve.cleaned_data["username"], first_name=first_name,
                        last_name=last_name, email=emp.email, phone=emp.phone,
                    )
                    new.set_password(approve.cleaned_data["password"])
                    new.save()
                    grant(new, approve.cleaned_data["positions"])
                    emp.user = new
                    emp.save()
                    emp.positions.set(approve.cleaned_data["positions"])
                    lr.status, lr.created_user = LoginRequest.Status.APPROVED, new
                    lr.save()
                    Approval.objects.create(target=lr, decision=Approval.Decision.APPROVED, by=u)
                    log(u, f"approved login request, created login {new.username} with positions "
                        + ", ".join(p.name for p in approve.cleaned_data["positions"]), lr, category=ACCESS)
                    notify([lr.requested_by], f"Login approved for {emp}. Username: {new.username}.", actor=u)
                messages.success(request, f"Login created for {emp}. Username: {new.username}. Give them the password you typed.")
                return redirect("login_request_list")
        elif request.POST.get("action") == "reject":
            reject = f.RejectForm(request.POST)
            if reject.is_valid():
                with transaction.atomic():
                    lr.status = LoginRequest.Status.REJECTED
                    lr.save()
                    Approval.objects.create(
                        target=lr, decision=Approval.Decision.REJECTED, by=u, comment=reject.cleaned_data["reason"]
                    )
                    log(u, "rejected login request", lr)
                    notify([lr.requested_by], f"Login request for {emp} was rejected: {reject.cleaned_data['reason']}", actor=u)
                messages.success(request, "Request rejected.")
                return redirect("login_request_list")
    return render(request, "core/login_request_decide.html", {
        "lr": lr, "pending": pending, "approve": approve, "reject": reject,
    })


# ---------- Users (admin) ----------

@admin_required
def user_list(request):
    q = request.GET.get("q", "").strip()
    qs = User.objects.prefetch_related("user_roles__position").order_by("first_name", "username")
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    return render(request, "core/user_list.html", {"users": qs, "q": q})


@admin_required
def user_create(request):
    form = f.UserCreateForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            new = form.save(commit=False)
            new.set_password(form.cleaned_data["password"])
            new.save()
            grant(new, form.cleaned_data["positions"])
            Employee.objects.create(name=str(new), email=new.email, phone=new.phone, user=new,
                                    team_owner=request.user, team_role=next(
                                        (p.role for p in form.cleaned_data["positions"]), Role.ADMIN))
            new.employee.positions.set(form.cleaned_data["positions"])
            log(request.user, "created login " + new.username + " with positions "
                + ", ".join(p.name for p in form.cleaned_data["positions"]), new, category=ACCESS)
        messages.success(request, f"Login created. Username: {new.username}. Give them the password you typed.")
        return redirect(new)
    return form_page(request, form, "Add login", reverse("user_list"), "Create login",
                     "You choose the password and tell the person. They can change it later.")


@admin_required
def user_edit(request, pk):
    target = get_object_or_404(User, pk=pk)
    form = f.UserEditForm(request.POST or None, instance=target,
                          initial={"positions": [p.pk for p in target.positions]})
    if request.method == "POST" and form.is_valid():
        me = target.pk == request.user.pk
        new_pos, active = list(form.cleaned_data["positions"]), form.cleaned_data["is_active"]
        if me and not active:
            form.add_error("is_active", "You cannot disable your own login.")
        elif me and not target.is_superuser and not any(p.role == Role.ADMIN for p in new_pos):
            form.add_error("positions", "You cannot remove your own Admin position.")
        elif would_leave_no_admin(target, new_pos, active):
            form.add_error(None, "There must always be at least one active admin.")
        else:
            with transaction.atomic():
                was_active = User.objects.get(pk=target.pk).is_active
                form.save()
                set_positions(target, new_pos, request.user)
                if was_active != active:
                    log(request.user, "enabled login" if active else "disabled login", target, category=ACCESS)
                if changes := {k: v for k, v in form_changes(form).items() if k not in ("positions", "is_active")}:
                    log(request.user, "edited user", target, changes=changes)
            messages.success(request, "User saved.")
            return redirect(target)
    return form_page(request, form, f"Edit {target}", target.get_absolute_url())


@admin_required
def user_reset_password(request, pk):
    target = get_object_or_404(User, pk=pk)
    form = f.SetPasswordForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        target.set_password(form.cleaned_data["password"])
        target.save(update_fields=["password"])
        log(request.user, "set a new password", target, category=ACCESS)
        messages.success(request, f"New password set for {target}. Give them the password you typed.")
        return redirect(target)
    return form_page(request, form, f"New password for {target}", target.get_absolute_url(), "Set password",
                     "The old password stops working. They can change this one later.")


class OwnPasswordChangeView(PasswordChangeView):
    form_class = f.OwnPasswordChangeForm
    success_url = reverse_lazy("dashboard")

    def form_valid(self, form):
        messages.success(self.request, "Password changed.")
        return super().form_valid(form)


# ---------- Activity, notifications, settings, search ----------

@admin_required
def activity_list(request):
    qs = ActivityLog.objects.select_related("actor", "project")
    g = request.GET
    if g.get("project"):
        qs = qs.filter(project_id=g["project"])
    if g.get("actor"):
        qs = qs.filter(actor_id=g["actor"])
    if g.get("date_from"):
        qs = qs.filter(at__date__gte=g["date_from"])
    if g.get("date_to"):
        qs = qs.filter(at__date__lte=g["date_to"])
    page = Paginator(qs, 100).get_page(g.get("page"))
    params = g.copy()
    params.pop("page", None)
    return render(request, "core/activity_list.html", {
        "page": page, "projects": Project.objects.order_by("code"),
        "actors": User.objects.order_by("first_name"), "g": g, "params": params.urlencode(),
    })


@login_required
def notification_list(request):
    if request.method == "POST":
        request.user.notifications.filter(is_read=False).update(is_read=True)
        return redirect("notifications")
    return render(request, "core/notification_list.html", {"items": request.user.notifications.all()[:200]})


@login_required
def notification_go(request, pk):
    n = get_object_or_404(Notification, pk=pk, user=request.user)
    n.is_read = True
    n.save(update_fields=["is_read"])
    return redirect(n.url or "notifications")


@admin_required
def firm_settings(request):
    firm = Firm.get()
    form = f.FirmForm(request.POST or None, instance=firm)
    if request.method == "POST" and form.is_valid():
        form.save()
        log(request.user, "edited firm settings", firm, changes=form_changes(form))
        messages.success(request, "Firm settings saved.")
        return redirect("firm_settings")
    return form_page(request, form, "Firm settings", reverse("dashboard"),
                     intro="Amounts show in rupees with lakh/crore grouping; dates show as DD/MM/YYYY.")


@admin_required
def search(request):
    q = request.GET.get("q", "").strip()
    ctx = {"q": q}
    if q:
        ctx["projects"] = Project.objects.filter(
            Q(name__icontains=q) | Q(code__icontains=q) | Q(client_name__icontains=q)
        )[:50]
        ctx["users"] = User.objects.filter(
            Q(username__icontains=q) | Q(first_name__icontains=q) | Q(last_name__icontains=q)
        )[:50]
        ctx["employees"] = Employee.objects.filter(
            Q(name__icontains=q) | Q(phone__icontains=q) | Q(designation__icontains=q)
        ).select_related("team_owner")[:50]
    return render(request, "core/search.html", ctx)


@login_required
def approvals(request):
    """Everything waiting for this person's decision, from every module."""
    from .registries import APPROVAL_SOURCES

    items = [row for fn in APPROVAL_SOURCES for row in fn(request.user)]
    items.sort(key=lambda r: r["since"] or timezone.now())
    return render(request, "core/approvals.html", {"items": items})

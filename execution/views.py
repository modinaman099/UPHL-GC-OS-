import datetime

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import form_changes, log, notify
from core.constants import Role
from core.models import Employee
from core.perms import admin_required, firm_admins, visible_projects
from core.views import form_page
from core.workflow import acts_as, get_project, members

from . import forms as f
from . import services
from .models import DeliveryScheduleItem, MaterialReceipt, SiteUpdate, Task, TaskTemplate, WorkPhase, WorkPhaseTemplate

K = TaskTemplate.Kind


def _is_pm(u, p):
    return acts_as(u, p, Role.PROJECT_MANAGER)


def _is_exe(u, p):
    return acts_as(u, p, Role.EXECUTION)


@login_required
def execution(request, pk):
    u = request.user
    p = get_project(u, pk)
    phases = list(p.work_phases.all())
    updates = p.site_updates.filter(submitted=True).select_related("reported_by", "work_phase")[:12]
    exes = members(p, Role.EXECUTION)
    return render(request, "execution/execution.html", {
        "p": p, "nav": "execution", "phases": phases, "updates": updates,
        "tasks": p.tasks.filter(status=Task.Status.OPEN).select_related("assignee")[:30],
        "flagged": p.tasks.filter(status=Task.Status.OPEN, flagged=True).count(),
        "onsite": Employee.objects.filter(team_owner__in=exes, on_site=True, is_active=True),
        "is_pm": _is_pm(u, p), "is_exe": _is_exe(u, p), "templates": WorkPhaseTemplate.objects.filter(active=True),
        "overall": round(sum(ph.progress for ph in phases) / len(phases)) if phases else 0,
        "today": timezone.localdate(),
    })


@login_required
@require_POST
def apply_phase_template(request, pk):
    u = request.user
    p = get_project(u, pk)
    if not _is_pm(u, p):
        raise PermissionDenied
    tpl = get_object_or_404(WorkPhaseTemplate, pk=request.POST.get("template"))
    try:
        start = datetime.date.fromisoformat(request.POST.get("start") or "")
    except ValueError:
        start = timezone.localdate()
    used = set(p.work_phases.values_list("letter", flat=True))
    letters = [c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if c not in used]
    with transaction.atomic():
        for letter, (name, weeks) in zip(letters, tpl.lines()):
            end = start + datetime.timedelta(weeks=weeks) - datetime.timedelta(days=1)
            WorkPhase.objects.create(project=p, letter=letter, name=name, planned_start=start, planned_end=end)
            start = end + datetime.timedelta(days=1)
        log(u, f"set up work phases from '{tpl}'", p)
    notify(members(p, Role.EXECUTION, Role.PROCUREMENT), f"{p.code}: work phases and targets are ready.",
           reverse("execution", args=[p.pk]), p, u)
    return redirect("execution", pk=p.pk)


@login_required
def workphase_form(request, pk=None, project_pk=None):
    u = request.user
    ph = get_object_or_404(WorkPhase, pk=pk, project__in=visible_projects(u)) if pk else None
    p = ph.project if ph else get_project(u, project_pk)
    if _is_pm(u, p):
        Form = f.WorkPhaseForm
    elif ph and _is_exe(u, p):
        Form = f.ProgressForm
    else:
        raise PermissionDenied
    form = Form(request.POST or None, instance=ph)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.project = p
        if obj.status == WorkPhase.Status.DONE:
            obj.progress, obj.actual_end = 100, obj.actual_end or timezone.localdate()
        if obj.status == WorkPhase.Status.IN_PROGRESS and not obj.actual_start:
            obj.actual_start = timezone.localdate()
        obj.save()
        log(u, f"updated {obj}" if ph else f"added {obj}", obj, project=p, changes=form_changes(form) if ph else None)
        if ph and "status" in form.changed_data:
            notify(members(p, Role.PROJECT_MANAGER), f"{p.code}: {obj} is {obj.get_status_display().lower()}.",
                   reverse("execution", args=[p.pk]), p, u)
        return redirect("execution", pk=p.pk)
    return form_page(request, form, f"{ph}" if ph else "New work phase", reverse("execution", args=[p.pk]))


# ---------- delivery schedule (shown on the Orders tab) ----------

def schedule_extra(request, p):
    u = request.user
    return {"template": "execution/_schedule.html", "p": p, "items": p.delivery_schedule.select_related("work_phase"),
            "can_plan": acts_as(u, p, Role.PROCUREMENT, Role.PROJECT_MANAGER), "is_exe": _is_exe(u, p),
            "receipts": p.material_receipts.select_related("reported_by")[:20]}


@login_required
def schedule_form(request, project_pk, pk=None):
    u = request.user
    p = get_project(u, project_pk)
    if not acts_as(u, p, Role.PROCUREMENT, Role.PROJECT_MANAGER):
        raise PermissionDenied
    obj = get_object_or_404(DeliveryScheduleItem, pk=pk, project=p) if pk else None
    form = f.ScheduleForm(request.POST or None, instance=obj, project=p)
    if request.method == "POST" and form.is_valid():
        s = form.save(commit=False)
        s.project = p
        if not obj:
            s.created_by = u
        s.save()
        log(u, "scheduled delivery" if not obj else "changed delivery schedule", s, project=p)
        if not obj:
            notify(members(p, Role.EXECUTION), f"{p.code}: expect {s}", reverse("execution", args=[p.pk]), p, u)
        return redirect("orders", pk=p.pk)
    return form_page(request, form, "Delivery schedule", reverse("orders", args=[p.pk]),
                     intro="When material should reach the site, per work phase. Custom items need fabrication time: tell the vendor early.")


@login_required
def receipt_form(request, project_pk):
    u = request.user
    p = get_project(u, project_pk)
    if not _is_exe(u, p):
        raise PermissionDenied
    initial = {"received_on": timezone.localdate()}
    if s := p.delivery_schedule.filter(pk=request.GET.get("schedule") or 0).first():
        initial.update(schedule_item=s, po_line=s.po_line, description=s.description,
                       quantity=s.quantity - s.received)
    form = f.ReceiptForm(request.POST or None, project=p, user=u, initial=initial)
    if request.method == "POST" and form.is_valid():
        r = form.save(commit=False)
        r.project, r.logged_by = p, u
        r.save()
        return redirect(r)
    return form_page(request, form, "Material received", reverse("orders", args=[p.pk]), "Next: add photos",
                     "Log what reached the site. On the next screen, add the proof photos from the on-site manager.")


@login_required
def receipt_detail(request, pk):
    r = get_object_or_404(MaterialReceipt.objects.select_related("project"), pk=pk, project__in=visible_projects(request.user))
    if request.method == "POST":
        if not _is_exe(request.user, r.project) or r.confirmed:
            raise PermissionDenied
        if not services.has_files(r, {"image", "video"}):
            messages.error(request, "Add at least one photo of the material first.")
        else:
            services.confirm_receipt(r, request.user)
            messages.success(request, "Delivery recorded with proof.")
            # The execution manager usually cannot open Orders (a procurement page); send them to Execution.
            return redirect("orders" if "bills.view" in request.user.perms else "execution", pk=r.project_id)
    return render(request, "execution/receipt_detail.html", {"r": r, "p": r.project, "nav": "orders",
                                                             "is_exe": _is_exe(request.user, r.project)})


# ---------- site updates (from on-site managers, uploaded by the execution manager) ----------

@login_required
def update_form(request, project_pk):
    u = request.user
    p = get_project(u, project_pk)
    if not _is_exe(u, p):
        raise PermissionDenied
    task = Task.objects.filter(pk=request.GET.get("task") or 0, assignee=u, project=p).first()
    kind = {K.WEEKLY_VIDEO: SiteUpdate.Kind.WEEKLY_VIDEO}.get(task.kind if task else None, SiteUpdate.Kind.DAILY_PHOTOS)
    form = f.UpdateForm(request.POST or None, project=p, user=u, initial={"kind": kind})
    if request.method == "POST" and form.is_valid():
        up = form.save(commit=False)
        up.project, up.created_by, up.task = p, u, task
        up.save()
        return redirect(up)
    return form_page(request, form, "Site update", reverse("execution", args=[p.pk]), "Next: add photos or video")


@login_required
def update_detail(request, pk):
    up = get_object_or_404(SiteUpdate.objects.select_related("project", "task"), pk=pk, project__in=visible_projects(request.user))
    if request.method == "POST":
        if not _is_exe(request.user, up.project) or up.submitted:
            raise PermissionDenied
        need = {SiteUpdate.Kind.DAILY_PHOTOS: {"image"}, SiteUpdate.Kind.WEEKLY_VIDEO: {"video"}}.get(up.kind)
        if need and not services.has_files(up, need):
            messages.error(request, "Add the " + ("video" if "video" in need else "photos") + " before submitting.")
        else:
            with transaction.atomic():
                up.submitted = True
                up.save(update_fields=["submitted"])
                if up.task and up.task.status == Task.Status.OPEN:
                    services.complete(up.task, request.user, f"Site update {up.pk}")
                log(request.user, f"posted {up.get_kind_display().lower()}", up, project=up.project)
            if up.kind == SiteUpdate.Kind.ISSUE:
                notify(members(up.project, Role.PROJECT_MANAGER), f"{up.project.code}: problem reported on site.",
                       up.get_absolute_url(), up.project, request.user)
            messages.success(request, "Update submitted.")
            return redirect("execution", pk=up.project_id)
    return render(request, "execution/update_detail.html", {"up": up, "p": up.project, "nav": "execution",
                                                            "is_exe": _is_exe(request.user, up.project)})


# ---------- tasks ----------

@login_required
def my_tasks(request):
    u = request.user
    open_ = Task.objects.filter(assignee=u, status=Task.Status.OPEN).select_related("project")
    done = Task.objects.filter(assignee=u, status=Task.Status.DONE,
                               done_at__gte=timezone.now() - datetime.timedelta(days=7)).select_related("project")
    given = Task.objects.filter(assigned_by=u, status=Task.Status.OPEN).exclude(assignee=u).select_related("project", "assignee")
    return render(request, "execution/my_tasks.html", {"open": open_, "done": done, "given": given, "now": timezone.now()})


@admin_required
def issues(request):
    tasks = Task.objects.filter(status=Task.Status.OPEN, flagged=True).select_related("project", "assignee")
    return render(request, "execution/issues.html", {"tasks": tasks})


def _can_assign(u, p):
    return u.is_firm_admin or _is_pm(u, p)


def _task_or_404(u, pk):
    """Admin, the assignee, the person who gave it, or someone on the project may open it."""
    t = get_object_or_404(Task.objects.select_related("project", "assignee", "assigned_by", "schedule_item"), pk=pk)
    ok = (u.is_firm_admin or t.assignee_id == u.pk or t.assigned_by_id == u.pk
          or (t.project_id and visible_projects(u).filter(pk=t.project_id).exists()))
    if not ok:
        raise Http404
    return t


@login_required
def task_detail(request, pk):
    u = request.user
    t = _task_or_404(u, pk)
    is_open = t.status == Task.Status.OPEN
    mine = t.assignee_id == u.pk and is_open
    can_cancel = is_open and not t.handoff_key and (u.is_firm_admin or t.assigned_by_id == u.pk
                                                    or (t.project and _is_pm(u, t.project)))
    if request.method == "POST":
        if request.POST.get("action") == "cancel":
            if not can_cancel:
                raise PermissionDenied
            t.status = Task.Status.CANCELLED
            t.save(update_fields=["status"])
            log(u, f"cancelled task: {t.title}", t, project=t.project)
            notify([t.assignee], f"Task cancelled: {t.title}", "", t.project, u)
            messages.success(request, "Task cancelled.")
            return redirect("project_tasks", pk=t.project_id) if t.project_id else redirect("my_tasks")
        if not mine or t.handoff_key or t.kind in (K.SITE_PHOTOS, K.WEEKLY_VIDEO, K.MATERIAL_PROOF, K.VERIFY_HANDOFF):
            raise PermissionDenied  # next-step tasks close by themselves when the work is done
        needs_file = (t.template and t.template.requires_proof) or t.kind == K.CLIENT_PAYMENT
        if needs_file and not services.has_files(t):
            messages.error(request, "Attach the proof (for example the bank statement) first.")
            return redirect(t)
        with transaction.atomic():
            services.complete(t, u, request.POST.get("note", "").strip())
            if t.kind == K.CLIENT_PAYMENT and request.POST.get("paid_in_full"):
                t.project.client_paid_in_full = True
                t.project.save(update_fields=["client_paid_in_full"])
                log(u, "confirmed the client has paid in full", t.project)
                notify(members(t.project, Role.PROJECT_MANAGER), f"{t.project.code}: client payment confirmed in full.",
                       t.get_absolute_url(), t.project, u)
        messages.success(request, "Task done.")
        return redirect("my_tasks")
    return render(request, "execution/task_detail.html", {"t": t, "p": t.project, "mine": mine, "K": K,
                                                          "can_cancel": can_cancel})


@login_required
def project_tasks(request, pk):
    """Every task on the project for the admin and PM; everyone else sees only their own."""
    u = request.user
    p = get_project(u, pk)
    can_assign = _can_assign(u, p)
    qs = Task.objects.filter(project=p).select_related("assignee", "assigned_by")
    if not (can_assign or u.is_firm_admin):
        qs = qs.filter(assignee=u)
    show = request.GET.get("show", "open")
    now = timezone.now()
    tasks = qs.filter(status=Task.Status.OPEN) if show == "open" else qs.filter(status=Task.Status.DONE).order_by("-done_at")[:100]
    return render(request, "execution/project_tasks.html", {
        "p": p, "nav": "tasks", "tasks": tasks, "show": show, "can_assign": can_assign, "now": now,
        "open_count": qs.filter(status=Task.Status.OPEN).count(),
        "late_count": qs.filter(status=Task.Status.OPEN, due_at__lt=now).count()})


@login_required
def task_assign(request, project_pk):
    u = request.user
    p = get_project(u, project_pk)
    if not _can_assign(u, p):
        raise PermissionDenied
    form = f.TaskAssignForm(request.POST or None, project=p, initial={
        "due_at": (timezone.localtime() + datetime.timedelta(days=2)).replace(hour=18, minute=0, second=0, microsecond=0)})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        role = next(iter(p.assignments.filter(user=d["assignee"], end_date__isnull=True).values_list("role", flat=True)),
                    Role.EXECUTION)
        t = Task.objects.create(project=p, assignee=d["assignee"], assigned_by=u, role=role, title=d["title"],
                                description=d["description"], due_at=d["due_at"])
        log(u, f"assigned task to {t.assignee}: {t.title}", t, project=p)
        notify([t.assignee], f"{u} gave you a task: {t.title} ({p.code}), due {d['due_at']:%d/%m/%Y %H:%M}",
               t.get_absolute_url(), p, u)
        messages.success(request, f"Task given to {t.assignee}. You can attach files to it below.")
        return redirect(t)
    return form_page(request, form, f"Assign a task on {p.code}", reverse("project_tasks", args=[p.pk]), "Assign task",
                     "The person gets an alert and sees it in My tasks. You are told when it is done, and the admin is told if it is late.")

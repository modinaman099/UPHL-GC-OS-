"""Admin's read-only area tabs, the Overview, and each person's work page."""
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from . import areas as A
from .models import ActivityLog, Employee, LoginEvent, Project, User
from .perms import admin_required, holders


def _filters(request):
    g = request.GET
    return g, dict(project=g.get("project") or None, date_from=parse_date(g.get("date_from") or ""),
                   date_to=parse_date(g.get("date_to") or ""))


def _with_task_counts(users):
    now = timezone.now()
    return users.annotate(
        open_tasks=Count("tasks", filter=Q(tasks__status="open"), distinct=True),
        overdue_tasks=Count("tasks", filter=Q(tasks__status="open", tasks__due_at__lt=now), distinct=True),
        done_tasks=Count("tasks", filter=Q(tasks__status="done"), distinct=True),
    ).order_by("first_name")


@admin_required
def area(request, slug):
    if slug not in A.AREA_BY_SLUG:
        raise Http404
    _, title, icon, roles, _ = A.AREA_BY_SLUG[slug]
    g, f = _filters(request)
    rows = A.filter_rows(A.area_rows(slug, Project.objects.all()), **f)
    counts = A.counts(rows)
    state = g.get("state", "")
    shown = sorted([r for r in rows if not state or r.state == state], key=A.sort_key)
    if roles:
        people = _with_task_counts(holders(*roles))
    else:  # Request Work: whoever asked for work
        from workrequests.models import WorkRequest

        people = _with_task_counts(User.objects.filter(pk__in=WorkRequest.objects.values("requested_by")))
    params = g.copy()
    params.pop("state", None)
    return render(request, "core/area.html", {
        "page_title": title, "slug": slug, "title": title, "icon": icon, "rows": shown, "counts": counts, "total": len(rows),
        "state": state, "states": A.STATES, "g": g, "base_query": params.urlencode(),
        "projects": Project.objects.all(), "people": people,
    })


@admin_required
def overview(request):
    from execution.models import Task
    from snags.models import Snag

    from .registries import APPROVAL_SOURCES

    projects = Project.objects.all()
    now = timezone.now()
    summary, overdue, waiting, seen = [], [], [], set()
    for slug, title, icon, _, _ in A.AREAS:
        rows = A.area_rows(slug, projects)
        summary.append({"slug": slug, "title": title, "icon": icon, **A.counts(rows)})
        for r in rows:
            if r.url in seen:
                continue
            if r.state == A.OVERDUE:
                overdue.append(r)
            elif r.state == A.APPROVAL:
                waiting.append(r)
            else:
                continue
            seen.add(r.url)
    approvals = [x for fn in APPROVAL_SOURCES for x in fn(request.user)]
    kpis = [
        {"label": "Overdue tasks", "value": Task.objects.filter(status="open", due_at__lt=now).count(),
         "sub": "past their due time", "url": reverse("issues"), "style": "warn"},
        {"label": "Flagged issues", "value": Task.objects.filter(status="open", flagged=True).count(),
         "sub": "overdue work flagged to you", "url": reverse("issues")},
        {"label": "Pending approvals", "value": len(approvals), "sub": "BOQs, tenders, handoffs, logins",
         "url": reverse("approvals"), "style": "dark"},
        {"label": "Open snags", "value": Snag.objects.exclude(status__in=["verified", "closed"]).count(),
         "sub": f"{Snag.objects.exclude(status__in=['verified', 'closed']).filter(due_date__lt=timezone.localdate()).count()} overdue",
         "url": reverse("area", args=["snags"]) + "?state=overdue"},
    ]
    return render(request, "core/overview.html", {
        "kpis": kpis, "summary": summary, "states": A.STATES,
        "overdue": sorted(overdue, key=A.sort_key)[:15], "waiting": sorted(waiting, key=A.sort_key)[:15],
    })


@admin_required
def person(request, pk):
    """Everything one person was given, finished and still has open, with dates and times, and their files."""
    from execution.models import Task
    from files.models import FileVersion
    from snags.models import Snag
    from workrequests.models import WorkRequest

    target = get_object_or_404(User, pk=pk)
    now = timezone.now()
    tasks = Task.objects.filter(assignee=target).exclude(status="cancelled").select_related("project")
    snags = Snag.objects.filter(assigned_to=target).select_related("project")
    work = []
    for t in tasks:
        state = A.DONE if t.status == "done" else A.OVERDUE if t.due_at < now else A.PROGRESS
        work.append({"kind": "Task", "title": t.title, "project": t.project, "url": t.get_absolute_url(),
                     "assigned": t.created_at, "due": t.due_at, "done": t.done_at, "state": state})
    for s in snags:
        finished = s.status in ("verified", "closed", "fixed")
        state = A.DONE if finished else A.OVERDUE if s.due_date < timezone.localdate() else A.PROGRESS
        work.append({"kind": "Snag", "title": s.title, "project": s.project, "url": s.get_absolute_url(),
                     "assigned": s.created_at, "due": s.due_date, "done": s.updated_at if finished else None,
                     "state": state})
    tab = request.GET.get("work", "pending")
    pending = [w for w in work if w["state"] != A.DONE]
    done = [w for w in work if w["state"] == A.DONE]
    shown = sorted(pending if tab == "pending" else done if tab == "done" else work,
                   key=lambda w: w["assigned"], reverse=True)
    return render(request, "core/user_detail.html", {
        "page_title": str(target), "target": target, "tab": tab, "work": shown,
        "work_counts": {"pending": len(pending), "done": len(done), "all": len(work),
                        "overdue": sum(w["state"] == A.OVERDUE for w in work)},
        "assignments": target.assignments.select_related("project").order_by("end_date", "-start_date"),
        "requests": WorkRequest.objects.filter(requested_by=target).select_related("provider", "project")[:20],
        "files": FileVersion.objects.filter(uploaded_by=target).select_related("file", "file__project")
        .order_by("-uploaded_at")[:50],
        "logins": LoginEvent.objects.filter(user=target)[:30],
        "activity": ActivityLog.objects.filter(actor=target).select_related("project")[:30],
        "employee": Employee.objects.filter(user=target).prefetch_related("positions").first(),
    })

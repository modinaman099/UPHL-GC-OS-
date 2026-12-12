from django.urls import reverse
from django.utils import timezone

from core.constants import Role
from core.registries import DASHBOARD_STATUS, admin_kpi, dashboard_section

from .models import Task


def task_status(projects, start, end):
    t = Task.objects.filter(project__in=projects)
    open_ = t.filter(status="open")
    late = open_.filter(due_at__lt=timezone.now()).count()
    return [("Tasks open", open_.count() - late), ("Tasks overdue", late),
            ("Tasks done", t.filter(status="done", done_at__date__range=(start, end)).count())]


DASHBOARD_STATUS.append(task_status)


def _tasks_for(role):
    def section(request):
        tasks = Task.objects.filter(assignee=request.user, role=role, status="open").select_related("project")
        if tasks:
            return {"template": "execution/_dash_tasks.html", "tasks": tasks[:8], "count": tasks.count(),
                    "now": timezone.now()}
    return section


for _role in Role:
    dashboard_section(_role)(_tasks_for(_role))


@dashboard_section(Role.EXECUTION)
def exe_links(request):
    from core.models import Project

    projects = Project.objects.filter(status="active", assignments__user=request.user,
                                      assignments__role=Role.EXECUTION, assignments__end_date__isnull=True).distinct()
    return {"template": "execution/_dash_exe.html", "projects": projects}


@admin_kpi
def issues_kpi(request):
    n = Task.objects.filter(status="open", flagged=True).count()
    return {"label": "Issue flags", "value": n, "sub": "tasks not done on time", "style": "warn" if n else "",
            "url": reverse("issues")}

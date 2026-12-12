from django.urls import reverse

from core.constants import Role
from core.registries import admin_kpi, dashboard_section

from .models import BOQ


@dashboard_section(Role.PROJECT_MANAGER)
def pm_approvals(request):
    boqs = BOQ.objects.filter(status=BOQ.Status.PENDING, project__assignments__user=request.user,
                              project__assignments__role=Role.PROJECT_MANAGER,
                              project__assignments__end_date__isnull=True).exclude(submitted_by=request.user).distinct()
    if boqs:
        return {"template": "procurement/_dash_approvals.html", "boqs": boqs}


@dashboard_section(Role.PROCUREMENT)
def procurement_links(request):
    return {"template": "procurement/_dash_procurement.html"}


@admin_kpi
def boq_kpi(request):
    n = BOQ.objects.filter(status=BOQ.Status.PENDING).count()
    return {"label": "BOQs to approve", "value": n, "sub": "waiting for admin or PM", "style": "warn" if n else "",
            "url": reverse("approvals")}


from core.registries import approval_source  # noqa: E402
from core.workflow import can_approve  # noqa: E402


@approval_source
def boq_approvals(user):
    return [{"kind": "BOQ", "title": f"Revision {b.revision} · {b.totals()['total']}", "url": b.get_absolute_url(),
             "project": b.project, "by": b.submitted_by, "since": b.submitted_at}
            for b in BOQ.objects.filter(status=BOQ.Status.PENDING).select_related("project", "submitted_by")
            if can_approve(user, b.project, b.submitted_by)]

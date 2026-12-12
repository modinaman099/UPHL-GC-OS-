from django.apps import AppConfig


class CloseoutConfig(AppConfig):
    name = "closeout"

    def ready(self):
        from django.urls import reverse

        from core.constants import Role
        from core.perms import visible_projects
        from core.registries import TASK_CONDITIONS, admin_kpi, approval_source, dashboard_section
        from core.workflow import acts_as, can_approve
        from files import registry

        from .models import CareItem, HandoffReport

        def sees(u, p):
            return visible_projects(u).filter(pk=p.pk).exists()

        registry.register(HandoffReport, view=lambda u, r: sees(u, r.project),
                          attach=lambda u, r: acts_as(u, r.project, Role.EXECUTION) and r.status == "draft")
        registry.register(CareItem, view=lambda u, c: sees(u, c.project),
                          attach=lambda u, c: acts_as(u, c.project, Role.CLOSEOUT))

        TASK_CONDITIONS["verify_handoff"] = lambda p: HandoffReport.objects.filter(project=p, status="submitted").exists()

        @approval_source
        def handoffs(user):
            return [{"kind": "Handoff report", "title": str(r), "url": r.get_absolute_url(), "project": r.project,
                     "by": r.submitted_by, "since": r.verified_at}
                    for r in HandoffReport.objects.filter(status="verified").select_related("project", "submitted_by")
                    if can_approve(user, r.project, r.submitted_by)]

        @dashboard_section(Role.CLOSEOUT)
        def ccm(request):
            mine = {"project__assignments__user": request.user, "project__assignments__role": Role.CLOSEOUT,
                    "project__assignments__end_date__isnull": True}
            return {"template": "closeout/_dash_ccm.html",
                    "reports": HandoffReport.objects.filter(status="submitted", **mine).distinct().select_related("project"),
                    "care": CareItem.objects.exclude(status__in=["resolved", "closed"]).filter(**mine).distinct().select_related("project")[:8]}

        @admin_kpi
        def handoff_kpi(request):
            n = HandoffReport.objects.filter(status__in=["submitted", "verified"]).count()
            if n:
                return {"label": "Handoffs in progress", "value": n, "sub": "reports being verified or approved",
                        "style": "warn", "url": reverse("approvals")}

from django.apps import AppConfig


class SnagsConfig(AppConfig):
    name = "snags"

    def ready(self):
        from django.db.models import Count
        from django.urls import reverse
        from django.utils import timezone

        from core.activity import notify
        from core.perms import firm_admins, visible_projects
        from core.registries import DASHBOARD_STATUS, HANDOFF_EXTRAS, admin_kpi, job
        from files import registry

        from .models import Snag

        registry.register(Snag, view=lambda u, s: visible_projects(u).filter(pk=s.project_id).exists(),
                          attach=lambda u, s: u.pk in (s.raised_by_id, s.assigned_to_id) or u.is_firm_admin)

        def overdue():
            return Snag.objects.filter(status__in=Snag.OPEN, due_date__lt=timezone.localdate())

        @job("snag_overdue", every_seconds=3600)
        def snag_overdue():
            late = list(overdue().filter(overdue_notified=False).select_related("project", "assigned_to"))
            for s in late:
                notify(firm_admins(), f"Overdue snag on {s.project.code}: {s} ({s.assigned_to})", s.get_absolute_url(), s.project)
            Snag.objects.filter(pk__in=[s.pk for s in late]).update(overdue_notified=True)
            return f"{len(late)} overdue snag(s) flagged"

        @admin_kpi
        def snags_kpi(request):
            n = overdue().count()
            return {"label": "Overdue snags", "value": n, "sub": f"{Snag.objects.filter(status__in=Snag.OPEN).count()} open",
                    "style": "warn" if n else "", "url": reverse("my_snags") + "?all=1"}

        def handoff_snags(p):
            qs = Snag.objects.filter(project=p)
            counts = dict(qs.values_list("status").annotate(n=Count("id")))
            open_ = qs.exclude(status__in=["verified", "closed"]).select_related("assigned_to")
            return "snags", {"total": sum(counts.values()), "closed": counts.get("closed", 0) + counts.get("verified", 0),
                             "open": open_.count(),
                             "open_list": [{"title": s.title, "status": s.get_status_display(), "assignee": str(s.assigned_to)} for s in open_]}

        HANDOFF_EXTRAS.append(handoff_snags)

        def snag_status(projects, start, end):
            open_ = Snag.objects.filter(project__in=projects, status__in=Snag.OPEN)
            late = open_.filter(due_date__lt=timezone.localdate()).count()
            return [("Snags open", open_.count() - late), ("Snags overdue", late)]

        DASHBOARD_STATUS.append(snag_status)

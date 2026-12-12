from django.apps import AppConfig


class PlanningConfig(AppConfig):
    name = "planning"

    def ready(self):
        from core.perms import visible_projects
        from files import registry

        from . import rules
        from .models import Drawing

        registry.register(
            Drawing,
            view=lambda u, d: visible_projects(u).filter(pk=d.project_id).exists(),
            attach=lambda u, d: rules.can_draw(u, d.project, d.kind),
        )

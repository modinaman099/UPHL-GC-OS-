from django.apps import AppConfig


class WorkrequestsConfig(AppConfig):
    name = "workrequests"

    def ready(self):
        from core.constants import Role
        from core.registries import dashboard_section, settings_model
        from files import registry

        from . import rules
        from .models import Provider, Service, WorkRequest

        registry.register(WorkRequest, view=rules.can_view, attach=rules.can_view)
        settings_model("providers", Provider, ["name", "contact_person", "email", "phone", "active"],
                       "Service providers",
                       "Outside companies the firm can request work from. Create their logins under Provider logins.",
                       ["name", "contact_person", "active"])
        settings_model("services", Service, ["name", "description", "phases", "provider", "active"],
                       "Request Work services", "The services each phase's Request Work button offers.",
                       ["name", "phases", "provider", "active"])

        def request_button(role):
            def section(request):
                mine = WorkRequest.objects.filter(requested_by=request.user, requested_role=role).exclude(status="closed")
                return {"template": "workrequests/_dash_button.html", "role": role, "open": mine.count(),
                        "delivered": mine.filter(status="delivered").count()}
            return section

        for role in Role:
            dashboard_section(role)(request_button(role))

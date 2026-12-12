from django.apps import AppConfig


class ProcurementConfig(AppConfig):
    name = "procurement"

    def ready(self):
        from core.perms import visible_projects
        from files import registry

        from . import rules
        from .models import MaterialRequest, PurchaseOrder, Quote, Vendor

        registry.register(Vendor, view=lambda u, v: rules.can_view_vendors(u),
                          attach=lambda u, v: rules.can_edit_vendors(u))
        registry.register(Quote, view=lambda u, q: visible_projects(u).filter(pk=q.item.project_id).exists(),
                          attach=lambda u, q: rules.can_price(u, q.item.project))
        registry.register(PurchaseOrder, view=lambda u, o: visible_projects(u).filter(pk=o.project_id).exists(),
                          attach=lambda u, o: rules.can_price(u, o.project))
        registry.register(MaterialRequest, view=lambda u, m: visible_projects(u).filter(pk=m.project_id).exists(),
                          attach=lambda u, m: visible_projects(u).filter(pk=m.project_id).exists())
        from . import dashboard  # noqa: F401

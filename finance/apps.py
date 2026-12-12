from django.apps import AppConfig


class FinanceConfig(AppConfig):
    name = "finance"

    def ready(self):
        from core.perms import visible_projects
        from files import registry

        from . import rules
        from .models import ClientPayment, Payment, VendorBill

        def sees(u, project):
            return visible_projects(u).filter(pk=project.pk).exists() and rules.can_see_money(u, project)

        registry.register(VendorBill, view=lambda u, b: sees(u, b.project),
                          attach=lambda u, b: rules.can_record_bills(u, b.project))
        registry.register(Payment, view=lambda u, p: sees(u, p.bill.project),
                          attach=lambda u, p: rules.can_pay(u, p.bill.project))
        registry.register(ClientPayment, view=lambda u, c: sees(u, c.project),
                          attach=lambda u, c: rules.can_pay(u, c.project) or rules.acts_as(u, c.project, "closeout"))
        from . import dashboard  # noqa: F401

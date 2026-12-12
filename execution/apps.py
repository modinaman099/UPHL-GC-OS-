from django.apps import AppConfig


class ExecutionConfig(AppConfig):
    name = "execution"

    def ready(self):
        from core.constants import Role
        from core.models import Project
        from core.perms import visible_projects
        from core.registries import ORDERS_EXTRAS, settings_model
        from core.workflow import acts_as
        from files import registry

        from django.db.models.signals import post_save

        from . import dashboard, handoff, services  # noqa: F401  registers jobs and dashboard sections
        from .models import MaterialReceipt, SiteUpdate, Task, TaskTemplate, WorkPhaseTemplate
        from .views import schedule_extra

        def sees(u, p):
            return p is None or visible_projects(u).filter(pk=p.pk).exists()

        registry.register(SiteUpdate, view=lambda u, x: sees(u, x.project),
                          attach=lambda u, x: acts_as(u, x.project, Role.EXECUTION) and not x.submitted)
        registry.register(MaterialReceipt, view=lambda u, x: sees(u, x.project),
                          attach=lambda u, x: acts_as(u, x.project, Role.EXECUTION) and not x.confirmed)
        registry.register(Task, view=lambda u, x: u.is_firm_admin or x.assignee_id == u.pk or sees(u, x.project),
                          attach=lambda u, x: x.status == "open" and (
                              x.assignee_id == u.pk or x.assigned_by_id == u.pk or u.is_firm_admin))

        # Any change to a record that moves work along re-checks who is up next (see execution/handoff.py).
        from closeout.models import HandoffReport
        from core.models import ProjectAssignment, ProjectPhase
        from finance.models import VendorBill
        from planning.models import Drawing, MaterialList
        from procurement.models import BOQ, MaterialRequest, PurchaseOrder
        from tenders.models import Tender

        from .models import WorkPhase

        def by_project(sender, instance, **kw):
            p = instance if isinstance(instance, Project) else getattr(instance, "project", None)
            if p is not None:
                handoff.sync_project(p)

        for model in (Project, ProjectPhase, ProjectAssignment, Drawing, MaterialList, BOQ, PurchaseOrder, VendorBill,
                      MaterialRequest, HandoffReport, WorkPhase):
            post_save.connect(by_project, sender=model, dispatch_uid=f"handoff_{model.__name__}")

        def by_tender(sender, instance, **kw):
            handoff.sync_tender(instance)
            if instance.project_id:
                handoff.sync_project(instance.project)

        post_save.connect(by_tender, sender=Tender, dispatch_uid="handoff_Tender")
        ORDERS_EXTRAS.append(schedule_extra)
        settings_model("task-templates", TaskTemplate,
                       ["name", "description", "role", "project_phase", "frequency", "weekday", "due_time", "kind",
                        "requires_proof", "active"],
                       "Task templates",
                       "Recurring tasks the software creates for each project, e.g. daily site photos. Late tasks are flagged to the admin.",
                       ["name", "role", "frequency", "kind", "active"])
        settings_model("work-phase-templates", WorkPhaseTemplate, ["name", "phases", "active"],
                       "Work phase templates", "Standard ways to split execution into phases A, B, C with durations.",
                       ["name", "active"])

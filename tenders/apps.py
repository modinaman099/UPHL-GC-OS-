from django.apps import AppConfig


class TendersConfig(AppConfig):
    name = "tenders"

    def ready(self):
        from core.registries import settings_model
        from files import registry

        from . import rules
        from .models import ChecklistTemplate, Tender, TenderChecklistItem, TenderSearchProfile, VaultDocument

        registry.register(Tender, view=rules.can_view, attach=rules.can_attach_to_tender)
        registry.register(TenderChecklistItem, view=lambda u, i: rules.can_view(u, i.tender),
                          attach=lambda u, i: rules.is_officer(u))
        registry.register(VaultDocument, view=lambda u, d: rules.can_use_vault(u),
                          attach=lambda u, d: rules.can_use_vault(u))

        settings_model("tender-checklists", ChecklistTemplate, ["name", "items", "active"],
                       "Tender document checklists",
                       "Lists of documents tenders usually ask for. The bid officer loads one into a tender.",
                       ["name", "active"])
        settings_model("tender-search", TenderSearchProfile,
                       ["name", "states", "min_value", "max_value", "max_security_deposit", "deadline_requirements",
                        "project_duration", "preferred_organisations", "eligibility_limit", "tender_preference",
                        "exclude", "active"],
                       "Tender search criteria", "What bid scouts look for when searching for tenders.",
                       ["name", "states", "active"])

        from . import dashboard, jobs  # noqa: F401  registers dashboard sections and jobs

"""Who may see and do what with tenders and the document vault."""
from core.constants import Role
from core.perms import visible_projects
from core.workflow import holds


def is_bid_team(user):
    return user.is_firm_admin or holds(user, Role.BID_SCOUT, Role.BID_OFFICER)


def can_view(user, tender):
    if is_bid_team(user):
        return True
    return tender.project_id is not None and visible_projects(user).filter(pk=tender.project_id).exists()


def visible_tenders(user):
    from .models import Tender

    if is_bid_team(user):
        return Tender.objects.all()
    return Tender.objects.filter(project__in=visible_projects(user))


def is_officer(user):
    return holds(user, Role.BID_OFFICER)


def can_edit(user, tender):
    S = tender.Status
    if is_officer(user):
        return tender.status in (S.FOUND, S.IN_REVIEW, S.APPROVED, S.FILING)
    return holds(user, Role.BID_SCOUT) and tender.status == S.FOUND


def can_use_vault(user):
    return user.is_firm_admin or is_officer(user)


def can_attach_to_tender(user, tender):
    return is_officer(user) or user.is_firm_admin or (
        holds(user, Role.BID_SCOUT) and tender.status in (tender.Status.FOUND, tender.Status.IN_REVIEW))

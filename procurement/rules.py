from core.constants import Role
from core.perms import visible_projects
from core.workflow import acts_as, holds


def can_view_vendors(user):
    return user.is_firm_admin or holds(user, Role.PROCUREMENT, Role.FINANCE, Role.PROJECT_MANAGER)


def can_edit_vendors(user):
    return holds(user, Role.PROCUREMENT)


def can_price(user, project):
    return acts_as(user, project, Role.PROCUREMENT)


def can_view_boq(user, boq):
    """Project team and admin; bid officers also see BOQs of tender projects (they file them)."""
    p = boq.project
    if visible_projects(user).filter(pk=p.pk).exists():
        return True
    return holds(user, Role.BID_OFFICER) and hasattr(p, "tender")

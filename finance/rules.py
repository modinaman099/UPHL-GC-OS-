from core.constants import Role
from core.workflow import acts_as  # noqa: F401  (re-exported for apps.py)


def can_record_bills(user, project):
    return acts_as(user, project, Role.PROCUREMENT)


def can_pay(user, project):
    return acts_as(user, project, Role.FINANCE)


def can_see_money(user, project):
    """Bills and payments: admin, PM, procurement, finance and client care on the project."""
    return user.is_firm_admin or acts_as(user, project, Role.PROJECT_MANAGER, Role.PROCUREMENT, Role.FINANCE,
                                         Role.CLOSEOUT)

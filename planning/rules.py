from core.constants import Role
from core.workflow import acts_as

DRAWING_ROLE = {"architectural": Role.ARCHITECT, "interior": Role.INTERIOR_DESIGNER}


def can_draw(user, project, kind):
    return acts_as(user, project, DRAWING_ROLE[kind])


def can_edit_list(user, project):
    ml = getattr(project, "material_list", None)
    return acts_as(user, project, Role.MATERIAL_ESTIMATION) and (ml is None or ml.status == "draft")


def can_mark_kind(user, project):
    return can_edit_list(user, project) or acts_as(user, project, Role.PROCUREMENT)


def can_reopen(user, project):
    return user.is_firm_admin or acts_as(user, project, Role.PROJECT_MANAGER)

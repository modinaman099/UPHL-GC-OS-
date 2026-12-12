"""Every access decision lives here, so screens and downloads ask the same question."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

from .constants import Role
from .models import Project, User


def admin_required(view):
    @login_required
    @wraps(view)
    def inner(request, *args, **kwargs):
        if not request.user.is_firm_admin:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return inner


def holders(*roles):
    """Active users holding one of these roles through an active position."""
    from django.db.models import Q

    return User.objects.filter(
        Q(user_roles__position__isnull=True) | Q(user_roles__position__is_active=True),
        is_active=True, user_roles__role__in=roles,
    ).distinct()


def firm_admins():
    return holders(Role.ADMIN)


def visible_projects(user):
    """Admin, and positions scoped to all projects, see every project; others only their assigned ones."""
    if user.is_firm_admin or user.scope_all_roles:
        return Project.objects.all()
    return Project.objects.filter(
        assignments__user=user, assignments__end_date__isnull=True
    ).distinct()


def project_roles(user, project):
    return set(
        project.assignments.filter(user=user, end_date__isnull=True).values_list("role", flat=True)
    )


def is_project_manager(user, project):
    return Role.PROJECT_MANAGER in project_roles(user, project)


def assignable_roles(user, project):
    """Admin assigns any role incl. PM; a PM assigns the rest of the team, not other PMs."""
    roles = [r for r in Role if r != Role.ADMIN]
    if user.is_firm_admin:
        return roles
    if is_project_manager(user, project):
        return [r for r in roles if r != Role.PROJECT_MANAGER]
    return []


def can(user, action, obj=None):
    admin = user.is_firm_admin
    match action:
        case "project.edit" | "project.set_phase":
            return admin or is_project_manager(user, obj)
        case "assignment.end":
            return obj.role in assignable_roles(user, obj.project)
        case "employee.manage":
            return admin or obj.team_owner_id == user.id
    raise ValueError(f"Unknown action {action}")

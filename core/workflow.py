"""Shared rules used by every module: project roles, approvals, money."""
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404

from .constants import Role
from .models import Approval, ProjectPhase, User
from .perms import firm_admins, visible_projects

TWO = Decimal("0.01")


def money(value):
    return Decimal(value or 0).quantize(TWO, ROUND_HALF_UP)


def get_project(user, pk):
    return get_object_or_404(visible_projects(user), pk=pk)


def acts_as(user, project, *roles):
    """True if the user may act on the project in one of these roles. The admin may act in every role.

    A position scoped to all projects counts as being on every project in its role."""
    if user.is_firm_admin or user.scope_all_roles & set(roles):
        return True
    return project.assignments.filter(user=user, role__in=roles, end_date__isnull=True).exists()


def require_role(user, project, *roles):
    if not acts_as(user, project, *roles):
        raise PermissionDenied


def holds(user, *roles):
    """Firm-wide role check (tenders, vault, vendor database). The admin passes every role."""
    return user.is_firm_admin or bool(user.roles & set(roles))


def members(project, *roles):
    qs = User.objects.filter(assignments__project=project, assignments__end_date__isnull=True, is_active=True)
    if roles:
        qs = qs.filter(assignments__role__in=roles)
    return qs.distinct()


def approvers(project):
    """BOQs and handoff reports are approved by the project's PM or the admin."""
    return list(members(project, Role.PROJECT_MANAGER)) + list(firm_admins())


def can_approve(user, project, submitted_by):
    if user.is_firm_admin:  # the admin may approve anything, even their own submission
        return True
    return acts_as(user, project, Role.PROJECT_MANAGER) and user.pk != getattr(submitted_by, "pk", submitted_by)


def record_approval(obj, user, approved, comment=""):
    return Approval.objects.create(
        target=obj, by=user, comment=comment,
        decision=Approval.Decision.APPROVED if approved else Approval.Decision.REJECTED,
    )


def set_phases(project, done=(), active=(), skipped=()):
    for ph in project.phases.filter(number__in=[*done, *active, *skipped]):
        target = (ProjectPhase.Status.DONE if ph.number in done else
                  ProjectPhase.Status.ACTIVE if ph.number in active else ProjectPhase.Status.SKIPPED)
        if ph.status != target:
            ph.set_status(target)


def phase_active(project, number):
    return project.phases.filter(number=number, status=ProjectPhase.Status.ACTIVE).exists()

from core.constants import Role
from core.perms import visible_projects
from core.workflow import acts_as, holds


def provider_of(user):
    return user.provider_link.provider_id if user.is_provider else None


def can_view(user, r):
    if user.is_provider:
        return provider_of(user) == r.provider_id
    if user.is_firm_admin or r.requested_by_id == user.pk:
        return True
    if r.project_id:
        return visible_projects(user).filter(pk=r.project_id).exists()
    return holds(user, Role.BID_SCOUT, Role.BID_OFFICER)


def firm_can_act(user, r):
    """Ask for changes / close: whoever asked, the project's PM, or the admin."""
    if user.is_provider:
        return False
    return user.is_firm_admin or r.requested_by_id == user.pk or (
        r.project_id is not None and acts_as(user, r.project, Role.PROJECT_MANAGER))


def visible_requests(user):
    from django.db.models import Q

    from .models import WorkRequest

    if user.is_provider:
        return WorkRequest.objects.filter(provider_id=provider_of(user))
    if user.is_firm_admin:
        return WorkRequest.objects.all()
    q = Q(requested_by=user) | Q(project__in=visible_projects(user))
    if holds(user, Role.BID_SCOUT, Role.BID_OFFICER):
        q |= Q(project__isnull=True)
    return WorkRequest.objects.filter(q).distinct()

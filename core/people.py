"""Giving people positions and logins. Every change here goes to the access log (ActivityLog category 'access')."""

from django.utils import timezone

from .activity import log, notify
from .constants import Role
from .models import Position, ProjectAssignment, User, UserRole

ACCESS = "access"


def is_admin_after(user, positions=None, active=None):
    active = user.is_active if active is None else active
    positions = user.positions if positions is None else positions
    return active and (user.is_superuser or any(p.role == Role.ADMIN and p.is_active for p in positions))


def would_leave_no_admin(user, positions=None, active=None):
    """True if this change would leave the firm with no active admin login."""
    if is_admin_after(user, positions, active):
        return False
    others = [u for u in User.objects.filter(is_active=True).exclude(pk=user.pk) if is_admin_after(u)]
    return not others


def set_positions(user, positions, actor):
    """Replace a user's positions. Project assignments in roles the person no longer holds end."""
    positions = list(positions)
    old = {r.position_id: r for r in user.user_roles.all()}
    new_ids = {p.pk for p in positions}
    removed = [r for pid, r in old.items() if pid not in new_ids]
    added = [p for p in positions if p.pk not in old]
    UserRole.objects.filter(pk__in=[r.pk for r in removed]).delete()
    UserRole.objects.bulk_create(UserRole(user=user, position=p, role=p.role) for p in added)
    still = {p.role for p in positions if p.is_active}
    ended = ProjectAssignment.objects.filter(user=user, end_date__isnull=True).exclude(role__in=still)
    for a in ended:
        log(actor, f"ended {a.user} as {a.get_role_display()} (position removed)", a)
    ended.update(end_date=timezone.localdate())
    for attr in ("roles", "positions", "perms", "scope_all_roles", "own_work_only"):
        user.__dict__.pop(attr, None)
    emp = getattr(user, "employee", None)
    if emp is not None:
        emp.positions.set(positions)
    if added or removed:
        before = sorted(str(r.position or Role(r.role).label) for r in old.values())
        log(actor, "changed positions", user, changes={"positions": [before, sorted(p.name for p in positions)]},
            category=ACCESS)
        notify([user], "Your positions were changed: " + (", ".join(p.name for p in positions) or "none"), actor=actor)


def set_roles(user, roles, actor):
    """Older code and tests speak in roles: map each to its default position."""
    set_positions(user, [p for r in roles if (p := Position.default_for(r))], actor)


def grant(user, positions):
    """Positions for a brand-new user (no log entry of a change; the caller logs the creation)."""
    UserRole.objects.bulk_create(UserRole(user=user, position=p, role=p.role) for p in positions)

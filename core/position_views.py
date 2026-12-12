"""Positions and access (admin only): one card per position, create/edit with a permission tick list, deactivate."""
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .access import ALL_PERMS, AREA_LABELS, grouped_perms
from .activity import log
from .constants import Role
from .forms import BootstrapMixin
from .models import ActivityLog, Employee, Position, UserRole
from .people import ACCESS, set_positions
from .perms import admin_required


class PositionForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = Position
        fields = ["name", "description", "scope", "role"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2}), "scope": forms.RadioSelect}
        help_texts = {"role": "Which dashboard the person lands on. It also decides which workflow steps "
                              "(approve a BOQ, verify a handoff...) they can take, within the ticks below."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Admin is a fixed position; nobody can make a second one through this form.
        self.fields["role"].choices = [(r.value, f"{r.label} dashboard") for r in Role if r != Role.ADMIN]


def _people_counts():
    return dict(Position.objects.annotate(
        n=Count("holders__user", filter=Q(holders__user__is_active=True), distinct=True)).values_list("pk", "n"))


@admin_required
def position_list(request):
    counts = _people_counts()
    cards = [{"p": p, "people": counts.get(p.pk, 0), "perm_count": len(p.permissions),
              "areas": sorted({AREA_LABELS[x.split(".")[0]] for x in p.permissions if x.split(".")[0] in AREA_LABELS})}
             for p in Position.objects.all()]
    return render(request, "core/position_list.html", {"cards": cards})


@admin_required
def position_form(request, pk=None):
    pos = get_object_or_404(Position, pk=pk) if pk else None
    if pos and pos.is_system:
        raise PermissionDenied  # the Admin card is fixed
    form = PositionForm(request.POST or None, instance=pos)
    ticked = request.POST.getlist("perm") if request.method == "POST" else (pos.permissions if pos else [])
    if request.method == "POST" and form.is_valid():
        perms = [p for p in ALL_PERMS if p in ticked]
        with transaction.atomic():
            before = (list(pos.permissions), pos.scope, pos.role, pos.name) if pos else None
            p = form.save(commit=False)
            p.permissions = perms
            p.save()
            UserRole.objects.filter(position=p).exclude(role=p.role).update(role=p.role)
            if pos:
                changes = {k: [str(a), str(b)] for k, a, b in zip(
                    ("permissions", "scope", "dashboard", "name"), before, (perms, p.scope, p.role, p.name)) if a != b}
                log(request.user, "edited position", p, changes=changes, category=ACCESS)
            else:
                log(request.user, "created position", p, changes={"permissions": ["", ", ".join(perms)]}, category=ACCESS)
        messages.success(request, f"Position {p} saved.")
        return redirect("position_list")
    return render(request, "core/position_form.html", {
        "form": form, "pos": pos, "groups": grouped_perms(ticked),
    })


@admin_required
def position_deactivate(request, pk):
    """With people still in it, the admin first picks where to move them."""
    pos = get_object_or_404(Position, pk=pk)
    if pos.is_system:
        raise PermissionDenied
    holders = [r.user for r in UserRole.objects.filter(position=pos).select_related("user")]
    staff = list(Employee.objects.filter(positions=pos, user__isnull=True))
    targets = Position.objects.filter(is_active=True).exclude(pk=pos.pk).exclude(is_system=True)
    error = ""
    if request.method == "POST":
        target = targets.filter(pk=request.POST.get("move_to") or 0).first()
        if (holders or staff) and not target:
            error = "Choose the position to move these people to."
        else:
            with transaction.atomic():
                for u in holders:
                    set_positions(u, [p for p in u.positions if p.pk != pos.pk] + [target], request.user)
                for e in staff:
                    e.positions.remove(pos)
                    e.positions.add(target)
                pos.is_active = False
                pos.save(update_fields=["is_active"])
                log(request.user, "deactivated position" + (f", moved {len(holders) + len(staff)} people to {target}"
                                                            if target else ""), pos, category=ACCESS)
            messages.success(request, f"{pos} deactivated.")
            return redirect("position_list")
    return render(request, "core/position_deactivate.html", {
        "pos": pos, "holders": holders, "staff": staff, "n": len(holders) + len(staff), "targets": targets, "error": error})


@admin_required
@require_POST
def position_activate(request, pk):
    pos = get_object_or_404(Position, pk=pk, is_system=False)
    pos.is_active = True
    pos.save(update_fields=["is_active"])
    log(request.user, "reactivated position", pos, category=ACCESS)
    return redirect("position_list")


@admin_required
def access_log(request):
    rows = ActivityLog.objects.filter(category=ACCESS).select_related("actor")[:300]
    return render(request, "core/access_log.html", {"rows": rows})

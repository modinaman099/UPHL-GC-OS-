from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import form_changes, log, notify
from core.constants import Role
from core.perms import visible_projects
from core.views import form_page
from core.workflow import acts_as, get_project, members, set_phases

from . import forms as f
from . import importer, rules
from .models import Drawing, MaterialItem, MaterialList


@login_required
def design(request, pk):
    u = request.user
    p = get_project(u, pk)
    drawings = p.drawings.select_related("created_by")
    return render(request, "planning/design.html", {
        "p": p, "nav": "design",
        "arch": [d for d in drawings if d.kind == "architectural"],
        "interior": [d for d in drawings if d.kind == "interior"],
        "can_arch": rules.can_draw(u, p, "architectural"), "can_int": rules.can_draw(u, p, "interior"),
    })


@login_required
@require_POST
def drawings_from_tender(request, pk):
    p = get_project(request.user, pk)
    if not rules.can_draw(request.user, p, "architectural"):
        raise PermissionDenied
    p.drawings_from_tender = request.POST.get("value") == "1"
    p.save(update_fields=["drawings_from_tender"])
    log(request.user, "marked drawings as included in the tender" if p.drawings_from_tender
        else "marked drawings as not included in the tender", p)
    return redirect("design", pk=p.pk)


@login_required
def drawing_form(request, pk=None, project_pk=None, kind=None):
    u = request.user
    d = get_object_or_404(Drawing, pk=pk, project__in=visible_projects(u)) if pk else None
    p = d.project if d else get_project(u, project_pk)
    kind = d.kind if d else kind
    if kind not in rules.DRAWING_ROLE or not rules.can_draw(u, p, kind):
        raise PermissionDenied
    form = f.DrawingForm(request.POST or None, instance=d)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not d:
            obj.project, obj.kind, obj.created_by = p, kind, u
        obj.save()
        log(u, "edited drawing" if d else "added drawing", obj, changes=form_changes(form) if d else None)
        return redirect(obj)
    return form_page(request, form, f"Edit drawing" if d else f"New {Drawing.Kind(kind).label.lower()} drawing",
                     d.get_absolute_url() if d else reverse("design", args=[p.pk]),
                     intro="After saving, upload the drawing files (PDF, DWG, DXF, images). New revisions go in as new versions.")


@login_required
def drawing_detail(request, pk):
    d = get_object_or_404(Drawing.objects.select_related("project"), pk=pk, project__in=visible_projects(request.user))
    return render(request, "planning/drawing_detail.html", {
        "d": d, "p": d.project, "nav": "design", "can_edit": rules.can_draw(request.user, d.project, d.kind)})


@login_required
@require_POST
def drawing_issue(request, pk):
    d = get_object_or_404(Drawing, pk=pk, project__in=visible_projects(request.user))
    if not rules.can_draw(request.user, d.project, d.kind):
        raise PermissionDenied
    d.status, d.issued_at = Drawing.Status.ISSUED, timezone.now()
    d.save()
    log(request.user, "issued drawing", d)
    notify(members(d.project, Role.MATERIAL_ESTIMATION, Role.PROJECT_MANAGER, Role.ARCHITECT, Role.INTERIOR_DESIGNER),
           f"{d.project.code}: drawing issued: {d}", d.get_absolute_url(), d.project, request.user)
    return redirect(d)


# ---------- list of quantity ----------

@login_required
def materials(request, pk):
    u = request.user
    p = get_project(u, pk)
    ml, _ = MaterialList.objects.get_or_create(project=p)
    items = p.material_items.prefetch_related("quotes__vendor")
    return render(request, "planning/materials.html", {
        "p": p, "nav": "materials", "ml": ml, "items": items,
        "can_edit": rules.can_edit_list(u, p), "can_kind": rules.can_mark_kind(u, p),
        "can_reopen": rules.can_reopen(u, p) and ml.status == "submitted",
        "is_procurement": acts_as(u, p, Role.PROCUREMENT),
        "import_form": f.ImportForm(),
    })


@login_required
def item_form(request, pk=None, project_pk=None):
    u = request.user
    item = get_object_or_404(MaterialItem, pk=pk, project__in=visible_projects(u)) if pk else None
    p = item.project if item else get_project(u, project_pk)
    if not rules.can_edit_list(u, p):
        raise PermissionDenied
    form = f.ItemForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.project = p
        obj.save()
        log(u, "edited material item" if item else "added material item", obj, project=p,
            changes=form_changes(form) if item else None)
        if "add_another" in request.POST:
            return redirect("item_create", project_pk=p.pk)
        return redirect("materials", pk=p.pk)
    return render(request, "planning/item_form.html", {"form": form, "p": p, "item": item, "nav": "materials"})


@login_required
@require_POST
def item_delete(request, pk):
    item = get_object_or_404(MaterialItem, pk=pk, project__in=visible_projects(request.user))
    if not rules.can_edit_list(request.user, item.project):
        raise PermissionDenied
    log(request.user, "deleted material item", item, project=item.project)
    item.delete()
    return redirect("materials", pk=item.project_id)


@login_required
@require_POST
def item_kind(request, pk):
    item = get_object_or_404(MaterialItem, pk=pk, project__in=visible_projects(request.user))
    if not rules.can_mark_kind(request.user, item.project) or request.POST.get("kind") not in MaterialItem.Kind.values:
        raise PermissionDenied
    item.kind = request.POST["kind"]
    item.save(update_fields=["kind"])
    log(request.user, f"marked item as {item.get_kind_display().lower()}", item, project=item.project)
    return redirect(request.POST.get("next") or reverse("materials", args=[item.project_id]))


@login_required
def import_template(request, pk):
    get_project(request.user, pk)
    resp = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = 'attachment; filename="list-of-quantity-template.xlsx"'
    importer.template_workbook().save(resp)
    return resp


@login_required
@require_POST
def import_items(request, pk):
    u = request.user
    p = get_project(u, pk)
    if not rules.can_edit_list(u, p):
        raise PermissionDenied
    form = f.ImportForm(request.POST, request.FILES)
    if not form.is_valid():
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
        return redirect("materials", pk=p.pk)
    rows, errors = importer.parse(form.cleaned_data["file"])
    if errors:
        messages.error(request, "Nothing imported. " + " ".join(errors[:15]) + (" …" if len(errors) > 15 else ""))
    elif not rows:
        messages.error(request, "The file has no rows.")
    else:
        with transaction.atomic():
            MaterialItem.objects.bulk_create(MaterialItem(project=p, **row) for row in rows)
            log(u, f"imported {len(rows)} material items from Excel", p)
        messages.success(request, f"Imported {len(rows)} items.")
    return redirect("materials", pk=p.pk)


@login_required
@require_POST
def list_submit(request, pk):
    u = request.user
    p = get_project(u, pk)
    if not rules.can_edit_list(u, p):
        raise PermissionDenied
    if not p.material_items.exists():
        messages.error(request, "Add items before submitting.")
        return redirect("materials", pk=p.pk)
    ml, _ = MaterialList.objects.get_or_create(project=p)
    ml.status, ml.submitted_by, ml.submitted_at = MaterialList.Status.SUBMITTED, u, timezone.now()
    ml.save()
    if p.phases.filter(number=3, status="active").exists():
        set_phases(p, done=(3,), active=(4,))
    log(u, "submitted the list of quantity to procurement", p)
    notify(members(p, Role.PROCUREMENT, Role.PROJECT_MANAGER),
           f"{p.code}: list of quantity is ready for pricing ({p.material_items.count()} items).",
           reverse("materials", args=[p.pk]), p, u)
    messages.success(request, "Sent to procurement.")
    return redirect("materials", pk=p.pk)


@login_required
@require_POST
def list_reopen(request, pk):
    p = get_project(request.user, pk)
    if not rules.can_reopen(request.user, p):
        raise PermissionDenied
    MaterialList.objects.filter(project=p).update(status=MaterialList.Status.DRAFT)
    log(request.user, "reopened the list of quantity for changes", p)
    notify(members(p, Role.MATERIAL_ESTIMATION), f"{p.code}: the list of quantity was reopened for changes.",
           reverse("materials", args=[p.pk]), p, request.user)
    return redirect("materials", pk=p.pk)

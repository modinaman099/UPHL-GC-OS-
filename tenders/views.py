from core.perms import holders
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import form_changes, log, notify
from core.constants import Role
from core.forms import extra_values
from core.models import Approval, Project, User
from core.perms import firm_admins, visible_projects
from core.views import form_page
from core.workflow import members, record_approval, set_phases
from files.models import StoredFile

from . import forms as f
from . import rules
from .models import ChecklistTemplate, Tender, TenderChecklistItem, TenderSearchProfile, VaultDocument

S = Tender.Status


def _officers():
    return holders(Role.BID_OFFICER)


def _tender(request, pk):
    t = get_object_or_404(Tender.objects.select_related("project", "created_by"), pk=pk)
    if not rules.can_view(request.user, t):
        raise Http404
    return t


@login_required
def tender_list(request):
    qs = rules.visible_tenders(request.user)
    counts = dict(qs.values_list("status").annotate(n=Count("id")))
    status, state, q = (request.GET.get(k, "").strip() for k in ("status", "state", "q"))
    if status:
        qs = qs.filter(status=status)
    if state:
        qs = qs.filter(state=state)
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(organisation__icontains=q) | Q(reference_no__icontains=q))
    return render(request, "tenders/list.html", {
        "tenders": qs.select_related("project"), "counts": counts, "total": sum(counts.values()),
        "statuses": S.choices, "f": {"status": status, "state": state, "q": q},
        "states": Tender._meta.get_field("state").choices,
        "can_add": request.user.has_role(Role.BID_SCOUT) or rules.is_officer(request.user),
        "profiles": TenderSearchProfile.objects.filter(active=True),
    })


@login_required
def tender_form(request, pk=None):
    u = request.user
    t = _tender(request, pk) if pk else None
    if t and not rules.can_edit(u, t):
        raise PermissionDenied
    if not t and not (u.has_role(Role.BID_SCOUT) or rules.is_officer(u)):
        raise PermissionDenied
    form = f.TenderForm(request.POST or None, instance=t)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not t:
            obj.created_by = u
        obj.save()
        log(u, "edited tender" if t else "added tender", obj, changes=form_changes(form) if t else None)
        messages.success(request, "Tender saved. Attach the tender documents below.")
        return redirect(obj)
    return form_page(request, form, f"Edit tender" if t else "Add tender",
                     t.get_absolute_url() if t else reverse("tender_list"))


@login_required
def tender_detail(request, pk):
    u = request.user
    t = _tender(request, pk)
    officer = rules.is_officer(u)
    checklist = list(t.checklist.select_related("vault_document", "ticked_by"))
    files_on = {i.pk: StoredFile.on(i).count() for i in checklist}
    for i in checklist:
        i.file_count = files_on[i.pk]
    filing_open = t.status in (S.APPROVED, S.FILING)
    missing = [i for i in checklist if i.required and not i.ticked_at]
    return render(request, "tenders/detail.html", {
        "t": t, "extra": extra_values(t, "tender"), "S": S,
        "project_visible": bool(t.project_id) and visible_projects(u).filter(pk=t.project_id).exists(),
        "can_edit": rules.can_edit(u, t), "officer": officer,
        "can_send": t.status == S.FOUND and (u.has_role(Role.BID_SCOUT) or officer),
        "can_review": officer and t.status == S.IN_REVIEW,
        "can_file": officer and filing_open,
        "can_outcome": (officer or u.is_firm_admin) and t.status == S.SUBMITTED,
        "analysis_form": f.AnalysisForm(instance=t), "decision_form": f.DecisionForm(),
        "checklist": checklist, "missing": missing, "templates": ChecklistTemplate.objects.filter(active=True),
        "vault_docs": VaultDocument.objects.all() if officer else [],
        "submit_form": f.SubmitForm(instance=t, initial={"submitted_at": timezone.localtime().strftime("%Y-%m-%dT%H:%M")}),
        "won_form": f.WonForm(instance=t), "lost_form": f.LostForm(instance=t),
        "has_loa": StoredFile.on(t, tag="loa").exists(),
        "approvals": Approval.for_object(t).select_related("by"),
        "activity": t.project.activity.select_related("actor")[:30] if t.project else [],
    })


@login_required
@require_POST
def tender_send(request, pk):
    t = _tender(request, pk)
    if not (t.status == S.FOUND and (request.user.has_role(Role.BID_SCOUT) or rules.is_officer(request.user))):
        raise PermissionDenied
    t.status, t.sent_for_review_at = S.IN_REVIEW, timezone.now()
    t.save()
    log(request.user, "sent tender for review", t)
    notify(_officers(), f"New tender to review: {t}", t.get_absolute_url(), actor=request.user)
    messages.success(request, "Sent to the bid officer for review.")
    return redirect(t)


@login_required
@require_POST
def tender_analysis(request, pk):
    t = _tender(request, pk)
    if not rules.can_edit(request.user, t) or not rules.is_officer(request.user):
        raise PermissionDenied
    form = f.AnalysisForm(request.POST, instance=t)
    if form.is_valid():
        form.save()
        log(request.user, "updated tender analysis", t)
        messages.success(request, "Analysis saved.")
    return redirect(t)


@login_required
@require_POST
def tender_decide(request, pk):
    u = request.user
    t = _tender(request, pk)
    if not (rules.is_officer(u) and t.status == S.IN_REVIEW):
        raise PermissionDenied
    form = f.DecisionForm(request.POST)
    form.is_valid()
    comment = form.cleaned_data.get("comment", "")
    approve = request.POST.get("action") == "approve"
    if not approve and not comment:
        messages.error(request, "Please give a reason for rejecting.")
        return redirect(t)
    with transaction.atomic():
        record_approval(t, u, approve, comment)
        if approve:
            p = Project.objects.create(
                name=t.title[:200], client_name=t.organisation, state=t.state, site_address=t.location,
                description=t.scope, created_by=u,
            )
            p.init_phases(3)
            set_phases(p, done=(1, 2))
            t.project, t.status = p, S.APPROVED
            t.save()
            log(u, "approved tender; project created", t, project=p)
            notify(firm_admins(), f"Tender approved: {t}. Assign a project manager to {p.code}.", p.get_absolute_url(), p, u)
        else:
            t.status = S.REJECTED
            t.save()
            log(u, "rejected tender", t)
        notify([t.created_by], f"Tender {'approved' if approve else 'rejected'}: {t}", t.get_absolute_url(), t.project, u)
    messages.success(request, "Tender approved and a project was created." if approve else "Tender rejected.")
    return redirect(t)


# ---------- filing (Phase 5) ----------

def _filing_tender(request, pk):
    t = _tender(request, pk)
    if not (rules.is_officer(request.user) and t.status in (S.APPROVED, S.FILING)):
        raise PermissionDenied
    return t


@login_required
@require_POST
def checklist_add(request, pk):
    t = _filing_tender(request, pk)
    start = t.checklist.count()
    if tpl_id := request.POST.get("template"):
        tpl = get_object_or_404(ChecklistTemplate, pk=tpl_id)
        have = {i.name.lower() for i in t.checklist.all()}
        new = [TenderChecklistItem(tender=t, name=n, required=r, order=start + k)
               for k, (n, r) in enumerate(tpl.lines()) if n.lower() not in have]
        TenderChecklistItem.objects.bulk_create(new)
        log(request.user, f"loaded checklist '{tpl}' ({len(new)} documents)", t)
    elif name := request.POST.get("name", "").strip():
        TenderChecklistItem.objects.create(tender=t, name=name[:200], required=bool(request.POST.get("required")), order=start)
        log(request.user, f"added '{name}' to the checklist", t)
    if t.status == S.APPROVED:
        t.status = S.FILING
        t.save(update_fields=["status"])
    return redirect(reverse("tender_detail", args=[t.pk]) + "#filing")


@login_required
@require_POST
def checklist_update(request, pk, item_id):
    t = _filing_tender(request, pk)
    item = get_object_or_404(t.checklist, pk=item_id)
    action = request.POST.get("action")
    if action == "link":
        item.vault_document = VaultDocument.objects.filter(pk=request.POST.get("vault_document") or 0).first()
        item.save()
    elif action == "tick":
        if not (item.vault_document_id or StoredFile.on(item).exists()):
            messages.error(request, f"Link a vault document or upload a file for '{item}' before ticking it.")
        else:
            item.ticked_by, item.ticked_at = request.user, timezone.now()
            item.save()
            log(request.user, f"ticked '{item}'", t)
    elif action == "untick":
        item.ticked_by = item.ticked_at = None
        item.save()
    elif action == "delete":
        item.delete()
    return redirect(reverse("tender_detail", args=[t.pk]) + "#filing")


@login_required
@require_POST
def tender_submit(request, pk):
    t = _filing_tender(request, pk)
    if not t.checklist.exists() or t.checklist.filter(required=True, ticked_at__isnull=True).exists():
        messages.error(request, "Every required document must be ticked before submitting.")
        return redirect(reverse("tender_detail", args=[t.pk]) + "#filing")
    form = f.SubmitForm(request.POST, instance=t)
    if form.is_valid():
        t = form.save(commit=False)
        t.status = S.SUBMITTED
        t.save()
        if t.project:
            set_phases(t.project, done=(5,))
        log(request.user, "submitted tender", t)
        notify(list(members(t.project, Role.PROJECT_MANAGER)) + list(firm_admins()) if t.project else firm_admins(),
               f"Tender submitted: {t}", t.get_absolute_url(), t.project, request.user)
        messages.success(request, "Tender marked as submitted.")
    else:
        messages.error(request, "Enter the submission date and time.")
    return redirect(t)


@login_required
@require_POST
def tender_outcome(request, pk):
    u = request.user
    t = _tender(request, pk)
    if not ((rules.is_officer(u) or u.is_firm_admin) and t.status == S.SUBMITTED):
        raise PermissionDenied
    won = request.POST.get("action") == "won"
    form = (f.WonForm if won else f.LostForm)(request.POST, instance=t)
    if won and not StoredFile.on(t, tag="loa").exists():
        messages.error(request, "Upload the letter of appointment (LOA) first.")
        return redirect(t)
    if not form.is_valid():
        messages.error(request, "Enter the LOA date." if won else "Enter the reason the tender was lost.")
        return redirect(t)
    with transaction.atomic():
        t = form.save(commit=False)
        t.status = S.WON if won else S.LOST
        t.save()
        p = t.project
        if p and won:
            set_phases(p, done=(3, 4, 5), active=(6, 7))
            notify(members(p, Role.PROJECT_MANAGER, Role.PROCUREMENT, Role.FINANCE, Role.EXECUTION),
                   f"LOA received for {p}. Procurement and execution can start.", p.get_absolute_url(), p, u)
        elif p:
            p.status = Project.Status.LOST
            p.save(update_fields=["status"])
            notify(members(p, Role.PROJECT_MANAGER), f"Tender lost: {t}", t.get_absolute_url(), p, u)
        log(u, "marked tender won (LOA received)" if won else "marked tender lost", t, project=p)
        notify(firm_admins(), f"Tender {'won' if won else 'lost'}: {t}", t.get_absolute_url(), p, u)
    return redirect(t)


# ---------- document vault (admin and bid officer only) ----------

def _vault_guard(request):
    if not rules.can_use_vault(request.user):
        raise PermissionDenied


@login_required
def vault_list(request):
    _vault_guard(request)
    qs = VaultDocument.objects.all()
    q, cat, exp = (request.GET.get(k, "").strip() for k in ("q", "category", "expiring"))
    if q:
        for word in q.split():
            qs = qs.filter(Q(title__icontains=word) | Q(category__icontains=word) | Q(tags__icontains=word)
                           | Q(year__icontains=word) | Q(notes__icontains=word))
    if cat:
        qs = qs.filter(category=cat)
    if exp:
        qs = qs.filter(expiry_date__lte=timezone.localdate() + timezone.timedelta(days=30))
    return render(request, "tenders/vault_list.html", {
        "docs": qs, "f": {"q": q, "category": cat, "expiring": exp},
        "categories": VaultDocument.objects.order_by("category").values_list("category", flat=True).distinct(),
    })


@login_required
def vault_form(request, pk=None):
    _vault_guard(request)
    d = get_object_or_404(VaultDocument, pk=pk) if pk else None
    form = f.VaultForm(request.POST or None, instance=d)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not d:
            obj.created_by = request.user
        obj.expiry_notified = None if "expiry_date" in form.changed_data else obj.expiry_notified
        obj.save()
        log(request.user, "edited vault document" if d else "added vault document", obj)
        return redirect(obj)
    return form_page(request, form, "Edit vault document" if d else "Add to vault",
                     d.get_absolute_url() if d else reverse("vault_list"))


@login_required
def vault_detail(request, pk):
    _vault_guard(request)
    d = get_object_or_404(VaultDocument, pk=pk)
    return render(request, "tenders/vault_detail.html", {"d": d, "used_in": d.tenderchecklistitem_set.select_related("tender")})

from core.perms import holders
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Max, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import form_changes, log, notify
from core.constants import Role
from core.forms import extra_values
from core.models import Approval, User
from core.perms import visible_projects
from core.views import form_page
from core.workflow import approvers, can_approve, get_project, members, money, record_approval, set_phases
from planning.models import MaterialItem

from . import forms as f
from . import rules
from .models import BOQ, BOQLine, Quote, Vendor
from .pricing import past_prices

# ---------- vendor database (firm-wide) ----------


@login_required
def vendor_list(request):
    if not rules.can_view_vendors(request.user):
        raise PermissionDenied
    qs = Vendor.objects.annotate(orders=Count("purchase_orders"))
    q, status, vtype = (request.GET.get(k, "").strip() for k in ("q", "status", "type"))
    if q:
        qs = qs.filter(Q(name__icontains=q) | Q(supplies__icontains=q) | Q(city__icontains=q) | Q(gstin__icontains=q))
    if status:
        qs = qs.filter(status=status)
    if vtype:
        qs = qs.filter(vendor_type=vtype)
    return render(request, "procurement/vendor_list.html", {
        "vendors": qs, "f": {"q": q, "status": status, "type": vtype},
        "statuses": Vendor.Status.choices, "types": Vendor.Type.choices,
        "can_edit": rules.can_edit_vendors(request.user),
    })


@login_required
def vendor_form(request, pk=None):
    u = request.user
    if not rules.can_edit_vendors(u):
        raise PermissionDenied
    v = get_object_or_404(Vendor, pk=pk) if pk else None
    item = None
    if not v and request.GET.get("for_item"):
        item = get_object_or_404(MaterialItem, pk=request.GET["for_item"], project__in=visible_projects(u))
    form = f.VendorForm(request.POST or None, instance=v,
                        initial={"supplies": item.description} if item else None)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        if not v:
            obj.found_by, obj.found_for = u, item
        obj.save()
        log(u, "edited vendor" if v else "added vendor", obj, project=item.project if item else None,
            changes=form_changes(form) if v else None)
        if item:
            return redirect(reverse("item_detail", args=[item.pk]) + f"?vendor={obj.pk}#add-quote")
        return redirect(obj)
    return form_page(request, form, f"Edit {v}" if v else ("New vendor for: " + item.description if item else "New vendor"),
                     v.get_absolute_url() if v else reverse("vendor_list"),
                     intro="" if v else "Record a vendor you found. Price and delivery time come from talking to them; add those as a quote.")


@login_required
def vendor_detail(request, pk):
    if not rules.can_view_vendors(request.user):
        raise PermissionDenied
    v = get_object_or_404(Vendor, pk=pk)
    return render(request, "procurement/vendor_detail.html", {
        "v": v, "extra": extra_values(v, "vendor"), "can_edit": rules.can_edit_vendors(request.user),
        "quotes": v.quotes.select_related("item__project").order_by("-quoted_on")[:30],
        "orders": v.purchase_orders.select_related("project")[:30],
    })


# ---------- pricing (Phase 4) ----------


@login_required
def pricing(request, pk):
    u = request.user
    p = get_project(u, pk)
    items = list(p.material_items.prefetch_related("quotes__vendor"))
    for i in items:
        qs = list(i.quotes.all())
        i.quote_count = len(qs)
        i.best = min(qs, key=lambda q: q.landed_total) if qs else None
        i.chosen = next((q for q in qs if q.selected), None)
    boqs = p.boqs.select_related("created_by")
    return render(request, "procurement/pricing.html", {
        "p": p, "nav": "pricing", "items": items, "boqs": boqs,
        "can_price": rules.can_price(u, p), "priced": sum(1 for i in items if i.chosen),
        "has_draft": boqs.filter(status__in=[BOQ.Status.DRAFT, BOQ.Status.REJECTED]).exists(),
        "list_status": getattr(getattr(p, "material_list", None), "status", "draft"),
    })


@login_required
def item_detail(request, pk):
    u = request.user
    item = get_object_or_404(MaterialItem.objects.select_related("project"), pk=pk, project__in=visible_projects(u))
    p = item.project
    can = rules.can_price(u, p)
    quotes = sorted(item.quotes.select_related("vendor", "created_by"), key=lambda q: q.landed_total)
    form = None
    if can:
        form = f.QuoteForm(request.POST or None, initial={"vendor": request.GET.get("vendor"),
                                                         "source": "online" if item.kind == "standard" else "vendor"})
        if request.method == "POST" and form.is_valid():
            q = form.save(commit=False)
            q.item, q.created_by = item, u
            q.save()
            log(u, f"added a price from {q.seller}", item, project=p)
            return redirect(item.get_absolute_url())
    return render(request, "procurement/item_detail.html", {
        "item": item, "p": p, "nav": "pricing", "quotes": quotes, "form": form, "can_price": can,
        "best": quotes[0] if quotes else None, "past": past_prices(item), "extra": extra_values(item, "material_item"),
    })


@login_required
@require_POST
def quote_select(request, pk):
    q = get_object_or_404(Quote.objects.select_related("item__project"), pk=pk)
    p = q.item.project
    if not rules.can_price(request.user, p):
        raise PermissionDenied
    with transaction.atomic():
        q.item.quotes.update(selected=False)
        q.selected = True
        q.save(update_fields=["selected"])
    log(request.user, f"chose {q.seller} at {money(q.unit_price_ex_gst)} per {q.item.unit}", q.item, project=p)
    return redirect(request.POST.get("next") or q.item.get_absolute_url())


@login_required
@require_POST
def quote_delete(request, pk):
    q = get_object_or_404(Quote.objects.select_related("item__project"), pk=pk)
    if not rules.can_price(request.user, q.item.project):
        raise PermissionDenied
    log(request.user, f"deleted price from {q.seller}", q.item, project=q.item.project)
    q.delete()
    return redirect(q.item.get_absolute_url())


# ---------- BOQ ----------


def _boq(request, pk):
    b = get_object_or_404(BOQ.objects.select_related("project"), pk=pk)
    if not rules.can_view_boq(request.user, b):
        raise Http404
    return b


def _editable(user, b):
    return b.status in (BOQ.Status.DRAFT, BOQ.Status.REJECTED) and rules.can_price(user, b.project)


@login_required
@require_POST
def boq_build(request, pk):
    u = request.user
    p = get_project(u, pk)
    if not rules.can_price(u, p):
        raise PermissionDenied
    if p.boqs.filter(status__in=[BOQ.Status.DRAFT, BOQ.Status.REJECTED, BOQ.Status.PENDING]).exists():
        messages.error(request, "There is already a BOQ being worked on. Open it instead.")
        return redirect("pricing", pk=p.pk)
    try:
        markup = Decimal(request.POST.get("markup") or 0)
    except Exception:
        markup = Decimal(0)
    with transaction.atomic():
        rev = (p.boqs.aggregate(m=Max("revision"))["m"] or 0) + 1
        b = BOQ.objects.create(project=p, revision=rev, markup_percent=markup, created_by=u)
        lines = []
        for n, item in enumerate(p.material_items.prefetch_related("quotes__vendor")):
            q = item.selected_quote
            rate = Decimal(0)
            if q:
                rate = q.unit_price_ex_gst + (q.delivery_charge / item.quantity if item.quantity else 0)
                rate = money(rate * (1 + markup / 100))
            lines.append(BOQLine(boq=b, item=item, vendor=q.vendor if q else None, description=item.description,
                                 unit=item.unit, quantity=item.quantity, rate=rate,
                                 gst_rate=q.gst_rate if q else Decimal(18), hsn=item.hsn, order=n))
        BOQLine.objects.bulk_create(lines)
        log(u, f"built BOQ revision {rev} from chosen prices", b)
    return redirect(b)


@login_required
def boq_detail(request, pk):
    u = request.user
    b = _boq(request, pk)
    editable = _editable(u, b)
    formset = f.LineFormSet(request.POST or None, queryset=b.lines.all()) if editable else None
    if request.method == "POST" and editable and formset.is_valid():
        formset.save()
        log(u, "edited BOQ lines", b)
        messages.success(request, "BOQ saved.")
        return redirect(b)
    return render(request, "procurement/boq_detail.html", {
        "b": b, "p": b.project, "nav": "pricing", "lines": b.lines.select_related("vendor"), "formset": formset,
        "totals": b.totals(), "editable": editable,
        "can_decide": b.status == BOQ.Status.PENDING and can_approve(u, b.project, b.submitted_by),
        "approvals": Approval.for_object(b).select_related("by"),
    })


@login_required
@require_POST
def boq_submit(request, pk):
    u = request.user
    b = _boq(request, pk)
    if not _editable(u, b):
        raise PermissionDenied
    t = b.totals()
    if not t["count"] or t["unpriced"]:
        messages.error(request, f"{t['unpriced']} line(s) have no rate. Price every line before submitting.")
        return redirect(b)
    b.status, b.submitted_by, b.submitted_at = BOQ.Status.PENDING, u, timezone.now()
    b.save()
    log(u, "submitted BOQ for approval", b)
    notify(approvers(b.project), f"{b.project.code}: BOQ revision {b.revision} needs your approval ({t['total']}).",
           b.get_absolute_url(), b.project, u)
    return redirect(b)


@login_required
@require_POST
def boq_decide(request, pk):
    u = request.user
    b = _boq(request, pk)
    if not (b.status == BOQ.Status.PENDING and can_approve(u, b.project, b.submitted_by)):
        raise PermissionDenied
    approve = request.POST.get("action") == "approve"
    comment = request.POST.get("comment", "").strip()
    if not approve and not comment:
        messages.error(request, "Please say what needs changing.")
        return redirect(b)
    p = b.project
    with transaction.atomic():
        record_approval(b, u, approve, comment)
        b.status = BOQ.Status.APPROVED if approve else BOQ.Status.REJECTED
        b.save(update_fields=["status"])
        if approve:
            p.boqs.filter(status=BOQ.Status.APPROVED).exclude(pk=b.pk).update(status=BOQ.Status.SUPERSEDED)
            if not p.phases.filter(number=4, status="done").exists():  # first approval, not a later revision
                tender = getattr(p, "tender", None)
                if tender is not None:
                    set_phases(p, done=(3, 4), active=(5,))
                    if tender.status == tender.Status.APPROVED:
                        tender.status = tender.Status.FILING
                        tender.save(update_fields=["status"])
                    notify(holders(Role.BID_OFFICER),
                           f"BOQ approved for {tender}. The tender can be filed.", tender.get_absolute_url(), p, u)
                else:
                    set_phases(p, done=(3, 4), skipped=(5,), active=(6, 7))
        log(u, "approved BOQ" if approve else "sent BOQ back for changes", b)
        notify(members(p, Role.PROCUREMENT, Role.PROJECT_MANAGER),
               f"{p.code}: BOQ revision {b.revision} {'approved' if approve else 'needs changes: ' + comment}",
               b.get_absolute_url(), p, u)
    return redirect(b)


@login_required
def boq_export(request, pk):
    import openpyxl
    from openpyxl.styles import Font

    b = _boq(request, pk)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = f"BOQ rev {b.revision}"
    ws.append([f"Bill of quantities: {b.project}", "", "", "", "", "", "", f"Revision {b.revision}, {b.get_status_display()}"])
    ws.append([])
    ws.append(["#", "Description", "HSN/SAC", "Unit", "Qty", "Rate (₹, excl. GST)", "Amount (₹)", "GST %", "GST (₹)"])
    for c in ws[3]:
        c.font = Font(bold=True)
    for n, ln in enumerate(b.lines.all(), start=1):
        ws.append([n, ln.description, ln.hsn, ln.unit, float(ln.quantity), float(ln.rate), float(ln.amount),
                   float(ln.gst_rate), float(ln.gst_amount)])
    t = b.totals()
    ws.append([])
    for label, key in (("Subtotal", "subtotal"), ("GST", "gst"), ("Total", "total")):
        ws.append(["", label, "", "", "", "", float(t[key])])
    for col, width in zip("ABCDEFGHI", [5, 50, 10, 8, 10, 16, 16, 8, 14]):
        ws.column_dimensions[col].width = width
    for row in ws.iter_rows(min_row=4):
        for c in row[4:9]:
            c.number_format = "#,##,##0.00"
    resp = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="BOQ-{b.project.code}-rev{b.revision}.xlsx"'
    wb.save(resp)
    log(request.user, "exported BOQ to Excel", b)
    return resp


# ---------- purchase orders and material requests (Phase 6) ----------

from django import forms as djforms  # noqa: E402

from core.forms import BootstrapMixin, DateInput  # noqa: E402

from finance.rules import can_see_money  # noqa: E402

from .models import MaterialRequest, POLine, PurchaseOrder  # noqa: E402

PO = PurchaseOrder.Status


class POForm(BootstrapMixin, djforms.ModelForm):
    class Meta:
        model = PurchaseOrder
        fields = ["vendor", "order_date", "expected_date", "notes"]
        widgets = {"order_date": DateInput(), "expected_date": DateInput(), "notes": djforms.Textarea(attrs={"rows": 2})}


_n = {"class": "form-control form-control-sm text-end", "step": "any"}
POLineFormSet = djforms.modelformset_factory(
    POLine, fields=["description", "unit", "quantity", "rate", "gst_rate", "hsn"], extra=0, can_delete=True,
    widgets={"description": djforms.TextInput(attrs={"class": "form-control form-control-sm"}),
             "unit": djforms.TextInput(attrs={"class": "form-control form-control-sm"}),
             "hsn": djforms.TextInput(attrs={"class": "form-control form-control-sm"}),
             "quantity": djforms.NumberInput(attrs=_n), "rate": djforms.NumberInput(attrs=_n),
             "gst_rate": djforms.NumberInput(attrs=_n)},
)


class MaterialRequestForm(BootstrapMixin, djforms.ModelForm):
    class Meta:
        model = MaterialRequest
        fields = ["item", "description", "quantity", "unit", "reason", "needed_by", "notes"]
        widgets = {"needed_by": DateInput(), "notes": djforms.Textarea(attrs={"rows": 2})}

    def __init__(self, *a, project, **kw):
        super().__init__(*a, **kw)
        self.fields["item"].queryset = project.material_items.all()
        self.fields["item"].required = False
        self.fields["item"].help_text = "Pick the item from the list of quantity, if it is one."


def _can_raise_request(user, project):
    from core.workflow import acts_as

    return acts_as(user, project, Role.EXECUTION, Role.CLOSEOUT)


@login_required
def orders(request, pk):
    u = request.user
    p = get_project(u, pk)
    from core.registries import ORDERS_EXTRAS

    return render(request, "procurement/orders.html", {
        "p": p, "nav": "orders", "pos": [(po, po.totals()) for po in p.purchase_orders.select_related("vendor")],
        "requests": p.material_requests.select_related("raised_by"),
        "can_order": rules.can_price(u, p), "can_request": _can_raise_request(u, p),
        "vendors": Vendor.objects.exclude(status=Vendor.Status.BLOCKED),
        "extras": [x for fn in ORDERS_EXTRAS if (x := fn(request, p))],
    })


def _po_initial_lines(project, vendor):
    """Approved-BOQ lines for this vendor that are not fully ordered yet."""
    boq = project.boqs.filter(status=BOQ.Status.APPROVED).first()
    if not boq:
        return []
    out = []
    for ln in boq.lines.filter(vendor=vendor):
        ordered = sum((x.quantity for x in POLine.objects.filter(item=ln.item, po__project=project)
                       .exclude(po__status=PO.CANCELLED)), Decimal(0)) if ln.item_id else Decimal(0)
        left = ln.quantity - ordered
        if left > 0:
            out.append({"item": ln.item, "description": ln.description, "unit": ln.unit, "quantity": left,
                        "rate": ln.rate, "gst_rate": ln.gst_rate, "hsn": ln.hsn})
    return out


@login_required
def po_create(request, project_pk):
    u = request.user
    p = get_project(u, project_pk)
    if not rules.can_price(u, p):
        raise PermissionDenied
    vendor = Vendor.objects.filter(pk=request.GET.get("vendor") or request.POST.get("vendor") or 0).first()
    initial = _po_initial_lines(p, vendor) if vendor else []
    blanks = 3
    FS = djforms.modelformset_factory(POLine, form=POLineFormSet.form, extra=len(initial) + blanks, can_delete=True)
    form = POForm(request.POST or None, initial={"vendor": vendor})
    formset = FS(request.POST or None, queryset=POLine.objects.none(), initial=initial)
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        rows = [fm for fm in formset if fm.has_changed() and not fm.cleaned_data.get("DELETE")
                and fm.cleaned_data.get("description")]
        if not rows:
            messages.error(request, "Add at least one line.")
        else:
            with transaction.atomic():
                po = form.save(commit=False)
                po.project, po.created_by = p, u
                po.save()
                items = {i["description"]: i["item"] for i in initial}
                for fm in rows:
                    line = fm.save(commit=False)
                    line.po, line.item = po, items.get(line.description)
                    line.save()
                if po.vendor.status == Vendor.Status.NEW:
                    po.vendor.status = Vendor.Status.ACTIVE
                    po.vendor.save(update_fields=["status"])
                log(u, f"created purchase order {po.number}", po)
            return redirect(po)
    return render(request, "procurement/po_form.html", {"p": p, "nav": "orders", "form": form, "formset": formset,
                                                        "vendor": vendor, "prefilled": len(initial),
                                                        "vendors": Vendor.objects.exclude(status=Vendor.Status.BLOCKED)})


def _po(request, pk):
    po = get_object_or_404(PurchaseOrder.objects.select_related("project", "vendor"), pk=pk)
    if not visible_projects(request.user).filter(pk=po.project_id).exists():
        raise Http404
    return po


@login_required
def po_detail(request, pk):
    po = _po(request, pk)
    lines = list(po.lines.select_related("item"))
    for ln in lines:
        ln.received = sum((r.quantity for r in ln.receipts.all()), Decimal(0)) if hasattr(ln, "receipts") else None
    return render(request, "procurement/po_detail.html", {
        "po": po, "p": po.project, "nav": "orders", "lines": lines, "t": po.totals(),
        "can_edit": rules.can_price(request.user, po.project),
        "bills": po.bills.all() if can_see_money(request.user, po.project) else None,
    })


@login_required
@require_POST
def po_status(request, pk):
    po = _po(request, pk)
    if not rules.can_price(request.user, po.project):
        raise PermissionDenied
    allowed = {"sent": [PO.DRAFT], "confirmed": [PO.SENT, PO.DRAFT], "cancelled": [PO.DRAFT, PO.SENT, PO.CONFIRMED],
               "delivered": [PO.CONFIRMED, PO.PART_DELIVERED, PO.SENT]}
    to = request.POST.get("status")
    if po.status not in allowed.get(to, []):
        messages.error(request, "That change is not possible now.")
        return redirect(po)
    po.status = to
    po.save(update_fields=["status"])
    log(request.user, f"marked {po.number} {po.get_status_display().lower()}", po)
    if to in ("confirmed", "sent"):
        notify(members(po.project, Role.EXECUTION), f"{po.project.code}: {po.number} {po.get_status_display().lower()}"
               f"{f', expected {po.expected_date:%d/%m/%Y}' if po.expected_date else ''}.", po.get_absolute_url(), po.project, request.user)
    return redirect(po)


@login_required
def mreq_form(request, project_pk):
    u = request.user
    p = get_project(u, project_pk)
    if not _can_raise_request(u, p):
        raise PermissionDenied
    form = MaterialRequestForm(request.POST or None, project=p,
                               initial={"needed_by": timezone.localdate() + timezone.timedelta(days=3)})
    if request.method == "POST" and form.is_valid():
        mr = form.save(commit=False)
        mr.project, mr.raised_by = p, u
        mr.save()
        log(u, "raised a material request", mr)
        notify(members(p, Role.PROCUREMENT), f"{p.code}: material needed by {mr.needed_by:%d/%m/%Y}: {mr}",
               mr.get_absolute_url(), p, u)
        messages.success(request, "Request sent to procurement. Add photos of the broken material if relevant.")
        return redirect(mr)
    return form_page(request, form, "Ask procurement for material", reverse("orders", args=[p.pk]), "Send request")


@login_required
def mreq_detail(request, pk):
    mr = get_object_or_404(MaterialRequest.objects.select_related("project", "raised_by", "po"), pk=pk,
                           project__in=visible_projects(request.user))
    return render(request, "procurement/mreq_detail.html", {
        "mr": mr, "p": mr.project, "nav": "orders", "is_procurement": rules.can_price(request.user, mr.project),
        "is_raiser": mr.raised_by_id == request.user.pk, "pos": mr.project.purchase_orders.all(),
    })


@login_required
@require_POST
def mreq_update(request, pk):
    u = request.user
    mr = get_object_or_404(MaterialRequest, pk=pk, project__in=visible_projects(u))
    MS = MaterialRequest.Status
    to = request.POST.get("status")
    proc = rules.can_price(u, mr.project)
    flow = {MS.ACCEPTED: [MS.RAISED], MS.REJECTED: [MS.RAISED, MS.ACCEPTED], MS.ORDERED: [MS.ACCEPTED, MS.RAISED],
            MS.DELIVERED: [MS.ORDERED]}
    if to == MS.CLOSED and (mr.raised_by_id == u.pk or proc) and mr.status in (MS.DELIVERED, MS.REJECTED):
        pass
    elif not (proc and mr.status in flow.get(to, [])):
        raise PermissionDenied
    if to == MS.REJECTED and not request.POST.get("response", "").strip():
        messages.error(request, "Say why the request is rejected.")
        return redirect(mr)
    mr.status = to
    if request.POST.get("response"):
        mr.response = request.POST["response"].strip()
    if to == MS.ORDERED and request.POST.get("po"):
        mr.po = mr.project.purchase_orders.filter(pk=request.POST["po"]).first()
    mr.save()
    log(u, f"material request {mr.get_status_display().lower()}", mr)
    other = [mr.raised_by] if proc else list(members(mr.project, Role.PROCUREMENT))
    notify(other, f"{mr.project.code}: material request {mr.get_status_display().lower()}: {mr}", mr.get_absolute_url(), mr.project, u)
    return redirect(mr)

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import form_changes, log, notify
from core.constants import Role
from core.perms import visible_projects
from core.views import form_page
from core.workflow import get_project, members

from . import forms as f
from . import rules
from .models import ClientPayment, Payment, VendorBill

S = VendorBill.Status


def _money_project(request, pk):
    p = get_project(request.user, pk)
    if not rules.can_see_money(request.user, p):
        raise PermissionDenied
    return p


def _bill(request, pk):
    b = get_object_or_404(VendorBill.objects.select_related("project", "vendor", "po"), pk=pk)
    if not (visible_projects(request.user).filter(pk=b.project_id).exists() and rules.can_see_money(request.user, b.project)):
        raise Http404
    return b


@login_required
def bills(request, pk):
    u = request.user
    p = _money_project(request, pk)
    rows = [(b, b.totals()) for b in p.vendor_bills.select_related("vendor")]
    cps = list(p.client_payments.all())
    return render(request, "finance/bills.html", {
        "p": p, "nav": "finance", "rows": rows, "client_payments": cps,
        "sum_total": sum(t["total"] for _, t in rows), "sum_paid": sum(t["paid"] for _, t in rows),
        "client_due": sum(c.amount for c in cps), "client_received": sum(c.received_amount for c in cps),
        "can_bill": rules.can_record_bills(u, p), "can_pay": rules.can_pay(u, p),
    })


@login_required
def bill_form(request, pk=None, project_pk=None):
    u = request.user
    b = _bill(request, pk) if pk else None
    p = b.project if b else get_project(u, project_pk)
    if not rules.can_record_bills(u, p) or (b and b.status != S.RECEIVED):
        raise PermissionDenied
    form = f.BillForm(request.POST or None, instance=b, project=p)
    formset = f.LineFormSet(request.POST or None, instance=b or VendorBill(project=p))
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            bill = form.save(commit=False)
            bill.project = p
            if not b:
                bill.created_by = u
            bill.save()
            formset.instance = bill
            formset.save()
            bill.recompute_lines()  # vendor or place of supply may have changed the split
            log(u, "edited vendor bill" if b else "recorded vendor bill", bill)
        messages.success(request, "Bill saved. Attach the bill copy below.")
        return redirect(bill)
    return render(request, "finance/bill_form.html", {"form": form, "formset": formset, "p": p, "b": b, "nav": "finance"})


@login_required
def bill_detail(request, pk):
    u = request.user
    b = _bill(request, pk)
    t = b.totals()
    can_pay = rules.can_pay(u, b.project) and t["balance"] > 0 and b.status in (S.VERIFIED, S.PAYMENT_REQUESTED, S.PART_PAID)
    return render(request, "finance/bill_detail.html", {
        "b": b, "p": b.project, "nav": "finance", "t": t, "lines": b.lines.all(),
        "payments": b.payments.select_related("recorded_by"),
        "can_bill": rules.can_record_bills(u, b.project), "can_pay": can_pay,
        "pay_form": f.PaymentForm(balance=t["balance"]) if can_pay else None,
    })


@login_required
@require_POST
def bill_action(request, pk):
    u = request.user
    b = _bill(request, pk)
    action = request.POST.get("action")
    if not rules.can_record_bills(u, b.project):
        raise PermissionDenied
    if action == "verify" and b.status == S.RECEIVED:
        b.status, b.verified_by = S.VERIFIED, u
        msg = "verified bill"
    elif action == "request" and b.status == S.VERIFIED:
        b.status, b.payment_requested_at = S.PAYMENT_REQUESTED, timezone.now()
        msg = "requested payment"
        notify(members(b.project, Role.FINANCE), f"{b.project.code}: please pay {b} ({b.totals()['balance']}).",
               b.get_absolute_url(), b.project, u)
    elif action == "dispute" and b.status in (S.RECEIVED, S.VERIFIED, S.PAYMENT_REQUESTED):
        b.status = S.DISPUTED
        msg = "marked bill as disputed"
    elif action == "undispute" and b.status == S.DISPUTED:
        b.status = S.RECEIVED
        msg = "reopened disputed bill"
    else:
        messages.error(request, "That action is not possible now.")
        return redirect(b)
    b.save()
    log(u, msg, b)
    return redirect(b)


@login_required
@require_POST
def bill_pay(request, pk):
    u = request.user
    b = _bill(request, pk)
    if not rules.can_pay(u, b.project):
        raise PermissionDenied
    t = b.totals()
    form = f.PaymentForm(request.POST, balance=t["balance"])
    if form.is_valid():
        with transaction.atomic():
            pay = form.save(commit=False)
            pay.bill, pay.recorded_by = b, u
            pay.save()
            b.refresh_payment_status()
            log(u, f"paid {pay.amount} to {b.vendor}", b)
        notify(members(b.project, Role.PROCUREMENT), f"{b.project.code}: {b} paid {pay.amount} ({b.get_status_display().lower()}).",
               b.get_absolute_url(), b.project, u)
        messages.success(request, "Payment recorded. Attach the payment proof under the payment.")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect(b)


@login_required
def client_payment_form(request, pk=None, project_pk=None):
    u = request.user
    cp = get_object_or_404(ClientPayment, pk=pk) if pk else None
    p = get_project(u, cp.project_id if cp else project_pk)
    if not rules.can_see_money(u, p):
        raise PermissionDenied
    editable = rules.can_pay(u, p)
    form = f.ClientPaymentForm(request.POST or None, instance=cp)
    if not editable:
        for fld in form.fields.values():
            fld.disabled = True
    if request.method == "POST" and editable and form.is_valid():
        was = cp.status if cp else None
        obj = form.save(commit=False)
        obj.project = p
        if not cp:
            obj.recorded_by = u
        obj.save()
        log(u, "updated client payment" if cp else "added client payment", obj, project=p,
            changes=form_changes(form) if cp else None)
        if obj.status != was and obj.received_amount:
            notify(members(p, Role.CLOSEOUT, Role.PROJECT_MANAGER),
                   f"{p.code}: client payment {obj.get_status_display().lower()}: {obj.description} ({obj.received_amount}).",
                   obj.get_absolute_url(), p, u)
        return redirect(obj)
    return render(request, "finance/client_payment.html", {"form": form, "cp": cp, "p": p, "nav": "finance",
                                                           "editable": editable})


@login_required
def ledger(request):
    """Every rupee in and out on the projects this person can see (finance view)."""
    u = request.user
    projects = visible_projects(u)
    if not u.is_firm_admin:
        projects = projects.filter(assignments__user=u, assignments__role__in=[Role.FINANCE, Role.PROJECT_MANAGER],
                                   assignments__end_date__isnull=True)
    g = request.GET
    outs = Payment.objects.filter(bill__project__in=projects).select_related("bill__vendor", "bill__project")
    ins = ClientPayment.objects.filter(project__in=projects, received_amount__gt=0).select_related("project")
    if g.get("project"):
        outs, ins = outs.filter(bill__project_id=g["project"]), ins.filter(project_id=g["project"])
    if g.get("date_from"):
        outs, ins = outs.filter(paid_on__gte=g["date_from"]), ins.filter(received_on__gte=g["date_from"])
    if g.get("date_to"):
        outs, ins = outs.filter(paid_on__lte=g["date_to"]), ins.filter(received_on__lte=g["date_to"])
    rows = [{"date": p.paid_on, "project": p.bill.project, "party": p.bill.vendor.name, "what": f"Bill {p.bill.bill_number}",
             "mode": p.get_mode_display(), "ref": p.reference, "out": p.amount, "in": None, "url": p.bill.get_absolute_url()}
            for p in outs]
    rows += [{"date": c.received_on, "project": c.project, "party": c.project.client_name, "what": c.description,
              "mode": c.get_mode_display(), "ref": c.reference, "out": None, "in": c.received_amount,
              "url": c.get_absolute_url()} for c in ins]
    rows.sort(key=lambda r: r["date"] or timezone.localdate(), reverse=True)
    return render(request, "finance/ledger.html", {
        "rows": rows, "total_out": sum(r["out"] or 0 for r in rows), "total_in": sum(r["in"] or 0 for r in rows),
        "projects": projects.distinct().order_by("code"), "g": g,
    })

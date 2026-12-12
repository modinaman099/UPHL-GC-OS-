from django.db.models import Sum
from django.urls import reverse

from core.constants import Role
from core.registries import DASHBOARD_MONEY, admin_kpi, dashboard_section

from .models import ClientPayment, Payment, VendorBill
from .rules import can_see_money


def money_by_day(user, projects, start, end):
    if not (user.is_firm_admin or "bills.view" in user.perms):  # same tick that opens the bills pages
        return None
    projects = [p for p in projects if can_see_money(user, p)]
    if not projects:
        return None
    # shortcut: a client payment has one received date, so part receipts all count on that date; upgrade if receipts get their own table
    got = (ClientPayment.objects.filter(project__in=projects, received_on__range=(start, end))
           .order_by().values_list("received_on").annotate(s=Sum("received_amount")))
    paid = (Payment.objects.filter(bill__project__in=projects, paid_on__range=(start, end))
            .order_by().values_list("paid_on").annotate(s=Sum("amount")))
    return dict(got), dict(paid)


DASHBOARD_MONEY.append(money_by_day)


def _mine(user, role):
    return {"project__assignments__user": user, "project__assignments__role": role,
            "project__assignments__end_date__isnull": True}


@dashboard_section(Role.FINANCE)
def finance_section(request):
    to_pay = VendorBill.objects.filter(status__in=["payment_requested", "part_paid"], **_mine(request.user, Role.FINANCE)).distinct()
    due = ClientPayment.objects.exclude(status="received").filter(**_mine(request.user, Role.FINANCE)).distinct()
    return {"template": "finance/_dash_finance.html", "to_pay": to_pay.select_related("vendor", "project")[:6],
            "client_due": due.select_related("project")[:6]}


@dashboard_section(Role.PROCUREMENT)
def procurement_bills(request):
    to_verify = VendorBill.objects.filter(status="received", **_mine(request.user, Role.PROCUREMENT)).distinct()
    if to_verify:
        return {"template": "finance/_dash_verify.html", "bills": to_verify.select_related("vendor", "project")[:6]}


@admin_kpi
def payables_kpi(request):
    from core.formatting import inr_short
    from core.workflow import money

    bills = VendorBill.objects.exclude(status="paid")
    total = sum((b.totals()["balance"] for b in bills), 0)
    return {"label": "Vendor payments due", "value": inr_short(money(total)), "sub": f"{bills.count()} unpaid bill(s)",
            "url": reverse("ledger")}

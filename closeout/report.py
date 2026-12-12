"""Builds the handoff report from the project's records. No typing needed: it reads what was logged."""
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count
from django.utils import timezone

from core.registries import HANDOFF_EXTRAS


def _d(value):
    return value.strftime("%d/%m/%Y") if value else ""


def _m(value):
    return str(Decimal(value or 0).quantize(Decimal("0.01")))


def build(project):
    from execution.models import DeliveryScheduleItem
    from files.models import StoredFile
    from finance.models import ClientPayment, VendorBill
    from procurement.models import MaterialRequest, PurchaseOrder, Vendor

    p = project
    data = {
        "generated_at": timezone.localtime().strftime("%d/%m/%Y %H:%M"),
        "project": {"code": p.code, "name": p.name, "client": p.client_name, "client_gstin": p.client_gstin,
                    "state": p.get_state_display(), "site": p.site_address, "created": _d(p.created_at)},
        "team": [{"name": str(a.user), "role": a.get_role_display(), "from": _d(a.start_date), "to": _d(a.end_date) or "handoff"}
                 for a in p.assignments.select_related("user").order_by("start_date", "role")],
        "phases": [{"number": ph.number, "name": ph.get_number_display(), "status": ph.get_status_display(),
                    "started": _d(ph.started_at), "completed": _d(ph.completed_at)} for ph in p.phases.all()],
        "work_phases": [{"letter": w.letter, "name": w.name, "target": _d(w.planned_end), "started": _d(w.actual_start),
                         "finished": _d(w.actual_end), "status": w.get_status_display(), "progress": w.progress}
                        for w in p.work_phases.all()],
    }

    by_vendor = defaultdict(lambda: {"orders": [], "total": Decimal(0)})
    for po in PurchaseOrder.objects.filter(project=p).exclude(status="cancelled").select_related("vendor").prefetch_related("lines"):
        t = po.totals()["total"]
        v = by_vendor[po.vendor_id]
        v.update(vendor=po.vendor.name, gstin=po.vendor.gstin, phone=po.vendor.phone)
        v["orders"].append({"number": po.number, "date": _d(po.order_date), "status": po.get_status_display(),
                            "total": _m(t), "items": [{"description": ln.description, "qty": f"{ln.quantity:g}",
                                                       "unit": ln.unit, "rate": _m(ln.rate)} for ln in po.lines.all()]})
        v["total"] += t
    data["purchases"] = [dict(v, total=_m(v["total"])) for v in sorted(by_vendor.values(), key=lambda x: x["vendor"])]

    bills = [b.totals() for b in VendorBill.objects.filter(project=p)]
    data["bills"] = {"count": len(bills), "total": _m(sum(b["total"] for b in bills)),
                     "paid": _m(sum(b["paid"] for b in bills)), "balance": _m(sum(b["balance"] for b in bills)),
                     "gst": _m(sum(b["gst"] for b in bills))}

    data["vendors_found"] = [{"name": v.name, "found_on": _d(v.found_on), "found_by": str(v.found_by or ""),
                              "for_item": v.found_for.description if v.found_for else ""}
                             for v in Vendor.objects.filter(found_for__project=p).select_related("found_by", "found_for")]

    sched = list(DeliveryScheduleItem.objects.filter(project=p))
    data["deliveries"] = {"scheduled": len(sched), "complete": sum(1 for s in sched if s.received >= s.quantity),
                          "missing": [{"description": s.description, "due": _d(s.due_date), "expected": f"{s.quantity:g}",
                                       "received": f"{s.received:g}"} for s in sched if s.received < s.quantity]}
    data["material_requests"] = dict(MaterialRequest.objects.filter(project=p).values_list("status").annotate(n=Count("id")))
    data["client_payments"] = [{"description": c.description, "amount": _m(c.amount), "received": _m(c.received_amount),
                                "status": c.get_status_display()} for c in ClientPayment.objects.filter(project=p)]
    data["files"] = [{"name": f.name, "record": f.content_type.name, "versions": f.versions.count(),
                      "by": str(f.created_by), "date": _d(f.created_at)}
                     for f in StoredFile.objects.filter(project=p, is_deleted=False).select_related("content_type", "created_by")]
    for fn in HANDOFF_EXTRAS:
        key, value = fn(p)
        data[key] = value
    return data

"""The admin's area tabs: one read-only view per part of the firm, built from the same tables the role screens use.

Every record becomes a row with a state: in progress, waiting for approval, overdue or done.
shortcut: rows are built in Python per request; fine for one firm's few thousand records, move to SQL
annotations if an area tab gets slow.
"""
from dataclasses import dataclass
from datetime import date, datetime

from django.urls import reverse
from django.utils import timezone

from .constants import Role

PROGRESS, APPROVAL, OVERDUE, DONE = "progress", "approval", "overdue", "done"
STATES = [(PROGRESS, "In progress"), (APPROVAL, "Waiting for approval"), (OVERDUE, "Overdue"), (DONE, "Done")]


@dataclass
class Row:
    kind: str
    title: str
    project: object
    state: str
    status: str
    status_label: str
    when: object  # date or datetime the row is filtered and sorted by
    url: str
    person: object = None
    due: object = None

    @property
    def day(self):
        w = self.when
        return timezone.localtime(w).date() if isinstance(w, datetime) else w


def _past(d):
    if d is None:
        return False
    return d < timezone.now() if isinstance(d, datetime) else d < timezone.localdate()


def _state(status, done, approval=(), due=None):
    if status in done:
        return DONE
    if status in approval:
        return APPROVAL
    return OVERDUE if _past(due) else PROGRESS


def _tenders(statuses, done, approval=()):
    from tenders.models import Tender

    for t in Tender.objects.filter(status__in=statuses).select_related("project", "created_by"):
        yield Row("Tender", t.title, t.project, _state(t.status, done, approval, t.closing_at), t.status,
                  t.get_status_display(), t.created_at, t.get_absolute_url(), t.created_by, t.closing_at)


def tender_finding(projects):
    yield from _tenders(["found", "in_review", "rejected"], done={"rejected"}, approval={"in_review"})


def tender_review(projects):
    yield from _tenders(["in_review", "approved", "rejected"], done={"approved", "rejected"}, approval={"in_review"})


def tender_filing(projects):
    yield from _tenders(["approved", "filing", "submitted", "won", "lost"], done={"won", "lost"},
                        approval={"submitted"})


def _drawings(projects, kind):
    from planning.models import Drawing

    for d in Drawing.objects.filter(project__in=projects, kind=kind).select_related("project", "created_by"):
        yield Row("Drawing", f"{d.number} {d.title}".strip(), d.project, _state(d.status, {"issued"}), d.status,
                  d.get_status_display(), d.issued_at or d.created_at, d.get_absolute_url(), d.created_by)


def architect(projects):
    yield from _drawings(projects, "architectural")


def interior(projects):
    yield from _drawings(projects, "interior")


def estimation(projects):
    from planning.models import MaterialList

    for m in MaterialList.objects.filter(project__in=projects).select_related("project", "submitted_by"):
        yield Row("Material list", f"Material list ({m.project.material_items.count()} items)", m.project,
                  _state(m.status, {"submitted"}), m.status, m.get_status_display(),
                  m.submitted_at or timezone.localdate(), reverse("materials", args=[m.project_id]), m.submitted_by)


def procurement(projects):
    from procurement.models import BOQ, MaterialRequest, PurchaseOrder

    for b in BOQ.objects.filter(project__in=projects).exclude(status="superseded").select_related("project", "created_by"):
        yield Row("BOQ", str(b), b.project, _state(b.status, {"approved", "rejected"}, {"pending_approval"}),
                  b.status, b.get_status_display(), b.submitted_at or b.created_at, b.get_absolute_url(), b.created_by)
    for po in PurchaseOrder.objects.filter(project__in=projects).select_related("project", "vendor", "created_by"):
        yield Row("Purchase order", f"{po.number} · {po.vendor}", po.project,
                  _state(po.status, {"delivered", "cancelled"}, due=po.expected_date), po.status,
                  po.get_status_display(), po.order_date, po.get_absolute_url(), po.created_by, po.expected_date)
    for mr in MaterialRequest.objects.filter(project__in=projects).select_related("project", "raised_by"):
        yield Row("Material request", mr.description, mr.project,
                  _state(mr.status, {"delivered", "closed", "rejected"}, due=mr.needed_by), mr.status,
                  mr.get_status_display(), mr.created_at, mr.get_absolute_url(), mr.raised_by, mr.needed_by)


def finance(projects):
    from finance.models import ClientPayment, VendorBill

    for b in VendorBill.objects.filter(project__in=projects).select_related("project", "vendor", "created_by"):
        yield Row("Vendor bill", f"{b.vendor} · {b.bill_number}", b.project,
                  _state(b.status, {"paid"}, {"payment_requested"}, b.due_date), b.status, b.get_status_display(),
                  b.bill_date, b.get_absolute_url(), b.created_by, b.due_date)
    for c in ClientPayment.objects.filter(project__in=projects).select_related("project", "recorded_by"):
        yield Row("Client payment", c.description, c.project, _state(c.status, {"received"}, due=c.due_date),
                  c.status, c.get_status_display(), c.received_on or c.due_date or c.updated_at,
                  c.get_absolute_url(), c.recorded_by, c.due_date)


def execution(projects):
    from execution.models import MaterialReceipt, SiteUpdate, WorkPhase

    for w in WorkPhase.objects.filter(project__in=projects).select_related("project"):
        yield Row("Work phase", f"{w.letter}. {w.name} ({w.progress}%)", w.project,
                  _state(w.status, {"done"}, due=w.planned_end), w.status, w.get_status_display(),
                  w.actual_start or w.planned_start or timezone.localdate(), reverse("execution", args=[w.project_id]),
                  None, w.planned_end)
    for r in MaterialReceipt.objects.filter(project__in=projects).select_related("project", "logged_by"):
        st = "confirmed" if r.confirmed else "draft"
        yield Row("Delivery received", r.description, r.project, DONE if r.confirmed else PROGRESS, st,
                  "Proof submitted" if r.confirmed else "Proof missing", r.received_on, r.get_absolute_url(), r.logged_by)
    for s in SiteUpdate.objects.filter(project__in=projects).select_related("project", "created_by"):
        yield Row("Site update", s.get_kind_display(), s.project, DONE if s.submitted else PROGRESS,
                  "done" if s.submitted else "draft", "Submitted" if s.submitted else "Draft", s.created_at,
                  s.get_absolute_url(), s.created_by)


def closeout(projects):
    from closeout.models import CareItem, HandoffReport

    for h in HandoffReport.objects.filter(project__in=projects).select_related("project", "submitted_by"):
        yield Row("Handoff report", f"Handoff report, {h.project.code}", h.project,
                  _state(h.status, {"approved"}, {"submitted", "verified"}), h.status, h.get_status_display(),
                  h.approved_at or h.verified_at or h.submitted_at or h.generated_at, h.get_absolute_url(), h.submitted_by)
    for c in CareItem.objects.filter(project__in=projects).select_related("project", "created_by"):
        yield Row(c.get_kind_display(), c.title, c.project, _state(c.status, {"resolved", "closed"}, due=c.due_date),
                  c.status, c.get_status_display(), c.reported_on, c.get_absolute_url(), c.created_by, c.due_date)


def snags(projects):
    from snags.models import Snag

    for s in Snag.objects.filter(project__in=projects).select_related("project", "assigned_to"):
        yield Row("Snag", s.title, s.project, _state(s.status, {"verified", "closed"}, {"fixed"}, s.due_date),
                  s.status, s.get_status_display(), s.created_at, s.get_absolute_url(), s.assigned_to, s.due_date)


def requests(projects):
    from django.db.models import Q

    from workrequests.models import WorkRequest

    qs = WorkRequest.objects.filter(Q(project__in=projects) | Q(project__isnull=True))
    for w in qs.select_related("project", "provider", "requested_by"):
        yield Row("Request", f"{w.title} · {w.provider}", w.project,
                  _state(w.status, {"closed"}, {"delivered"}, w.deadline), w.status, w.get_status_display(),
                  w.created_at, w.get_absolute_url(), w.requested_by, w.deadline)


def tasks_for(roles):
    def build(projects):
        from execution.models import Task

        from django.db.models import Q

        for t in Task.objects.filter(Q(project__in=projects) | Q(project__isnull=True), role__in=roles).exclude(
                status="cancelled").select_related("project", "assignee"):
            state = DONE if t.status == "done" else OVERDUE if t.is_overdue else PROGRESS
            yield Row("Task", t.title, t.project, state, "overdue" if state == OVERDUE else t.status,
                      "Overdue" if state == OVERDUE else t.get_status_display(), t.created_at,
                      t.get_absolute_url(), t.assignee, t.due_at)
    return build


# slug, title, icon, roles whose people belong here, record sources
AREAS = [
    ("tender-finding", "Tender finding", "search", [Role.BID_SCOUT], [tender_finding]),
    ("tender-review", "Tender review", "clipboard-check", [Role.BID_OFFICER], [tender_review, tasks_for([Role.BID_OFFICER])]),
    ("tender-filing", "Tender filing", "send-check", [Role.BID_OFFICER], [tender_filing]),
    ("architect", "Architect", "rulers", [Role.ARCHITECT], [architect, tasks_for([Role.ARCHITECT])]),
    ("interior-design", "Interior design", "palette", [Role.INTERIOR_DESIGNER], [interior, tasks_for([Role.INTERIOR_DESIGNER])]),
    ("material-estimation", "Material estimation", "list-check", [Role.MATERIAL_ESTIMATION], [estimation, tasks_for([Role.MATERIAL_ESTIMATION])]),
    ("procurement", "Procurement", "cart", [Role.PROCUREMENT], [procurement, tasks_for([Role.PROCUREMENT])]),
    ("finance", "Finance", "cash-coin", [Role.FINANCE], [finance, tasks_for([Role.FINANCE])]),
    ("execution", "Execution", "cone-striped", [Role.EXECUTION], [execution, tasks_for([Role.EXECUTION])]),
    ("closeout", "Closeout and client care", "patch-check", [Role.CLOSEOUT], [closeout, tasks_for([Role.CLOSEOUT])]),
    ("snags", "Snags", "bug", [Role.EXECUTION, Role.CLOSEOUT, Role.PROJECT_MANAGER], [snags]),
    ("request-work", "Request Work", "send", [], [requests]),
]
AREA_BY_SLUG = {a[0]: a for a in AREAS}


def area_rows(slug, projects):
    return [r for src in AREA_BY_SLUG[slug][4] for r in src(projects)]


def filter_rows(rows, project=None, date_from=None, date_to=None):
    def keep(r):
        if project and (r.project is None or str(r.project.pk) != str(project)):
            return False
        d = r.day
        if date_from and (d is None or d < date_from):
            return False
        return not (date_to and (d is None or d > date_to))
    return [r for r in rows if keep(r)]


def counts(rows):
    out = {s: 0 for s, _ in STATES}
    for r in rows:
        out[r.state] += 1
    return out


def sort_key(r):
    d = r.when
    if isinstance(d, datetime):
        d = timezone.localtime(d).date()
    order = {OVERDUE: 0, APPROVAL: 1, PROGRESS: 2, DONE: 3}[r.state]
    return (order, -(d or date.min).toordinal())

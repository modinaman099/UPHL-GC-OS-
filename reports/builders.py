"""The reports. Each one returns a table: title, columns, rows, which columns are money, plus summary tables.

Scope: the admin sees everything; everyone else only the projects they are on (core.perms.visible_projects).
"""
import datetime
from collections import defaultdict
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from core.constants import Role
from core.models import LoginRequest, ProjectPhase, User
from core.perms import visible_projects
from core.workflow import holds


class F:
    """Filters from the query string."""

    def __init__(self, user, g):
        self.user = user
        self.projects = visible_projects(user)
        self.project = g.get("project") or ""
        if self.project:
            self.projects = self.projects.filter(pk=self.project)
        self.date_from = _date(g.get("date_from"))
        self.date_to = _date(g.get("date_to"))
        self.group = g.get("group", "")
        self.person = g.get("person", "")

    def dates(self, qs, field):
        if self.date_from:
            qs = qs.filter(**{f"{field}__gte": self.date_from})
        if self.date_to:
            qs = qs.filter(**{f"{field}__lte": self.date_to})
        return qs


def _date(s):
    try:
        return datetime.date.fromisoformat(s) if s else None
    except ValueError:
        return None


def _d(v):
    return v.strftime("%d/%m/%Y") if v else ""


def _dt(v):
    return timezone.localtime(v).strftime("%d/%m/%Y %H:%M") if v else ""


def table(title, columns, rows, money=(), summary=None, note=""):
    return {"title": title, "columns": columns, "rows": rows, "money": set(money), "summary": summary or [], "note": note}


def projects_by_phase(f):
    qs = f.dates(f.projects, "created_at__date").prefetch_related("phases")
    rows, by_phase, by_status = [], defaultdict(int), defaultdict(int)
    for p in qs:
        active = [ph for ph in p.phases.all() if ph.status == ProjectPhase.Status.ACTIVE]
        for ph in active:
            by_phase[f"{ph.number}. {ph.get_number_display()}"] += 1
        by_status[p.get_status_display()] += 1
        rows.append([p.code, p.name, p.client_name, p.get_status_display(),
                     ", ".join(f"{ph.number}. {ph.get_number_display()}" for ph in active) or "-", _d(p.created_at)])
    return table("Projects by phase and status", ["Code", "Project", "Client", "Status", "Current phase(s)", "Created"], rows,
                 summary=[("By phase", sorted(by_phase.items())), ("By status", sorted(by_status.items()))])


def tender_pipeline(f):
    from tenders.models import Tender

    qs = Tender.objects.all() if (f.user.is_firm_admin or holds(f.user, Role.BID_SCOUT, Role.BID_OFFICER)) \
        else Tender.objects.filter(project__in=visible_projects(f.user))
    if f.project:
        qs = qs.filter(project_id=f.project)
    qs = f.dates(qs, "created_at__date")
    counts = dict(qs.values_list("status").annotate(n=Count("id")))
    stages = [("Found", ["found"]), ("In review", ["in_review"]), ("Approved", ["approved", "filing"]),
              ("Submitted", ["submitted"]), ("Won", ["won"]), ("Lost", ["lost"]), ("Rejected", ["rejected"])]
    rows = [[t.title, t.organisation, t.get_state_display(), t.estimated_value or 0, _dt(t.closing_at), t.get_status_display(),
             t.project.code if t.project else ""] for t in qs.select_related("project")]
    return table("Tender pipeline", ["Tender", "Organisation", "State", "Est. value", "Closes", "Status", "Project"], rows,
                 money=[3], summary=[("Pipeline", [(label, sum(counts.get(s, 0) for s in sts)) for label, sts in stages])])


def overdue_tasks(f):
    from execution.models import Task

    now = timezone.now()
    qs = f.dates(Task.objects.filter(project__in=f.projects, status="open", due_at__lt=now), "due_at__date")
    rows = [[t.project.code, t.title, str(t.assignee), t.get_role_display(), _dt(t.due_at),
             "Yes" if t.flagged else "No", round((now - t.due_at).total_seconds() / 3600)] for t in qs.select_related("project", "assignee")]
    flagged = sum(1 for r in rows if r[5] == "Yes")
    return table("Overdue tasks and issue flags", ["Project", "Task", "Person", "Role", "Was due", "Flagged", "Hours late"], rows,
                 summary=[("Totals", [("Overdue", len(rows)), ("Flagged as issues", flagged)])])


def snags(f):
    from snags.models import Snag

    today = timezone.localdate()
    qs = f.dates(Snag.objects.filter(project__in=f.projects).exclude(status__in=["verified", "closed"]), "created_at__date")
    qs = qs.select_related("project", "assigned_to", "raised_by")
    per_person, per_project = defaultdict(lambda: [0, 0]), defaultdict(lambda: [0, 0])
    rows = []
    for s in qs:
        late = s.is_overdue
        for bucket, key in ((per_person, str(s.assigned_to)), (per_project, s.project.code)):
            bucket[key][0] += 1
            bucket[key][1] += late
        rows.append([s.project.code, s.title, s.get_priority_display(), str(s.assigned_to), str(s.raised_by),
                     _d(s.due_date), s.get_status_display(), (today - s.due_date).days if late else 0])
    return table("Open and overdue snags", ["Project", "Snag", "Priority", "Assigned to", "Raised by", "Due", "Status", "Days overdue"],
                 rows, summary=[("By person (open / overdue)", [(k, f"{v[0]} / {v[1]}") for k, v in sorted(per_person.items())]),
                                ("By project (open / overdue)", [(k, f"{v[0]} / {v[1]}") for k, v in sorted(per_project.items())])])


def pending_approvals(f):
    from closeout.models import HandoffReport
    from procurement.models import BOQ

    rows = [["BOQ", b.project.code, f"Revision {b.revision}", str(b.submitted_by or ""), _dt(b.submitted_at)]
            for b in f.dates(BOQ.objects.filter(project__in=f.projects, status="pending_approval"), "submitted_at__date").select_related("project", "submitted_by")]
    rows += [["Handoff report", r.project.code, r.get_status_display(), str(r.submitted_by or ""), _dt(r.submitted_at)]
             for r in f.dates(HandoffReport.objects.filter(project__in=f.projects, status__in=["submitted", "verified"]), "submitted_at__date").select_related("project", "submitted_by")]
    if f.user.is_firm_admin and not f.project:
        rows += [["Login request", "", f"{lr.employee} ({', '.join(lr.role_labels())})", str(lr.requested_by), _dt(lr.created_at)]
                 for lr in f.dates(LoginRequest.objects.filter(status="pending"), "created_at__date").select_related("employee", "requested_by")]
    counts = defaultdict(int)
    for r in rows:
        counts[r[0]] += 1
    return table("Pending approvals", ["What", "Project", "Item", "Submitted by", "Since"], rows, summary=[("Waiting", sorted(counts.items()))])


def procurement_spend(f):
    from finance.models import VendorBill

    bills = f.dates(VendorBill.objects.filter(project__in=f.projects), "bill_date").select_related("project", "vendor")
    by_vendor = f.group == "vendor"
    agg = defaultdict(lambda: [Decimal(0)] * 7)
    for b in bills:
        t = b.totals()
        key = b.vendor.name if by_vendor else f"{b.project.code} {b.project.name}"
        for i, k in enumerate(["taxable", "cgst", "sgst", "igst", "total", "paid", "balance"]):
            agg[key][i] += t[k]
    rows = [[k, *v] for k, v in sorted(agg.items())]
    if rows:
        rows.append(["Total", *[sum(r[i] for r in rows) for i in range(1, 8)]])
    return table(f"Procurement spend by {'vendor' if by_vendor else 'project'}",
                 ["Vendor" if by_vendor else "Project", "Taxable", "CGST", "SGST", "IGST", "Total", "Paid", "Pending"], rows,
                 money=range(1, 8), note="From recorded vendor bills (bill date). Group by vendor or project with the filter.")


def deliveries(f):
    from execution.models import DeliveryScheduleItem

    upto = f.date_to or timezone.localdate()
    qs = DeliveryScheduleItem.objects.filter(project__in=f.projects)
    if f.date_from:
        qs = qs.filter(due_date__gte=f.date_from)
    groups = defaultdict(lambda: {"scheduled": 0, "due": 0, "received": 0, "late": 0})
    for s in qs.select_related("project", "work_phase"):
        g = groups[(s.project.code, f"{s.work_phase.letter}. {s.work_phase.name}" if s.work_phase else "No phase")]
        g["scheduled"] += 1
        if s.due_date <= upto:
            g["due"] += 1
            if s.received >= s.quantity:
                g["received"] += 1
            else:
                g["late"] += 1
    rows = [[p, ph, v["scheduled"], v["due"], v["received"], v["late"]] for (p, ph), v in sorted(groups.items())]
    return table("Material deliveries: due vs received", ["Project", "Work phase", "Scheduled", f"Due by {_d(upto)}",
                                                          "Fully received", "Due but not received"], rows)


def request_work(f):
    from workrequests.models import WorkRequest
    from workrequests.rules import visible_requests

    qs = f.dates(visible_requests(f.user), "created_at__date").select_related("project", "service", "provider", "requested_by")
    if f.project:
        qs = qs.filter(project_id=f.project)
    open_ = qs.filter(status__in=["sent", "accepted", "in_progress"]).count()
    rows = [[r.title, r.service.name, r.project.code if r.project else "Tender stage", r.provider.name, str(r.requested_by),
             _d(r.created_at), _d(r.deadline), r.get_status_display()] for r in qs]
    return table("Request Work status", ["Request", "Service", "Project", "Provider", "Asked by", "Asked on", "Deadline", "Status"], rows,
                 summary=[("Status", [("Open", open_), ("Delivered", qs.filter(status="delivered").count()),
                                      ("Change requested", qs.filter(status="change_requested").count()),
                                      ("Closed", qs.filter(status="closed").count())])])


def workload(f):
    from execution.models import Task
    from snags.models import Snag

    tasks = f.dates(Task.objects.filter(project__in=f.projects), "created_at__date")
    if f.person:
        rows = [[t.project.code, t.title, _dt(t.created_at), _dt(t.due_at), t.get_status_display(), _dt(t.done_at),
                 "Yes" if t.flagged else ""] for t in tasks.filter(assignee_id=f.person).select_related("project").order_by("-due_at")]
        person = User.objects.filter(pk=f.person).first()
        return table(f"Workload: {person}", ["Project", "Task", "Assigned", "Due", "Status", "Done at", "Flagged"], rows)
    per = defaultdict(lambda: {"assigned": 0, "done": 0, "pending": 0, "late": 0, "snags": 0, "last": None})
    now = timezone.now()
    for t in tasks.select_related("assignee"):
        d = per[t.assignee]
        d["assigned"] += 1
        d["done"] += t.status == "done"
        d["pending"] += t.status == "open"
        d["late"] += t.status == "open" and t.due_at < now
        if t.done_at and (d["last"] is None or t.done_at > d["last"]):
            d["last"] = t.done_at
    for s in Snag.objects.filter(project__in=f.projects).exclude(status="closed").select_related("assigned_to"):
        per[s.assigned_to]["snags"] += 1
    rows = [[str(u), ", ".join(u.role_labels()), d["assigned"], d["done"], d["pending"], d["late"], d["snags"], _dt(d["last"]), u.pk]
            for u, d in sorted(per.items(), key=lambda kv: str(kv[0]))]
    return table("Per-person workload", ["Person", "Roles", "Tasks assigned", "Done", "Pending", "Late", "Open snags",
                                         "Last task done", ""], rows, note="Click a person for every task with dates and times.")


REPORTS = {
    "projects": ("Projects by phase and status", projects_by_phase),
    "tenders": ("Tender pipeline", tender_pipeline),
    "overdue": ("Overdue tasks and issue flags", overdue_tasks),
    "snags": ("Open and overdue snags", snags),
    "approvals": ("Pending approvals", pending_approvals),
    "spend": ("Procurement spend", procurement_spend),
    "deliveries": ("Deliveries due vs received", deliveries),
    "requests": ("Request Work status", request_work),
    "workload": ("Per-person workload", workload),
}

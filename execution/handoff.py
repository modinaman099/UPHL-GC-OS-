"""The handoff engine: when one person finishes a step, the next person's task appears by itself.

How it works: for a project we look at its real records (drawings issued? list submitted? BOQ sent?) and work
out which steps are waiting right now and for which role. Each waiting step becomes an open task for whoever holds
that role on the project (the admin if nobody does, so nothing stalls). A task whose step is finished closes itself.
It runs after every save of the records below and again every few minutes in the worker, so it can never drift.
Nothing here changes a record; it only creates, closes and cancels tasks.
"""
import datetime
import threading
from dataclasses import dataclass
from decimal import Decimal

from django.conf import settings
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from core.activity import notify
from core.constants import Role
from core.models import Project
from core.perms import firm_admins, holders
from core.registries import job
from core.workflow import members

from .models import Task

DUE_DAYS = getattr(settings, "HANDOFF_DUE_DAYS", 2)  # how long a person has for a step before it is flagged
_busy = threading.local()


@dataclass
class Step:
    key: str
    role: str
    title: str
    link: str
    detail: str = ""
    due: datetime.datetime | None = None


# ---------------------------------------------------------------- what is waiting, per project

def _phase_active(p, n):
    return p.phases.filter(number=n, status="active").exists()


def _project_steps(p):
    from closeout.models import HandoffReport
    from finance.models import VendorBill
    from planning.models import Drawing, MaterialList
    from procurement.models import BOQ, MaterialRequest, POLine
    from procurement.models import PurchaseOrder as PO

    R = Role
    team = lambda role: members(p, role).exists()  # noqa: E731
    steps = []

    if not members(p, R.PROJECT_MANAGER).exists():
        # A project with no manager has no team yet: the only step is to build one (nothing else piles up on the admin).
        return [Step("project_team", R.ADMIN, f"Assign a project manager and the team to {p.code}",
                     reverse("project_detail", args=[p.pk]) + "?tab=team",
                     "Nobody can start until the project has a manager.")]

    if _phase_active(p, 3):
        arch_wait = (not p.drawings_from_tender and team(R.ARCHITECT)
                     and not Drawing.objects.filter(project=p, kind="architectural", status="issued").exists())
        int_wait = (team(R.INTERIOR_DESIGNER)
                    and not Drawing.objects.filter(project=p, kind="interior", status="issued").exists())
        design = reverse("design", args=[p.pk])
        if arch_wait:
            steps.append(Step("architect_drawings", R.ARCHITECT, f"{p.code}: prepare and issue the architectural drawings",
                              design, "Upload the drawings, then press Issue. The estimator starts when they are issued."))
        if int_wait:
            steps.append(Step("interior_drawings", R.INTERIOR_DESIGNER, f"{p.code}: prepare and issue the interior design drawings",
                              design, "Upload the drawings, then press Issue."))
        ml = MaterialList.objects.filter(project=p).first()
        if not arch_wait and not int_wait and not (ml and ml.status == "submitted"):
            steps.append(Step("material_list", R.MATERIAL_ESTIMATION, f"{p.code}: build the list of materials and quantities",
                              reverse("materials", args=[p.pk]), "Use the drawings. Submit the list to procurement when done."))

    boqs = list(p.boqs.exclude(status="superseded"))
    if _phase_active(p, 4) and not any(b.status in ("pending_approval", "approved") for b in boqs):
        back = any(b.status == "rejected" for b in boqs)
        steps.append(Step("pricing_boq", R.PROCUREMENT,
                          f"{p.code}: " + ("rework the BOQ that was sent back" if back else "price the materials and send the BOQ for approval"),
                          reverse("pricing", args=[p.pk]), "Compare quotes, choose a price for every item, then submit the BOQ."))
    for b in boqs:
        if b.status == "pending_approval":
            steps.append(Step(f"boq_approval:{b.pk}", R.PROJECT_MANAGER, f"{p.code}: approve or return BOQ revision {b.revision}",
                              b.get_absolute_url(), "Approve it, or send it back and say what to change."))

    approved = next((b for b in boqs if b.status == "approved"), None)
    if approved and _phase_active(p, 6):
        for ln in approved.lines.exclude(vendor=None):
            ordered = sum((x.quantity for x in POLine.objects.filter(item=ln.item, po__project=p)
                           .exclude(po__status=PO.Status.CANCELLED)), Decimal(0)) if ln.item_id else Decimal(0)
            if ln.quantity - ordered > 0:
                steps.append(Step("place_orders", R.PROCUREMENT, f"{p.code}: place purchase orders for the approved BOQ",
                                  reverse("orders", args=[p.pk]), "Some approved lines are not ordered yet."))
                break

    if _phase_active(p, 7):
        wps = list(p.work_phases.all())
        if not wps:
            steps.append(Step("work_phases", R.PROJECT_MANAGER, f"{p.code}: set up the work phases (A, B, C…)",
                              reverse("execution", args=[p.pk]), "Pick a work phase template and a start date."))
        report = HandoffReport.objects.filter(project=p).first()
        if wps and all(w.status == "done" for w in wps) and (report is None or report.status == "draft"):
            steps.append(Step("handoff_report", R.EXECUTION, f"{p.code}: report the handoff",
                              reverse("handoff", args=[p.pk]), "All work phases are done. Add your notes and submit the report."))
    report = HandoffReport.objects.filter(project=p).first()
    if report and report.status == "verified":
        steps.append(Step("handoff_approve", R.PROJECT_MANAGER, f"{p.code}: approve the handoff report",
                          reverse("handoff", args=[p.pk]), "Client care has verified it."))

    for b in VendorBill.objects.filter(project=p).select_related("vendor"):
        name = f"{p.code}: {b.vendor} bill {b.bill_number}"
        if b.status == "received":
            steps.append(Step(f"bill_verify:{b.pk}", R.PROCUREMENT, f"{name}: check it against the order", b.get_absolute_url()))
        elif b.status == "verified":
            steps.append(Step(f"bill_request:{b.pk}", R.PROCUREMENT, f"{name}: request payment", b.get_absolute_url()))
        elif b.status in ("payment_requested", "part_paid"):
            steps.append(Step(f"bill_pay:{b.pk}", R.FINANCE, f"{name}: pay it", b.get_absolute_url(), "Record the payment with proof."))

    for mr in MaterialRequest.objects.filter(project=p, status__in=["raised", "accepted", "ordered"]):
        due = timezone.make_aware(datetime.datetime.combine(mr.needed_by, datetime.time(18)))
        steps.append(Step(f"mreq:{mr.pk}", R.PROCUREMENT, f"{p.code}: material needed: {mr.description}", mr.get_absolute_url(),
                          "Accept it, order it and mark it delivered.", due))
    return steps


def _tender_steps(t):
    steps = []
    S = t.Status
    if t.status == S.IN_REVIEW:
        steps.append(Step(f"tender_review:{t.pk}", Role.BID_OFFICER, f"Review tender: {t.title}", t.get_absolute_url(),
                          "Approve it (this creates the project) or reject it with a reason."))
    elif t.status == S.FILING:
        steps.append(Step(f"tender_file:{t.pk}", Role.BID_OFFICER, f"File tender: {t.title}", t.get_absolute_url(),
                          "The BOQ is approved. Complete the checklist and submit.", t.closing_at))
    elif t.status == S.SUBMITTED and t.closing_at < timezone.now():
        steps.append(Step(f"tender_outcome:{t.pk}", Role.BID_OFFICER, f"Record the result of tender: {t.title}",
                          t.get_absolute_url(), "Won or lost? Upload the award letter if won."))
    return steps


# ---------------------------------------------------------------- turn steps into tasks

def _people(project, role):
    if role == Role.ADMIN:
        return list(firm_admins())
    found = list(members(project, role)) if project else list(holders(role))
    return found or list(firm_admins())  # nobody holds the role: the admin sees it rather than it stalling


def _reconcile(project, steps, open_tasks):
    now = timezone.now()
    want = {}
    for s in steps:
        for u in _people(project, s.role):
            want[(s.key, u.pk)] = s
    have = {(t.handoff_key, t.assignee_id): t for t in open_tasks}
    still_wanted_keys = {k for k, _ in want}
    for (key, uid), t in have.items():
        if (key, uid) in want:
            continue
        if key in still_wanted_keys:  # someone else holds the step now: this person is no longer on it
            t.status = Task.Status.CANCELLED
            t.note = "Moved to another person."
        else:  # the step is finished
            t.status, t.done_at = Task.Status.DONE, now
            t.note = "Done: the work for this step has been completed."
        t.save(update_fields=["status", "done_at", "note"])
    created = 0
    for (key, uid), s in want.items():
        if (key, uid) in have:
            continue
        try:
            with transaction.atomic():
                task = Task.objects.create(
                    project=project, assignee_id=uid, role=s.role, title=s.title[:200], description=s.detail,
                    handoff_key=key, link=s.link, due_at=s.due or now + datetime.timedelta(days=DUE_DAYS))
        except IntegrityError:  # another process just made the same task
            continue
        notify([task.assignee], f"Your turn: {s.title}", task.get_absolute_url(), project)
        created += 1
    return created


def sync_project(project):
    if getattr(_busy, "on", False):
        return 0
    _busy.on = True
    try:
        open_tasks = list(Task.objects.filter(project=project, status=Task.Status.OPEN).exclude(handoff_key=""))
        steps = _project_steps(project) if project.status == Project.Status.ACTIVE else []
        return _reconcile(project, steps, open_tasks)
    finally:
        _busy.on = False


def sync_tender(tender):
    if getattr(_busy, "on", False):
        return 0
    _busy.on = True
    try:
        mine = [t for t in Task.objects.filter(project__isnull=True, status=Task.Status.OPEN)
                if t.handoff_key.endswith(f":{tender.pk}") and t.handoff_key.startswith("tender_")]
        return _reconcile(None, _tender_steps(tender), mine)
    finally:
        _busy.on = False


@job("handoff_sync", every_seconds=300)
def sync_all():
    from tenders.models import Tender

    n = sum(sync_project(p) for p in Project.objects.all())
    n += sum(sync_tender(t) for t in Tender.objects.all())
    return f"{n} new step(s) handed over"

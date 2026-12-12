"""Recurring tasks from templates, overdue flags, and what completes a task."""
import datetime

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.activity import log, notify
from core.constants import Role
from core.models import Project
from core.perms import firm_admins
from core.registries import TASK_CONDITIONS, job
from core.workflow import members
from files.models import StoredFile
from procurement.models import PurchaseOrder

from .models import DeliveryScheduleItem, Task, TaskTemplate

K = TaskTemplate.Kind

TASK_CONDITIONS.setdefault(K.CLIENT_PAYMENT, lambda p: not p.client_paid_in_full)
TASK_CONDITIONS.setdefault(K.CARE_REVIEW, lambda p: bool(p.maintenance_until and p.maintenance_until >= timezone.localdate()))


def _at(day, t):
    return timezone.make_aware(datetime.datetime.combine(day, t))


def generate_tasks(today=None):
    """Create today's/this week's tasks. Safe to run any number of times (one task per period)."""
    today = today or timezone.localdate()
    created = cancelled = 0
    for tpl in TaskTemplate.objects.filter(active=True):
        projects = Project.objects.filter(status=Project.Status.ACTIVE, phases__number=tpl.project_phase,
                                          phases__status="active")
        for p in projects:
            ok = TASK_CONDITIONS.get(tpl.kind, lambda _p: True)(p)
            if not ok:
                cancelled += Task.objects.filter(template=tpl, project=p, status=Task.Status.OPEN).update(
                    status=Task.Status.CANCELLED)
                continue
            people = list(members(p, tpl.role)) or list(members(p, Role.PROJECT_MANAGER))
            for slot in _slots(tpl, p, today):
                for u in people:
                    _, new = Task.objects.get_or_create(
                        template=tpl, project=p, assignee=u, period_key=slot["key"],
                        defaults={"role": tpl.role, "kind": tpl.kind, "title": slot["title"],
                                  "description": tpl.description, "due_at": slot["due"],
                                  "schedule_item": slot.get("item")})
                    created += new
    return f"{created} created, {cancelled} cancelled"


def _slots(tpl, project, today):
    if tpl.kind == K.MATERIAL_PROOF:
        for item in DeliveryScheduleItem.objects.filter(project=project, due_date__lte=today):
            if item.received < item.quantity:
                yield {"key": f"item-{item.pk}", "item": item, "due": _at(item.due_date, tpl.due_time),
                       "title": f"{tpl.name}: {item.description}"}
        return
    if tpl.frequency == TaskTemplate.Frequency.DAILY:
        yield {"key": today.isoformat(), "due": _at(today, tpl.due_time), "title": f"{tpl.name} ({today:%d/%m})"}
    elif tpl.frequency == TaskTemplate.Frequency.WEEKLY:
        monday = today - datetime.timedelta(days=today.weekday())
        y, w, _ = today.isocalendar()
        due_day = monday + datetime.timedelta(days=tpl.weekday)
        yield {"key": f"{y}-W{w:02d}", "due": _at(due_day, tpl.due_time),
               "title": f"{tpl.name} (week of {monday:%d/%m})"}
    else:
        yield {"key": "once", "due": _at(today + datetime.timedelta(days=7), tpl.due_time), "title": tpl.name}


def flag_overdue(now=None):
    """Open tasks past their due time become issues the admin sees."""
    now = now or timezone.now()
    late = list(Task.objects.filter(status=Task.Status.OPEN, flagged=False, due_at__lt=now).select_related("project", "assignee"))
    for t in late:
        t.flagged, t.flagged_at = True, now
        t.save(update_fields=["flagged", "flagged_at"])
        watchers = list(firm_admins()) + (list(members(t.project, Role.PROJECT_MANAGER)) if t.project else [])
        if t.assigned_by:
            watchers.append(t.assigned_by)
        notify(watchers, f"Issue: {t.where} task not done on time: {t.title} ({t.assignee})", t.get_absolute_url(),
               t.project)
    return f"{len(late)} flagged"


@job("generate_tasks", every_seconds=300)
def _gen_job():
    return generate_tasks()


@job("flag_overdue", every_seconds=300)
def _flag_job():
    return flag_overdue()


def complete(task, user, note=""):
    task.status, task.done_at, task.done_by = Task.Status.DONE, timezone.now(), user
    if note:
        task.note = note
    task.save()
    log(user, f"completed task: {task.title}", task, project=task.project)
    if task.assigned_by_id and task.assigned_by_id != getattr(user, "pk", None):
        notify([task.assigned_by], f"Done: {task.title} ({task.assignee})", task.get_absolute_url(), task.project, user)


def has_files(obj, kinds=None):
    files = StoredFile.on(obj)
    return any(f.kind in kinds for f in files) if kinds else files.exists()


@transaction.atomic
def confirm_receipt(receipt, user):
    """Receipt with proof photos: count it, update the order, finish the proof task."""
    receipt.confirmed = True
    receipt.save(update_fields=["confirmed"])
    po = receipt.po_line.po if receipt.po_line else None
    if po and po.status not in (PurchaseOrder.Status.CANCELLED,):
        lines = list(po.lines.all())
        got = {ln.pk: ln.receipts.filter(confirmed=True).aggregate(q=Sum("quantity"))["q"] or 0 for ln in lines}
        po.status = (PurchaseOrder.Status.DELIVERED if all(got[ln.pk] >= ln.quantity for ln in lines)
                     else PurchaseOrder.Status.PART_DELIVERED)
        po.save(update_fields=["status"])
    if receipt.schedule_item:
        for t in Task.objects.filter(schedule_item=receipt.schedule_item, status=Task.Status.OPEN):
            complete(t, user, f"Delivery logged: {receipt}")
    log(user, "logged material received with proof", receipt, project=receipt.project)
    notify(members(receipt.project, Role.PROCUREMENT),
           f"{receipt.project.code}: received {receipt}{'' if receipt.condition == 'ok' else ' (' + receipt.get_condition_display().lower() + ')'}",
           receipt.get_absolute_url(), receipt.project, user)

import subprocess
import tempfile
from pathlib import Path

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.activity import form_changes, log, notify
from core.constants import Role
from core.forms import BootstrapMixin, DateInput
from core.models import Approval, Project
from core.perms import firm_admins, visible_projects
from core.views import form_page
from core.workflow import acts_as, approvers, can_approve, get_project, members, record_approval, set_phases
from execution.models import Task
from execution.services import complete
from files.models import StoredFile

from . import report
from .models import CareItem, HandoffReport

S = HandoffReport.Status


class CareForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = CareItem
        fields = ["kind", "title", "description", "reported_on", "due_date", "status", "resolution", "resolved_on"]
        widgets = {"reported_on": DateInput(), "due_date": DateInput(), "resolved_on": DateInput()}


def _roles(u, p):
    return {"exe": acts_as(u, p, Role.EXECUTION), "ccm": acts_as(u, p, Role.CLOSEOUT),
            "pm": acts_as(u, p, Role.PROJECT_MANAGER), "admin": u.is_firm_admin}


@login_required
def handoff(request, pk):
    u = request.user
    p = get_project(u, pk)
    r = HandoffReport.objects.filter(project=p).first()
    roles = _roles(u, p)
    return render(request, "closeout/handoff.html", {
        "p": p, "nav": "handoff", "r": r, "d": r.data if r else None, "S": S, **roles,
        "can_start": roles["exe"] and not r and p.phases.filter(number=7, status="active").exists(),
        "can_approve": r is not None and r.status == S.VERIFIED and can_approve(u, p, r.submitted_by),
        "final_pdf": StoredFile.on(r, tag="final").first() if r else None,
        "approvals": Approval.for_object(r).select_related("by") if r else [],
        "care": p.care_items.all(), "can_care": roles["ccm"],
        "can_close": (roles["pm"] or roles["admin"]) and r is not None and r.status == S.APPROVED and p.status == Project.Status.ACTIVE,
        "open_care": p.care_items.exclude(status__in=["resolved", "closed"]).count(),
    })


def _report(request, pk):
    p = get_project(request.user, pk)
    return p, get_object_or_404(HandoffReport, project=p)


@login_required
@require_POST
def handoff_start(request, pk):
    u = request.user
    p = get_project(u, pk)
    if not acts_as(u, p, Role.EXECUTION):
        raise PermissionDenied
    r, created = HandoffReport.objects.get_or_create(project=p, defaults={"data": report.build(p)})
    if not created and r.status == S.DRAFT:
        r.data, r.generated_at = report.build(p), timezone.now()
        r.save(update_fields=["data", "generated_at"])
    log(u, "generated the handoff report" if created else "refreshed the handoff report data", r, project=p)
    return redirect("handoff", pk=p.pk)


@login_required
@require_POST
def handoff_action(request, pk):
    u = request.user
    p, r = _report(request, pk)
    action = request.POST.get("action")
    comment = request.POST.get("comment", "").strip()
    roles = _roles(u, p)
    with transaction.atomic():
        if action == "notes" and roles["exe"] and r.status == S.DRAFT:
            r.exec_notes = comment
            msg = "edited handoff notes"
        elif action == "submit" and roles["exe"] and r.status == S.DRAFT:
            r.data, r.generated_at = report.build(p), timezone.now()
            r.status, r.submitted_by, r.submitted_at, r.exec_notes = S.SUBMITTED, u, timezone.now(), comment or r.exec_notes
            set_phases(p, done=(7,), active=(8,))
            notify(list(members(p, Role.CLOSEOUT, Role.PROJECT_MANAGER)) + list(firm_admins()),
                   f"{p.code}: handoff reported. The report is waiting for verification.", r.get_absolute_url(), p, u)
            msg = "reported the handoff"
        elif action == "verify" and roles["ccm"] and r.status == S.SUBMITTED:
            r.status, r.verified_by, r.verified_at, r.ccm_notes = S.VERIFIED, u, timezone.now(), comment
            for t in Task.objects.filter(project=p, kind="verify_handoff", status="open", assignee=u):
                complete(t, u, "Handoff report verified")
            notify(approvers(p), f"{p.code}: handoff report verified, needs your approval.", r.get_absolute_url(), p, u)
            msg = "verified the handoff report"
        elif action == "approve" and r.status == S.VERIFIED and can_approve(u, p, r.submitted_by):
            record_approval(r, u, True, comment)
            r.status, r.approved_at = S.APPROVED, timezone.now()
            set_phases(p, done=(6, 7))
            msg = "approved the handoff report (final)"
            notify(list(firm_admins()) + list(members(p, Role.EXECUTION, Role.CLOSEOUT, Role.PROJECT_MANAGER)),
                   f"{p.code}: handoff report approved. Final report received.", r.get_absolute_url(), p, u)
        elif action == "return" and r.status in (S.SUBMITTED, S.VERIFIED) and (
                roles["ccm"] or can_approve(u, p, r.submitted_by)):
            if not comment:
                messages.error(request, "Say what needs fixing.")
                return redirect("handoff", pk=p.pk)
            if r.status == S.VERIFIED:
                record_approval(r, u, False, comment)
            r.status, r.return_comment = S.DRAFT, comment
            set_phases(p, active=(7,))
            notify(members(p, Role.EXECUTION), f"{p.code}: handoff report sent back: {comment}", r.get_absolute_url(), p, u)
            msg = "sent the handoff report back"
        else:
            raise PermissionDenied
        r.save()
        log(u, msg, r, project=p)
    if action == "approve":
        _make_pdf(request, r)
    return redirect("handoff", pk=p.pk)


def _make_pdf(request, r):
    """Final PDF via LibreOffice, stored on the report as a normal versioned file."""
    from files.services import attach_generated

    html = render_to_string("closeout/report_print.html", {"r": r, "d": r.data, "p": r.project, "standalone": True})
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "handoff.html"
            src.write_text(html, encoding="utf-8")
            subprocess.run([settings.SOFFICE_PATH, f"-env:UserInstallation={(Path(tmp) / 'lo').as_uri()}", "--headless",
                            "--convert-to", "pdf:writer_web_pdf_Export", "--outdir", tmp, str(src)],
                           capture_output=True, timeout=120)
            pdf = Path(tmp) / "handoff.pdf"
            if not pdf.exists():
                raise RuntimeError("LibreOffice made no PDF")
            attach_generated(r, pdf, f"Handoff report {r.project.code}.pdf", request.user, tag="final")
    except Exception as e:  # the approval stands; the printable page is still there
        messages.warning(request, f"Approved. The PDF could not be made ({e}); use Print on the report page.")


@login_required
def handoff_print(request, pk):
    p, r = _report(request, pk)
    return render(request, "closeout/report_print.html", {"r": r, "d": r.data, "p": p})


@login_required
def handoff_excel(request, pk):
    import openpyxl

    p, r = _report(request, pk)
    d = r.data
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    for k, v in d["project"].items():
        ws.append([k.replace("_", " ").title(), v])
    ws.append(["Report generated", d["generated_at"]])
    ws.append(["Status", r.get_status_display()])
    sheets = {
        "Team": (["Name", "Role", "From", "To"], [[t["name"], t["role"], t["from"], t["to"]] for t in d["team"]]),
        "Phases": (["#", "Phase", "Status", "Started", "Completed"], [[x["number"], x["name"], x["status"], x["started"], x["completed"]] for x in d["phases"]]),
        "Work phases": (["Phase", "Name", "Target", "Started", "Finished", "Status", "Progress %"],
                        [[w["letter"], w["name"], w["target"], w["started"], w["finished"], w["status"], w["progress"]] for w in d["work_phases"]]),
        "Purchases": (["Vendor", "GSTIN", "Order", "Date", "Item", "Qty", "Unit", "Rate"],
                      [[v["vendor"], v["gstin"], o["number"], o["date"], i["description"], i["qty"], i["unit"], float(i["rate"])]
                       for v in d["purchases"] for o in v["orders"] for i in o["items"]]),
        "Vendors found": (["Vendor", "Found on", "By", "For item"], [[v["name"], v["found_on"], v["found_by"], v["for_item"]] for v in d["vendors_found"]]),
        "Files": (["File", "On", "Versions", "By", "Date"], [[f["name"], f["record"], f["versions"], f["by"], f["date"]] for f in d["files"]]),
    }
    for title, (head, rows) in sheets.items():
        s = wb.create_sheet(title)
        s.append(head)
        for row in rows:
            s.append(row)
    resp = HttpResponse(content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="Handoff-{p.code}.xlsx"'
    wb.save(resp)
    return resp


@login_required
@require_POST
def project_close(request, pk):
    u = request.user
    p, r = _report(request, pk)
    if not ((u.is_firm_admin or acts_as(u, p, Role.PROJECT_MANAGER)) and r.status == S.APPROVED):
        raise PermissionDenied
    p.status = Project.Status.CLOSED
    p.save(update_fields=["status"])
    set_phases(p, done=(8,))
    log(u, "closed the project", p)
    notify(members(p), f"{p.code} is closed.", p.get_absolute_url(), p, u)
    return redirect("handoff", pk=p.pk)


@login_required
@require_POST
def maintenance(request, pk):
    u = request.user
    p = get_project(u, pk)
    if not (u.is_firm_admin or acts_as(u, p, Role.PROJECT_MANAGER, Role.CLOSEOUT)):
        raise PermissionDenied
    from datetime import date

    try:
        p.maintenance_until = date.fromisoformat(request.POST.get("maintenance_until", ""))
    except ValueError:
        p.maintenance_until = None
    p.save(update_fields=["maintenance_until"])
    log(u, f"set maintenance period until {p.maintenance_until:%d/%m/%Y}" if p.maintenance_until else "cleared maintenance period", p)
    return redirect("handoff", pk=p.pk)


@login_required
def care_form(request, pk=None, project_pk=None):
    u = request.user
    item = get_object_or_404(CareItem, pk=pk, project__in=visible_projects(u)) if pk else None
    p = item.project if item else get_project(u, project_pk)
    can = acts_as(u, p, Role.CLOSEOUT)
    if not item and not can:
        raise PermissionDenied
    form = CareForm(request.POST or None, instance=item)
    if not can:
        for fld in form.fields.values():
            fld.disabled = True
    if request.method == "POST" and can and form.is_valid():
        obj = form.save(commit=False)
        obj.project = p
        if not item:
            obj.created_by = u
        if obj.status in ("resolved", "closed") and not obj.resolved_on:
            obj.resolved_on = timezone.localdate()
        obj.save()
        log(u, "updated client care item" if item else "added client care item", obj, project=p,
            changes=form_changes(form) if item else None)
        return redirect("care_edit", pk=obj.pk)
    return render(request, "closeout/care_form.html", {"form": form, "item": item, "p": p, "nav": "handoff", "can": can})

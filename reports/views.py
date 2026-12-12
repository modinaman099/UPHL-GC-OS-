import datetime
import re
import tempfile
import zipfile
from decimal import Decimal
from io import BytesIO

import openpyxl
from django.apps import apps
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from openpyxl.styles import Font

from core.activity import log
from core.perms import admin_required, visible_projects

from .builders import REPORTS, F

# Excel has no lakh/crore grouping setting, so the format switches by size: ₹1,23,45,678.00
INR_FORMAT = '[>=10000000]"₹"##\\,##\\,##\\,##0.00;[>=100000]"₹"##\\,##\\,##0.00;"₹"##,##0.00'


@login_required
def report_index(request):
    return render(request, "reports/index.html", {"reports": [(k, v[0]) for k, v in REPORTS.items()]})


@login_required
def report_view(request, slug):
    if slug not in REPORTS:
        raise Http404
    f = F(request.user, request.GET)
    t = REPORTS[slug][1](f)
    if request.GET.get("export") == "xlsx":
        log(request.user, f"exported report: {t['title']}")
        return _xlsx(t, f"{slug}-{timezone.localdate():%Y%m%d}.xlsx")
    return render(request, "reports/report.html", {
        "t": t, "slug": slug, "g": request.GET, "projects": visible_projects(request.user).order_by("code"),
        "query": request.GET.urlencode(), "reports": [(k, v[0]) for k, v in REPORTS.items()],
    })


def _sheet_title(text):
    return re.sub(r"[\\/*?:\[\]]", "-", text)[:31]  # characters Excel refuses in sheet names


def _xlsx(t, filename):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = _sheet_title(t["title"])
    cols = [c for c in t["columns"] if c]
    ws.append(cols)
    for c in ws[1]:
        c.font = Font(bold=True)
    for row in t["rows"]:
        ws.append([float(v) if isinstance(v, Decimal) else v for v in row[:len(cols)]])
    for i in t["money"]:
        for (cell,) in ws.iter_rows(min_row=2, min_col=i + 1, max_col=i + 1):
            cell.number_format = INR_FORMAT
    for title, items in t["summary"]:
        s = wb.create_sheet(_sheet_title(title))
        for k, v in items:
            s.append([k, v])
    for col in ws.columns:
        ws.column_dimensions[col[0].column_letter].width = min(50, max(10, *(len(str(c.value or "")) + 2 for c in col)))
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    return resp


# ---------- full data export ----------

OUR_APPS = ["core", "files", "tenders", "planning", "procurement", "finance", "execution", "closeout", "snags", "workrequests"]
SKIP_FIELDS = {"password"}


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, Decimal):
        return float(v)
    if isinstance(v, datetime.datetime):
        return timezone.localtime(v).replace(tzinfo=None) if timezone.is_aware(v) else v
    if isinstance(v, (dict, list)):
        import json

        return json.dumps(v, ensure_ascii=False, default=str)[:32000]
    return v if isinstance(v, (int, float, datetime.date, bool)) else str(v)


def build_export(path):
    """One Excel workbook per app (one sheet per table) plus a files manifest, zipped."""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for label in OUR_APPS:
            wb = openpyxl.Workbook()
            wb.remove(wb.active)
            for model in apps.get_app_config(label).get_models():
                fields = [fld for fld in model._meta.concrete_fields if fld.name not in SKIP_FIELDS]
                ws = wb.create_sheet(model._meta.model_name[:31])
                ws.append([fld.attname for fld in fields])
                for obj in model.objects.all().iterator(chunk_size=2000):
                    ws.append([_cell(getattr(obj, fld.attname)) for fld in fields])
            buf = BytesIO()
            wb.save(buf)
            z.writestr(f"{label}.xlsx", buf.getvalue())
        z.writestr("README.txt", "Each .xlsx holds one sheet per table. Files themselves are in object storage; "
                                 "files.xlsx > fileversion lists each version's storage key. "
                                 "Run `manage.py export_data --with-files` on the server to include the files.\n")


@admin_required
def data_export(request):
    if request.method != "POST":
        return render(request, "reports/export.html")
    tmp = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
    tmp.close()
    build_export(tmp.name)
    log(request.user, "exported all firm data")
    return FileResponse(open(tmp.name, "rb"), as_attachment=True,
                        filename=f"firm-data-{timezone.localdate():%Y%m%d}.zip")

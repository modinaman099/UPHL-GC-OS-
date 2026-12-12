"""Turn one file into a preview. Run as `python -m files.convert <kind> <src> <outdir>`.

It runs in its own process so a bad or huge file can be killed on timeout without
touching the database or the web server. Prints {"path", "mime"} as JSON on success.
"""
import csv
import datetime
import io
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

MAX_ROWS, MAX_COLS, MAX_SHEETS = 500, 50, 5
TOOL_TIMEOUT = int(os.environ.get("PREVIEW_TOOL_TIMEOUT", "150"))


def _cell(v):
    if v is None:
        return ""
    if isinstance(v, datetime.datetime):
        return v.strftime("%d/%m/%Y") if v.time() == datetime.time() else v.strftime("%d/%m/%Y %H:%M")
    if isinstance(v, datetime.date):
        return v.strftime("%d/%m/%Y")
    return str(v)


def sheet(src, out):
    if src.suffix.lower() == ".csv":
        raw = src.read_bytes()[: 5 * 1024**2]
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        rows = [r[:MAX_COLS] for r in itertools.islice(csv.reader(io.StringIO(text)), MAX_ROWS)]
        sheets = [{"name": "Sheet 1", "rows": rows}]
    else:
        import openpyxl

        wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
        sheets = [
            {"name": ws.title,
             "rows": [[_cell(v) for v in r] for r in ws.iter_rows(max_row=MAX_ROWS, max_col=MAX_COLS, values_only=True)]}
            for ws in wb.worksheets[:MAX_SHEETS]
        ]
        wb.close()
    for s in sheets:  # drop empty trailing columns, keep the table rectangular
        width = max((len(r) - next((i for i, c in enumerate(reversed(r)) if c != ""), len(r)) for r in s["rows"]), default=0)
        s["rows"] = [(r + [""] * width)[:width] for r in s["rows"]]
    path = out / "preview.json"
    path.write_text(json.dumps({"sheets": sheets, "max_rows": MAX_ROWS, "max_cols": MAX_COLS}))
    return path, "application/json"


def doc(src, out):
    soffice = os.environ.get("SOFFICE_PATH", "soffice")
    profile = (out / "lo-profile").resolve().as_uri()  # private profile: no clash with a running LibreOffice
    subprocess.run(
        [soffice, f"-env:UserInstallation={profile}", "--headless", "--norestore",
         "--convert-to", "pdf", "--outdir", str(out), str(src)],
        capture_output=True, timeout=TOOL_TIMEOUT,
    )
    pdf = out / f"{src.stem}.pdf"
    if not pdf.exists():
        raise RuntimeError("LibreOffice could not convert this file.")
    return pdf, "application/pdf"


def cad(src, out):
    if src.suffix.lower() == ".dwg":
        dxf = out / "converted.dxf"
        subprocess.run([os.environ.get("DWG2DXF_PATH", "dwg2dxf"), "-y", "-o", str(dxf), str(src)],
                       capture_output=True, timeout=TOOL_TIMEOUT)
        if not dxf.exists():
            raise RuntimeError("This DWG version could not be read. Please also upload a PDF print.")
        src = dxf
    from ezdxf import recover
    from ezdxf.addons.drawing import Frontend, RenderContext, config, layout, svg

    drawing, _auditor = recover.readfile(str(src))
    backend = svg.SVGBackend()
    cfg = config.Configuration(background_policy=config.BackgroundPolicy.WHITE,
                               color_policy=config.ColorPolicy.BLACK,
                               lineweight_policy=config.LineweightPolicy.RELATIVE)
    Frontend(RenderContext(drawing), backend, config=cfg).draw_layout(drawing.modelspace())
    page = layout.Page(0, 0, layout.Units.mm, margins=layout.Margins.all(5))
    path = out / "preview.svg"
    # Line widths relative to the drawing size (real mm widths vanish on a metres-wide page).
    settings = layout.Settings(max_stroke_width=0.003, min_stroke_width=0.5)
    path.write_text(backend.get_string(page, settings=settings))
    return path, "image/svg+xml"


CONVERTERS = {"sheet": sheet, "doc": doc, "cad": cad}

if __name__ == "__main__":
    kind, src, out = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3])
    path, mime = CONVERTERS[kind](src, out)
    print(json.dumps({"path": str(path), "mime": mime}))

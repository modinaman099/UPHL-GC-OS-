"""Read a list of quantity from Excel. All rows must be valid, or nothing is imported."""
from decimal import Decimal, InvalidOperation

import openpyxl

HEADERS = ["Code", "Category", "Description", "Specification", "Brand", "Unit", "Quantity", "Kind",
           "Work phase", "HSN/SAC", "Notes"]
FIELDS = ["code", "category", "description", "specification", "brand", "unit", "quantity", "kind",
          "work_phase", "hsn", "notes"]
MAX_ROWS = 5000


def template_workbook():
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "List of quantity"
    ws.append(HEADERS)
    ws.append(["FL-01", "Flooring", "Vitrified tiles 600x600", "Double charged, matt", "Kajaria", "sq ft", 1200,
               "standard", "B", "6907", ""])
    for col, width in zip("ABCDEFGHIJK", [10, 16, 36, 30, 14, 8, 10, 10, 10, 10, 20]):
        ws.column_dimensions[col].width = width
    return wb


def parse(fileobj):
    """Returns (rows as dicts, errors as strings)."""
    try:
        wb = openpyxl.load_workbook(fileobj, read_only=True, data_only=True)
    except Exception:
        return [], ["This file could not be read as Excel."]
    ws = wb.worksheets[0]
    it = ws.iter_rows(values_only=True)
    header = [str(h or "").strip().lower() for h in next(it, [])]
    index = {}
    for field, label in zip(FIELDS, HEADERS):
        if label.lower() in header:
            index[field] = header.index(label.lower())
    missing = [h for f, h in zip(FIELDS, HEADERS) if f in ("description", "unit", "quantity") and f not in index]
    if missing:
        return [], [f"Missing column(s): {', '.join(missing)}. Use the template."]
    rows, errors = [], []
    for n, raw in enumerate(it, start=2):
        if n > MAX_ROWS:
            errors.append(f"More than {MAX_ROWS} rows; split the file.")
            break
        if not any(c not in (None, "") for c in raw):
            continue
        row = {f: ("" if (v := raw[i] if i < len(raw) else None) is None else str(v).strip()) for f, i in index.items()}
        if not row.get("description"):
            errors.append(f"Row {n}: description is empty.")
        if not row.get("unit"):
            errors.append(f"Row {n}: unit is empty.")
        try:
            row["quantity"] = Decimal(row.get("quantity", "").replace(",", ""))
            if row["quantity"] <= 0:
                raise InvalidOperation
        except (InvalidOperation, AttributeError):
            errors.append(f"Row {n}: quantity must be a number above 0.")
        kind = row.get("kind", "").lower()
        row["kind"] = kind if kind in ("standard", "variable") else "variable"
        row["description"] = row.get("description", "")[:300]
        row["work_phase"] = row.get("work_phase", "")[:5].upper()
        row["hsn"] = row.get("hsn", "")[:10]
        rows.append(row)
    return rows, errors

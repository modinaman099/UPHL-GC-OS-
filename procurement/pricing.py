"""Past-price lookup: the same or a close item from the firm's earlier quotes and orders."""
import re

STOP = {"and", "the", "with", "for", "per", "nos"}


def words(text):
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 3 and w not in STOP}


def past_prices(item, limit=10):
    """Rows from other projects whose description shares at least half of this item's words."""
    from .models import POLine, Quote

    mine = words(item.description)
    if not mine:
        return []
    rx = "(" + "|".join(re.escape(w) for w in mine) + ")"
    found = []
    for q in (Quote.objects.exclude(item__project=item.project).filter(item__description__iregex=rx)
              .select_related("item__project", "vendor")[:300]):
        found.append(_row(mine, q.item.description, q.item.unit, q.unit_price_ex_gst, q.seller, q.quoted_on,
                          q.item.project.code, "Quote"))
    for ln in (POLine.objects.exclude(po__project=item.project).filter(description__iregex=rx)
               .select_related("po__vendor", "po__project")[:300]):
        found.append(_row(mine, ln.description, ln.unit, ln.rate, ln.po.vendor.name, ln.po.order_date,
                          ln.po.project.code, f"Order {ln.po.number}"))
    found = [r for r in found if r["score"] >= 0.5]
    for r in found:
        r["approximate"] = r["score"] < 1 or r["unit"].lower() != item.unit.lower()
    found.sort(key=lambda r: (r["score"], r["date"]), reverse=True)
    return found[:limit]


def _row(mine, description, unit, rate, vendor, date, project, source):
    return {"description": description, "unit": unit, "rate": rate, "vendor": vendor, "date": date,
            "project": project, "source": source, "score": len(mine & words(description)) / len(mine)}

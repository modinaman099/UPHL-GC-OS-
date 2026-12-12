from decimal import ROUND_HALF_UP, Decimal


def group_indian(digits):
    """'1234567' -> '12,34,567' (lakh/crore grouping)."""
    if len(digits) <= 3:
        return digits
    head, tail = digits[:-3], digits[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def inr(value, symbol=True):
    if value is None or value == "":
        return ""
    d = Decimal(str(value)).quantize(Decimal("0.01"), ROUND_HALF_UP)
    whole, frac = f"{abs(d):.2f}".split(".")
    return f"{'-' if d < 0 else ''}{'₹' if symbol else ''}{group_indian(whole)}.{frac}"


def inr_short(value):
    """Summary form: ₹1.23 Cr, ₹4.50 L, else full rupees."""
    if value is None or value == "":
        return ""
    d = Decimal(str(value))
    sign, a = ("-" if d < 0 else ""), abs(d)
    if a >= 10**7:
        return f"{sign}₹{a / 10**7:.2f} Cr"
    if a >= 10**5:
        return f"{sign}₹{a / 10**5:.2f} L"
    return inr(d)

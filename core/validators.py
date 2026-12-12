import re

from django.core.exceptions import ValidationError

from .constants import STATES

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def gstin_checksum(first14):
    """Check character of a GSTIN (official mod-36 algorithm)."""
    total = 0
    for i, ch in enumerate(first14):
        product = _CHARS.index(ch) * (2 if i % 2 else 1)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def validate_gstin(value):
    if not value:
        return
    if not GSTIN_RE.match(value):
        raise ValidationError("GSTIN must be 15 characters, like 27AAPFU0939F1ZV.")
    if value[:2] not in STATES:
        raise ValidationError("GSTIN starts with an unknown state code.")
    if gstin_checksum(value[:14]) != value[14]:
        raise ValidationError("GSTIN check digit is wrong. Please re-check the number.")


def validate_pan(value):
    if value and not PAN_RE.match(value):
        raise ValidationError("PAN must be 10 characters, like AAPFU0939F.")


def gstin_consistency_errors(gstin, pan, state, prefix=""):
    """GSTIN contains the PAN (chars 3-12) and the state code (chars 1-2)."""
    errors = {}
    if gstin and pan and gstin[2:12] != pan:
        errors[prefix + "pan"] = "PAN does not match the PAN inside the GSTIN."
    if gstin and state and gstin[:2] != state:
        errors[prefix + "state"] = "State does not match the state code of the GSTIN."
    return errors

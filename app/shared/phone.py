"""Bangladesh mobile phone normalization, validation, and masking."""

from __future__ import annotations

import re

_BN_DIGITS_TRANS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
_STRIP_RE = re.compile(r"[\s\-()]+")
_BD_PHONE_RE = re.compile(r"^01[3-9]\d{8}$")


def normalize_bd_phone(raw: str) -> str:
    """Normalize a Bangladeshi mobile number to canonical 11-digit format (01XXXXXXXXX).

    Accepts Bengali digits, spaces/dashes, +880/880 country prefix, or bare 1XXXXXXXXX.
    Raises ValueError if the input is not a valid BD mobile number.
    """
    if not raw or not isinstance(raw, str):
        raise ValueError("সঠিক মোবাইল নম্বর দিন।")

    cleaned = _STRIP_RE.sub("", raw.translate(_BN_DIGITS_TRANS).strip())

    if cleaned.startswith("+880"):
        cleaned = "0" + cleaned[4:]
    elif cleaned.startswith("880"):
        cleaned = "0" + cleaned[3:]
    elif cleaned.startswith("00880"):
        cleaned = "0" + cleaned[5:]
    elif len(cleaned) == 10 and cleaned.startswith("1"):
        cleaned = "0" + cleaned

    if not _BD_PHONE_RE.match(cleaned):
        raise ValueError("সঠিক ১১ ডিজিটের বাংলাদেশি মোবাইল নম্বর দিন (যেমন: 017XXXXXXXX)।")

    return cleaned


def is_valid_bd_phone(raw: str) -> bool:
    """Return True if raw string represents a valid Bangladeshi mobile number."""
    try:
        normalize_bd_phone(raw)
        return True
    except ValueError:
        return False


def mask_phone(phone: str) -> str:
    """Mask a phone number for public display (e.g. '01712345678' -> '017****5678')."""
    try:
        normalized = normalize_bd_phone(phone)
    except ValueError:
        digits = re.sub(r"\D", "", phone or "")
        if len(digits) < 6:
            return "****"
        return f"{digits[:3]}****{digits[-3:]}"
    return f"{normalized[:3]}****{normalized[-4:]}"

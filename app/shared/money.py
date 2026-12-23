"""Integer-only currency helpers for Bangladeshi Taka (poisha: 1 BDT = 100 poisha)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

POISHA_PER_TAKA = 100


def assert_poisha(amount: int, *, allow_negative: bool = False) -> int:
    """Validate that a monetary amount is strictly an integer (never float)."""
    if isinstance(amount, bool) or not isinstance(amount, int):
        raise TypeError("Monetary amount must be an integer in poisha, never float.")
    if not allow_negative and amount < 0:
        raise ValueError("Monetary amount cannot be negative.")
    return amount


def taka_to_poisha(taka: int | str | Decimal) -> int:
    """Convert a Taka value (int, Decimal, or numeric string) into integer poisha."""
    if isinstance(taka, bool):
        raise TypeError("Boolean is not a valid currency amount.")
    if isinstance(taka, float):
        raise TypeError("Use int, str, or Decimal instead of float for currency conversion.")
    try:
        dec = Decimal(str(taka).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"Invalid taka amount: {taka!r}") from exc
    return int((dec * POISHA_PER_TAKA).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def poisha_to_taka_decimal(poisha: int) -> Decimal:
    """Convert integer poisha to a quantized Decimal in Taka."""
    assert_poisha(poisha, allow_negative=True)
    return (Decimal(poisha) / Decimal(POISHA_PER_TAKA)).quantize(Decimal("0.01"))


def poisha_to_taka_str(poisha: int, *, strip_zero_decimals: bool = True) -> str:
    """Format integer poisha as a Taka numeric string (e.g. '1250' or '1250.50')."""
    dec = poisha_to_taka_decimal(poisha)
    if strip_zero_decimals and dec == dec.to_integral_value():
        return str(int(dec))
    return f"{dec:.2f}"


def format_bdt(poisha: int, *, strip_zero_decimals: bool = True) -> str:
    """Format integer poisha for display with Taka symbol (e.g. '৳1,250')."""
    assert_poisha(poisha, allow_negative=True)
    sign = "-" if poisha < 0 else ""
    abs_dec = poisha_to_taka_decimal(abs(poisha))
    if strip_zero_decimals and abs_dec == abs_dec.to_integral_value():
        return f"{sign}৳{int(abs_dec):,}"
    return f"{sign}৳{abs_dec:,.2f}"

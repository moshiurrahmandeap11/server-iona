"""Enums for the inventory module."""

from __future__ import annotations

from enum import StrEnum


class StockMovementType(StrEnum):
    """Canonical stock movement reasons (plan §18)."""

    RESTOCK = "restock"
    SALE = "sale"
    RESERVE = "reserve"
    RELEASE = "release"
    RETURN = "return"
    ADJUSTMENT = "adjustment"
    DAMAGE = "damage"


MANUAL_ADJUSTMENT_TYPES: frozenset[StockMovementType] = frozenset(
    {
        StockMovementType.RESTOCK,
        StockMovementType.RETURN,
        StockMovementType.ADJUSTMENT,
        StockMovementType.DAMAGE,
    }
)

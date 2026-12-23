"""Enumerations for manual courier shipments."""

from __future__ import annotations

from enum import StrEnum


class ShipmentStatus(StrEnum):
    READY = "ready"
    IN_TRANSIT = "in_transit"
    ON_HOLD = "on_hold"
    DELIVERED = "delivered"
    PARTIAL_DELIVERED = "partial_delivered"
    RETURNED = "returned"

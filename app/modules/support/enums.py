"""Enumerations for the live customer support module."""

from __future__ import annotations

from enum import StrEnum

from app.shared.enums import SupportThreadStatus


class SupportSenderType(StrEnum):
    """Sender role for a support chat message."""

    CUSTOMER = "customer"
    ADMIN = "admin"
    SYSTEM = "system"


__all__ = ["SupportSenderType", "SupportThreadStatus"]

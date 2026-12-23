"""Enumerations for the users module."""

from __future__ import annotations

from enum import StrEnum


class UserStatus(StrEnum):
    """Account lifecycle status."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    DELETED = "deleted"

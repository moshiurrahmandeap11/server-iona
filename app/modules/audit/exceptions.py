"""Domain exceptions for the audit module."""

from __future__ import annotations

from app.core.exceptions import ValidationError


class InvalidAuditFilterError(ValidationError):
    default_code = "INVALID_AUDIT_FILTER"
    default_message = "অডিট লগ ফিল্টারের তথ্য সঠিক নয়।"

"""Domain exceptions for the reports module (Bengali messages, English codes)."""

from __future__ import annotations

from app.core.exceptions import ValidationError


class InvalidReportRangeError(ValidationError):
    default_code = "INVALID_DATE_RANGE"
    default_message = "সঠিক তারিখের সীমা নির্বাচন করুন (সর্বোচ্চ ৩৬৬ দিন)।"

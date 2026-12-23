"""Domain exceptions for the settings module."""

from __future__ import annotations

from app.core.exceptions import ValidationError


class InvalidSettingKeyError(ValidationError):
    default_code = "INVALID_SETTING_KEY"
    default_message = "অবৈধ সেটিং কী প্রদান করা হয়েছে।"


class InvalidSettingValueError(ValidationError):
    default_code = "INVALID_SETTING_VALUE"
    default_message = "সেটিংয়ের মান সঠিক নয়।"

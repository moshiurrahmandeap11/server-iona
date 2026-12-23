"""Domain exceptions for the notifications module."""

from __future__ import annotations

from app.core.exceptions import NotFoundError, ValidationError


class NotificationNotFoundError(NotFoundError):
    default_code = "NOTIFICATION_NOT_FOUND"
    default_message = "নোটিফিকেশনটি পাওয়া যায়নি।"


class NotificationTemplateError(ValidationError):
    default_code = "NOTIFICATION_TEMPLATE_ERROR"
    default_message = "ইমেইল টেমপ্লেটটি রেন্ডার করা যায়নি।"

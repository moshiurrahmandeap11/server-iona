"""Notifications module (Resend email client, Jinja2 templates, admin in-app)."""

from app.modules.notifications.email_client import EmailSendResult, send_email
from app.modules.notifications.service import (
    create_admin_notification,
    list_for_staff,
    mark_all_read,
    mark_read,
    render_email_template,
    send_templated_email,
    unread_count,
)

__all__ = [
    "EmailSendResult",
    "create_admin_notification",
    "list_for_staff",
    "mark_all_read",
    "mark_read",
    "render_email_template",
    "send_email",
    "send_templated_email",
    "unread_count",
]

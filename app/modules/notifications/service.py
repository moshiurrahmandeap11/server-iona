"""Notifications service: Jinja2 email rendering, Resend dispatch, and admin inbox."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, TemplateError, select_autoescape
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.email_client import EmailSendResult, send_email
from app.modules.notifications.exceptions import (
    NotificationNotFoundError,
    NotificationTemplateError,
)
from app.modules.notifications.models import EmailLog, Notification
from app.modules.notifications.repository import NotificationRepository
from app.modules.notifications.schemas import NotificationRead
from app.shared.base_model import utc_now
from app.shared.pagination import Page

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"

_jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
    trim_blocks=True,
    lstrip_blocks=True,
)

_repo = NotificationRepository()


def _normalize_template_name(template: str) -> str:
    cleaned = template.strip()
    if not cleaned:
        raise NotificationTemplateError("টেমপ্লেটের নাম খালি রাখা যাবে না।")
    if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
        raise NotificationTemplateError("অবৈধ টেমপ্লেটের নাম।")
    return cleaned if cleaned.endswith(".html") else f"{cleaned}.html"


def render_email_template(template_name: str, context: dict[str, Any]) -> str:
    """Render a Jinja2 HTML email template with auto-escaping enabled."""
    filename = _normalize_template_name(template_name)
    render_ctx = dict(context)
    if filename == "support_admin_alert.html" and not render_ctx.get("admin_thread_url"):
        thread_id = render_ctx.get("thread_id", "")
        if thread_id:
            render_ctx["admin_thread_url"] = f"https://admin.iona.bd/support/{thread_id}"

    try:
        tmpl = _jinja_env.get_template(filename)
        return tmpl.render(**render_ctx)
    except TemplateError as exc:
        raise NotificationTemplateError(
            f"ইমেইল টেমপ্লেট '{filename}' রেন্ডার করা যায়নি।",
            details={"template": filename, "reason": str(exc)},
        ) from exc


async def send_templated_email(
    session: AsyncSession | None,
    *,
    to_email: str,
    template: str,
    subject: str,
    context: dict[str, Any],
    text: str | None = None,
    from_email: str | None = None,
    reply_to: str | None = None,
) -> tuple[EmailSendResult, EmailLog | None]:
    """Render a template, log to `email_logs`, and send via Resend."""
    template_file = _normalize_template_name(template)
    log_row: EmailLog | None = None

    if session is not None:
        log_row = await _repo.create_email_log(
            session,
            EmailLog(
                to_email=to_email,
                template=template_file,
                subject=subject,
                status="queued",
            ),
        )

    try:
        html = render_email_template(template_file, context)
    except NotificationTemplateError as exc:
        if session is not None and log_row is not None:
            await _repo.update_email_log(
                session,
                log_row,
                status="failed",
                error=str(exc.details or exc.message),
            )
            await session.commit()
        raise

    result = await send_email(
        to=to_email,
        subject=subject,
        html=html,
        text=text,
        from_email=from_email,
        reply_to=reply_to,
    )

    if session is not None and log_row is not None:
        await _repo.update_email_log(
            session,
            log_row,
            status=result.status,
            provider_message_id=result.provider_message_id,
            error=result.error,
        )
        await session.commit()

    return result, log_row


async def create_admin_notification(
    session: AsyncSession,
    *,
    type: str,
    title: str,
    body: str,
    link: str | None = None,
    user_id: uuid.UUID | None = None,
    role_key: str | None = None,
) -> Notification:
    """Create an in-app notification for staff (user_id=None broadcasts to staff)."""
    notification = Notification(
        user_id=user_id,
        role_key=role_key,
        type=type,
        title=title,
        body=body,
        link=link,
    )
    created = await _repo.create(session, notification)
    await session.flush()
    return created


async def list_for_staff(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    role_keys: Sequence[str],
    unread_only: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> Page[NotificationRead]:
    """List paginated in-app notifications visible to the given staff member."""
    offset = (page - 1) * page_size
    rows, total = await _repo.list_for_staff(
        session,
        user_id=user_id,
        role_keys=role_keys,
        unread_only=unread_only,
        offset=offset,
        limit=page_size,
    )
    items = [NotificationRead.model_validate(row) for row in rows]
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def unread_count(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    role_keys: Sequence[str],
) -> int:
    """Return unread notification count visible to the given staff member."""
    return await _repo.unread_count_for_staff(
        session,
        user_id=user_id,
        role_keys=role_keys,
    )


async def mark_read(
    session: AsyncSession,
    notification_id: uuid.UUID,
    *,
    user_id: uuid.UUID,
    role_keys: Sequence[str],
) -> NotificationRead:
    """Mark a single visible notification as read."""
    notification = await _repo.get_visible_by_id(
        session,
        notification_id,
        user_id=user_id,
        role_keys=role_keys,
    )
    if notification is None:
        raise NotificationNotFoundError()
    updated = await _repo.mark_read(session, notification, read_at=utc_now())
    await session.commit()
    return NotificationRead.model_validate(updated)


async def mark_all_read(
    session: AsyncSession,
    *,
    user_id: uuid.UUID,
    role_keys: Sequence[str],
) -> int:
    """Mark all visible unread notifications for a staff member as read."""
    count = await _repo.mark_all_read_for_staff(
        session,
        user_id=user_id,
        role_keys=role_keys,
        read_at=utc_now(),
    )
    await session.commit()
    return count

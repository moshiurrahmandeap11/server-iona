"""Async Resend email client wrapper with retries and dev fallback."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, cast

import resend
from tenacity import retry, stop_after_attempt, wait_exponential

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class EmailSendResult:
    """Outcome of a transactional email send attempt."""

    success: bool
    status: str  # "sent" | "failed"
    provider_message_id: str | None = None
    dry_run: bool = False
    error: str | None = None


def _extract_message_id(response: object) -> str | None:
    if isinstance(response, dict):
        msg_id = response.get("id")
        return str(msg_id) if msg_id else None
    msg_id = getattr(response, "id", None)
    return str(msg_id) if msg_id else None


def _send_via_resend_sync(payload: dict[str, Any], api_key: str) -> object:
    resend.api_key = api_key
    return resend.Emails.send(cast(Any, payload))


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, min=0.5, max=4),
    reraise=True,
)
async def _dispatch_with_retry(payload: dict[str, Any], api_key: str) -> object:
    return await asyncio.to_thread(_send_via_resend_sync, payload, api_key)


async def send_email(
    *,
    to: str | list[str],
    subject: str,
    html: str,
    text: str | None = None,
    from_email: str | None = None,
    reply_to: str | None = None,
) -> EmailSendResult:
    """Send an email via Resend using `settings.EMAIL_FROM`.

    Falls back to structured logging in development/test when `RESEND_API_KEY` is empty.
    """
    recipients = [to] if isinstance(to, str) else list(to)
    sender = (from_email or settings.EMAIL_FROM).strip()
    api_key = settings.RESEND_API_KEY.strip()

    if not api_key:
        logger.info(
            "email_dev_fallback",
            to=recipients,
            sender=sender,
            subject=subject,
            has_text=bool(text),
        )
        return EmailSendResult(
            success=True,
            status="sent",
            provider_message_id=None,
            dry_run=True,
        )

    payload: dict[str, Any] = {
        "from": sender,
        "to": recipients,
        "subject": subject,
        "html": html,
    }
    if text:
        payload["text"] = text
    if reply_to:
        payload["reply_to"] = reply_to

    try:
        response = await _dispatch_with_retry(payload, api_key)
        provider_id = _extract_message_id(response)
        logger.info(
            "email_sent",
            to=recipients,
            sender=sender,
            subject=subject,
            provider_message_id=provider_id,
        )
        return EmailSendResult(
            success=True,
            status="sent",
            provider_message_id=provider_id,
            dry_run=False,
        )
    except Exception as exc:
        logger.warning(
            "email_send_failed",
            to=recipients,
            sender=sender,
            subject=subject,
            error=str(exc),
        )
        return EmailSendResult(
            success=False,
            status="failed",
            provider_message_id=None,
            dry_run=False,
            error=str(exc),
        )

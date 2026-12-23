"""Append-only audit logging service with sensitive key redaction."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.exceptions import InvalidAuditFilterError
from app.modules.audit.models import AuditLog
from app.modules.audit.repository import AuditRepository
from app.modules.audit.schemas import AuditLogRead
from app.shared.pagination import Page

_REDACTED = "[REDACTED]"
_MAX_USER_AGENT_LEN = 1000

_SENSITIVE_EXACT_KEYS = frozenset(
    {
        "password",
        "passwd",
        "pwd",
        "password_hash",
        "new_password",
        "current_password",
        "secret",
        "jwt_secret",
        "client_secret",
        "cloudinary_api_secret",
        "google_client_secret",
        "token",
        "access_token",
        "refresh_token",
        "refresh_token_hash",
        "token_hash",
        "auth_token",
        "csrf_token",
        "x-csrf-token",
        "api_key",
        "apikey",
        "resend_api_key",
        "gemini_api_key",
        "authorization",
        "cookie",
        "set-cookie",
        "private_key",
        "database_url",
        "credential",
        "credentials",
    }
)

_SENSITIVE_SUBSTRINGS = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "private_key",
    "authorization",
    "cookie",
    "credential",
)

_repo = AuditRepository()


def _is_sensitive_key(key: str) -> bool:
    lower = key.strip().lower()
    if lower in _SENSITIVE_EXACT_KEYS:
        return True
    return any(part in lower for part in _SENSITIVE_SUBSTRINGS)


def redact_sensitive_data(value: Any) -> Any:
    """Recursively redact sensitive keys (passwords, tokens, API keys, secrets)."""
    if isinstance(value, dict):
        return {
            str(k): (_REDACTED if _is_sensitive_key(str(k)) else redact_sensitive_data(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [redact_sensitive_data(item) for item in value]
    if isinstance(value, tuple):
        return [redact_sensitive_data(item) for item in value]
    return value


def _redact_snapshot(snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    redacted = redact_sensitive_data(snapshot)
    return redacted if isinstance(redacted, dict) else {"value": redacted}


async def record_audit(
    session: AsyncSession,
    actor_id: uuid.UUID | None,
    action: str,
    entity_type: str,
    entity_id: str | uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> AuditLog:
    """Append an audit log entry with sensitive fields redacted.

    Flushes to the current transaction without committing so callers can keep
    business writes and audit entries atomic.
    """
    safe_ua = user_agent[:_MAX_USER_AGENT_LEN] if user_agent else None
    entry = AuditLog(
        actor_id=actor_id,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id) if entity_id is not None else None,
        before=_redact_snapshot(before),
        after=_redact_snapshot(after),
        ip_address=ip_address[:64] if ip_address else None,
        user_agent=safe_ua,
    )
    return await _repo.create(session, entry)


async def list_audit_logs(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[AuditLogRead]:
    """List paginated audit logs with optional filters."""
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidAuditFilterError(
            "শুরুর তারিখ শেষের তারিখের পরে হতে পারবে না।",
        )
    offset = (page - 1) * page_size
    rows, total = await _repo.list_logs(
        session,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        date_from=date_from,
        date_to=date_to,
        offset=offset,
        limit=page_size,
    )
    items = [AuditLogRead.model_validate(row) for row in rows]
    return Page.create(items=items, total=total, page=page, page_size=page_size)

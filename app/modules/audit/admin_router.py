"""Read-only admin router for append-only audit logs."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.audit.schemas import AuditLogRead
from app.modules.audit.service import list_audit_logs
from app.shared.pagination import Page

router = APIRouter(prefix="/admin/audit-logs", tags=["admin-audit"])


@router.get(
    "",
    response_model=Page[AuditLogRead],
    operation_id="admin_list_audit_logs",
    summary="List append-only audit logs",
)
async def admin_list_audit_logs(
    actor_id: uuid.UUID | None = Query(default=None),
    entity_type: str | None = Query(default=None, max_length=80),
    entity_id: str | None = Query(default=None, max_length=120),
    action: str | None = Query(default=None, max_length=120),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _current_user: CurrentUser = Depends(require_permission("audit:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[AuditLogRead]:
    return await list_audit_logs(
        session,
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        date_from=date_from,
        date_to=date_to,
        page=page,
        page_size=page_size,
    )

"""Repository for in-app notifications and email_logs."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.notifications.models import EmailLog, Notification


def _staff_visibility_clause(user_id: uuid.UUID, role_keys: Sequence[str]):
    """Build SQL visibility filter for a staff member's inbox.

    A notification is visible if:
    - it is targeted directly to `user_id`, OR
    - it is a broadcast (`user_id IS NULL`) with no `role_key`, OR
    - it is a broadcast (`user_id IS NULL`) matching one of the staff member's roles.
    """
    if role_keys:
        broadcast = and_(
            col(Notification.user_id).is_(None),
            or_(
                col(Notification.role_key).is_(None),
                col(Notification.role_key).in_(list(role_keys)),
            ),
        )
    else:
        broadcast = and_(
            col(Notification.user_id).is_(None),
            col(Notification.role_key).is_(None),
        )
    return or_(col(Notification.user_id) == user_id, broadcast)


class NotificationRepository:
    """Data access layer for `notifications` and `email_logs`."""

    async def create(self, session: AsyncSession, notification: Notification) -> Notification:
        session.add(notification)
        await session.flush()
        return notification

    async def list_for_staff(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        role_keys: Sequence[str],
        unread_only: bool = False,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[Notification], int]:
        visibility = _staff_visibility_clause(user_id, role_keys)
        conditions = [visibility]
        if unread_only:
            conditions.append(col(Notification.read_at).is_(None))

        count_stmt = select(func.count()).select_from(Notification).where(*conditions)
        data_stmt = (
            select(Notification)
            .where(*conditions)
            .order_by(col(Notification.created_at).desc())
            .offset(offset)
            .limit(limit)
        )
        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(data_stmt)).scalars().all())
        return rows, total

    async def unread_count_for_staff(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        role_keys: Sequence[str],
    ) -> int:
        visibility = _staff_visibility_clause(user_id, role_keys)
        stmt = (
            select(func.count())
            .select_from(Notification)
            .where(visibility, col(Notification.read_at).is_(None))
        )
        return int((await session.execute(stmt)).scalar_one())

    async def get_visible_by_id(
        self,
        session: AsyncSession,
        notification_id: uuid.UUID,
        *,
        user_id: uuid.UUID,
        role_keys: Sequence[str],
    ) -> Notification | None:
        visibility = _staff_visibility_clause(user_id, role_keys)
        stmt = select(Notification).where(col(Notification.id) == notification_id, visibility)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def mark_read(
        self,
        session: AsyncSession,
        notification: Notification,
        *,
        read_at: datetime,
    ) -> Notification:
        if notification.read_at is None:
            notification.read_at = read_at
            session.add(notification)
            await session.flush()
        return notification

    async def mark_all_read_for_staff(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        role_keys: Sequence[str],
        read_at: datetime,
    ) -> int:
        visibility = _staff_visibility_clause(user_id, role_keys)
        stmt = (
            update(Notification)
            .where(visibility, col(Notification.read_at).is_(None))
            .values(read_at=read_at)
        )
        result = await session.execute(stmt)
        await session.flush()
        return int(result.rowcount or 0)  # type: ignore[attr-defined]

    async def create_email_log(self, session: AsyncSession, log: EmailLog) -> EmailLog:
        session.add(log)
        await session.flush()
        return log

    async def update_email_log(
        self,
        session: AsyncSession,
        log: EmailLog,
        *,
        status: str,
        provider_message_id: str | None = None,
        error: str | None = None,
    ) -> EmailLog:
        log.status = status
        log.provider_message_id = provider_message_id
        log.error = error
        session.add(log)
        await session.flush()
        return log

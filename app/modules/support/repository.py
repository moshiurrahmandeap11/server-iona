"""Async database repository for live customer support."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.support.enums import SupportThreadStatus
from app.modules.support.models import SupportMessage, SupportThread


class SupportRepository:
    """Async SQLAlchemy repository for `support_threads` and `support_messages`."""

    async def create_thread(self, session: AsyncSession, thread: SupportThread) -> SupportThread:
        session.add(thread)
        await session.flush()
        await session.refresh(thread)
        return thread

    async def create_message(
        self, session: AsyncSession, message: SupportMessage
    ) -> SupportMessage:
        session.add(message)
        await session.flush()
        await session.refresh(message)
        return message

    async def get_thread_by_id(
        self, session: AsyncSession, thread_id: uuid.UUID
    ) -> SupportThread | None:
        return await session.get(SupportThread, thread_id)

    async def get_messages_for_thread(
        self, session: AsyncSession, thread_id: uuid.UUID
    ) -> list[SupportMessage]:
        stmt = (
            sa.select(SupportMessage)
            .where(col(SupportMessage.thread_id) == thread_id)
            .order_by(col(SupportMessage.created_at).asc(), col(SupportMessage.id).asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def list_customer_threads(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID | None,
        guest_token_hash: str | None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[SupportThread], int]:
        owner_clauses: list[sa.ColumnElement[bool]] = []
        if user_id is not None:
            owner_clauses.append(col(SupportThread.user_id) == user_id)
        if guest_token_hash:
            owner_clauses.append(
                sa.and_(
                    col(SupportThread.user_id).is_(None),
                    col(SupportThread.guest_token_hash) == guest_token_hash,
                )
            )
        if not owner_clauses:
            return [], 0

        where_clause = sa.or_(*owner_clauses)
        count_stmt = sa.select(sa.func.count()).select_from(SupportThread).where(where_clause)
        total = int((await session.execute(count_stmt)).scalar_one())

        items_stmt = (
            sa.select(SupportThread)
            .where(where_clause)
            .order_by(col(SupportThread.last_message_at).desc(), col(SupportThread.id).desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total

    async def list_admin_threads(
        self,
        session: AsyncSession,
        *,
        status: SupportThreadStatus | None = None,
        assigned_to: uuid.UUID | None = None,
        unassigned_only: bool = False,
        search: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[SupportThread], int]:
        conditions: list[sa.ColumnElement[bool]] = []
        if status is not None:
            conditions.append(col(SupportThread.status) == status.value)
        if assigned_to is not None:
            conditions.append(col(SupportThread.assigned_to) == assigned_to)
        elif unassigned_only:
            conditions.append(col(SupportThread.assigned_to).is_(None))
        if search and search.strip():
            pattern = f"%{search.strip()}%"
            conditions.append(
                sa.or_(
                    col(SupportThread.customer_name).ilike(pattern),
                    col(SupportThread.customer_phone).ilike(pattern),
                    col(SupportThread.customer_email).ilike(pattern),
                    col(SupportThread.subject).ilike(pattern),
                    col(SupportThread.order_number).ilike(pattern),
                )
            )

        count_stmt = sa.select(sa.func.count()).select_from(SupportThread)
        items_stmt = sa.select(SupportThread)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            items_stmt = items_stmt.where(*conditions)

        total = int((await session.execute(count_stmt)).scalar_one())
        items_stmt = (
            items_stmt.order_by(
                col(SupportThread.unread_by_admin).desc(),
                col(SupportThread.last_message_at).desc(),
            )
            .offset(offset)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total

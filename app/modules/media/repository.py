"""Database repository for the media module."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.media.models import MediaFile


class MediaRepository:
    """Async SQLAlchemy repository for `media_files`."""

    async def create(self, session: AsyncSession, media: MediaFile) -> MediaFile:
        session.add(media)
        await session.flush()
        await session.refresh(media)
        return media

    async def get_by_id(self, session: AsyncSession, media_id: uuid.UUID) -> MediaFile | None:
        return await session.get(MediaFile, media_id)

    async def get_by_ids(
        self, session: AsyncSession, media_ids: Sequence[uuid.UUID]
    ) -> list[MediaFile]:
        if not media_ids:
            return []
        stmt = sa.select(MediaFile).where(col(MediaFile.id).in_(list(media_ids)))
        result = await session.execute(stmt)
        return list(result.scalars().all())

    async def get_by_public_id(
        self, session: AsyncSession, public_id: str
    ) -> MediaFile | None:
        stmt = sa.select(MediaFile).where(col(MediaFile.public_id) == public_id)
        result = await session.execute(stmt)
        return result.scalar_one_or_none()

    async def list_media(
        self,
        session: AsyncSession,
        *,
        folder: str | None = None,
        search: str | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[MediaFile], int]:
        conditions: list[sa.ColumnElement[bool]] = []
        if folder:
            conditions.append(col(MediaFile.folder) == folder)
        if search:
            pattern = f"%{search.strip()}%"
            conditions.append(
                sa.or_(
                    col(MediaFile.public_id).ilike(pattern),
                    col(MediaFile.alt_text).ilike(pattern),
                )
            )

        count_stmt = sa.select(sa.func.count()).select_from(MediaFile)
        items_stmt = sa.select(MediaFile)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            items_stmt = items_stmt.where(*conditions)

        total = int((await session.execute(count_stmt)).scalar_one())
        items_stmt = (
            items_stmt.order_by(col(MediaFile.created_at).desc(), col(MediaFile.id).desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total

    async def delete(self, session: AsyncSession, media: MediaFile) -> None:
        await session.delete(media)
        await session.flush()

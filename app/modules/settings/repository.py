"""Database repository for site_settings."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.settings.models import SiteSetting
from app.shared.base_model import utc_now


class SettingsRepository:
    """Data access layer for `site_settings`."""

    async def list_all(self, session: AsyncSession) -> list[SiteSetting]:
        result = await session.execute(select(SiteSetting).order_by(SiteSetting.key))
        return list(result.scalars().all())

    async def get_by_key(self, session: AsyncSession, key: str) -> SiteSetting | None:
        return await session.get(SiteSetting, key)

    async def upsert_many(
        self,
        session: AsyncSession,
        values: dict[str, Any],
        *,
        updated_by: uuid.UUID | None = None,
    ) -> list[SiteSetting]:
        now = utc_now()
        updated_rows: list[SiteSetting] = []
        for key, value in values.items():
            existing = await session.get(SiteSetting, key)
            if existing is None:
                row = SiteSetting(
                    key=key,
                    value=value,
                    updated_by=updated_by,
                    updated_at=now,
                )
                session.add(row)
                updated_rows.append(row)
            else:
                existing.value = value
                existing.updated_by = updated_by
                existing.updated_at = now
                session.add(existing)
                updated_rows.append(existing)
        await session.flush()
        return updated_rows

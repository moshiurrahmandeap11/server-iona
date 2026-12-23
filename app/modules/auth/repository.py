"""Database repository for auth sessions, OAuth accounts, and one-time auth tokens."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.auth.models import AuthToken, OAuthAccount, Session


async def get_session_by_hash(
    session: AsyncSession, refresh_token_hash: str
) -> Session | None:
    stmt = select(Session).where(col(Session.refresh_token_hash) == refresh_token_hash)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_user_session_by_id(
    session: AsyncSession, session_id: UUID, user_id: UUID
) -> Session | None:
    stmt = select(Session).where(col(Session.id) == session_id, col(Session.user_id) == user_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_active_sessions(
    session: AsyncSession, user_id: UUID, *, now: datetime
) -> list[Session]:
    stmt = (
        select(Session)
        .where(
            col(Session.user_id) == user_id,
            col(Session.revoked_at).is_(None),
            col(Session.expires_at) > now,
        )
        .order_by(col(Session.last_used_at).desc().nulls_last(), col(Session.created_at).desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def revoke_session_family(
    session: AsyncSession, family_id: UUID, *, now: datetime
) -> None:
    await session.execute(
        update(Session)
        .where(col(Session.family_id) == family_id, col(Session.revoked_at).is_(None))
        .values(revoked_at=now)
    )


async def revoke_all_user_sessions(
    session: AsyncSession, user_id: UUID, *, now: datetime
) -> None:
    await session.execute(
        update(Session)
        .where(col(Session.user_id) == user_id, col(Session.revoked_at).is_(None))
        .values(revoked_at=now)
    )


async def get_oauth_account(
    session: AsyncSession, provider: str, provider_account_id: str
) -> OAuthAccount | None:
    stmt = select(OAuthAccount).where(
        col(OAuthAccount.provider) == provider,
        col(OAuthAccount.provider_account_id) == provider_account_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_auth_token_by_hash(
    session: AsyncSession, *, token_hash: str, purpose: str
) -> AuthToken | None:
    stmt = select(AuthToken).where(
        col(AuthToken.token_hash) == token_hash,
        col(AuthToken.purpose) == purpose,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def invalidate_unused_auth_tokens(
    session: AsyncSession, *, user_id: UUID, purpose: str, now: datetime
) -> None:
    await session.execute(
        update(AuthToken)
        .where(
            col(AuthToken.user_id) == user_id,
            col(AuthToken.purpose) == purpose,
            col(AuthToken.used_at).is_(None),
        )
        .values(used_at=now)
    )

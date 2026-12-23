"""Database repository for users and saved addresses."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.rbac.models import Role, UserRole
from app.modules.users.models import Address, User


async def get_user_by_id(session: AsyncSession, user_id: UUID) -> User | None:
    stmt = select(User).where(col(User.id) == user_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_active_user_by_id(session: AsyncSession, user_id: UUID) -> User | None:
    stmt = select(User).where(col(User.id) == user_id, col(User.deleted_at).is_(None))
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    normalized = email.strip().lower()
    stmt = select(User).where(func.lower(col(User.email)) == normalized)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_users(
    session: AsyncSession,
    *,
    search: str | None = None,
    status: str | None = None,
    role_key: str | None = None,
    offset: int = 0,
    limit: int = 20,
) -> tuple[list[User], int]:
    stmt = select(User)
    count_stmt = select(func.count(func.distinct(col(User.id)))).select_from(User)

    if role_key:
        stmt = (
            stmt.join(UserRole, col(UserRole.user_id) == col(User.id))
            .join(Role, col(Role.id) == col(UserRole.role_id))
            .where(col(Role.key) == role_key.strip().lower())
            .distinct()
        )
        count_stmt = (
            count_stmt.join(UserRole, col(UserRole.user_id) == col(User.id))
            .join(Role, col(Role.id) == col(UserRole.role_id))
            .where(col(Role.key) == role_key.strip().lower())
        )

    if status:
        stmt = stmt.where(col(User.status) == status)
        count_stmt = count_stmt.where(col(User.status) == status)

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        condition = or_(
            col(User.email).ilike(pattern),
            col(User.full_name).ilike(pattern),
            col(User.phone).ilike(pattern),
        )
        stmt = stmt.where(condition)
        count_stmt = count_stmt.where(condition)

    total_result = await session.execute(count_stmt)
    total = int(total_result.scalar_one() or 0)

    stmt = stmt.order_by(col(User.created_at).desc()).offset(offset).limit(limit)
    rows_result = await session.execute(stmt)
    return list(rows_result.scalars().all()), total


async def list_addresses(session: AsyncSession, user_id: UUID) -> list[Address]:
    stmt = (
        select(Address)
        .where(col(Address.user_id) == user_id)
        .order_by(col(Address.is_default).desc(), col(Address.updated_at).desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_address_by_id(
    session: AsyncSession, address_id: UUID, user_id: UUID
) -> Address | None:
    stmt = select(Address).where(col(Address.id) == address_id, col(Address.user_id) == user_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def clear_default_addresses(
    session: AsyncSession, user_id: UUID, *, exclude_id: UUID | None = None
) -> None:
    stmt = update(Address).where(
        col(Address.user_id) == user_id,
        col(Address.is_default).is_(True),
    )
    if exclude_id is not None:
        stmt = stmt.where(col(Address.id) != exclude_id)
    await session.execute(stmt.values(is_default=False))


async def count_user_addresses(session: AsyncSession, user_id: UUID) -> int:
    stmt = select(func.count(col(Address.id))).where(col(Address.user_id) == user_id)
    result = await session.execute(stmt)
    return int(result.scalar_one() or 0)


async def get_most_recent_address(session: AsyncSession, user_id: UUID) -> Address | None:
    stmt = (
        select(Address)
        .where(col(Address.user_id) == user_id)
        .order_by(col(Address.updated_at).desc(), col(Address.created_at).desc())
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def delete_address(session: AsyncSession, address_id: UUID, user_id: UUID) -> None:
    await session.execute(
        delete(Address).where(col(Address.id) == address_id, col(Address.user_id) == user_id)
    )

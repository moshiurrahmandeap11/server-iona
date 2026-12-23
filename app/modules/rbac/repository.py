"""Database repository for the RBAC module."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.rbac.constants import SUPER_ADMIN_ROLE_KEY
from app.modules.rbac.models import Permission, Role, RolePermission, UserRole
from app.modules.users.enums import UserStatus
from app.modules.users.models import User


async def list_permissions(session: AsyncSession) -> list[Permission]:
    stmt = select(Permission).order_by(col(Permission.resource), col(Permission.action))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_permissions_by_keys(session: AsyncSession, keys: Sequence[str]) -> list[Permission]:
    if not keys:
        return []
    stmt = select(Permission).where(col(Permission.key).in_(list(keys)))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_permission_by_key(session: AsyncSession, key: str) -> Permission | None:
    stmt = select(Permission).where(col(Permission.key) == key)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def list_roles(session: AsyncSession) -> list[Role]:
    stmt = select(Role).order_by(col(Role.is_system).desc(), col(Role.key).asc())
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_role_by_id(session: AsyncSession, role_id: UUID) -> Role | None:
    stmt = select(Role).where(col(Role.id) == role_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_role_by_key(session: AsyncSession, key: str) -> Role | None:
    stmt = select(Role).where(col(Role.key) == key)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def get_roles_by_keys(session: AsyncSession, keys: Sequence[str]) -> list[Role]:
    if not keys:
        return []
    stmt = select(Role).where(col(Role.key).in_(list(keys)))
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_role_permission_keys(session: AsyncSession, role_id: UUID) -> list[str]:
    stmt = (
        select(col(Permission.key))
        .join(RolePermission, col(RolePermission.permission_id) == col(Permission.id))
        .where(col(RolePermission.role_id) == role_id)
        .order_by(col(Permission.key))
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_permission_keys_by_role_ids(
    session: AsyncSession, role_ids: Sequence[UUID]
) -> dict[UUID, list[str]]:
    if not role_ids:
        return {}
    stmt = (
        select(col(RolePermission.role_id), col(Permission.key))
        .join(Permission, col(Permission.id) == col(RolePermission.permission_id))
        .where(col(RolePermission.role_id).in_(list(role_ids)))
        .order_by(col(Permission.key))
    )
    result = await session.execute(stmt)
    mapping: dict[UUID, list[str]] = {rid: [] for rid in role_ids}
    for role_id, perm_key in result.all():
        mapping.setdefault(role_id, []).append(perm_key)
    return mapping


async def get_role_user_counts(
    session: AsyncSession, role_ids: Sequence[UUID]
) -> dict[UUID, int]:
    if not role_ids:
        return {}
    stmt = (
        select(col(UserRole.role_id), func.count(col(UserRole.user_id)))
        .where(col(UserRole.role_id).in_(list(role_ids)))
        .group_by(col(UserRole.role_id))
    )
    result = await session.execute(stmt)
    counts: dict[UUID, int] = {rid: 0 for rid in role_ids}
    for role_id, count in result.all():
        counts[role_id] = int(count)
    return counts


async def get_user_roles(session: AsyncSession, user_id: UUID) -> list[Role]:
    stmt = (
        select(Role)
        .join(UserRole, col(UserRole.role_id) == col(Role.id))
        .where(col(UserRole.user_id) == user_id)
        .order_by(col(Role.key))
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_role_keys_for_users(
    session: AsyncSession, user_ids: Sequence[UUID]
) -> dict[UUID, tuple[list[str], bool]]:
    """Return mapping user_id -> (role_keys, is_staff)."""
    if not user_ids:
        return {}
    stmt = (
        select(col(UserRole.user_id), col(Role.key), col(Role.is_staff))
        .join(Role, col(Role.id) == col(UserRole.role_id))
        .where(col(UserRole.user_id).in_(list(user_ids)))
        .order_by(col(Role.key))
    )
    result = await session.execute(stmt)
    mapping: dict[UUID, tuple[list[str], bool]] = {uid: ([], False) for uid in user_ids}
    for uid, role_key, is_staff in result.all():
        roles, cur_staff = mapping.setdefault(uid, ([], False))
        roles.append(role_key)
        mapping[uid] = (roles, cur_staff or bool(is_staff) or role_key == SUPER_ADMIN_ROLE_KEY)
    return mapping


async def get_user_ids_for_role(session: AsyncSession, role_id: UUID) -> list[UUID]:
    stmt = select(col(UserRole.user_id)).where(col(UserRole.role_id) == role_id)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def replace_role_permissions(
    session: AsyncSession, role_id: UUID, permission_ids: Sequence[UUID]
) -> None:
    await session.execute(delete(RolePermission).where(col(RolePermission.role_id) == role_id))
    for perm_id in dict.fromkeys(permission_ids):
        session.add(RolePermission(role_id=role_id, permission_id=perm_id))


async def replace_user_roles(
    session: AsyncSession,
    user_id: UUID,
    role_ids: Sequence[UUID],
    *,
    assigned_by: UUID | None,
) -> None:
    await session.execute(delete(UserRole).where(col(UserRole.user_id) == user_id))
    for role_id in dict.fromkeys(role_ids):
        session.add(UserRole(user_id=user_id, role_id=role_id, assigned_by=assigned_by))


async def count_active_super_admins(session: AsyncSession) -> int:
    stmt = (
        select(func.count(func.distinct(col(User.id))))
        .join(UserRole, col(UserRole.user_id) == col(User.id))
        .join(Role, col(Role.id) == col(UserRole.role_id))
        .where(
            col(Role.key) == SUPER_ADMIN_ROLE_KEY,
            col(User.status) == UserStatus.ACTIVE.value,
            col(User.deleted_at).is_(None),
        )
    )
    result = await session.execute(stmt)
    return int(result.scalar_one() or 0)


async def user_has_role_key(session: AsyncSession, user_id: UUID, role_key: str) -> bool:
    stmt = (
        select(col(UserRole.user_id))
        .join(Role, col(Role.id) == col(UserRole.role_id))
        .where(col(UserRole.user_id) == user_id, col(Role.key) == role_key)
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none() is not None


async def bump_users_perm_ver(session: AsyncSession, user_ids: Sequence[UUID]) -> None:
    if not user_ids:
        return
    await session.execute(
        update(User)
        .where(col(User.id).in_(list(user_ids)))
        .values(perm_ver=col(User.perm_ver) + 1)
    )

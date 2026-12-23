"""CurrentUser loader with Redis permission cache & perm_ver invalidation."""

from __future__ import annotations

import contextlib
import json
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session_factory
from app.core.exceptions import UnauthorizedError
from app.core.permissions import (
    CurrentUser,
    PermissionCode,
    register_current_user_loader,
    register_permission_resolver,
)
from app.core.redis import get_redis
from app.modules.rbac import service as rbac_service
from app.modules.users import repository as user_repo
from app.modules.users.enums import UserStatus

PERM_CACHE_TTL_SECONDS = 300


def _serialize_cached_user(user: CurrentUser, *, status: str) -> str:
    payload: dict[str, Any] = {
        "id": str(user.id),
        "email": user.email,
        "full_name": user.full_name,
        "phone": user.phone,
        "roles": sorted(user.roles),
        "permissions": sorted(user.permissions),
        "is_staff": user.is_staff,
        "is_super_admin": user.is_super_admin,
        "perm_ver": user.perm_ver,
        "status": status,
    }
    return json.dumps(payload)


def _deserialize_cached_user(raw: str) -> tuple[CurrentUser, str] | None:
    try:
        data = json.loads(raw)
        user = CurrentUser(
            id=UUID(data["id"]),
            email=str(data["email"]),
            full_name=str(data["full_name"]),
            phone=data.get("phone"),
            roles=frozenset(data.get("roles", [])),
            permissions=frozenset(data.get("permissions", [])),
            is_staff=bool(data.get("is_staff", False)),
            is_super_admin=bool(data.get("is_super_admin", False)),
            perm_ver=int(data.get("perm_ver", 1)),
        )
        return user, str(data.get("status", UserStatus.ACTIVE.value))
    except Exception:
        return None


async def _read_cache(user_id: UUID) -> tuple[CurrentUser, str] | None:
    client = get_redis()
    if client is None:
        return None
    try:
        raw = await client.get(rbac_service.perm_cache_key(user_id))
        if not raw:
            return None
        return _deserialize_cached_user(str(raw))
    except Exception:
        return None


async def _write_cache(user: CurrentUser, *, status: str) -> None:
    client = get_redis()
    if client is None:
        return
    with contextlib.suppress(Exception):
        await client.set(
            rbac_service.perm_cache_key(user.id),
            _serialize_cached_user(user, status=status),
            ex=PERM_CACHE_TTL_SECONDS,
        )


async def build_current_user_from_db(
    session: AsyncSession, user_id: UUID
) -> tuple[CurrentUser, str] | None:
    """Query DB for user and effective RBAC access profile."""
    user = await user_repo.get_user_by_id(session, user_id)
    if user is None or user.deleted_at is not None:
        return None
    profile = await rbac_service.get_user_access_profile(session, user.id)
    principal = CurrentUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        roles=profile.roles,
        permissions=profile.permissions,
        is_staff=profile.is_staff,
        is_super_admin=profile.is_super_admin,
        perm_ver=user.perm_ver,
    )
    return principal, user.status


async def load_current_user(
    session: AsyncSession,
    user_id: UUID,
    token_perm_ver: int | None,
) -> CurrentUser:
    """Load and validate an active CurrentUser, checking Redis cache and perm_ver."""
    cached = await _read_cache(user_id)
    if cached is not None:
        principal, cached_status = cached
        if cached_status != UserStatus.ACTIVE.value:
            raise UnauthorizedError(
                "আপনার অ্যাকাউন্টটি নিষ্ক্রিয় বা স্থগিত করা হয়েছে।",
                code="ACCOUNT_INACTIVE",
            )
        if token_perm_ver is not None and principal.perm_ver != token_perm_ver:
            raise UnauthorizedError(
                "আপনার অনুমতির পরিবর্তন হয়েছে। অনুগ্রহ করে আবার লগইন করুন।",
                code="PERMISSION_VERSION_MISMATCH",
            )
        return principal

    loaded = await build_current_user_from_db(session, user_id)
    if loaded is None:
        raise UnauthorizedError(
            "অ্যাকাউন্টটি পাওয়া যায়নি অথবা মুছে ফেলা হয়েছে।",
            code="ACCOUNT_NOT_FOUND",
        )
    principal, db_status = loaded
    if db_status != UserStatus.ACTIVE.value:
        await rbac_service.invalidate_user_perm_cache(user_id)
        raise UnauthorizedError(
            "আপনার অ্যাকাউন্টটি নিষ্ক্রিয় বা স্থগিত করা হয়েছে।",
            code="ACCOUNT_INACTIVE",
        )
    if token_perm_ver is not None and principal.perm_ver != token_perm_ver:
        raise UnauthorizedError(
            "আপনার অনুমতির পরিবর্তন হয়েছে। অনুগ্রহ করে আবার লগইন করুন।",
            code="PERMISSION_VERSION_MISMATCH",
        )

    await _write_cache(principal, status=db_status)
    return principal


async def resolve_permissions_for_user(user_id: str) -> frozenset[PermissionCode]:
    """PermissionResolver protocol implementation backed by Redis cache + DB."""
    parsed_id = UUID(user_id)
    cached = await _read_cache(parsed_id)
    if cached is not None:
        principal, status = cached
        if status != UserStatus.ACTIVE.value:
            return frozenset()
        return principal.permissions

    factory = get_session_factory()
    async with factory() as session:
        loaded = await build_current_user_from_db(session, parsed_id)
        if loaded is None:
            return frozenset()
        principal, status = loaded
        if status != UserStatus.ACTIVE.value:
            return frozenset()
        await _write_cache(principal, status=status)
        return principal.permissions


def wire_auth_dependencies() -> None:
    """Register the DB/Redis CurrentUser loader and PermissionResolver hooks."""
    register_current_user_loader(load_current_user)
    register_permission_resolver(resolve_permissions_for_user)

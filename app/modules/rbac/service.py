"""Business logic for RBAC roles, permissions, seeding, and safety invariants."""

from __future__ import annotations

import contextlib
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import CurrentUser, has_permission
from app.core.redis import get_redis
from app.modules.rbac import repository as rbac_repo
from app.modules.rbac.constants import (
    DEFAULT_ROLES,
    PERMISSION_SPECS,
    SUPER_ADMIN_ROLE_KEY,
    WILDCARD_PERMISSION,
)
from app.modules.rbac.exceptions import (
    LastSuperAdminError,
    PermissionNotFoundError,
    PrivilegeEscalationError,
    RoleAlreadyExistsError,
    RoleInUseError,
    RoleNotFoundError,
    SystemRoleError,
)
from app.modules.rbac.models import Permission, Role
from app.modules.rbac.schemas import (
    PermissionResponse,
    RoleCreateRequest,
    RolePermissionsUpdateRequest,
    RoleResponse,
    RoleUpdateRequest,
)


@dataclass(frozen=True, slots=True)
class AccessProfile:
    roles: frozenset[str]
    permissions: frozenset[str]
    is_staff: bool
    is_super_admin: bool


def perm_cache_key(user_id: UUID) -> str:
    return f"user:{user_id}:perms"


async def invalidate_user_perm_cache(user_id: UUID) -> None:
    client = get_redis()
    if client is None:
        return
    with contextlib.suppress(Exception):
        await client.delete(perm_cache_key(user_id))


async def invalidate_users_perm_cache(user_ids: Iterable[UUID]) -> None:
    keys = [perm_cache_key(uid) for uid in set(user_ids)]
    if not keys:
        return
    client = get_redis()
    if client is None:
        return
    with contextlib.suppress(Exception):
        await client.delete(*keys)


async def get_user_access_profile(session: AsyncSession, user_id: UUID) -> AccessProfile:
    """Resolve effective roles, permissions, is_staff, and is_super_admin for a user."""
    roles = await rbac_repo.get_user_roles(session, user_id)
    if not roles:
        return AccessProfile(
            roles=frozenset(),
            permissions=frozenset(),
            is_staff=False,
            is_super_admin=False,
        )

    role_keys = frozenset(r.key for r in roles)
    is_super_admin = SUPER_ADMIN_ROLE_KEY in role_keys
    is_staff = is_super_admin or any(r.is_staff for r in roles)

    role_ids = [r.id for r in roles]
    perms_map = await rbac_repo.get_permission_keys_by_role_ids(session, role_ids)
    perm_set: set[str] = set()
    for keys in perms_map.values():
        perm_set.update(keys)
    if is_super_admin:
        perm_set.add(WILDCARD_PERMISSION)

    return AccessProfile(
        roles=role_keys,
        permissions=frozenset(perm_set),
        is_staff=is_staff,
        is_super_admin=is_super_admin,
    )


def _check_actor_has_permissions(actor: CurrentUser, permission_keys: Iterable[str]) -> None:
    if actor.is_super_admin:
        return
    disallowed = [
        key for key in permission_keys if not has_permission(actor.permissions, key)
    ]
    if disallowed:
        raise PrivilegeEscalationError(
            details={"disallowed_permissions": sorted(set(disallowed))}
        )


async def ensure_not_removing_last_super_admin(
    session: AsyncSession,
    *,
    user_id: UUID,
    removing_super_admin: bool,
) -> None:
    """Prevent removing, suspending, or deleting the last active super_admin."""
    if not removing_super_admin:
        return
    is_super = await rbac_repo.user_has_role_key(session, user_id, SUPER_ADMIN_ROLE_KEY)
    if not is_super:
        return
    count = await rbac_repo.count_active_super_admins(session)
    if count <= 1:
        raise LastSuperAdminError()


async def seed_rbac(session: AsyncSession) -> dict[str, int]:
    """Idempotently seed all permissions, default system roles, and role_permissions."""
    existing_perms = {p.key: p for p in await rbac_repo.list_permissions(session)}
    perms_created = 0
    for spec in PERMISSION_SPECS:
        perm = existing_perms.get(spec.key)
        if perm is None:
            perm = Permission(
                key=spec.key,
                resource=spec.resource,
                action=spec.action,
                description=spec.description,
            )
            session.add(perm)
            existing_perms[spec.key] = perm
            perms_created += 1
        elif perm.description != spec.description:
            perm.description = spec.description
            session.add(perm)

    await session.flush()

    existing_roles = {r.key: r for r in await rbac_repo.list_roles(session)}
    roles_created = 0
    affected_user_ids: set[UUID] = set()

    for role_spec in DEFAULT_ROLES:
        role = existing_roles.get(role_spec.key)
        if role is None:
            role = Role(
                key=role_spec.key,
                name=role_spec.name,
                description=role_spec.description,
                is_system=role_spec.is_system,
                is_staff=role_spec.is_staff,
            )
            session.add(role)
            await session.flush()
            existing_roles[role_spec.key] = role
            roles_created += 1

        target_perm_ids = [
            existing_perms[k].id for k in role_spec.permissions if k in existing_perms
        ]
        current_keys = set(await rbac_repo.get_role_permission_keys(session, role.id))
        target_keys = set(role_spec.permissions)
        if current_keys != target_keys:
            await rbac_repo.replace_role_permissions(session, role.id, target_perm_ids)
            affected_user_ids.update(await rbac_repo.get_user_ids_for_role(session, role.id))

    if affected_user_ids:
        await rbac_repo.bump_users_perm_ver(session, list(affected_user_ids))

    await session.commit()
    if affected_user_ids:
        await invalidate_users_perm_cache(affected_user_ids)

    return {
        "permissions_created": perms_created,
        "permissions_total": len(existing_perms),
        "roles_created": roles_created,
        "roles_total": len(existing_roles),
    }


async def _to_role_response(
    session: AsyncSession,
    role: Role,
    *,
    permissions: list[str] | None = None,
    user_count: int | None = None,
) -> RoleResponse:
    if permissions is None:
        permissions = await rbac_repo.get_role_permission_keys(session, role.id)
    if user_count is None:
        counts = await rbac_repo.get_role_user_counts(session, [role.id])
        user_count = counts.get(role.id, 0)
    return RoleResponse(
        id=role.id,
        key=role.key,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        is_staff=role.is_staff,
        permissions=permissions,
        user_count=user_count,
        created_at=role.created_at,
        updated_at=role.updated_at,
    )


async def list_permissions(session: AsyncSession) -> list[PermissionResponse]:
    perms = await rbac_repo.list_permissions(session)
    return [PermissionResponse.model_validate(p) for p in perms]


async def list_roles(session: AsyncSession) -> list[RoleResponse]:
    roles = await rbac_repo.list_roles(session)
    role_ids = [r.id for r in roles]
    perms_map = await rbac_repo.get_permission_keys_by_role_ids(session, role_ids)
    counts_map = await rbac_repo.get_role_user_counts(session, role_ids)
    return [
        await _to_role_response(
            session,
            role,
            permissions=perms_map.get(role.id, []),
            user_count=counts_map.get(role.id, 0),
        )
        for role in roles
    ]


async def get_role(session: AsyncSession, role_id: UUID) -> RoleResponse:
    role = await rbac_repo.get_role_by_id(session, role_id)
    if role is None:
        raise RoleNotFoundError()
    return await _to_role_response(session, role)


async def _resolve_permission_entities(
    session: AsyncSession, keys: Sequence[str]
) -> list[Permission]:
    unique_keys = list(dict.fromkeys(k.strip() for k in keys if k.strip()))
    if not unique_keys:
        return []
    found = await rbac_repo.get_permissions_by_keys(session, unique_keys)
    found_keys = {p.key for p in found}
    missing = sorted(set(unique_keys) - found_keys)
    if missing:
        raise PermissionNotFoundError(details={"missing_permissions": missing})
    return found


async def create_role(
    session: AsyncSession, actor: CurrentUser, payload: RoleCreateRequest
) -> RoleResponse:
    existing = await rbac_repo.get_role_by_key(session, payload.key)
    if existing is not None:
        raise RoleAlreadyExistsError()

    perms = await _resolve_permission_entities(session, payload.permissions)
    _check_actor_has_permissions(actor, [p.key for p in perms])

    role = Role(
        key=payload.key,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        is_system=False,
        is_staff=payload.is_staff,
    )
    session.add(role)
    await session.flush()

    if perms:
        await rbac_repo.replace_role_permissions(session, role.id, [p.id for p in perms])

    await session.commit()
    await session.refresh(role)
    return await _to_role_response(
        session, role, permissions=sorted(p.key for p in perms), user_count=0
    )


async def update_role(
    session: AsyncSession, role_id: UUID, payload: RoleUpdateRequest
) -> RoleResponse:
    role = await rbac_repo.get_role_by_id(session, role_id)
    if role is None:
        raise RoleNotFoundError()

    if payload.is_staff is not None and role.is_system and payload.is_staff != role.is_staff:
        raise SystemRoleError(
            "সিস্টেম রোলের স্টাফ স্টেটাস পরিবর্তন করা যাবে না।",
        )

    if payload.name is not None:
        role.name = payload.name.strip()
    if payload.description is not None:
        role.description = payload.description.strip() or None
    staff_changed = False
    if payload.is_staff is not None and payload.is_staff != role.is_staff:
        role.is_staff = payload.is_staff
        staff_changed = True

    session.add(role)
    affected_users: list[UUID] = []
    if staff_changed:
        affected_users = await rbac_repo.get_user_ids_for_role(session, role.id)
        await rbac_repo.bump_users_perm_ver(session, affected_users)

    await session.commit()
    await session.refresh(role)
    if affected_users:
        await invalidate_users_perm_cache(affected_users)

    return await _to_role_response(session, role)


async def delete_role(session: AsyncSession, role_id: UUID) -> None:
    role = await rbac_repo.get_role_by_id(session, role_id)
    if role is None:
        raise RoleNotFoundError()
    if role.is_system:
        raise SystemRoleError("সিস্টেম রোল মুছে ফেলা যাবে না।")

    counts = await rbac_repo.get_role_user_counts(session, [role.id])
    if counts.get(role.id, 0) > 0:
        raise RoleInUseError()

    await session.delete(role)
    await session.commit()


async def set_role_permissions(
    session: AsyncSession,
    actor: CurrentUser,
    role_id: UUID,
    payload: RolePermissionsUpdateRequest,
) -> RoleResponse:
    role = await rbac_repo.get_role_by_id(session, role_id)
    if role is None:
        raise RoleNotFoundError()
    if role.key == SUPER_ADMIN_ROLE_KEY:
        raise SystemRoleError("সুপার অ্যাডমিন রোলের পারমিশন পরিবর্তন করা যাবে না।")

    perms = await _resolve_permission_entities(session, payload.permissions)
    _check_actor_has_permissions(actor, [p.key for p in perms])

    await rbac_repo.replace_role_permissions(session, role.id, [p.id for p in perms])
    affected_users = await rbac_repo.get_user_ids_for_role(session, role.id)
    await rbac_repo.bump_users_perm_ver(session, affected_users)
    await session.commit()
    if affected_users:
        await invalidate_users_perm_cache(affected_users)

    return await _to_role_response(
        session,
        role,
        permissions=sorted(p.key for p in perms),
        user_count=len(affected_users),
    )


async def assign_roles_to_user(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    target_user_id: UUID,
    role_keys: Sequence[str],
) -> list[str]:
    """Replace a user's roles with full safety checks (last super_admin + privilege escalation)."""
    cleaned_keys = list(dict.fromkeys(k.strip().lower() for k in role_keys if k.strip()))
    target_roles = await rbac_repo.get_roles_by_keys(session, cleaned_keys)
    found_keys = {r.key for r in target_roles}
    missing = sorted(set(cleaned_keys) - found_keys)
    if missing:
        raise RoleNotFoundError(details={"missing_roles": missing})

    current_roles = await rbac_repo.get_user_roles(session, target_user_id)
    current_keys = {r.key for r in current_roles}
    target_key_set = {r.key for r in target_roles}

    # Only super_admin may grant or revoke the super_admin role
    touches_super_admin = (
        SUPER_ADMIN_ROLE_KEY in current_keys
        and SUPER_ADMIN_ROLE_KEY not in target_key_set
    ) or (
        SUPER_ADMIN_ROLE_KEY in target_key_set
        and SUPER_ADMIN_ROLE_KEY not in current_keys
    )
    if touches_super_admin and not actor.is_super_admin:
        raise PrivilegeEscalationError(
            "শুধুমাত্র সুপার অ্যাডমিন এই রোলটি পরিবর্তন করতে পারবেন।",
        )

    # Actor cannot assign a role containing permissions they don't hold
    if not actor.is_super_admin and target_roles:
        perms_map = await rbac_repo.get_permission_keys_by_role_ids(
            session, [r.id for r in target_roles]
        )
        all_target_perms: set[str] = set()
        for pkeys in perms_map.values():
            all_target_perms.update(pkeys)
        _check_actor_has_permissions(actor, all_target_perms)

    # Never leave the system without an active super_admin
    removing_super_admin = (
        SUPER_ADMIN_ROLE_KEY in current_keys and SUPER_ADMIN_ROLE_KEY not in target_key_set
    )
    await ensure_not_removing_last_super_admin(
        session,
        user_id=target_user_id,
        removing_super_admin=removing_super_admin,
    )

    await rbac_repo.replace_user_roles(
        session,
        target_user_id,
        [r.id for r in target_roles],
        assigned_by=actor.id,
    )
    await rbac_repo.bump_users_perm_ver(session, [target_user_id])
    await session.commit()
    await invalidate_user_perm_cache(target_user_id)

    return sorted(target_key_set)

"""Business logic for users, profiles, saved addresses, and admin user management."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import CurrentUser
from app.core.security import hash_password, verify_password
from app.modules.rbac import repository as rbac_repo
from app.modules.rbac import service as rbac_service
from app.modules.rbac.constants import SUPER_ADMIN_ROLE_KEY
from app.modules.users import repository as user_repo
from app.modules.users.enums import UserStatus
from app.modules.users.exceptions import (
    AddressNotFoundError,
    CannotModifySelfStatusError,
    EmailAlreadyExistsError,
    InvalidCurrentPasswordError,
    PasswordNotSetError,
    UserNotFoundError,
)
from app.modules.users.models import Address, User
from app.modules.users.schemas import (
    AddressCreateRequest,
    AddressResponse,
    AddressUpdateRequest,
    AdminUserDetailResponse,
    AdminUserListItem,
    ChangePasswordRequest,
    UserProfileResponse,
    UserUpdateRequest,
)
from app.shared.base_model import utc_now
from app.shared.pagination import Page


async def get_user_by_id(session: AsyncSession, user_id: UUID) -> User | None:
    """Service API for cross-module lookup (used by auth)."""
    return await user_repo.get_user_by_id(session, user_id)


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    """Service API for cross-module lookup by email."""
    return await user_repo.get_user_by_email(session, email)


async def create_user_with_password(
    session: AsyncSession,
    *,
    email: str,
    password_hash: str,
    full_name: str,
    phone: str | None = None,
    commit: bool = True,
) -> User:
    """Create a standard email/password user account."""
    normalized_email = email.strip().lower()
    existing = await user_repo.get_user_by_email(session, normalized_email)
    if existing is not None:
        raise EmailAlreadyExistsError()

    user = User(
        email=normalized_email,
        password_hash=password_hash,
        full_name=full_name.strip(),
        phone=phone,
        status=UserStatus.ACTIVE.value,
        perm_ver=1,
    )
    session.add(user)
    await session.flush()
    if commit:
        await session.commit()
        await session.refresh(user)
    return user


async def find_or_create_oauth_user(
    session: AsyncSession,
    *,
    email: str,
    full_name: str,
    avatar_url: str | None = None,
    email_verified: bool = True,
    commit: bool = False,
) -> tuple[User, bool]:
    """Find an existing user by email or create a passwordless OAuth user.

    Returns (user, created).
    """
    normalized_email = email.strip().lower()
    existing = await user_repo.get_user_by_email(session, normalized_email)
    now = utc_now()
    if existing is not None:
        changed = False
        if email_verified and existing.email_verified_at is None:
            existing.email_verified_at = now
            changed = True
        if avatar_url and not existing.avatar_url:
            existing.avatar_url = avatar_url
            changed = True
        if changed:
            session.add(existing)
            await session.flush()
        if commit:
            await session.commit()
            await session.refresh(existing)
        return existing, False

    user = User(
        email=normalized_email,
        email_verified_at=now if email_verified else None,
        password_hash=None,
        full_name=full_name.strip() or normalized_email.split("@")[0],
        avatar_url=avatar_url,
        status=UserStatus.ACTIVE.value,
        perm_ver=1,
    )
    session.add(user)
    await session.flush()
    if commit:
        await session.commit()
        await session.refresh(user)
    return user, True


async def build_user_profile(session: AsyncSession, user: User) -> UserProfileResponse:
    """Build full UserProfileResponse with resolved RBAC roles and permissions."""
    access = await rbac_service.get_user_access_profile(session, user.id)
    return UserProfileResponse(
        id=user.id,
        email=user.email,
        email_verified_at=user.email_verified_at,
        full_name=user.full_name,
        phone=user.phone,
        phone_verified_at=user.phone_verified_at,
        avatar_url=user.avatar_url,
        status=user.status,
        has_password=bool(user.password_hash),
        roles=sorted(access.roles),
        permissions=sorted(access.permissions),
        is_staff=access.is_staff,
        is_super_admin=access.is_super_admin,
        last_login_at=user.last_login_at,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


async def get_my_profile(session: AsyncSession, current_user: CurrentUser) -> UserProfileResponse:
    user = await user_repo.get_active_user_by_id(session, current_user.id)
    if user is None:
        raise UserNotFoundError()
    return await build_user_profile(session, user)


async def update_my_profile(
    session: AsyncSession, current_user: CurrentUser, payload: UserUpdateRequest
) -> UserProfileResponse:
    user = await user_repo.get_active_user_by_id(session, current_user.id)
    if user is None:
        raise UserNotFoundError()

    fields_set = payload.model_fields_set
    if "full_name" in fields_set and payload.full_name is not None:
        user.full_name = payload.full_name
    if "phone" in fields_set and payload.phone != user.phone:
        user.phone = payload.phone
        user.phone_verified_at = None
    if "avatar_url" in fields_set:
        user.avatar_url = payload.avatar_url

    user.updated_at = utc_now()
    session.add(user)
    await session.commit()
    await session.refresh(user)
    await rbac_service.invalidate_user_perm_cache(user.id)
    return await build_user_profile(session, user)


async def change_my_password(
    session: AsyncSession, current_user: CurrentUser, payload: ChangePasswordRequest
) -> None:
    user = await user_repo.get_active_user_by_id(session, current_user.id)
    if user is None:
        raise UserNotFoundError()
    if not user.password_hash:
        raise PasswordNotSetError()
    if not verify_password(payload.current_password, user.password_hash):
        raise InvalidCurrentPasswordError()

    user.password_hash = hash_password(payload.new_password)
    user.perm_ver += 1
    user.updated_at = utc_now()
    session.add(user)
    await session.commit()
    await rbac_service.invalidate_user_perm_cache(user.id)


async def soft_delete_me(session: AsyncSession, current_user: CurrentUser) -> None:
    user = await user_repo.get_active_user_by_id(session, current_user.id)
    if user is None:
        raise UserNotFoundError()

    await rbac_service.ensure_not_removing_last_super_admin(
        session,
        user_id=user.id,
        removing_super_admin=True,
    )

    now = utc_now()
    user.status = UserStatus.DELETED.value
    user.deleted_at = now
    user.perm_ver += 1
    user.updated_at = now
    session.add(user)
    await session.commit()
    await rbac_service.invalidate_user_perm_cache(user.id)


# --- Addresses ---


async def list_my_addresses(session: AsyncSession, user_id: UUID) -> list[AddressResponse]:
    rows = await user_repo.list_addresses(session, user_id)
    return [AddressResponse.model_validate(row) for row in rows]


async def get_my_address(
    session: AsyncSession, user_id: UUID, address_id: UUID
) -> AddressResponse:
    address = await user_repo.get_address_by_id(session, address_id, user_id)
    if address is None:
        raise AddressNotFoundError()
    return AddressResponse.model_validate(address)


async def create_my_address(
    session: AsyncSession, user_id: UUID, payload: AddressCreateRequest
) -> AddressResponse:
    existing_count = await user_repo.count_user_addresses(session, user_id)
    make_default = payload.is_default or existing_count == 0
    if make_default:
        await user_repo.clear_default_addresses(session, user_id)

    address = Address(
        user_id=user_id,
        label=payload.label.strip(),
        recipient_name=payload.recipient_name.strip(),
        phone=payload.phone,
        division=payload.division.strip(),
        district=payload.district.strip(),
        area=payload.area.strip(),
        address_line=payload.address_line.strip(),
        landmark=payload.landmark.strip() if payload.landmark else None,
        is_default=make_default,
    )
    session.add(address)
    await session.commit()
    await session.refresh(address)
    return AddressResponse.model_validate(address)


async def update_my_address(
    session: AsyncSession,
    user_id: UUID,
    address_id: UUID,
    payload: AddressUpdateRequest,
) -> AddressResponse:
    address = await user_repo.get_address_by_id(session, address_id, user_id)
    if address is None:
        raise AddressNotFoundError()

    data = payload.model_dump(exclude_unset=True)
    make_default = data.pop("is_default", None)

    for key, value in data.items():
        if isinstance(value, str):
            setattr(address, key, value.strip())
        else:
            setattr(address, key, value)

    if make_default is True:
        await user_repo.clear_default_addresses(session, user_id, exclude_id=address.id)
        address.is_default = True
    elif make_default is False:
        address.is_default = False

    address.updated_at = utc_now()
    session.add(address)
    await session.commit()
    await session.refresh(address)
    return AddressResponse.model_validate(address)


async def set_default_address(
    session: AsyncSession, user_id: UUID, address_id: UUID
) -> AddressResponse:
    address = await user_repo.get_address_by_id(session, address_id, user_id)
    if address is None:
        raise AddressNotFoundError()

    await user_repo.clear_default_addresses(session, user_id, exclude_id=address.id)
    address.is_default = True
    address.updated_at = utc_now()
    session.add(address)
    await session.commit()
    await session.refresh(address)
    return AddressResponse.model_validate(address)


async def delete_my_address(
    session: AsyncSession, user_id: UUID, address_id: UUID
) -> None:
    address = await user_repo.get_address_by_id(session, address_id, user_id)
    if address is None:
        raise AddressNotFoundError()

    was_default = address.is_default
    await user_repo.delete_address(session, address.id, user_id)

    if was_default:
        replacement = await user_repo.get_most_recent_address(session, user_id)
        if replacement is not None:
            replacement.is_default = True
            session.add(replacement)

    await session.commit()


# --- Admin user management ---


async def admin_list_users(
    session: AsyncSession,
    *,
    search: str | None = None,
    status: str | None = None,
    role_key: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[AdminUserListItem]:
    offset = (page - 1) * page_size
    users, total = await user_repo.list_users(
        session,
        search=search,
        status=status,
        role_key=role_key,
        offset=offset,
        limit=page_size,
    )
    role_map = await rbac_repo.get_role_keys_for_users(session, [u.id for u in users])
    items: list[AdminUserListItem] = []
    for u in users:
        role_keys, is_staff = role_map.get(u.id, ([], False))
        items.append(
            AdminUserListItem(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                phone=u.phone,
                avatar_url=u.avatar_url,
                status=u.status,
                email_verified_at=u.email_verified_at,
                roles=role_keys,
                is_staff=is_staff,
                last_login_at=u.last_login_at,
                created_at=u.created_at,
            )
        )
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def admin_get_user_detail(
    session: AsyncSession, user_id: UUID
) -> AdminUserDetailResponse:
    user = await user_repo.get_user_by_id(session, user_id)
    if user is None:
        raise UserNotFoundError()
    profile = await build_user_profile(session, user)
    addresses = await list_my_addresses(session, user.id)
    return AdminUserDetailResponse(
        **profile.model_dump(),
        perm_ver=user.perm_ver,
        deleted_at=user.deleted_at,
        addresses=addresses,
    )


async def admin_update_user_status(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    target_user_id: UUID,
    new_status: UserStatus,
) -> AdminUserDetailResponse:
    if actor.id == target_user_id and new_status != UserStatus.ACTIVE:
        raise CannotModifySelfStatusError()

    user = await user_repo.get_user_by_id(session, target_user_id)
    if user is None:
        raise UserNotFoundError()

    if new_status != UserStatus.ACTIVE:
        await rbac_service.ensure_not_removing_last_super_admin(
            session,
            user_id=user.id,
            removing_super_admin=True,
        )
        # Non-super-admins cannot suspend/delete a super_admin
        is_target_super = await rbac_repo.user_has_role_key(
            session, user.id, SUPER_ADMIN_ROLE_KEY
        )
        if is_target_super and not actor.is_super_admin:
            raise CannotModifySelfStatusError(
                "সুপার অ্যাডমিনের অ্যাকাউন্ট স্থগিত করার অনুমতি আপনার নেই।",
                code="CANNOT_MODIFY_SUPER_ADMIN",
            )

    now = utc_now()
    user.status = new_status.value
    user.deleted_at = now if new_status == UserStatus.DELETED else None
    user.perm_ver += 1
    user.updated_at = now
    session.add(user)
    await session.commit()
    await rbac_service.invalidate_user_perm_cache(user.id)
    return await admin_get_user_detail(session, user.id)


async def admin_assign_user_roles(
    session: AsyncSession,
    *,
    actor: CurrentUser,
    target_user_id: UUID,
    role_keys: list[str],
) -> AdminUserDetailResponse:
    user = await user_repo.get_user_by_id(session, target_user_id)
    if user is None:
        raise UserNotFoundError()

    await rbac_service.assign_roles_to_user(
        session,
        actor=actor,
        target_user_id=user.id,
        role_keys=role_keys,
    )
    return await admin_get_user_detail(session, user.id)

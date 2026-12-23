"""Authentication & RBAC shared dependency contract for server-iona.

All domain modules import `CurrentUser`, `get_current_user`, `get_current_user_optional`,
`require_staff`, `require_permission`, `require_any_permission`, and
`require_all_permissions` from this module.
"""

from __future__ import annotations

import contextlib
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, cast
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session, get_session_factory
from app.core.exceptions import ForbiddenError, UnauthorizedError
from app.core.security import ACCESS_COOKIE_NAME, decode_access_token

# Canonical permission string format: "<resource>:<action>" (e.g. "product:create", "order:read")
PermissionCode = str


@dataclass(frozen=True, slots=True)
class CurrentUser:
    """Immutable authenticated user principal attached to request dependencies."""

    id: UUID
    email: str
    full_name: str
    phone: str | None
    roles: frozenset[str]
    permissions: frozenset[str]
    is_staff: bool
    is_super_admin: bool
    perm_ver: int


class PermissionResolver(Protocol):
    """Protocol implemented by `app.modules.users.dependencies` / `app.modules.rbac`."""

    def __call__(self, user_id: str) -> Awaitable[frozenset[PermissionCode]]: ...


class CurrentUserLoader(Protocol):
    """Protocol loading and validating a CurrentUser (including perm_ver check)."""

    def __call__(
        self,
        session: AsyncSession,
        user_id: UUID,
        token_perm_ver: int | None,
    ) -> Awaitable[CurrentUser]: ...


# Registry hooks wired by `app.modules.users.dependencies` during app initialization.
_permission_resolver: PermissionResolver | None = None
_current_user_loader: CurrentUserLoader | None = None


def register_permission_resolver(resolver: PermissionResolver) -> None:
    """Register the active RBAC permission resolver."""
    global _permission_resolver
    _permission_resolver = resolver


def get_permission_resolver() -> PermissionResolver | None:
    """Return the registered RBAC permission resolver, if any."""
    return _permission_resolver


def register_current_user_loader(loader: CurrentUserLoader) -> None:
    """Register the active CurrentUser loader (DB + Redis cache + perm_ver check)."""
    global _current_user_loader
    _current_user_loader = loader


def get_current_user_loader() -> CurrentUserLoader | None:
    """Return the registered CurrentUser loader, if any."""
    return _current_user_loader


def has_permission(permissions: frozenset[PermissionCode], required: PermissionCode) -> bool:
    """Check whether a permission set satisfies `required` (supports `*` super-admin wildcard)."""
    return "*" in permissions or required in permissions


def _extract_access_token(request: Request) -> str | None:
    """Extract JWT access token from `iona_at` cookie (primary) or Bearer header (fallback)."""
    cookie_token = request.cookies.get(ACCESS_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip() or None

    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        return token or None

    return None


def _parse_token_claims(raw_token: str) -> tuple[UUID, int | None]:
    """Decode JWT access token and parse (user_id, perm_ver)."""
    payload = decode_access_token(raw_token)
    raw_sub = payload.get("sub")
    if not raw_sub:
        raise UnauthorizedError(
            "সেশনের টোকেনটি বৈধ নয়।",
            code="INVALID_TOKEN",
        )
    try:
        user_id = UUID(str(raw_sub))
    except ValueError as exc:
        raise UnauthorizedError(
            "সেশনের টোকেনটি বৈধ নয়।",
            code="INVALID_TOKEN",
        ) from exc

    raw_perm_ver = payload.get("perm_ver")
    token_perm_ver: int | None = None
    if raw_perm_ver is not None:
        try:
            token_perm_ver = int(raw_perm_ver)
        except (TypeError, ValueError) as exc:
            raise UnauthorizedError(
                "সেশনের টোকেনটি বৈধ নয়।",
                code="INVALID_TOKEN",
            ) from exc

    return user_id, token_perm_ver


async def _load_with_request_session(
    request: Request,
    loader: CurrentUserLoader,
    user_id: UUID,
    token_perm_ver: int | None,
) -> CurrentUser:
    """Acquire an AsyncSession (respecting FastAPI dependency overrides) and load CurrentUser."""
    override = request.app.dependency_overrides.get(get_session)
    if override is not None:
        dep_result = override()
        if hasattr(dep_result, "__anext__"):
            gen = cast(AsyncGenerator[AsyncSession, None], dep_result)
            try:
                session = await gen.__anext__()
                return await loader(session, user_id, token_perm_ver)
            finally:
                with contextlib.suppress(Exception):
                    await gen.aclose()
        if isinstance(dep_result, Awaitable):
            session = cast(AsyncSession, await dep_result)
            return await loader(session, user_id, token_perm_ver)
        return await loader(cast(AsyncSession, dep_result), user_id, token_perm_ver)

    factory = get_session_factory()
    async with factory() as session:
        return await loader(session, user_id, token_perm_ver)


def _get_loader_or_default() -> CurrentUserLoader:
    """Return the registered loader, lazily wiring the default users/rbac loader if needed."""
    global _current_user_loader
    if _current_user_loader is None:
        from app.modules.users.dependencies import load_current_user

        _current_user_loader = load_current_user
    return _current_user_loader


async def get_current_user(request: Request) -> CurrentUser:
    """Return the authenticated active user or raise 401."""
    raw_token = _extract_access_token(request)
    if not raw_token:
        raise UnauthorizedError(
            "অনুগ্রহ করে প্রথমে লগইন করুন।",
            code="AUTHENTICATION_REQUIRED",
        )

    user_id, token_perm_ver = _parse_token_claims(raw_token)
    loader = _get_loader_or_default()
    return await _load_with_request_session(request, loader, user_id, token_perm_ver)


async def get_current_user_optional(request: Request) -> CurrentUser | None:
    """Return the authenticated active user, or None when cookie/token is missing or invalid."""
    raw_token = _extract_access_token(request)
    if not raw_token:
        return None

    try:
        user_id, token_perm_ver = _parse_token_claims(raw_token)
        loader = _get_loader_or_default()
        return await _load_with_request_session(request, loader, user_id, token_perm_ver)
    except UnauthorizedError:
        return None


async def require_staff(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    """Require an authenticated staff user (403 otherwise)."""
    if not user.is_super_admin and not user.is_staff:
        raise ForbiddenError(
            "শুধুমাত্র স্টাফ সদস্যদের জন্য এই সুবিধাটি সংরক্ষিত।",
            code="STAFF_REQUIRED",
        )
    return user


def _user_has_perm(user: CurrentUser, code: PermissionCode) -> bool:
    return user.is_super_admin or has_permission(user.permissions, code)


def require_permission(code: PermissionCode) -> Callable[..., Awaitable[CurrentUser]]:
    """FastAPI dependency requiring `code` (or super_admin / `*` wildcard)."""

    async def _dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not _user_has_perm(user, code):
            raise ForbiddenError(
                "এই কাজটি করার অনুমতি আপনার নেই।",
                code="PERMISSION_DENIED",
                details={"required_permission": code},
            )
        return user

    return _dependency


def require_any_permission(*codes: PermissionCode) -> Callable[..., Awaitable[CurrentUser]]:
    """FastAPI dependency requiring at least one permission from `codes`."""
    required = tuple(codes)

    async def _dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        if not any(_user_has_perm(user, code) for code in required):
            raise ForbiddenError(
                "এই কাজটি করার অনুমতি আপনার নেই।",
                code="PERMISSION_DENIED",
                details={"required_any_permission": list(required)},
            )
        return user

    return _dependency


def require_all_permissions(*codes: PermissionCode) -> Callable[..., Awaitable[CurrentUser]]:
    """FastAPI dependency requiring every permission listed in `codes`."""
    required = tuple(codes)

    async def _dependency(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
        missing = [code for code in required if not _user_has_perm(user, code)]
        if missing:
            raise ForbiddenError(
                "এই কাজটি করার জন্য প্রয়োজনীয় সব অনুমতি আপনার নেই।",
                code="PERMISSION_DENIED",
                details={"missing_permissions": missing},
            )
        return user

    return _dependency


RequirePermissionFactory = Callable[[PermissionCode], Callable[..., Awaitable[CurrentUser]]]

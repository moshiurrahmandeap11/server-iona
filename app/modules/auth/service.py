"""Authentication business logic: register, login, refresh rotation, OAuth, verify/reset."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.logging import get_logger
from app.core.security import (
    create_access_token,
    generate_opaque_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.modules.auth import google as google_oauth
from app.modules.auth import repository as auth_repo
from app.modules.auth.exceptions import (
    AccountSuspendedError,
    EmailAlreadyRegisteredError,
    InvalidAuthTokenError,
    InvalidCredentialsError,
    InvalidRefreshTokenError,
    RefreshTokenReuseError,
    SessionNotFoundError,
)
from app.modules.auth.models import AuthToken, AuthTokenPurpose, OAuthAccount, Session
from app.modules.auth.schemas import (
    GoogleStartResponse,
    LoginRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SessionResponse,
)
from app.modules.rbac import service as rbac_service
from app.modules.users import service as user_service
from app.modules.users.enums import UserStatus
from app.modules.users.exceptions import EmailAlreadyExistsError
from app.modules.users.models import User
from app.modules.users.schemas import UserProfileResponse
from app.shared.base_model import utc_now
from app.shared.ids import uuid7

logger = get_logger(__name__)

EMAIL_VERIFY_TTL_HOURS = 24
PASSWORD_RESET_TTL_HOURS = 1

CONSTANT_RESET_MESSAGE = (
    "যদি এই ইমেইলে কোনো অ্যাকাউন্ট থাকে, তবে পাসওয়ার্ড রিসেট লিংক পাঠানো হয়েছে।"
)
CONSTANT_VERIFY_RESEND_MESSAGE = (
    "যদি এই ইমেইলটি নিবন্ধিত ও অযাচাইকৃত থাকে, তবে যাচাইকরণ লিংক পাঠানো হয়েছে।"
)

# Dummy Argon2 hash used to equalize login timing when an account is not found.
_DUMMY_HASH = hash_password("iona-dummy-timing-shield-password")


class AuthEmailSender(Protocol):
    """Hook implemented by Wave 6 wiring to `notifications.service.send_templated_email`."""

    def __call__(
        self,
        *,
        kind: str,
        to_email: str,
        full_name: str,
        action_url: str,
        token: str,
    ) -> Awaitable[None]: ...


_auth_email_sender: AuthEmailSender | None = None


def register_auth_email_sender(sender: AuthEmailSender) -> None:
    """Register the email delivery adapter for verify/reset links."""
    global _auth_email_sender
    _auth_email_sender = sender


async def _dispatch_auth_email(
    *, kind: str, to_email: str, full_name: str, action_url: str, token: str
) -> None:
    if _auth_email_sender is not None:
        await _auth_email_sender(
            kind=kind,
            to_email=to_email,
            full_name=full_name,
            action_url=action_url,
            token=token,
        )
        return
    # Dev stub until notifications module is wired in Wave 6
    logger.info(
        "auth_email_stub",
        kind=kind,
        to_email=to_email,
        action_url=action_url if not settings.is_production else "[redacted]",
    )


def _as_utc(dt: datetime) -> datetime:
    """Normalize naive datetimes (e.g. from SQLite tests) to UTC-aware."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class AuthTokenBundle:
    access_token: str
    refresh_token: str
    user_profile: UserProfileResponse


@dataclass(frozen=True, slots=True)
class ClientMeta:
    user_agent: str | None = None
    ip_address: str | None = None


async def _issue_session_tokens(
    session: AsyncSession,
    *,
    user: User,
    meta: ClientMeta,
    family_id: UUID | None = None,
) -> tuple[Session, str, str]:
    now = utc_now()
    raw_refresh = generate_opaque_token(48)
    refresh_hash = hash_token(raw_refresh)
    expires_at = now + timedelta(days=settings.REFRESH_TTL_DAYS)

    auth_session = Session(
        user_id=user.id,
        refresh_token_hash=refresh_hash,
        family_id=family_id or uuid7(),
        user_agent=meta.user_agent[:512] if meta.user_agent else None,
        ip_address=meta.ip_address[:64] if meta.ip_address else None,
        expires_at=expires_at,
        last_used_at=now,
    )
    session.add(auth_session)
    await session.flush()

    access_token = create_access_token(
        str(user.id),
        extra_claims={"perm_ver": user.perm_ver, "sid": str(auth_session.id)},
    )
    return auth_session, access_token, raw_refresh


async def _create_one_time_token(
    session: AsyncSession,
    *,
    user_id: UUID,
    purpose: AuthTokenPurpose,
    ttl_hours: int,
) -> str:
    now = utc_now()
    await auth_repo.invalidate_unused_auth_tokens(
        session, user_id=user_id, purpose=purpose.value, now=now
    )
    raw_token = generate_opaque_token(32)
    record = AuthToken(
        user_id=user_id,
        purpose=purpose.value,
        token_hash=hash_token(raw_token),
        expires_at=now + timedelta(hours=ttl_hours),
    )
    session.add(record)
    await session.flush()
    return raw_token


def _build_verify_url(token: str) -> str:
    return f"{settings.DASHBOARD_URL.rstrip('/')}/verify-email?token={token}"


def _build_reset_url(token: str) -> str:
    return f"{settings.DASHBOARD_URL.rstrip('/')}/reset-password?token={token}"


async def register(
    session: AsyncSession,
    payload: RegisterRequest,
    *,
    meta: ClientMeta,
) -> AuthTokenBundle:
    try:
        user = await user_service.create_user_with_password(
            session,
            email=payload.email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name,
            phone=payload.phone,
            commit=False,
        )
    except EmailAlreadyExistsError as exc:
        raise EmailAlreadyRegisteredError() from exc

    user.last_login_at = utc_now()
    session.add(user)

    verify_token = await _create_one_time_token(
        session,
        user_id=user.id,
        purpose=AuthTokenPurpose.EMAIL_VERIFY,
        ttl_hours=EMAIL_VERIFY_TTL_HOURS,
    )
    _, access_token, refresh_token = await _issue_session_tokens(
        session, user=user, meta=meta
    )
    await session.commit()
    await session.refresh(user)

    await _dispatch_auth_email(
        kind="email_verify",
        to_email=user.email,
        full_name=user.full_name,
        action_url=_build_verify_url(verify_token),
        token=verify_token,
    )

    profile = await user_service.build_user_profile(session, user)
    return AuthTokenBundle(
        access_token=access_token,
        refresh_token=refresh_token,
        user_profile=profile,
    )


async def login(
    session: AsyncSession,
    payload: LoginRequest,
    *,
    meta: ClientMeta,
) -> AuthTokenBundle:
    user = await user_service.get_user_by_email(session, payload.email)
    if user is None or not user.password_hash:
        verify_password(payload.password, _DUMMY_HASH)
        raise InvalidCredentialsError()

    if not verify_password(payload.password, user.password_hash):
        raise InvalidCredentialsError()

    if user.deleted_at is not None or user.status != UserStatus.ACTIVE.value:
        raise AccountSuspendedError()

    user.last_login_at = utc_now()
    session.add(user)
    _, access_token, refresh_token = await _issue_session_tokens(
        session, user=user, meta=meta
    )
    await session.commit()
    await session.refresh(user)

    profile = await user_service.build_user_profile(session, user)
    return AuthTokenBundle(
        access_token=access_token,
        refresh_token=refresh_token,
        user_profile=profile,
    )


async def refresh(
    session: AsyncSession,
    raw_refresh_token: str | None,
    *,
    meta: ClientMeta,
) -> AuthTokenBundle:
    """Rotate refresh token; revoke entire family on token reuse."""
    if not raw_refresh_token:
        raise InvalidRefreshTokenError()

    now = utc_now()
    token_hash = hash_token(raw_refresh_token)
    existing = await auth_repo.get_session_by_hash(session, token_hash)
    if existing is None:
        raise InvalidRefreshTokenError()

    # Reuse detection: an already-revoked or already-rotated token was presented again!
    if existing.revoked_at is not None or existing.replaced_by_id is not None:
        logger.warning(
            "refresh_token_reuse_detected",
            user_id=str(existing.user_id),
            family_id=str(existing.family_id),
            session_id=str(existing.id),
        )
        await auth_repo.revoke_session_family(session, existing.family_id, now=now)
        await session.commit()
        raise RefreshTokenReuseError()

    if _as_utc(existing.expires_at) <= now:
        existing.revoked_at = now
        session.add(existing)
        await session.commit()
        raise InvalidRefreshTokenError()

    user = await user_service.get_user_by_id(session, existing.user_id)
    if user is None or user.deleted_at is not None or user.status != UserStatus.ACTIVE.value:
        existing.revoked_at = now
        session.add(existing)
        await session.commit()
        raise AccountSuspendedError()

    new_session, access_token, new_refresh_token = await _issue_session_tokens(
        session,
        user=user,
        meta=meta,
        family_id=existing.family_id,
    )
    existing.revoked_at = now
    existing.replaced_by_id = new_session.id
    existing.last_used_at = now
    session.add(existing)

    await session.commit()
    profile = await user_service.build_user_profile(session, user)
    return AuthTokenBundle(
        access_token=access_token,
        refresh_token=new_refresh_token,
        user_profile=profile,
    )


async def logout(session: AsyncSession, raw_refresh_token: str | None) -> None:
    if not raw_refresh_token:
        return
    token_hash = hash_token(raw_refresh_token)
    existing = await auth_repo.get_session_by_hash(session, token_hash)
    if existing is not None and existing.revoked_at is None:
        existing.revoked_at = utc_now()
        session.add(existing)
        await session.commit()


async def logout_all(session: AsyncSession, *, user_id: UUID) -> None:
    now = utc_now()
    await auth_repo.revoke_all_user_sessions(session, user_id, now=now)
    user = await user_service.get_user_by_id(session, user_id)
    if user is not None:
        user.perm_ver += 1
        session.add(user)
    await session.commit()
    await rbac_service.invalidate_user_perm_cache(user_id)


async def verify_email(session: AsyncSession, raw_token: str) -> None:
    now = utc_now()
    token_hash = hash_token(raw_token)
    record = await auth_repo.get_auth_token_by_hash(
        session, token_hash=token_hash, purpose=AuthTokenPurpose.EMAIL_VERIFY.value
    )
    if record is None or record.used_at is not None or _as_utc(record.expires_at) <= now:
        raise InvalidAuthTokenError()

    user = await user_service.get_user_by_id(session, record.user_id)
    if user is None or user.deleted_at is not None:
        raise InvalidAuthTokenError()

    record.used_at = now
    user.email_verified_at = user.email_verified_at or now
    session.add(record)
    session.add(user)
    await session.commit()


async def resend_verification(session: AsyncSession, email: str) -> None:
    user = await user_service.get_user_by_email(session, email)
    if (
        user is None
        or user.deleted_at is not None
        or user.status != UserStatus.ACTIVE.value
        or user.email_verified_at is not None
    ):
        return

    verify_token = await _create_one_time_token(
        session,
        user_id=user.id,
        purpose=AuthTokenPurpose.EMAIL_VERIFY,
        ttl_hours=EMAIL_VERIFY_TTL_HOURS,
    )
    await session.commit()
    await _dispatch_auth_email(
        kind="email_verify",
        to_email=user.email,
        full_name=user.full_name,
        action_url=_build_verify_url(verify_token),
        token=verify_token,
    )


async def forgot_password(session: AsyncSession, email: str) -> None:
    user = await user_service.get_user_by_email(session, email)
    if user is None or user.deleted_at is not None or user.status != UserStatus.ACTIVE.value:
        return

    reset_token = await _create_one_time_token(
        session,
        user_id=user.id,
        purpose=AuthTokenPurpose.PASSWORD_RESET,
        ttl_hours=PASSWORD_RESET_TTL_HOURS,
    )
    await session.commit()
    await _dispatch_auth_email(
        kind="password_reset",
        to_email=user.email,
        full_name=user.full_name,
        action_url=_build_reset_url(reset_token),
        token=reset_token,
    )


async def reset_password(session: AsyncSession, payload: ResetPasswordRequest) -> None:
    """Reset password, consume token, and revoke ALL active sessions."""
    now = utc_now()
    token_hash = hash_token(payload.token)
    record = await auth_repo.get_auth_token_by_hash(
        session, token_hash=token_hash, purpose=AuthTokenPurpose.PASSWORD_RESET.value
    )
    if record is None or record.used_at is not None or _as_utc(record.expires_at) <= now:
        raise InvalidAuthTokenError()

    user = await user_service.get_user_by_id(session, record.user_id)
    if user is None or user.deleted_at is not None:
        raise InvalidAuthTokenError()

    record.used_at = now
    user.password_hash = hash_password(payload.new_password)
    user.perm_ver += 1
    user.updated_at = now
    session.add(record)
    session.add(user)

    await auth_repo.revoke_all_user_sessions(session, user.id, now=now)
    await session.commit()
    await rbac_service.invalidate_user_perm_cache(user.id)


async def list_my_sessions(
    session: AsyncSession,
    *,
    user_id: UUID,
    current_session_id: UUID | None = None,
    current_refresh_token: str | None = None,
) -> list[SessionResponse]:
    now = utc_now()
    current_hash = hash_token(current_refresh_token) if current_refresh_token else None
    rows = await auth_repo.list_active_sessions(session, user_id, now=now)
    return [
        SessionResponse(
            id=row.id,
            user_agent=row.user_agent,
            ip_address=row.ip_address,
            expires_at=row.expires_at,
            last_used_at=row.last_used_at,
            created_at=row.created_at,
            is_current=(
                (current_session_id is not None and row.id == current_session_id)
                or (current_hash is not None and row.refresh_token_hash == current_hash)
            ),
        )
        for row in rows
    ]


async def revoke_my_session(
    session: AsyncSession,
    *,
    user_id: UUID,
    session_id: UUID,
) -> None:
    record = await auth_repo.get_user_session_by_id(session, session_id, user_id)
    if record is None:
        raise SessionNotFoundError()
    if record.revoked_at is None:
        record.revoked_at = utc_now()
        session.add(record)
        await session.commit()


# --- Google OAuth (PKCE + state + redirect allowlist) ---


async def start_google_oauth(*, redirect_to: str | None = None) -> GoogleStartResponse:
    validated_redirect = google_oauth.validate_redirect_url(redirect_to)
    pkce = google_oauth.generate_pkce_pair()
    state = google_oauth.generate_state()
    await google_oauth.store_oauth_state(
        state,
        google_oauth.GoogleStatePayload(
            code_verifier=pkce.code_verifier,
            redirect_to=validated_redirect,
        ),
    )
    auth_url = google_oauth.build_google_authorization_url(
        state=state,
        code_challenge=pkce.code_challenge,
    )
    return GoogleStartResponse(authorization_url=auth_url, state=state)


async def handle_google_oauth_callback(
    session: AsyncSession,
    *,
    code: str,
    state: str,
    meta: ClientMeta,
    userinfo_fetcher: Callable[..., Awaitable[google_oauth.GoogleUserInfo]] | None = None,
) -> tuple[AuthTokenBundle, str]:
    state_payload = await google_oauth.consume_oauth_state(state)
    fetcher = userinfo_fetcher or google_oauth.exchange_code_for_userinfo
    info = await fetcher(code=code, code_verifier=state_payload.code_verifier)

    oauth_account = await auth_repo.get_oauth_account(
        session, "google", info.provider_account_id
    )
    if oauth_account is not None:
        user = await user_service.get_user_by_id(session, oauth_account.user_id)
        if user is None or user.deleted_at is not None or user.status != UserStatus.ACTIVE.value:
            raise AccountSuspendedError()
    else:
        user, _created = await user_service.find_or_create_oauth_user(
            session,
            email=info.email,
            full_name=info.full_name,
            avatar_url=info.avatar_url,
            email_verified=info.email_verified,
            commit=False,
        )
        if user.deleted_at is not None or user.status != UserStatus.ACTIVE.value:
            raise AccountSuspendedError()
        session.add(
            OAuthAccount(
                user_id=user.id,
                provider="google",
                provider_account_id=info.provider_account_id,
                email=info.email,
            )
        )

    user.last_login_at = utc_now()
    session.add(user)
    _, access_token, refresh_token = await _issue_session_tokens(
        session, user=user, meta=meta
    )
    await session.commit()
    await session.refresh(user)

    profile = await user_service.build_user_profile(session, user)
    bundle = AuthTokenBundle(
        access_token=access_token,
        refresh_token=refresh_token,
        user_profile=profile,
    )
    return bundle, state_payload.redirect_to

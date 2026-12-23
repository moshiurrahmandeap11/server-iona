"""HTTP routes for authentication (`/auth/*`) and session management (`/me/sessions`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, get_current_user
from app.core.rate_limit import get_client_ip, rate_limit
from app.core.security import (
    ACCESS_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    clear_auth_cookies,
    decode_access_token,
    set_auth_cookies,
    set_csrf_cookie,
)
from app.modules.auth import service as auth_service
from app.modules.auth.schemas import (
    AuthResponse,
    CsrfResponse,
    ForgotPasswordRequest,
    GoogleStartResponse,
    LoginRequest,
    RegisterRequest,
    ResendVerificationRequest,
    ResetPasswordRequest,
    SessionResponse,
    VerifyEmailRequest,
)
from app.shared.schemas import MessageResponse

router = APIRouter(tags=["auth"])


def _client_meta(request: Request) -> auth_service.ClientMeta:
    return auth_service.ClientMeta(
        user_agent=request.headers.get("User-Agent"),
        ip_address=get_client_ip(request),
    )


@router.get(
    "/auth/csrf",
    response_model=CsrfResponse,
    operation_id="auth_get_csrf",
    summary="Issue a CSRF double-submit cookie and token",
)
async def get_csrf(response: Response) -> CsrfResponse:
    token = set_csrf_cookie(response)
    return CsrfResponse(csrf_token=token)


@router.post(
    "/auth/register",
    response_model=AuthResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="auth_register",
    summary="Register a new customer account",
    dependencies=[Depends(rate_limit(scope="auth_register", limit=10, window_seconds=60))],
)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    bundle = await auth_service.register(session, payload, meta=_client_meta(request))
    csrf_token = set_auth_cookies(
        response,
        access_token=bundle.access_token,
        refresh_token=bundle.refresh_token,
    )
    return AuthResponse(user=bundle.user_profile, csrf_token=csrf_token)


@router.post(
    "/auth/login",
    response_model=AuthResponse,
    operation_id="auth_login",
    summary="Sign in with email and password",
    dependencies=[Depends(rate_limit(scope="auth_login", limit=10, window_seconds=60))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    bundle = await auth_service.login(session, payload, meta=_client_meta(request))
    csrf_token = set_auth_cookies(
        response,
        access_token=bundle.access_token,
        refresh_token=bundle.refresh_token,
    )
    return AuthResponse(user=bundle.user_profile, csrf_token=csrf_token)


@router.post(
    "/auth/refresh",
    response_model=AuthResponse,
    operation_id="auth_refresh",
    summary="Rotate refresh token and issue a fresh access token",
    dependencies=[Depends(rate_limit(scope="auth_refresh", limit=30, window_seconds=60))],
)
async def refresh(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> AuthResponse:
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    try:
        bundle = await auth_service.refresh(session, raw_refresh, meta=_client_meta(request))
    except Exception:
        clear_auth_cookies(response)
        raise

    csrf_token = set_auth_cookies(
        response,
        access_token=bundle.access_token,
        refresh_token=bundle.refresh_token,
    )
    return AuthResponse(user=bundle.user_profile, csrf_token=csrf_token)


@router.post(
    "/auth/logout",
    response_model=MessageResponse,
    operation_id="auth_logout",
    summary="Sign out of the current session",
)
async def logout(
    request: Request,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    await auth_service.logout(session, raw_refresh)
    clear_auth_cookies(response)
    return MessageResponse(message="সফলভাবে লগআউট করা হয়েছে।")


@router.post(
    "/auth/logout-all",
    response_model=MessageResponse,
    operation_id="auth_logout_all",
    summary="Revoke all sessions across every device for the current user",
)
async def logout_all(
    response: Response,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await auth_service.logout_all(session, user_id=current_user.id)
    clear_auth_cookies(response)
    return MessageResponse(message="সব ডিভাইস থেকে সফলভাবে লগআউট করা হয়েছে।")


@router.get(
    "/auth/google/start",
    response_model=GoogleStartResponse,
    operation_id="auth_google_start",
    summary="Initiate Google OAuth 2.0 Authorization Code + PKCE flow",
)
async def google_start(
    redirect_to: str | None = Query(default=None, max_length=500),
) -> GoogleStartResponse:
    return await auth_service.start_google_oauth(redirect_to=redirect_to)


@router.get(
    "/auth/google/callback",
    operation_id="auth_google_callback",
    summary="Handle Google OAuth callback, set cookies, and redirect",
)
async def google_callback(
    request: Request,
    code: str = Query(min_length=1),
    state: str = Query(min_length=1),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    bundle, redirect_url = await auth_service.handle_google_oauth_callback(
        session,
        code=code,
        state=state,
        meta=_client_meta(request),
    )
    redirect_resp = RedirectResponse(url=redirect_url, status_code=status.HTTP_302_FOUND)
    set_auth_cookies(
        redirect_resp,
        access_token=bundle.access_token,
        refresh_token=bundle.refresh_token,
    )
    return redirect_resp


@router.post(
    "/auth/verify-email",
    response_model=MessageResponse,
    operation_id="auth_verify_email",
    summary="Verify user email address using one-time token",
)
async def verify_email(
    payload: VerifyEmailRequest,
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await auth_service.verify_email(session, payload.token)
    return MessageResponse(message="আপনার ইমেইল সফলভাবে যাচাই করা হয়েছে।")


@router.post(
    "/auth/resend-verification",
    response_model=MessageResponse,
    operation_id="auth_resend_verification",
    summary="Resend email verification link",
    dependencies=[Depends(rate_limit(scope="auth_resend_verify", limit=5, window_seconds=60))],
)
async def resend_verification(
    payload: ResendVerificationRequest,
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await auth_service.resend_verification(session, payload.email)
    return MessageResponse(message=auth_service.CONSTANT_VERIFY_RESEND_MESSAGE)


@router.post(
    "/auth/forgot-password",
    response_model=MessageResponse,
    operation_id="auth_forgot_password",
    summary="Request a password reset email (constant response)",
    dependencies=[Depends(rate_limit(scope="auth_forgot_password", limit=5, window_seconds=60))],
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await auth_service.forgot_password(session, payload.email)
    return MessageResponse(message=auth_service.CONSTANT_RESET_MESSAGE)


@router.post(
    "/auth/reset-password",
    response_model=MessageResponse,
    operation_id="auth_reset_password",
    summary="Reset password with one-time token and revoke all sessions",
    dependencies=[Depends(rate_limit(scope="auth_reset_password", limit=5, window_seconds=60))],
)
async def reset_password(
    payload: ResetPasswordRequest,
    response: Response,
    session: AsyncSession = Depends(get_session),
) -> MessageResponse:
    await auth_service.reset_password(session, payload)
    clear_auth_cookies(response)
    return MessageResponse(
        message="পাসওয়ার্ড সফলভাবে রিসেট হয়েছে। অনুগ্রহ করে নতুন পাসওয়ার্ড দিয়ে লগইন করুন।"
    )


def _extract_current_session_id(request: Request) -> UUID | None:
    raw = request.cookies.get(ACCESS_COOKIE_NAME)
    if not raw:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.lower().startswith("bearer "):
            raw = auth_header[7:].strip()
    if not raw:
        return None
    try:
        payload = decode_access_token(raw)
        sid = payload.get("sid")
        return UUID(str(sid)) if sid else None
    except Exception:
        return None


@router.get(
    "/me/sessions",
    response_model=list[SessionResponse],
    operation_id="list_my_sessions",
    summary="List active sessions for the current user",
)
async def list_my_sessions(
    request: Request,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> list[SessionResponse]:
    return await auth_service.list_my_sessions(
        session,
        user_id=current_user.id,
        current_session_id=_extract_current_session_id(request),
        current_refresh_token=request.cookies.get(REFRESH_COOKIE_NAME),
    )


@router.delete(
    "/me/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    operation_id="revoke_my_session",
    summary="Revoke a specific session belonging to the current user",
)
async def revoke_my_session(
    session_id: UUID,
    current_user: CurrentUser = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> Response:
    await auth_service.revoke_my_session(
        session,
        user_id=current_user.id,
        session_id=session_id,
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)

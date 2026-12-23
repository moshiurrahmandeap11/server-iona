"""HTTP middleware: Request ID context, security headers, Origin and CSRF double-submit check."""

from __future__ import annotations

import re
import time
import uuid

from fastapi import status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from app.core.config import settings
from app.core.exceptions import build_error_payload
from app.core.logging import get_logger, request_id_ctx
from app.core.security import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    constant_time_equals,
)

logger = get_logger(__name__)

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

_CSRF_EXEMPT_EXACT = frozenset(
    {
        "/health",
        "/ready",
        "/docs",
        "/redoc",
        "/openapi.json",
        "/api/v1/auth/csrf",
        "/api/v1/auth/login",
        "/api/v1/auth/register",
        "/api/v1/auth/refresh",
        "/api/v1/auth/verify-email",
        "/api/v1/auth/forgot-password",
        "/api/v1/auth/reset-password",
        "/api/v1/track",
    }
)
_CSRF_EXEMPT_PREFIXES = ("/api/v1/auth/google/",)


def _is_csrf_exempt(path: str) -> bool:
    normalized = path.rstrip("/") or "/"
    if normalized in _CSRF_EXEMPT_EXACT:
        return True
    return any(path.startswith(prefix) for prefix in _CSRF_EXEMPT_PREFIXES)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Assign/propagate X-Request-ID and emit structured request completion logs."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        incoming_id = request.headers.get("X-Request-ID", "").strip()
        req_id = (
            incoming_id
            if incoming_id and _SAFE_REQUEST_ID_RE.match(incoming_id)
            else uuid.uuid4().hex
        )
        token = request_id_ctx.set(req_id)
        start = time.perf_counter()
        try:
            response = await call_next(request)
            response.headers["X-Request-ID"] = req_id
            duration_ms = round((time.perf_counter() - start) * 1000, 2)
            if request.url.path not in ("/health", "/ready"):
                logger.info(
                    "http_request",
                    method=request.method,
                    path=request.url.path,
                    status_code=response.status_code,
                    duration_ms=duration_ms,
                )
            return response
        finally:
            request_id_ctx.reset(token)


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach baseline defensive HTTP security headers."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        if settings.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


class CSRFAndOriginMiddleware(BaseHTTPMiddleware):
    """Validate Origin header and double-submit CSRF token on unsafe cookie-authenticated calls."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method not in _UNSAFE_METHODS or _is_csrf_exempt(request.url.path):
            return await call_next(request)

        # 1. Origin allowlist check whenever browser sends Origin
        origin = request.headers.get("Origin")
        if origin:
            normalized_origin = origin.strip().rstrip("/")
            if normalized_origin not in settings.allowed_origins:
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content=build_error_payload(
                        code="ORIGIN_NOT_ALLOWED",
                        message="অনুমোদিত নয় এমন উৎস থেকে অনুরোধ পাঠানো হয়েছে।",
                    ),
                )

        # 2. Double-submit CSRF check when auth cookies are attached
        has_auth_cookie = (
            ACCESS_COOKIE_NAME in request.cookies or REFRESH_COOKIE_NAME in request.cookies
        )
        if has_auth_cookie:
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
            csrf_header = request.headers.get("X-CSRF-Token", "")
            if (
                not csrf_cookie
                or not csrf_header
                or not constant_time_equals(csrf_cookie, csrf_header)
            ):
                return JSONResponse(
                    status_code=status.HTTP_403_FORBIDDEN,
                    content=build_error_payload(
                        code="CSRF_INVALID",
                        message="নিরাপত্তা যাচাই (CSRF) ব্যর্থ হয়েছে। পেজটি রিলোড করে আবার চেষ্টা করুন।",
                    ),
                )

        return await call_next(request)

"""Security helpers: Argon2id password hashing, JWT, httpOnly cookies, CSRF, token hashing."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from fastapi import Response
from jwt import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import settings
from app.core.exceptions import UnauthorizedError

# Cookie names (consistent across auth, cart, support modules)
ACCESS_COOKIE_NAME = "iona_at"
REFRESH_COOKIE_NAME = "iona_rt"
CSRF_COOKIE_NAME = "iona_csrf"
CART_COOKIE_NAME = "iona_cart"
SUPPORT_COOKIE_NAME = "iona_support"

_password_hash = PasswordHash.recommended()


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hash.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against an Argon2id hash."""
    if not plain_password or not password_hash:
        return False
    try:
        return _password_hash.verify(plain_password, password_hash)
    except Exception:
        return False


def hash_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest of an opaque token for safe DB storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    """Compare two secrets/tokens in constant time."""
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def generate_csrf_token() -> str:
    """Generate a URL-safe random CSRF token."""
    return secrets.token_urlsafe(32)


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a cryptographically secure opaque token."""
    return secrets.token_urlsafe(nbytes)


def create_access_token(
    subject: str,
    *,
    extra_claims: dict[str, Any] | None = None,
    ttl_minutes: int | None = None,
) -> str:
    """Create a signed JWT access token."""
    now = datetime.now(UTC)
    expires_delta = timedelta(
        minutes=ttl_minutes if ttl_minutes is not None else settings.JWT_ACCESS_TTL_MINUTES
    )
    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + expires_delta).timestamp()),
        "jti": secrets.token_urlsafe(12),
    }
    if extra_claims:
        payload.update(extra_claims)
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a JWT access token."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["sub", "exp", "type"]},
        )
    except InvalidTokenError as exc:
        raise UnauthorizedError(
            "সেশনের মেয়াদ শেষ অথবা টোকেনটি সঠিক নয়। অনুগ্রহ করে আবার লগইন করুন।",
            code="INVALID_TOKEN",
        ) from exc

    if payload.get("type") != "access":
        raise UnauthorizedError(
            "সেশনের টোকেনটি বৈধ নয়।",
            code="INVALID_TOKEN_TYPE",
        )
    return payload


def set_csrf_cookie(response: Response, token: str | None = None) -> str:
    """Set the readable CSRF cookie used for double-submit validation."""
    csrf_value = token or generate_csrf_token()
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_value,
        max_age=settings.REFRESH_TTL_DAYS * 86400,
        path="/",
        domain=settings.cookie_domain_or_none,
        secure=settings.COOKIE_SECURE,
        httponly=False,
        samesite="lax",
    )
    return csrf_value


def set_auth_cookies(
    response: Response,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str | None = None,
) -> str:
    """Attach httpOnly access & refresh cookies plus CSRF cookie to a response."""
    domain = settings.cookie_domain_or_none
    secure = settings.COOKIE_SECURE

    response.set_cookie(
        key=ACCESS_COOKIE_NAME,
        value=access_token,
        max_age=settings.JWT_ACCESS_TTL_MINUTES * 60,
        path="/",
        domain=domain,
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=settings.REFRESH_TTL_DAYS * 86400,
        path="/api/v1/auth",
        domain=domain,
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    return set_csrf_cookie(response, csrf_token)


def clear_auth_cookies(response: Response) -> None:
    """Clear auth cookies (access, refresh, CSRF) using matching domain/path."""
    domain = settings.cookie_domain_or_none
    secure = settings.COOKIE_SECURE

    response.delete_cookie(
        key=ACCESS_COOKIE_NAME,
        path="/",
        domain=domain,
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path="/api/v1/auth",
        domain=domain,
        secure=secure,
        httponly=True,
        samesite="lax",
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path="/",
        domain=domain,
        secure=secure,
        httponly=False,
        samesite="lax",
    )

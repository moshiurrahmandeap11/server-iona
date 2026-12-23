"""Google OAuth 2.0 Authorization Code + PKCE (S256) helpers."""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode, urlsplit

import httpx

from app.core.config import settings
from app.core.redis import get_redis
from app.modules.auth.exceptions import (
    OAuthNotConfiguredError,
    OAuthProviderError,
    OAuthRedirectNotAllowedError,
    OAuthStateError,
)

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
GOOGLE_OAUTH_STATE_TTL_SECONDS = 600
_STATE_KEY_PREFIX = "oauth:google:state:"

# Development/test fallback when Redis is unavailable (never used in production)
_in_memory_states: dict[str, dict[str, str]] = {}


@dataclass(frozen=True, slots=True)
class PKCEPair:
    code_verifier: str
    code_challenge: str


@dataclass(frozen=True, slots=True)
class GoogleStatePayload:
    code_verifier: str
    redirect_to: str


@dataclass(frozen=True, slots=True)
class GoogleUserInfo:
    provider_account_id: str
    email: str
    email_verified: bool
    full_name: str
    avatar_url: str | None


def generate_pkce_pair() -> PKCEPair:
    """Generate an RFC 7636 PKCE verifier and S256 challenge."""
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return PKCEPair(code_verifier=verifier, code_challenge=challenge)


def generate_state() -> str:
    return secrets.token_urlsafe(32)


def validate_redirect_url(redirect_to: str | None) -> str:
    """Ensure post-OAuth redirect targets an allowed origin or safe relative path."""
    default_target = f"{settings.STORE_URL.rstrip('/')}/"
    if not redirect_to:
        return default_target

    candidate = redirect_to.strip()
    if not candidate:
        return default_target

    # Allow safe app-relative paths (reject protocol-relative '//evil.com')
    if candidate.startswith("/"):
        if candidate.startswith("//") or "\\" in candidate:
            raise OAuthRedirectNotAllowedError()
        return f"{settings.STORE_URL.rstrip('/')}{candidate}"

    parsed = urlsplit(candidate)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise OAuthRedirectNotAllowedError()

    origin = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    if origin not in settings.allowed_origins:
        raise OAuthRedirectNotAllowedError()

    return candidate


async def store_oauth_state(state: str, payload: GoogleStatePayload) -> None:
    """Persist PKCE verifier and validated redirect URI keyed by state."""
    data = json.dumps(
        {
            "code_verifier": payload.code_verifier,
            "redirect_to": payload.redirect_to,
        }
    )
    client = get_redis()
    if client is not None:
        try:
            await client.set(
                f"{_STATE_KEY_PREFIX}{state}",
                data,
                ex=GOOGLE_OAUTH_STATE_TTL_SECONDS,
            )
            return
        except Exception:
            if settings.is_production:
                raise OAuthStateError() from None

    if settings.is_production:
        raise OAuthStateError()

    _in_memory_states[state] = {
        "code_verifier": payload.code_verifier,
        "redirect_to": payload.redirect_to,
    }


async def consume_oauth_state(state: str) -> GoogleStatePayload:
    """Retrieve and atomically delete OAuth state (single-use CSRF/PKCE protection)."""
    if not state or len(state) < 16:
        raise OAuthStateError()

    client = get_redis()
    if client is not None:
        key = f"{_STATE_KEY_PREFIX}{state}"
        try:
            raw = await client.get(key)
            if raw:
                await client.delete(key)
                parsed = json.loads(str(raw))
                return GoogleStatePayload(
                    code_verifier=str(parsed["code_verifier"]),
                    redirect_to=str(parsed["redirect_to"]),
                )
        except Exception:
            if settings.is_production:
                raise OAuthStateError() from None

    if not settings.is_production:
        mem = _in_memory_states.pop(state, None)
        if mem is not None:
            return GoogleStatePayload(
                code_verifier=mem["code_verifier"],
                redirect_to=mem["redirect_to"],
            )

    raise OAuthStateError()


def build_google_authorization_url(
    *,
    state: str,
    code_challenge: str,
) -> str:
    """Build Google OAuth2 authorization URL with PKCE S256."""
    if not settings.GOOGLE_CLIENT_ID:
        raise OAuthNotConfiguredError()

    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urlencode(params)}"


async def exchange_code_for_userinfo(
    *,
    code: str,
    code_verifier: str,
) -> GoogleUserInfo:
    """Exchange Google authorization code + PKCE verifier and fetch verified userinfo."""
    if not settings.GOOGLE_CLIENT_ID or not settings.GOOGLE_CLIENT_SECRET:
        raise OAuthNotConfiguredError()

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            token_resp = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "client_id": settings.GOOGLE_CLIENT_ID,
                    "client_secret": settings.GOOGLE_CLIENT_SECRET,
                    "code": code,
                    "code_verifier": code_verifier,
                    "grant_type": "authorization_code",
                    "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                },
            )
            if token_resp.status_code != 200:
                raise OAuthProviderError()
            token_data: dict[str, Any] = token_resp.json()
            access_token = str(token_data.get("access_token") or "")
            if not access_token:
                raise OAuthProviderError()

            userinfo_resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if userinfo_resp.status_code != 200:
                raise OAuthProviderError()
            info: dict[str, Any] = userinfo_resp.json()
    except OAuthProviderError:
        raise
    except Exception as exc:
        raise OAuthProviderError() from exc

    sub = str(info.get("sub") or "").strip()
    email = str(info.get("email") or "").strip().lower()
    if not sub or not email:
        raise OAuthProviderError()

    return GoogleUserInfo(
        provider_account_id=sub,
        email=email,
        email_verified=bool(info.get("email_verified", False)),
        full_name=str(info.get("name") or email.split("@")[0]).strip(),
        avatar_url=str(info["picture"]).strip() if info.get("picture") else None,
    )

"""Smoke tests for health, unified error envelopes, shared helpers, and security utilities."""

from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI
from httpx import AsyncClient

from app.core.config import Settings
from app.core.exceptions import UnauthorizedError
from app.core.security import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    create_access_token,
    decode_access_token,
    generate_csrf_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.shared.ids import generate_order_number, uuid7
from app.shared.money import format_bdt, poisha_to_taka_str, taka_to_poisha
from app.shared.phone import is_valid_bd_phone, mask_phone, normalize_bd_phone
from app.shared.slug import slugify


async def test_health_endpoint(client: AsyncClient) -> None:
    response = await client.get("/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "server-iona"
    assert response.headers.get("X-Request-ID")
    assert response.headers.get("X-Content-Type-Options") == "nosniff"
    assert response.headers.get("X-Frame-Options") == "DENY"


async def test_api_meta_endpoint(client: AsyncClient) -> None:
    response = await client.get("/api/v1/meta")
    assert response.status_code == 200
    assert response.json()["api_version"] == "v1"


async def test_unified_404_error_envelope(client: AsyncClient) -> None:
    response = await client.get("/api/v1/does-not-exist", headers={"X-Request-ID": "req-404-test"})
    assert response.status_code == 404
    body = response.json()
    assert "error" in body
    err = body["error"]
    assert err["code"] == "NOT_FOUND"
    assert isinstance(err["message"], str) and err["message"]
    assert err["request_id"] == "req-404-test"


async def test_unified_422_validation_error_envelope(client: AsyncClient) -> None:
    response = await client.post("/api/v1/_test/validate", json={"phone": "01712345678"})
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert isinstance(body["error"]["details"], list)
    assert body["error"]["details"][0]["field"] == "quantity"
    assert body["error"]["request_id"]


async def test_csrf_protection_enforced_when_auth_cookie_present(
    client: AsyncClient, test_app: FastAPI
) -> None:
    assert test_app is not None
    # With auth cookie but no CSRF header -> 403
    client.cookies.set(ACCESS_COOKIE_NAME, "dummy-token")
    client.cookies.set(CSRF_COOKIE_NAME, "expected-csrf")
    blocked = await client.post(
        "/api/v1/_test/validate",
        json={"phone": "01712345678", "quantity": 1},
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "CSRF_INVALID"

    # With matching CSRF header -> passes CSRF check
    allowed = await client.post(
        "/api/v1/_test/validate",
        json={"phone": "01712345678", "quantity": 2},
        headers={"X-CSRF-Token": "expected-csrf"},
    )
    assert allowed.status_code == 200
    assert allowed.json() == {"ok": True, "quantity": 2}


async def test_origin_check_blocks_unknown_origin(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/_test/validate",
        json={"phone": "01712345678", "quantity": 1},
        headers={"Origin": "https://evil.example.com"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"


def test_phone_helpers() -> None:
    assert normalize_bd_phone("01712345678") == "01712345678"
    assert normalize_bd_phone("+880 1712-345678") == "01712345678"
    assert normalize_bd_phone("8801912345678") == "01912345678"
    assert normalize_bd_phone("০১৭১২৩৪৫৬৭৮") == "01712345678"
    assert is_valid_bd_phone("01300000000") is True
    assert is_valid_bd_phone("01200000000") is False
    assert is_valid_bd_phone("0171234567") is False
    assert mask_phone("01712345678") == "017****5678"


def test_money_helpers() -> None:
    assert taka_to_poisha(1250) == 125000
    assert taka_to_poisha("199.50") == 19950
    assert poisha_to_taka_str(125000) == "1250"
    assert poisha_to_taka_str(125050) == "1250.50"
    assert format_bdt(125000) == "৳1,250"
    assert format_bdt(125050) == "৳1,250.50"
    with pytest.raises(TypeError):
        taka_to_poisha(12.5)  # type: ignore[arg-type]


def test_id_and_slug_helpers() -> None:
    u1 = uuid7()
    u2 = uuid7()
    assert isinstance(u1, uuid.UUID)
    assert u1.version == 7
    assert u2.version == 7
    assert u1 != u2

    order_no = generate_order_number()
    assert order_no.startswith("IONA-")
    parts = order_no.split("-")
    assert len(parts) == 3
    assert len(parts[1]) == 6
    assert len(parts[2]) == 4

    assert slugify("Premium Dubai Borka!") == "premium-dubai-borka"
    assert slugify("কালো বোরকা ২০২৬", allow_unicode=True) == "কালো-বোরকা-২০২৬"


def test_security_password_jwt_and_tokens() -> None:
    hashed = hash_password("StrongP@ss123!")
    assert hashed != "StrongP@ss123!"
    assert verify_password("StrongP@ss123!", hashed) is True
    assert verify_password("WrongP@ss", hashed) is False

    token = create_access_token("user-123", extra_claims={"roles": ["customer"]})
    claims = decode_access_token(token)
    assert claims["sub"] == "user-123"
    assert claims["type"] == "access"
    assert claims["roles"] == ["customer"]

    with pytest.raises(UnauthorizedError):
        decode_access_token("not.a.valid.jwt")

    csrf = generate_csrf_token()
    assert len(csrf) >= 32
    assert len(hash_token(csrf)) == 64


def test_production_requires_jwt_secret() -> None:
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(APP_ENV="production", JWT_SECRET="", _env_file=None)  # type: ignore[call-arg]

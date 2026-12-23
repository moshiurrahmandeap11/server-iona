"""Comprehensive unit & FastAPI integration tests for Wave 2 (users, rbac, auth)."""

from __future__ import annotations

import hashlib
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import pytest
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session as SyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.core.config import settings
from app.core.database import get_session
from app.core.permissions import (
    CurrentUser,
    get_current_user,
    get_current_user_optional,
    require_all_permissions,
    require_any_permission,
    require_permission,
    require_staff,
)
from app.core.security import (
    ACCESS_COOKIE_NAME,
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    create_access_token,
    hash_password,
    hash_token,
)
from app.db import registry as _registry  # noqa: F401
from app.main import create_app
from app.modules.auth import google as google_oauth
from app.modules.auth import service as auth_service
from app.modules.auth.exceptions import OAuthRedirectNotAllowedError, OAuthStateError
from app.modules.auth.models import AuthToken, AuthTokenPurpose, Session
from app.modules.rbac import repository as rbac_repo
from app.modules.rbac import service as rbac_service
from app.modules.rbac.constants import PERMISSION_SPECS, SUPER_ADMIN_ROLE_KEY
from app.modules.rbac.exceptions import (
    LastSuperAdminError,
    PrivilegeEscalationError,
    SystemRoleError,
)
from app.modules.rbac.models import UserRole
from app.modules.rbac.schemas import RolePermissionsUpdateRequest
from app.modules.users.enums import UserStatus
from app.modules.users.models import User


class _SyncAsAsyncSession:
    """Minimal AsyncSession adapter over SQLite in-memory SQLAlchemy Session for testing."""

    def __init__(self, sync_session: SyncSession) -> None:
        self._s = sync_session

    def add(self, instance: object) -> None:
        self._s.add(instance)

    def add_all(self, instances: list[object]) -> None:
        self._s.add_all(instances)

    async def flush(self) -> None:
        self._s.flush()

    async def commit(self) -> None:
        self._s.commit()

    async def rollback(self) -> None:
        self._s.rollback()

    async def refresh(self, instance: object) -> None:
        self._s.refresh(instance)

    async def delete(self, instance: object) -> None:
        self._s.delete(instance)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._s.execute(statement, *args, **kwargs)

    async def close(self) -> None:
        self._s.close()


class _FakeRedis:
    """In-memory async Redis double supporting get/set/delete for cache & OAuth state tests."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.store.get(key)

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        return True

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            if self.store.pop(key, None) is not None:
                removed += 1
        return removed


@dataclass
class _CapturedEmail:
    kind: str
    to_email: str
    full_name: str
    action_url: str
    token: str


@pytest.fixture
def fake_redis(monkeypatch: pytest.MonkeyPatch) -> _FakeRedis:
    redis_double = _FakeRedis()
    monkeypatch.setattr("app.modules.rbac.service.get_redis", lambda: redis_double)
    monkeypatch.setattr("app.modules.users.dependencies.get_redis", lambda: redis_double)
    monkeypatch.setattr("app.modules.auth.google.get_redis", lambda: redis_double)
    # Disable rate limiting in unit tests (tested independently)
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    return redis_double


@pytest.fixture
def captured_emails() -> list[_CapturedEmail]:
    items: list[_CapturedEmail] = []

    async def _sender(
        *,
        kind: str,
        to_email: str,
        full_name: str,
        action_url: str,
        token: str,
    ) -> None:
        items.append(
            _CapturedEmail(
                kind=kind,
                to_email=to_email,
                full_name=full_name,
                action_url=action_url,
                token=token,
            )
        )

    auth_service.register_auth_email_sender(_sender)
    return items


@pytest.fixture
async def db_session() -> AsyncIterator[_SyncAsAsyncSession]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    # Create only Wave 2 tables (other modules may not exist yet)
    wave2_table_names = {
        "users",
        "addresses",
        "roles",
        "permissions",
        "role_permissions",
        "user_roles",
        "oauth_accounts",
        "sessions",
        "auth_tokens",
    }
    tables = [
        tbl
        for name, tbl in SQLModel.metadata.tables.items()
        if name in wave2_table_names
    ]
    SQLModel.metadata.create_all(engine, tables=tables)

    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    sync_sess = factory()
    adapter = _SyncAsAsyncSession(sync_sess)
    try:
        yield adapter
    finally:
        sync_sess.close()
        engine.dispose()


@pytest.fixture
def wave2_app(
    db_session: _SyncAsAsyncSession,
    fake_redis: _FakeRedis,
    captured_emails: list[_CapturedEmail],
) -> FastAPI:
    app = create_app()

    async def _override_get_session() -> AsyncIterator[_SyncAsAsyncSession]:
        yield db_session

    app.dependency_overrides[get_session] = _override_get_session  # type: ignore[assignment]

    # Add lightweight probe routes for testing permission dependency helpers
    @app.get("/api/v1/_probe/optional")
    async def _probe_optional(
        user: CurrentUser | None = Depends(get_current_user_optional),
    ) -> dict[str, object]:
        return {"email": user.email if user else None}

    @app.get("/api/v1/_probe/staff")
    async def _probe_staff(user: CurrentUser = Depends(require_staff)) -> dict[str, object]:
        return {"email": user.email, "roles": sorted(user.roles)}

    @app.get("/api/v1/_probe/any")
    async def _probe_any(
        user: CurrentUser = Depends(require_any_permission("product:create", "order:verify")),
    ) -> dict[str, object]:
        return {"ok": True, "email": user.email}

    @app.get("/api/v1/_probe/all")
    async def _probe_all(
        user: CurrentUser = Depends(require_all_permissions("product:create", "payment:verify")),
    ) -> dict[str, object]:
        return {"ok": True, "email": user.email}

    @app.get("/api/v1/_probe/perm-custom")
    async def _probe_custom(
        user: CurrentUser = Depends(require_permission("ultra:secret")),
    ) -> dict[str, object]:
        return {"ok": True, "email": user.email}

    @app.get("/api/v1/_probe/me")
    async def _probe_me(user: CurrentUser = Depends(get_current_user)) -> dict[str, object]:
        return {"id": str(user.id), "perm_ver": user.perm_ver}

    return app


@pytest.fixture
async def api_client(wave2_app: FastAPI) -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=wave2_app)
    async with AsyncClient(transport=transport, base_url="https://testserver") as client:
        yield client


def _csrf_headers(client: AsyncClient) -> dict[str, str]:
    token = client.cookies.get(CSRF_COOKIE_NAME, "")
    return {"X-CSRF-Token": token}


async def _create_seeded_user(
    session: _SyncAsAsyncSession,
    *,
    email: str,
    password: str = "StrongPass123!",
    full_name: str = "Test User",
    role_keys: list[str] | None = None,
    status: str = UserStatus.ACTIVE.value,
) -> User:
    user = User(
        email=email.lower(),
        password_hash=hash_password(password),
        full_name=full_name,
        status=status,
        perm_ver=1,
    )
    session.add(user)
    await session.flush()

    if role_keys:
        roles = await rbac_repo.get_roles_by_keys(session, role_keys)  # type: ignore[arg-type]
        for role in roles:
            session.add(UserRole(user_id=user.id, role_id=role.id, assigned_by=None))
    await session.commit()
    await session.refresh(user)
    return user


# --- Tests ---


def test_registry_contains_wave2_tables() -> None:
    expected = {
        "users",
        "addresses",
        "roles",
        "permissions",
        "role_permissions",
        "user_roles",
        "oauth_accounts",
        "sessions",
        "auth_tokens",
    }
    assert expected.issubset(set(SQLModel.metadata.tables.keys()))


async def test_register_login_me_logout_flow(
    api_client: AsyncClient,
    captured_emails: list[_CapturedEmail],
) -> None:
    # Register
    reg_resp = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "Amina@Example.com",
            "password": "Password123!",
            "full_name": "Amina Begum",
            "phone": "+880 1712-345678",
        },
    )
    assert reg_resp.status_code == 201
    data = reg_resp.json()
    assert data["user"]["email"] == "amina@example.com"
    assert data["user"]["phone"] == "01712345678"
    assert data["user"]["roles"] == []
    assert data["user"]["is_staff"] is False
    assert api_client.cookies.get(ACCESS_COOKIE_NAME)
    assert api_client.cookies.get(REFRESH_COOKIE_NAME)
    assert api_client.cookies.get(CSRF_COOKIE_NAME)
    assert len(captured_emails) == 1
    assert captured_emails[0].kind == "email_verify"

    # /me returns authenticated profile
    me_resp = await api_client.get("/api/v1/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "amina@example.com"

    # Logout requires valid CSRF token when cookie is present
    bad_logout = await api_client.post("/api/v1/auth/logout")
    assert bad_logout.status_code == 403
    assert bad_logout.json()["error"]["code"] == "CSRF_INVALID"

    # Logout with CSRF clears cookies
    ok_logout = await api_client.post("/api/v1/auth/logout", headers=_csrf_headers(api_client))
    assert ok_logout.status_code == 200
    me_after = await api_client.get("/api/v1/me")
    assert me_after.status_code == 401

    # Wrong password returns unified Bengali error envelope
    bad_login = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "amina@example.com", "password": "WrongPassword!"},
    )
    assert bad_login.status_code == 401
    assert bad_login.json()["error"]["code"] == "INVALID_CREDENTIALS"

    # Good login works
    good_login = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "amina@example.com", "password": "Password123!"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["user"]["last_login_at"] is not None


async def test_refresh_rotation_and_reuse_detection_revokes_family(
    api_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
) -> None:
    await rbac_service.seed_rbac(db_session)  # type: ignore[arg-type]
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "rotate@example.com",
            "password": "Password123!",
            "full_name": "Rotate User",
        },
    )
    assert reg.status_code == 201
    rt1 = api_client.cookies.get(REFRESH_COOKIE_NAME)
    assert rt1

    # First rotation succeeds: rt1 -> rt2
    r1 = await api_client.post("/api/v1/auth/refresh")
    assert r1.status_code == 200
    rt2 = api_client.cookies.get(REFRESH_COOKIE_NAME)
    assert rt2 and rt2 != rt1

    # Replay stolen/old rt1 -> REUSE DETECTED, revokes entire family (including rt2)
    api_client.cookies.set(REFRESH_COOKIE_NAME, rt1, path="/api/v1/auth")
    replay = await api_client.post("/api/v1/auth/refresh")
    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "REFRESH_TOKEN_REUSE_DETECTED"

    # Now even rt2 is revoked!
    api_client.cookies.set(REFRESH_COOKIE_NAME, rt2, path="/api/v1/auth")
    after_revoke = await api_client.post("/api/v1/auth/refresh")
    assert after_revoke.status_code == 401
    assert after_revoke.json()["error"]["code"] == "REFRESH_TOKEN_REUSE_DETECTED"


async def test_csrf_and_origin_enforcement(api_client: AsyncClient) -> None:
    # Seed session
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "csrf@example.com",
            "password": "Password123!",
            "full_name": "CSRF User",
        },
    )
    assert reg.status_code == 201

    # Bad Origin rejected
    bad_origin = await api_client.patch(
        "/api/v1/me",
        json={"full_name": "Hacked"},
        headers={**_csrf_headers(api_client), "Origin": "https://evil.attacker"},
    )
    assert bad_origin.status_code == 403
    assert bad_origin.json()["error"]["code"] == "ORIGIN_NOT_ALLOWED"

    # Missing CSRF header rejected
    no_csrf = await api_client.patch("/api/v1/me", json={"full_name": "No CSRF"})
    assert no_csrf.status_code == 403
    assert no_csrf.json()["error"]["code"] == "CSRF_INVALID"

    # Valid Origin + CSRF succeeds
    ok = await api_client.patch(
        "/api/v1/me",
        json={"full_name": "Updated Name"},
        headers={**_csrf_headers(api_client), "Origin": settings.STORE_URL},
    )
    assert ok.status_code == 200
    assert ok.json()["full_name"] == "Updated Name"


async def test_permission_matrix_and_multi_role_staff_customer(
    api_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
) -> None:
    await rbac_service.seed_rbac(db_session)  # type: ignore[arg-type]

    # Unauthenticated optional probe returns None
    opt_anon = await api_client.get("/api/v1/_probe/optional")
    assert opt_anon.status_code == 200
    assert opt_anon.json()["email"] is None

    # Regular customer (no roles)
    customer = await _create_seeded_user(db_session, email="cust@iona.bd")
    cust_token = create_access_token(str(customer.id), extra_claims={"perm_ver": 1})
    api_client.cookies.set(ACCESS_COOKIE_NAME, cust_token)

    assert (await api_client.get("/api/v1/_probe/optional")).json()["email"] == "cust@iona.bd"
    assert (await api_client.get("/api/v1/_probe/staff")).status_code == 403
    assert (await api_client.get("/api/v1/admin/roles")).status_code == 403

    # Editor can create products, cannot verify payments
    editor = await _create_seeded_user(db_session, email="editor@iona.bd", role_keys=["editor"])
    editor_token = create_access_token(str(editor.id), extra_claims={"perm_ver": 1})
    api_client.cookies.set(ACCESS_COOKIE_NAME, editor_token)

    assert (await api_client.get("/api/v1/_probe/staff")).status_code == 200
    assert (await api_client.get("/api/v1/_probe/any")).status_code == 200
    assert (await api_client.get("/api/v1/_probe/all")).status_code == 403

    # Multi-role staff (editor + moderator) gets union of permissions AND customer /me/addresses
    combo = await _create_seeded_user(
        db_session,
        email="combo@iona.bd",
        role_keys=["editor", "moderator"],
    )
    combo_token = create_access_token(str(combo.id), extra_claims={"perm_ver": 1})
    api_client.cookies.set(ACCESS_COOKIE_NAME, combo_token)
    api_client.cookies.set(CSRF_COOKIE_NAME, "combo-csrf")

    assert (await api_client.get("/api/v1/_probe/all")).status_code == 200
    assert (await api_client.get("/api/v1/_probe/perm-custom")).status_code == 403
    addr_resp = await api_client.post(
        "/api/v1/me/addresses",
        json={
            "label": "Home",
            "recipient_name": "Combo User",
            "phone": "01711223344",
            "division": "Mymensingh",
            "district": "Netrokona",
            "area": "Sadar",
            "address_line": "Station Road, Netrokona",
        },
        headers={"X-CSRF-Token": "combo-csrf"},
    )
    assert addr_resp.status_code == 201
    assert addr_resp.json()["is_default"] is True

    # super_admin bypasses even nonexistent custom permissions
    sa = await _create_seeded_user(
        db_session, email="boss@iona.bd", role_keys=[SUPER_ADMIN_ROLE_KEY]
    )
    sa_token = create_access_token(str(sa.id), extra_claims={"perm_ver": 1})
    api_client.cookies.set(ACCESS_COOKIE_NAME, sa_token)
    assert (await api_client.get("/api/v1/_probe/perm-custom")).status_code == 200


async def test_suspended_user_and_perm_ver_invalidation(
    api_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
) -> None:
    await rbac_service.seed_rbac(db_session)  # type: ignore[arg-type]

    staff = await _create_seeded_user(db_session, email="staff@iona.bd", role_keys=["editor"])
    old_token = create_access_token(str(staff.id), extra_claims={"perm_ver": 1})
    api_client.cookies.set(ACCESS_COOKIE_NAME, old_token)

    # Works initially
    assert (await api_client.get("/api/v1/_probe/me")).status_code == 200

    # Updating editor role permissions bumps staff.perm_ver & clears cache
    sa = await _create_seeded_user(
        db_session, email="sa@iona.bd", role_keys=[SUPER_ADMIN_ROLE_KEY]
    )
    sa_principal = CurrentUser(
        id=sa.id,
        email=sa.email,
        full_name=sa.full_name,
        phone=None,
        roles=frozenset({SUPER_ADMIN_ROLE_KEY}),
        permissions=frozenset({"*"}),
        is_staff=True,
        is_super_admin=True,
        perm_ver=1,
    )
    editor_role = await rbac_repo.get_role_by_key(db_session, "editor")  # type: ignore[arg-type]
    assert editor_role is not None
    await rbac_service.set_role_permissions(
        db_session,  # type: ignore[arg-type]
        sa_principal,
        editor_role.id,
        RolePermissionsUpdateRequest(permissions=["dashboard:read", "product:read"]),
    )

    # Old token with perm_ver=1 is immediately rejected!
    stale_resp = await api_client.get("/api/v1/_probe/me")
    assert stale_resp.status_code == 401
    assert stale_resp.json()["error"]["code"] == "PERMISSION_VERSION_MISMATCH"

    # Fresh token with perm_ver=2 works again
    fresh_token = create_access_token(str(staff.id), extra_claims={"perm_ver": 2})
    api_client.cookies.set(ACCESS_COOKIE_NAME, fresh_token)
    assert (await api_client.get("/api/v1/_probe/me")).status_code == 200

    # Suspended user rejected immediately with 401
    suspended = await _create_seeded_user(
        db_session,
        email="banned@iona.bd",
        status=UserStatus.SUSPENDED.value,
    )
    suspended_token = create_access_token(str(suspended.id), extra_claims={"perm_ver": 1})
    api_client.cookies.set(ACCESS_COOKIE_NAME, suspended_token)
    banned_resp = await api_client.get("/api/v1/_probe/me")
    assert banned_resp.status_code == 401
    assert banned_resp.json()["error"]["code"] == "ACCOUNT_INACTIVE"


async def test_rbac_seed_idempotency_and_safety_rules(
    db_session: _SyncAsAsyncSession,
    fake_redis: _FakeRedis,
) -> None:
    first = await rbac_service.seed_rbac(db_session)  # type: ignore[arg-type]
    second = await rbac_service.seed_rbac(db_session)  # type: ignore[arg-type]
    assert first["permissions_total"] == len(PERMISSION_SPECS)
    assert second["permissions_created"] == 0
    assert second["roles_created"] == 0
    assert second["roles_total"] == 5

    # System role cannot be deleted
    viewer = await rbac_repo.get_role_by_key(db_session, "viewer")  # type: ignore[arg-type]
    assert viewer is not None
    with pytest.raises(SystemRoleError):
        await rbac_service.delete_role(db_session, viewer.id)  # type: ignore[arg-type]

    # Last super_admin cannot be demoted
    sa = await _create_seeded_user(
        db_session, email="onlysa@iona.bd", role_keys=[SUPER_ADMIN_ROLE_KEY]
    )
    sa_principal = CurrentUser(
        id=sa.id,
        email=sa.email,
        full_name=sa.full_name,
        phone=None,
        roles=frozenset({SUPER_ADMIN_ROLE_KEY}),
        permissions=frozenset({"*"}),
        is_staff=True,
        is_super_admin=True,
        perm_ver=1,
    )
    with pytest.raises(LastSuperAdminError):
        await rbac_service.assign_roles_to_user(
            db_session,  # type: ignore[arg-type]
            actor=sa_principal,
            target_user_id=sa.id,
            role_keys=["admin"],
        )

    # Admin without role:manage cannot assign super_admin role
    admin_user = await _create_seeded_user(db_session, email="op@iona.bd", role_keys=["admin"])
    admin_profile = await rbac_service.get_user_access_profile(db_session, admin_user.id)  # type: ignore[arg-type]
    admin_principal = CurrentUser(
        id=admin_user.id,
        email=admin_user.email,
        full_name=admin_user.full_name,
        phone=None,
        roles=admin_profile.roles,
        permissions=admin_profile.permissions,
        is_staff=True,
        is_super_admin=False,
        perm_ver=1,
    )
    victim = await _create_seeded_user(db_session, email="victim@iona.bd")
    with pytest.raises(PrivilegeEscalationError):
        await rbac_service.assign_roles_to_user(
            db_session,  # type: ignore[arg-type]
            actor=admin_principal,
            target_user_id=victim.id,
            role_keys=[SUPER_ADMIN_ROLE_KEY],
        )


async def test_addresses_single_default_and_idor_protection(
    api_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
) -> None:
    alice = await _create_seeded_user(db_session, email="alice@iona.bd")
    bob = await _create_seeded_user(db_session, email="bob@iona.bd")

    alice_token = create_access_token(str(alice.id), extra_claims={"perm_ver": 1})
    bob_token = create_access_token(str(bob.id), extra_claims={"perm_ver": 1})

    api_client.cookies.set(ACCESS_COOKIE_NAME, alice_token)
    api_client.cookies.set(CSRF_COOKIE_NAME, "csrf-alice")
    headers = {"X-CSRF-Token": "csrf-alice"}

    a1 = await api_client.post(
        "/api/v1/me/addresses",
        json={
            "label": "Home",
            "recipient_name": "Alice",
            "phone": "01711111111",
            "division": "Mymensingh",
            "district": "Netrokona",
            "area": "Sadar",
            "address_line": "House 1, Road 2, Netrokona",
        },
        headers=headers,
    )
    assert a1.status_code == 201
    assert a1.json()["is_default"] is True
    addr1_id = a1.json()["id"]

    a2 = await api_client.post(
        "/api/v1/me/addresses",
        json={
            "label": "Office",
            "recipient_name": "Alice",
            "phone": "01722222222",
            "division": "Dhaka",
            "district": "Dhaka",
            "area": "Mirpur",
            "address_line": "House 9, Section 10, Mirpur",
            "is_default": True,
        },
        headers=headers,
    )
    assert a2.status_code == 201
    assert a2.json()["is_default"] is True
    addr2_id = a2.json()["id"]

    listed = (await api_client.get("/api/v1/me/addresses")).json()
    defaults = [row["id"] for row in listed if row["is_default"]]
    assert defaults == [addr2_id]

    # Deleting current default promotes remaining address
    del_resp = await api_client.delete(f"/api/v1/me/addresses/{addr2_id}", headers=headers)
    assert del_resp.status_code == 204
    listed_after = (await api_client.get("/api/v1/me/addresses")).json()
    assert len(listed_after) == 1
    assert listed_after[0]["id"] == addr1_id
    assert listed_after[0]["is_default"] is True

    # Bob cannot access or delete Alice's address (IDOR check)
    api_client.cookies.set(ACCESS_COOKIE_NAME, bob_token)
    api_client.cookies.set(CSRF_COOKIE_NAME, "csrf-bob")
    assert (await api_client.get(f"/api/v1/me/addresses/{addr1_id}")).status_code == 404
    assert (
        await api_client.delete(
            f"/api/v1/me/addresses/{addr1_id}", headers={"X-CSRF-Token": "csrf-bob"}
        )
    ).status_code == 404


async def test_verify_email_and_password_reset_revokes_all_sessions(
    api_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
    captured_emails: list[_CapturedEmail],
) -> None:
    # Register -> captures email_verify token
    reg = await api_client.post(
        "/api/v1/auth/register",
        json={
            "email": "resetme@iona.bd",
            "password": "OldPassword123!",
            "full_name": "Reset User",
        },
    )
    assert reg.status_code == 201
    verify_token = captured_emails[0].token

    # Verify email succeeds once, replay fails (CSRF header sent when logged in)
    csrf_headers = _csrf_headers(api_client)
    v_ok = await api_client.post(
        "/api/v1/auth/verify-email",
        json={"token": verify_token},
        headers=csrf_headers,
    )
    assert v_ok.status_code == 200
    v_replay = await api_client.post(
        "/api/v1/auth/verify-email",
        json={"token": verify_token},
        headers=csrf_headers,
    )
    assert v_replay.status_code == 400

    # Create a second active session
    login2 = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "resetme@iona.bd", "password": "OldPassword123!"},
    )
    assert login2.status_code == 200
    rt_second = api_client.cookies.get(REFRESH_COOKIE_NAME)
    assert rt_second

    # Forgot password returns identical message for existing vs non-existing emails
    csrf_headers = _csrf_headers(api_client)
    fp_missing = await api_client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "nobody@iona.bd"},
        headers=csrf_headers,
    )
    fp_exists = await api_client.post(
        "/api/v1/auth/forgot-password",
        json={"email": "resetme@iona.bd"},
        headers=csrf_headers,
    )
    assert fp_missing.status_code == 200
    assert fp_exists.status_code == 200
    assert fp_missing.json()["message"] == fp_exists.json()["message"]

    reset_token = captured_emails[-1].token
    assert captured_emails[-1].kind == "password_reset"

    # Reset password revokes ALL sessions
    rst = await api_client.post(
        "/api/v1/auth/reset-password",
        json={"token": reset_token, "new_password": "NewPassword456!"},
        headers=csrf_headers,
    )
    assert rst.status_code == 200

    # Old refresh token is revoked
    api_client.cookies.set(REFRESH_COOKIE_NAME, rt_second, path="/api/v1/auth")
    refresh_after = await api_client.post("/api/v1/auth/refresh")
    assert refresh_after.status_code == 401

    # Old password fails, new password succeeds
    old_pw = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "resetme@iona.bd", "password": "OldPassword123!"},
    )
    assert old_pw.status_code == 401
    new_pw = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "resetme@iona.bd", "password": "NewPassword456!"},
    )
    assert new_pw.status_code == 200

    # Confirm auth_token marked used in DB
    token_row = await db_session.execute(
        SQLModel.metadata.tables["auth_tokens"].select().where(
            AuthToken.token_hash == hash_token(reset_token),
            AuthToken.purpose == AuthTokenPurpose.PASSWORD_RESET.value,
        )
    )
    assert token_row.first() is not None


async def test_google_oauth_pkce_state_and_redirect_allowlist(
    db_session: _SyncAsAsyncSession,
    fake_redis: _FakeRedis,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "test-client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_SECRET", "test-secret")

    # Redirect allowlist checks
    assert google_oauth.validate_redirect_url("/checkout").startswith(settings.STORE_URL)
    assert google_oauth.validate_redirect_url(f"{settings.ADMIN_URL}/orders").startswith(
        settings.ADMIN_URL
    )
    with pytest.raises(OAuthRedirectNotAllowedError):
        google_oauth.validate_redirect_url("https://evil.phishing/steal")
    with pytest.raises(OAuthRedirectNotAllowedError):
        google_oauth.validate_redirect_url("//evil.phishing/steal")

    # Start flow produces S256 PKCE URL
    start = await auth_service.start_google_oauth(redirect_to="/dashboard")
    parsed_qs = parse_qs(urlsplit(start.authorization_url).query)
    assert parsed_qs["code_challenge_method"] == ["S256"]
    assert parsed_qs["state"] == [start.state]
    challenge_sent = parsed_qs["code_challenge"][0]

    # Callback exchanges code, verifies PKCE challenge matches stored verifier, creates user
    async def _fake_userinfo(*, code: str, code_verifier: str) -> google_oauth.GoogleUserInfo:
        assert code == "auth-code-123"
        digest = hashlib.sha256(code_verifier.encode("ascii")).digest()
        import base64

        computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        assert computed == challenge_sent
        return google_oauth.GoogleUserInfo(
            provider_account_id="google-sub-999",
            email="farhana@gmail.com",
            email_verified=True,
            full_name="Farhana Yasmin",
            avatar_url="https://lh3.googleusercontent.com/avatar.png",
        )

    bundle, redirect_url = await auth_service.handle_google_oauth_callback(
        db_session,  # type: ignore[arg-type]
        code="auth-code-123",
        state=start.state,
        meta=auth_service.ClientMeta(user_agent="pytest", ip_address="127.0.0.1"),
        userinfo_fetcher=_fake_userinfo,
    )
    assert redirect_url.endswith("/dashboard")
    assert bundle.user_profile.email == "farhana@gmail.com"
    assert bundle.user_profile.has_password is False
    assert bundle.user_profile.email_verified_at is not None

    # State is single-use; replaying fails
    with pytest.raises(OAuthStateError):
        await auth_service.handle_google_oauth_callback(
            db_session,  # type: ignore[arg-type]
            code="auth-code-123",
            state=start.state,
            meta=auth_service.ClientMeta(),
            userinfo_fetcher=_fake_userinfo,
        )


async def test_user_sessions_list_and_idor_delete(
    api_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
) -> None:
    alice = await _create_seeded_user(db_session, email="s_alice@iona.bd")
    bob = await _create_seeded_user(db_session, email="s_bob@iona.bd")

    alice_login = await api_client.post(
        "/api/v1/auth/login",
        json={"email": "s_alice@iona.bd", "password": "StrongPass123!"},
    )
    assert alice_login.status_code == 200
    sessions_resp = await api_client.get("/api/v1/me/sessions")
    assert sessions_resp.status_code == 200
    sessions_data = sessions_resp.json()
    assert len(sessions_data) == 1
    assert sessions_data[0]["is_current"] is True
    alice_session_id = UUID(sessions_data[0]["id"])

    # Bob tries to revoke Alice's session -> 404
    bob_token = create_access_token(str(bob.id), extra_claims={"perm_ver": 1})
    api_client.cookies.set(ACCESS_COOKIE_NAME, bob_token)
    api_client.cookies.set(CSRF_COOKIE_NAME, "bob-csrf")
    bob_del = await api_client.delete(
        f"/api/v1/me/sessions/{alice_session_id}",
        headers={"X-CSRF-Token": "bob-csrf"},
    )
    assert bob_del.status_code == 404

    # Alice session still active in DB
    stmt_res = await db_session.execute(
        Session.__table__.select().where(Session.id == alice_session_id)  # type: ignore[attr-defined]
    )
    row = stmt_res.mappings().first()
    assert row is not None and row["revoked_at"] is None
    assert row["user_id"] == alice.id

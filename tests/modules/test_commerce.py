"""End-to-end tests for Wave 4B: cart, checkout, orders, payments, shipping, tracking."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session as SyncSession
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel

from app.core.config import settings
from app.core.database import get_session
from app.core.exceptions import register_exception_handlers
from app.core.permissions import CurrentUser, get_current_user, get_current_user_optional
from app.core.security import CART_COOKIE_NAME

# Register all needed SQLModel tables for SQLite test schema
from app.modules.audit import models as _audit_models  # noqa: F401
from app.modules.cart import models as _cart_models  # noqa: F401
from app.modules.cart import service as cart_service
from app.modules.cart.router import router as cart_router
from app.modules.catalog import models as _catalog_models  # noqa: F401
from app.modules.catalog.models import Category, Product, ProductVariant
from app.modules.checkout import models as _checkout_models  # noqa: F401
from app.modules.checkout import service as checkout_service
from app.modules.checkout.admin_router import router as zones_admin_router
from app.modules.checkout.router import router as checkout_router
from app.modules.coupons import models as _coupons_models  # noqa: F401
from app.modules.coupons.models import Coupon
from app.modules.inventory import models as _inventory_models  # noqa: F401
from app.modules.media import models as _media_models  # noqa: F401
from app.modules.notifications import models as _notifications_models  # noqa: F401
from app.modules.orders import models as _orders_models  # noqa: F401
from app.modules.orders import service as order_service
from app.modules.orders.admin_router import router as orders_admin_router
from app.modules.orders.enums import OrderPaymentMethod, OrderStatus
from app.modules.orders.models import Order
from app.modules.orders.router import router as orders_router
from app.modules.orders.state_machine import can_transition
from app.modules.payments import models as _payments_models  # noqa: F401
from app.modules.payments.admin_router import router as payments_admin_router
from app.modules.payments.enums import PaymentStatus
from app.modules.payments.router import router as payments_router
from app.modules.rbac import models as _rbac_models  # noqa: F401
from app.modules.settings import models as _settings_models  # noqa: F401
from app.modules.settings.models import SiteSetting
from app.modules.shipping import models as _shipping_models  # noqa: F401
from app.modules.shipping.admin_router import router as shipping_admin_router
from app.modules.tracking.router import router as tracking_router
from app.modules.users import models as _users_models  # noqa: F401
from app.modules.users.models import User
from app.shared.ids import uuid7


class _SyncAsAsyncSession:
    """Minimal AsyncSession adapter over SQLite in-memory SQLAlchemy Session."""

    def __init__(self, sync_session: SyncSession) -> None:
        self._s = sync_session

    def add(self, instance: object) -> None:
        self._s.add(instance)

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

    async def get(self, entity: Any, ident: Any) -> Any:
        return self._s.get(entity, ident)

    async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
        return self._s.execute(statement, *args, **kwargs)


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

    @event.listens_for(Coupon, "load")
    def _restore_coupon_tz(target: Coupon, _context: Any) -> None:
        if target.starts_at is not None and target.starts_at.tzinfo is None:
            target.starts_at = target.starts_at.replace(tzinfo=UTC)
        if target.expires_at is not None and target.expires_at.tzinfo is None:
            target.expires_at = target.expires_at.replace(tzinfo=UTC)

    SQLModel.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    sync_sess = factory()
    adapter = _SyncAsAsyncSession(sync_sess)
    try:
        yield adapter
    finally:
        sync_sess.close()
        engine.dispose()


@pytest.fixture
def actor_holder() -> dict[str, CurrentUser | None]:
    return {"user": None}


@pytest.fixture
async def commerce_client(
    db_session: _SyncAsAsyncSession,
    actor_holder: dict[str, CurrentUser | None],
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[AsyncClient]:
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", False)
    monkeypatch.setattr(settings, "COOKIE_SECURE", False)
    monkeypatch.setattr("app.modules.settings.service.get_redis", lambda: None)

    app = FastAPI()
    register_exception_handlers(app)

    async def _get_db() -> AsyncIterator[_SyncAsAsyncSession]:
        yield db_session

    async def _get_user() -> CurrentUser:
        if actor_holder["user"] is None:
            from app.core.exceptions import UnauthorizedError

            raise UnauthorizedError()
        return actor_holder["user"]

    async def _get_user_opt() -> CurrentUser | None:
        return actor_holder["user"]

    app.dependency_overrides[get_session] = _get_db  # type: ignore[assignment]
    app.dependency_overrides[get_current_user] = _get_user
    app.dependency_overrides[get_current_user_optional] = _get_user_opt

    prefix = "/api/v1"
    for router in (
        cart_router,
        checkout_router,
        zones_admin_router,
        orders_router,
        orders_admin_router,
        payments_router,
        payments_admin_router,
        shipping_admin_router,
        tracking_router,
    ):
        app.include_router(router, prefix=prefix)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="https://testserver") as client:
        yield client


def _make_principal(user: User, *, staff: bool = False) -> CurrentUser:
    perms = frozenset({"*"}) if staff else frozenset()
    return CurrentUser(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        phone=user.phone,
        roles=frozenset({"super_admin"}) if staff else frozenset(),
        permissions=perms,
        is_staff=staff,
        is_super_admin=staff,
        perm_ver=1,
    )


async def _seed_catalog_and_users(
    session: _SyncAsAsyncSession,
) -> dict[str, Any]:
    await checkout_service.seed_shipping_zones(session)  # type: ignore[arg-type]

    cat = Category(name="Borka", name_bn="বোরকা", slug="borka", is_active=True)
    session.add(cat)
    await session.flush()

    prod = Product(
        category_id=cat.id,
        name="Dubai Cherry Borka",
        name_bn="দুবাই চেরি বোরকা",
        slug="dubai-cherry-borka",
        base_price=200000,  # ৳2000.00
        status="active",
    )
    session.add(prod)
    await session.flush()

    variant = ProductVariant(
        product_id=prod.id,
        sku="BRK-BLK-54",
        title="Black / 54",
        price=200000,  # ৳2000.00
        stock_quantity=10,
        reserved_quantity=0,
        low_stock_threshold=2,
        is_active=True,
    )
    session.add(variant)

    admin_user = User(
        email="admin@iona.bd", full_name="Admin", phone="01700000000", status="active", perm_ver=1
    )
    customer_user = User(
        email="sadia@iona.bd",
        full_name="Sadia Islam",
        phone="01712345678",
        status="active",
        perm_ver=1,
    )
    session.add(admin_user)
    session.add(customer_user)

    now = datetime.now(UTC)
    coupon_pct = Coupon(
        code="EID10",
        title="Eid 10%",
        title_bn="ঈদ ১০% ছাড়",
        discount_type="percentage",
        discount_value=10,
        max_discount_amount=50000,  # max ৳500
        min_order_amount=100000,  # min ৳1000
        usage_limit_total=5,
        usage_limit_per_user=2,
        applies_to="all",
        starts_at=now - timedelta(days=1),
        expires_at=now + timedelta(days=10),
        is_active=True,
    )
    coupon_free_del = Coupon(
        code="FREEDEL",
        title="Free Delivery",
        title_bn="ফ্রি ডেলিভারি",
        discount_type="free_delivery",
        discount_value=0,
        min_order_amount=0,
        applies_to="all",
        starts_at=now - timedelta(days=1),
        expires_at=now + timedelta(days=10),
        is_active=True,
    )
    session.add(coupon_pct)
    session.add(coupon_free_del)

    session.add(SiteSetting(key="payment.bkash.number", value="01911223344"))
    await session.commit()
    await session.refresh(variant)
    await session.refresh(admin_user)
    await session.refresh(customer_user)

    return {
        "product": prod,
        "variant": variant,
        "admin": admin_user,
        "customer": customer_user,
    }


def _addr_payload(district: str = "Netrokona Sadar") -> dict[str, str]:
    return {
        "recipient_name": "Sadia Islam",
        "phone": "01712345678",
        "division": "Mymensingh",
        "district": district,
        "area": "Sadar",
        "address_line": "House 12, Station Road, Netrokona",
    }


# --- Tests ---


def test_compute_payment_split_exact_poisha() -> None:
    # COD with advance: subtotal ৳2000, discount ৳200, delivery ৳60 -> adv ৳60, cod ৳1800
    m, eff_d, total, adv, cod = checkout_service.compute_payment_split(
        subtotal=200000,
        discount_total=20000,
        delivery_charge=6000,
        free_delivery=False,
        requested_method="cod_with_advance",
    )
    assert (m, eff_d, total, adv, cod) == ("cod_with_advance", 6000, 186000, 6000, 180000)

    # Full bKash
    m, eff_d, total, adv, cod = checkout_service.compute_payment_split(
        subtotal=200000,
        discount_total=20000,
        delivery_charge=13000,
        free_delivery=False,
        requested_method="bkash_full",
    )
    assert (m, eff_d, total, adv, cod) == ("bkash_full", 13000, 193000, 193000, 0)

    # Free delivery coupon turns COD into cod_no_advance
    m, eff_d, total, adv, cod = checkout_service.compute_payment_split(
        subtotal=200000,
        discount_total=0,
        delivery_charge=13000,
        free_delivery=True,
        requested_method="cod_with_advance",
    )
    assert (m, eff_d, total, adv, cod) == ("cod_no_advance", 0, 200000, 0, 200000)


def test_order_state_machine_strict_transitions() -> None:
    assert can_transition(OrderStatus.PENDING, OrderStatus.CONFIRMED)
    assert can_transition(OrderStatus.PENDING, OrderStatus.CANCELLED)
    assert can_transition(OrderStatus.CONFIRMED, OrderStatus.PROCESSING)
    assert can_transition(OrderStatus.PROCESSING, OrderStatus.SHIPPED)
    assert can_transition(OrderStatus.SHIPPED, OrderStatus.DELIVERED)
    assert can_transition(OrderStatus.SHIPPED, OrderStatus.ON_HOLD)
    assert can_transition(OrderStatus.ON_HOLD, OrderStatus.RETURNED)

    assert not can_transition(OrderStatus.PENDING, OrderStatus.DELIVERED)
    assert not can_transition(OrderStatus.DELIVERED, OrderStatus.CANCELLED)
    assert not can_transition(OrderStatus.CANCELLED, OrderStatus.CONFIRMED)


async def test_seed_shipping_zones_idempotent_and_payment_methods(
    commerce_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
) -> None:
    first = await checkout_service.seed_shipping_zones(db_session)  # type: ignore[arg-type]
    second = await checkout_service.seed_shipping_zones(db_session)  # type: ignore[arg-type]
    assert first["created"] == 4
    assert second["created"] == 0
    assert second["total"] == 4

    zones = (await commerce_client.get("/api/v1/shipping-zones")).json()
    assert len(zones) == 4
    assert zones[0]["charge"] == 6000  # Netrokona Sadar ৳60
    assert zones[-1]["charge"] == 13000  # Dhaka & others ৳130

    db_session.add(SiteSetting(key="payment.bkash.number", value="01999888777"))
    await db_session.commit()
    pm = (await commerce_client.get("/api/v1/payment-methods")).json()
    assert pm["bkash_number"] == "01999888777"
    assert pm["bkash_account_type"] == "personal"


async def test_guest_cart_merge_on_login(
    commerce_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
) -> None:
    data = await _seed_catalog_and_users(db_session)
    variant: ProductVariant = data["variant"]
    customer: User = data["customer"]

    # Guest adds 2 items
    add_resp = await commerce_client.post(
        "/api/v1/cart/items",
        json={"variant_id": str(variant.id), "quantity": 2},
    )
    assert add_resp.status_code == 200
    assert add_resp.json()["subtotal"] == 400000
    guest_cookie = commerce_client.cookies.get(CART_COOKIE_NAME)
    assert guest_cookie

    # Merge into authenticated user cart
    merged = await cart_service.merge_guest_cart(
        db_session,  # type: ignore[arg-type]
        user_id=customer.id,
        guest_token=guest_cookie,
    )
    assert merged is not None
    assert merged.user_id == customer.id
    assert merged.token_hash is None


async def test_checkout_advance_split_idempotency_and_duplicate_trx(
    commerce_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
    actor_holder: dict[str, CurrentUser | None],
) -> None:
    data = await _seed_catalog_and_users(db_session)
    variant: ProductVariant = data["variant"]
    customer: User = data["customer"]
    actor_holder["user"] = _make_principal(customer, staff=False)

    # Add 1 item (৳2000) to cart
    r = await commerce_client.post(
        "/api/v1/cart/items",
        json={"variant_id": str(variant.id), "quantity": 1},
    )
    assert r.status_code == 200

    # Quote with EID10 (10% = ৳200 off) + Netrokona Sadar (৳60)
    quote_resp = await commerce_client.post(
        "/api/v1/checkout/quote",
        json={
            "district": "Netrokona Sadar",
            "coupon_code": "EID10",
            "payment_method": "cod_with_advance",
        },
    )
    assert quote_resp.status_code == 200
    q = quote_resp.json()
    assert q["subtotal"] == 200000
    assert q["discount_total"] == 20000
    assert q["delivery_charge"] == 6000
    assert q["advance_required"] == 6000
    assert q["cod_due"] == 180000
    assert q["total"] == 186000

    # Missing Idempotency-Key fails
    no_key = await commerce_client.post(
        "/api/v1/checkout",
        json={
            "customer_name": "Sadia Islam",
            "customer_phone": "01712345678",
            "shipping_address": _addr_payload(),
            "payment_method": "cod_with_advance",
            "bkash_sender_number": "01712345678",
            "bkash_trx_id": "ABC1234567",
        },
    )
    assert no_key.status_code == 400
    assert no_key.json()["error"]["code"] == "MISSING_IDEMPOTENCY_KEY"

    # Missing bKash details for cod_with_advance fails
    no_bkash = await commerce_client.post(
        "/api/v1/checkout",
        headers={"Idempotency-Key": "idem-no-bkash"},
        json={
            "customer_name": "Sadia Islam",
            "customer_phone": "01712345678",
            "shipping_address": _addr_payload(),
            "payment_method": "cod_with_advance",
        },
    )
    assert no_bkash.status_code == 400
    assert no_bkash.json()["error"]["code"] == "BKASH_DETAILS_REQUIRED"

    # Successful atomic checkout
    submit_payload = {
        "customer_name": "Sadia Islam",
        "customer_phone": "01712345678",
        "customer_email": "sadia@iona.bd",
        "shipping_address": _addr_payload(),
        "coupon_code": "EID10",
        "payment_method": "cod_with_advance",
        "bkash_sender_number": "01712345678",
        "bkash_trx_id": "trx998877",
    }
    ok = await commerce_client.post(
        "/api/v1/checkout",
        headers={"Idempotency-Key": "idem-order-1"},
        json=submit_payload,
    )
    assert ok.status_code == 201
    res = ok.json()
    assert res["idempotent_replay"] is False
    order_id = UUID(res["order"]["id"])
    assert res["order"]["advance_required"] == 6000
    assert res["order"]["cod_due"] == 180000
    assert res["order"]["payment_status"] == "pending_verification"
    assert res["order"]["items"][0]["sku"] == "BRK-BLK-54"

    # Stock reserved (1), cart cleared
    await db_session.refresh(variant)
    assert variant.reserved_quantity == 1
    assert (await commerce_client.get("/api/v1/cart")).json()["items"] == []

    # Idempotency replay returns same order without double-reserving
    replay = await commerce_client.post(
        "/api/v1/checkout",
        headers={"Idempotency-Key": "idem-order-1"},
        json=submit_payload,
    )
    assert replay.status_code == 201
    assert replay.json()["idempotent_replay"] is True
    assert UUID(replay.json()["order"]["id"]) == order_id
    await db_session.refresh(variant)
    assert variant.reserved_quantity == 1

    # Duplicate TrxID on a second order is rejected (409)
    await commerce_client.post(
        "/api/v1/cart/items",
        json={"variant_id": str(variant.id), "quantity": 1},
    )
    dup_trx = await commerce_client.post(
        "/api/v1/checkout",
        headers={"Idempotency-Key": "idem-order-2"},
        json=submit_payload,
    )
    assert dup_trx.status_code == 409
    assert dup_trx.json()["error"]["code"] == "DUPLICATE_TRX_ID"


async def test_free_delivery_coupon_allows_cod_no_advance(
    commerce_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
    actor_holder: dict[str, CurrentUser | None],
) -> None:
    data = await _seed_catalog_and_users(db_session)
    variant: ProductVariant = data["variant"]
    customer: User = data["customer"]
    actor_holder["user"] = _make_principal(customer, staff=False)

    await commerce_client.post(
        "/api/v1/cart/items",
        json={"variant_id": str(variant.id), "quantity": 1},
    )
    resp = await commerce_client.post(
        "/api/v1/checkout",
        headers={"Idempotency-Key": "idem-free-del"},
        json={
            "customer_name": "Sadia Islam",
            "customer_phone": "01712345678",
            "shipping_address": _addr_payload(district="Dhaka"),
            "coupon_code": "FREEDEL",
            "payment_method": "cod_with_advance",
        },
    )
    assert resp.status_code == 201
    order = resp.json()["order"]
    assert order["payment_method"] == "cod_no_advance"
    assert order["delivery_charge"] == 0
    assert order["advance_required"] == 0
    assert order["cod_due"] == 200000


async def test_payment_reject_retry_verify_ship_deliver_and_tracking(
    commerce_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
    actor_holder: dict[str, CurrentUser | None],
) -> None:
    data = await _seed_catalog_and_users(db_session)
    variant: ProductVariant = data["variant"]
    customer: User = data["customer"]
    admin: User = data["admin"]

    # Customer places order
    actor_holder["user"] = _make_principal(customer, staff=False)
    await commerce_client.post(
        "/api/v1/cart/items",
        json={"variant_id": str(variant.id), "quantity": 2},
    )
    chk = await commerce_client.post(
        "/api/v1/checkout",
        headers={"Idempotency-Key": "idem-full-flow"},
        json={
            "customer_name": "Sadia Islam",
            "customer_phone": "01712345678",
            "shipping_address": _addr_payload(district="Dhaka"),
            "payment_method": "cod_with_advance",
            "bkash_sender_number": "01712345678",
            "bkash_trx_id": "BADTRX001",
        },
    )
    assert chk.status_code == 201
    order_dict = chk.json()["order"]
    order_id = UUID(order_dict["id"])
    order_number = order_dict["order_number"]

    # Switch to admin
    actor_holder["user"] = _make_principal(admin, staff=True)

    # Pending verification inbox shows customer contact details
    pending_resp = await commerce_client.get("/api/v1/admin/payments/pending-verification")
    assert pending_resp.status_code == 200
    pending_items = pending_resp.json()["items"]
    assert len(pending_items) == 1
    assert pending_items[0]["customer_phone"] == "01712345678"
    assert pending_items[0]["bkash_trx_id"] == "BADTRX001"
    bad_pay_id = pending_items[0]["id"]

    # Admin logs contact attempt (unverified bKash follow-up)
    contact_resp = await commerce_client.post(
        f"/api/v1/admin/orders/{order_id}/contact",
        json={"note": "Called customer, asking to double-check TrxID"},
    )
    assert contact_resp.status_code == 200
    assert contact_resp.json()["contact_attempts"] == 1
    assert contact_resp.json()["last_contacted_at"] is not None

    # Admin rejects bad TrxID — order stays pending (NO auto-cancel!)
    rej = await commerce_client.post(
        f"/api/v1/admin/payments/{bad_pay_id}/reject",
        json={"reason": "TrxID not matched in bKash statement"},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == PaymentStatus.REJECTED.value

    # Customer retries with wrong phone -> 404
    bad_retry = await commerce_client.post(
        f"/api/v1/orders/{order_number}/bkash-retry",
        json={
            "phone": "01999999999",
            "bkash_sender_number": "01712345678",
            "bkash_trx_id": "GOODTRX002",
        },
    )
    assert bad_retry.status_code == 404

    # Customer retries with matching phone + fresh TrxID -> 201
    good_retry = await commerce_client.post(
        f"/api/v1/orders/{order_number}/bkash-retry",
        json={
            "phone": "01712345678",
            "bkash_sender_number": "01712345678",
            "bkash_trx_id": "GOODTRX002",
        },
    )
    assert good_retry.status_code == 201
    good_pay_id = good_retry.json()["id"]

    # Admin verifies -> order auto-transitions pending -> confirmed
    ver = await commerce_client.post(f"/api/v1/admin/payments/{good_pay_id}/verify")
    assert ver.status_code == 200
    assert ver.json()["status"] == PaymentStatus.VERIFIED.value

    # Invalid skip confirmed -> delivered rejected
    skip = await commerce_client.post(
        f"/api/v1/admin/orders/{order_id}/status",
        json={"status": "delivered"},
    )
    assert skip.status_code == 400
    assert skip.json()["error"]["code"] == "INVALID_ORDER_TRANSITION"

    # confirmed -> processing -> ship (commits reserved stock!)
    await commerce_client.post(
        f"/api/v1/admin/orders/{order_id}/status",
        json={"status": "processing", "note": "Packing started"},
    )
    ship = await commerce_client.post(
        f"/api/v1/admin/orders/{order_id}/ship",
        json={
            "courier_name": "Pathao",
            "tracking_code": "PTH-99881",
            "tracking_url": "https://track.pathao.example/PTH-99881",
            "delivery_fee": 12000,
        },
    )
    assert ship.status_code == 201
    shipment_id = ship.json()["id"]

    await db_session.refresh(variant)
    assert variant.stock_quantity == 8  # 10 - 2 committed
    assert variant.reserved_quantity == 0

    # Append manual shipment event
    ev = await commerce_client.post(
        f"/api/v1/admin/shipments/{shipment_id}/events",
        json={"status": "in_transit", "message": "ময়মনসিংহ হাবে পৌঁছেছে।"},
    )
    assert ev.status_code == 201
    assert len(ev.json()["events"]) == 2

    # Public tracking requires matching phone, masks phone, hides full street address
    bad_track = await commerce_client.post(
        "/api/v1/track",
        json={"order_number": order_number, "phone": "01888888888"},
    )
    assert bad_track.status_code == 404

    ok_track = await commerce_client.post(
        "/api/v1/track",
        json={"order_number": order_number, "phone": "01712345678"},
    )
    assert ok_track.status_code == 200
    t = ok_track.json()
    assert t["customer_phone_masked"] == "017****5678"
    assert "shipping_address" not in t
    assert t["shipment"]["courier_name"] == "Pathao"
    assert t["shipment"]["tracking_code"] == "PTH-99881"
    assert len(t["timeline"]) >= 4

    # Deliver order -> collects COD payment & marks order paid
    deliv = await commerce_client.post(
        f"/api/v1/admin/orders/{order_id}/status",
        json={"status": "delivered", "note": "Delivered successfully"},
    )
    assert deliv.status_code == 200
    assert deliv.json()["payment_status"] == "paid"
    assert deliv.json()["cod_due"] == 0

    # Invoice JSON/HTML + CSV export smoke check
    inv_html = await commerce_client.get(f"/api/v1/admin/orders/{order_id}/invoice?format=html")
    assert inv_html.status_code == 200
    assert order_number in inv_html.text

    csv_resp = await commerce_client.get("/api/v1/admin/orders/export")
    assert csv_resp.status_code == 200
    assert order_number in csv_resp.text


async def test_manual_facebook_order_and_guest_order_linking(
    commerce_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
    actor_holder: dict[str, CurrentUser | None],
) -> None:
    data = await _seed_catalog_and_users(db_session)
    variant: ProductVariant = data["variant"]
    admin: User = data["admin"]
    customer: User = data["customer"]
    actor_holder["user"] = _make_principal(admin, staff=True)

    manual = await commerce_client.post(
        "/api/v1/admin/orders",
        json={
            "source": "facebook",
            "external_ref": "https://fb.com/messages/t/12345",
            "customer_name": "Sadia Guest",
            "customer_phone": "01712345678",
            "customer_email": "sadia@iona.bd",
            "shipping_address": _addr_payload(district="Netrokona Sadar"),
            "payment_method": OrderPaymentMethod.COD_NO_ADVANCE.value,
            "items": [{"variant_id": str(variant.id), "quantity": 1}],
        },
    )
    assert manual.status_code == 201
    order_id = UUID(manual.json()["id"])
    assert manual.json()["source"] == "facebook"
    assert manual.json()["delivery_charge"] == 6000

    # Link guest orders to verified customer email
    linked = await order_service.link_guest_orders_by_email(
        db_session,  # type: ignore[arg-type]
        user_id=customer.id,
        verified_email="sadia@iona.bd",
    )
    assert linked == 1

    order_row = await db_session.get(Order, order_id)
    assert order_row is not None and order_row.user_id == customer.id


async def test_customer_cancel_releases_stock_and_coupon_usage(
    commerce_client: AsyncClient,
    db_session: _SyncAsAsyncSession,
    actor_holder: dict[str, CurrentUser | None],
) -> None:
    data = await _seed_catalog_and_users(db_session)
    variant: ProductVariant = data["variant"]
    customer: User = data["customer"]
    actor_holder["user"] = _make_principal(customer, staff=False)

    await commerce_client.post(
        "/api/v1/cart/items",
        json={"variant_id": str(variant.id), "quantity": 2},
    )
    chk = await commerce_client.post(
        "/api/v1/checkout",
        headers={"Idempotency-Key": "idem-cancel-me"},
        json={
            "customer_name": "Sadia Islam",
            "customer_phone": "01712345678",
            "shipping_address": _addr_payload(),
            "coupon_code": "EID10",
            "payment_method": "cod_with_advance",
            "bkash_sender_number": "01712345678",
            "bkash_trx_id": "CANCELTRX1",
        },
    )
    assert chk.status_code == 201
    order_number = chk.json()["order"]["order_number"]

    await db_session.refresh(variant)
    assert variant.reserved_quantity == 2

    cancel_resp = await commerce_client.post(
        f"/api/v1/me/orders/{order_number}/cancel",
        json={"reason": "Changed mind"},
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    await db_session.refresh(variant)
    assert variant.reserved_quantity == 0

    # Ensure coupon usage_count decremented back to 0
    coupon_res = await db_session.execute(
        Coupon.__table__.select().where(Coupon.code == "EID10")  # type: ignore[attr-defined]
    )
    assert coupon_res.mappings().first()["usage_count"] == 0

    # Random other user cannot track/view private order
    actor_holder["user"] = CurrentUser(
        id=uuid7(),
        email="other@iona.bd",
        full_name="Other",
        phone=None,
        roles=frozenset(),
        permissions=frozenset(),
        is_staff=False,
        is_super_admin=False,
        perm_ver=1,
    )
    assert (await commerce_client.get(f"/api/v1/me/orders/{order_number}")).status_code == 404
    assert (
        await commerce_client.get(f"/api/v1/me/orders/{order_number}/tracking")
    ).status_code == 404

"""Checkout service: Netrokona delivery zones, quote, bKash advance split, atomic submit."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ConflictError
from app.modules.cart import service as cart_service
from app.modules.catalog.service import CatalogService
from app.modules.checkout import repository as zone_repo
from app.modules.checkout.exceptions import (
    BkashDetailsRequiredError,
    EmptyCartError,
    MissingIdempotencyKeyError,
    ShippingZoneNotFoundError,
)
from app.modules.checkout.models import ShippingZone
from app.modules.checkout.schemas import (
    CheckoutQuoteRequest,
    CheckoutQuoteResponse,
    CheckoutSubmitRequest,
    CheckoutSubmitResponse,
    PaymentMethodsResponse,
    ShippingZoneCreateRequest,
    ShippingZoneRead,
    ShippingZoneUpdateRequest,
)
from app.modules.coupons.exceptions import CouponInvalidError
from app.modules.coupons.schemas import CouponLineItem
from app.modules.coupons.service import consume_coupon_locked, validate_and_calculate
from app.modules.inventory.service import reserve_stock
from app.modules.notifications.service import create_admin_notification
from app.modules.orders import repository as order_repo
from app.modules.orders import service as order_service
from app.modules.orders.enums import (
    OrderPaymentMethod,
    OrderPaymentStatus,
    OrderSource,
    OrderStatus,
)
from app.modules.orders.models import Order, OrderItem
from app.modules.payments.enums import PaymentMethod, PaymentPurpose, PaymentStatus
from app.modules.payments.exceptions import DuplicateTrxIdError
from app.modules.payments.models import Payment
from app.modules.payments.repository import get_by_trx_id
from app.modules.settings.service import get_bkash_config, get_setting
from app.shared.base_model import utc_now

_catalog_service = CatalogService()

# Default 4 Netrokona-centric shipping zones (seeded by scripts/seed_shipping_zones.py)
DEFAULT_SHIPPING_ZONES: tuple[dict[str, object], ...] = (
    {
        "name": "Netrokona Sadar",
        "name_bn": "নেত্রকোনা সদর",
        "districts": ["Netrokona Sadar", "নেত্রকোনা সদর"],
        "charge": 6000,  # ৳60
        "estimated_days": "Same day - 1 day",
        "estimated_days_bn": "একই দিন - ১ দিন",
        "sort_order": 1,
    },
    {
        "name": "Netrokona District (Other Upazilas)",
        "name_bn": "নেত্রকোনা জেলার অন্যান্য উপজেলা",
        "districts": [
            "Netrokona",
            "নেত্রকোনা",
            "Atpara",
            "Barhatta",
            "Durgapur",
            "Kalmakanda",
            "Kendua",
            "Khaliajuri",
            "Madan",
            "Mohanganj",
            "Purbadhala",
        ],
        "charge": 9000,  # ৳90
        "estimated_days": "1-2 days",
        "estimated_days_bn": "১-২ দিন",
        "sort_order": 2,
    },
    {
        "name": "Mymensingh Division & Nearby",
        "name_bn": "ময়মনসিংহ বিভাগ ও পার্শ্ববর্তী জেলা",
        "districts": [
            "Mymensingh",
            "ময়মনসিংহ",
            "Jamalpur",
            "জামালপুর",
            "Sherpur",
            "শেরপুর",
            "Kishoreganj",
            "কিশোরগঞ্জ",
            "Sunamganj",
            "সুনামগঞ্জ",
        ],
        "charge": 11000,  # ৳110
        "estimated_days": "2-3 days",
        "estimated_days_bn": "২-৩ দিন",
        "sort_order": 3,
    },
    {
        "name": "Dhaka & Rest of Bangladesh",
        "name_bn": "ঢাকা ও অন্যান্য জেলা",
        "districts": [
            "Dhaka",
            "ঢাকা",
            "Chattogram",
            "Rajshahi",
            "Khulna",
            "Sylhet",
            "Barishal",
            "Rangpur",
        ],
        "charge": 13000,  # ৳130
        "estimated_days": "2-4 days",
        "estimated_days_bn": "২-৪ দিন",  # noqa: RUF001
        "sort_order": 4,
    },
)


def compute_payment_split(
    *,
    subtotal: int,
    discount_total: int,
    delivery_charge: int,
    free_delivery: bool,
    requested_method: str,
) -> tuple[str, int, int, int, int]:
    """Compute exact integer-poisha split between bKash advance and COD.

    Returns:
        (effective_payment_method, effective_delivery_charge, total, advance_required, cod_due)
    """
    eff_delivery = 0 if free_delivery else delivery_charge
    goods_total = max(0, subtotal - discount_total)
    total = goods_total + eff_delivery

    if requested_method == OrderPaymentMethod.BKASH_FULL.value:
        return OrderPaymentMethod.BKASH_FULL.value, eff_delivery, total, total, 0

    if eff_delivery == 0:
        return OrderPaymentMethod.COD_NO_ADVANCE.value, 0, total, 0, total

    return OrderPaymentMethod.COD_WITH_ADVANCE.value, eff_delivery, total, eff_delivery, goods_total


async def seed_shipping_zones(session: AsyncSession) -> dict[str, int]:
    """Idempotently seed default Netrokona-centric shipping zones."""
    created = 0
    for spec in DEFAULT_SHIPPING_ZONES:
        name = str(spec["name"])
        existing = await zone_repo.get_zone_by_name(session, name)
        if existing is None:
            session.add(
                ShippingZone(
                    name=name,
                    name_bn=str(spec["name_bn"]),
                    districts=list(spec["districts"]),  # type: ignore[arg-type]
                    charge=int(spec["charge"]),  # type: ignore[arg-type]
                    estimated_days=str(spec["estimated_days"]),
                    estimated_days_bn=str(spec["estimated_days_bn"]),
                    sort_order=int(spec["sort_order"]),  # type: ignore[arg-type]
                    is_active=True,
                )
            )
            created += 1
    await session.commit()
    total = len(await zone_repo.list_zones(session, active_only=False))
    return {"created": created, "total": total}


async def list_public_zones(session: AsyncSession) -> list[ShippingZoneRead]:
    rows = await zone_repo.list_zones(session, active_only=True)
    return [ShippingZoneRead.model_validate(r) for r in rows]


async def list_admin_zones(session: AsyncSession) -> list[ShippingZoneRead]:
    rows = await zone_repo.list_zones(session, active_only=False)
    return [ShippingZoneRead.model_validate(r) for r in rows]


async def create_zone(
    session: AsyncSession, payload: ShippingZoneCreateRequest
) -> ShippingZoneRead:
    if await zone_repo.get_zone_by_name(session, payload.name) is not None:
        raise ConflictError("এই নামে একটি ডেলিভারি জোন ইতিমধ্যে বিদ্যমান।", code="ZONE_EXISTS")
    zone = ShippingZone(
        name=payload.name.strip(),
        name_bn=payload.name_bn.strip(),
        districts=[d.strip() for d in payload.districts if d.strip()],
        charge=payload.charge,
        estimated_days=payload.estimated_days.strip(),
        estimated_days_bn=payload.estimated_days_bn.strip(),
        sort_order=payload.sort_order,
        is_active=payload.is_active,
    )
    session.add(zone)
    await session.commit()
    await session.refresh(zone)
    return ShippingZoneRead.model_validate(zone)


async def update_zone(
    session: AsyncSession, zone_id: UUID, payload: ShippingZoneUpdateRequest
) -> ShippingZoneRead:
    zone = await zone_repo.get_zone_by_id(session, zone_id)
    if zone is None:
        raise ShippingZoneNotFoundError()
    data = payload.model_dump(exclude_unset=True)
    for key, value in data.items():
        if key == "districts" and value is not None:
            setattr(zone, key, [str(d).strip() for d in value if str(d).strip()])
        elif isinstance(value, str):
            setattr(zone, key, value.strip())
        else:
            setattr(zone, key, value)
    zone.updated_at = utc_now()
    session.add(zone)
    await session.commit()
    await session.refresh(zone)
    return ShippingZoneRead.model_validate(zone)


async def delete_zone(session: AsyncSession, zone_id: UUID) -> None:
    zone = await zone_repo.get_zone_by_id(session, zone_id)
    if zone is None:
        raise ShippingZoneNotFoundError()
    await session.delete(zone)
    await session.commit()


async def resolve_shipping_zone_and_charge(
    session: AsyncSession,
    *,
    zone_id: UUID | None = None,
    district: str | None = None,
) -> tuple[ShippingZone | None, int]:
    """Match zone by explicit ID, then district name, else fallback to highest/last active zone."""
    if zone_id is not None:
        zone = await zone_repo.get_zone_by_id(session, zone_id)
        if zone is None or not zone.is_active:
            raise ShippingZoneNotFoundError()
        return zone, zone.charge

    zones = await zone_repo.list_zones(session, active_only=True)
    if not zones:
        raise ShippingZoneNotFoundError("কোনো সক্রিয় ডেলিভারি জোন কনফিগার করা হয়নি।")

    if district and district.strip():
        needle = district.strip().lower()
        for zone in zones:
            if any(d.strip().lower() == needle for d in (zone.districts or [])):
                return zone, zone.charge

    # Default fallback: last active zone (typically "Dhaka & Rest of Bangladesh")
    fallback = zones[-1]
    return fallback, fallback.charge


async def get_payment_methods(session: AsyncSession) -> PaymentMethodsResponse:
    bkash = await get_bkash_config(session)
    cod_enabled = bool(await get_setting(session, "payment.cod.enabled", True))
    cod_advance = bool(await get_setting(session, "payment.cod.require_delivery_advance", True))
    return PaymentMethodsResponse(
        bkash_enabled=bkash.enabled,
        bkash_number=bkash.number,
        bkash_account_type=bkash.account_type,
        bkash_instructions_bn=bkash.instructions_bn,
        bkash_instructions_en=bkash.instructions_en,
        cod_enabled=cod_enabled,
        cod_require_delivery_advance=cod_advance,
    )


async def quote_checkout(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
    payload: CheckoutQuoteRequest,
) -> CheckoutQuoteResponse:
    cart = await cart_service.get_existing_cart(
        session, user_id=user_id, guest_token=guest_token
    )
    cart_resp = await cart_service.build_cart_response(session, cart, user_id=user_id)
    if not cart_resp.items:
        raise EmptyCartError()

    zone, raw_charge = await resolve_shipping_zone_and_charge(
        session, zone_id=payload.shipping_zone_id, district=payload.district
    )
    assert zone is not None

    coupon_code = payload.coupon_code or cart_resp.coupon_code
    discount_total = 0
    free_delivery = False
    coupon_error: str | None = None
    applied_code: str | None = None

    if coupon_code:
        coupon_items = [
            CouponLineItem(product_id=i.product_id, line_total=i.line_total)
            for i in cart_resp.items
        ]
        try:
            calc = await validate_and_calculate(
                session,
                code=coupon_code,
                subtotal=cart_resp.subtotal,
                delivery_charge=raw_charge,
                user_id=user_id,
                phone=payload.customer_phone,
                items=coupon_items,
            )
            discount_total = calc.discount_amount
            free_delivery = calc.free_delivery
            applied_code = calc.code
        except CouponInvalidError as exc:
            coupon_error = exc.message

    eff_method, eff_delivery, total, advance_req, cod_due = compute_payment_split(
        subtotal=cart_resp.subtotal,
        discount_total=discount_total,
        delivery_charge=raw_charge,
        free_delivery=free_delivery,
        requested_method=payload.payment_method,
    )
    return CheckoutQuoteResponse(
        shipping_zone_id=zone.id,
        shipping_zone_name=zone.name,
        shipping_zone_name_bn=zone.name_bn,
        estimated_days_bn=zone.estimated_days_bn,
        subtotal=cart_resp.subtotal,
        discount_total=discount_total,
        delivery_charge=eff_delivery,
        free_delivery=free_delivery,
        total=total,
        payment_method=eff_method,
        advance_required=advance_req,
        cod_due=cod_due,
        bkash_required=advance_req > 0,
        coupon_code=applied_code,
        coupon_error=coupon_error,
    )


async def submit_checkout(
    session: AsyncSession,
    *,
    user_id: UUID | None,
    guest_token: str | None,
    idempotency_key: str | None,
    payload: CheckoutSubmitRequest,
) -> CheckoutSubmitResponse:
    """Atomically create order, reserve stock, consume coupon, create payments, clear cart."""
    clean_key = (idempotency_key or "").strip()
    if not clean_key:
        raise MissingIdempotencyKeyError()

    # 1. Idempotency replay check (returns existing order without double-charging/reserving)
    existing_order = await order_repo.get_order_by_idempotency_key(session, clean_key)
    if existing_order is not None:
        detail = await order_service.build_order_detail(session, existing_order)
        return CheckoutSubmitResponse(order=detail, idempotent_replay=True)

    # 2. Load cart items and re-fetch LIVE catalog prices (never trust client amounts)
    cart = await cart_service.get_existing_cart(
        session, user_id=user_id, guest_token=guest_token
    )
    cart_resp = await cart_service.build_cart_response(session, cart, user_id=user_id)
    if cart is None or not cart_resp.items:
        raise EmptyCartError()

    # 3. Resolve Netrokona shipping zone
    zone, raw_delivery_charge = await resolve_shipping_zone_and_charge(
        session,
        zone_id=payload.shipping_zone_id,
        district=payload.shipping_address.district,
    )
    assert zone is not None

    subtotal = 0
    order_snapshots = []
    for item in cart_resp.items:
        snap = await _catalog_service.get_variant_for_order(session, item.variant_id, lock=True)
        if snap is None or not snap.is_active or snap.product_status != "active":
            raise EmptyCartError("কার্টের একটি পণ্য বর্তমানে অনুপলব্ধ।")
        line_total = snap.unit_price * item.quantity
        subtotal += line_total
        order_snapshots.append((snap, item.quantity, line_total))

    # 4. Create Order shell
    order_number = await order_service.generate_unique_order_number(session)
    order = Order(
        order_number=order_number,
        user_id=user_id,
        customer_name=payload.customer_name.strip(),
        customer_phone=payload.customer_phone,
        customer_email=str(payload.customer_email).lower() if payload.customer_email else None,
        shipping_address=payload.shipping_address.model_dump(),
        shipping_zone_id=zone.id,
        subtotal=subtotal,
        discount_total=0,
        delivery_charge=raw_delivery_charge,
        total=subtotal + raw_delivery_charge,
        advance_required=0,
        advance_paid=0,
        cod_due=0,
        payment_method=payload.payment_method,
        payment_status=OrderPaymentStatus.UNPAID.value,
        status=OrderStatus.PENDING.value,
        source=OrderSource.WEB.value,
        idempotency_key=clean_key,
        customer_note=payload.customer_note,
    )
    session.add(order)
    await session.flush()

    # 5. Lock & consume coupon if provided (or attached to cart)
    coupon_code = payload.coupon_code or cart.coupon_code
    discount_total = 0
    free_delivery = False
    if coupon_code:
        coupon_items = [
            CouponLineItem(product_id=snap.product_id, line_total=lt)
            for snap, _qty, lt in order_snapshots
        ]
        calc, _usage = await consume_coupon_locked(
            session,
            code=coupon_code,
            subtotal=subtotal,
            delivery_charge=raw_delivery_charge,
            order_id=order.id,
            user_id=user_id,
            phone=payload.customer_phone,
            items=coupon_items,
        )
        order.coupon_id = calc.coupon_id
        order.coupon_code = calc.code
        discount_total = calc.discount_amount
        free_delivery = calc.free_delivery

    # 6. Mandatory bKash Delivery Charge Advance Split (plan §16)
    eff_method, eff_delivery, total, advance_req, cod_due = compute_payment_split(
        subtotal=subtotal,
        discount_total=discount_total,
        delivery_charge=raw_delivery_charge,
        free_delivery=free_delivery,
        requested_method=payload.payment_method,
    )

    if advance_req > 0:
        if not payload.bkash_sender_number or not payload.bkash_trx_id:
            raise BkashDetailsRequiredError()
        if await get_by_trx_id(session, payload.bkash_trx_id) is not None:
            raise DuplicateTrxIdError()

    order.discount_total = discount_total
    order.delivery_charge = eff_delivery
    order.total = total
    order.advance_required = advance_req
    order.advance_paid = 0
    order.cod_due = cod_due
    order.payment_method = eff_method
    order.payment_status = (
        OrderPaymentStatus.PENDING_VERIFICATION.value
        if advance_req > 0
        else OrderPaymentStatus.UNPAID.value
    )
    session.add(order)

    # 7. Reserve stock (FOR UPDATE) + snapshot order items
    low_stock_alerts: list[str] = []
    for snap, qty, line_total in order_snapshots:
        _new_stock, _new_res, low_triggered = await reserve_stock(
            session,
            snap.variant_id,
            qty,
            reference_type="order",
            reference_id=order.id,
            note=f"Reserved for order {order.order_number}",
            created_by=user_id,
        )
        if low_triggered:
            low_stock_alerts.append(snap.sku)
        session.add(
            OrderItem(
                order_id=order.id,
                product_id=snap.product_id,
                variant_id=snap.variant_id,
                product_name=snap.product_name,
                product_name_bn=snap.product_name_bn,
                variant_title=snap.variant_title,
                sku=snap.sku,
                image_url=snap.image_url,
                unit_price=snap.unit_price,
                unit_cost=snap.unit_cost,
                quantity=qty,
                line_total=line_total,
            )
        )

    # 8. Create payment records
    if advance_req > 0:
        purpose = (
            PaymentPurpose.FULL_ORDER.value
            if eff_method == OrderPaymentMethod.BKASH_FULL.value
            else PaymentPurpose.DELIVERY_ADVANCE.value
        )
        session.add(
            Payment(
                order_id=order.id,
                method=PaymentMethod.BKASH_MANUAL.value,
                purpose=purpose,
                amount=advance_req,
                status=PaymentStatus.PENDING_VERIFICATION.value,
                bkash_sender_number=payload.bkash_sender_number,
                bkash_trx_id=payload.bkash_trx_id,
            )
        )
    if cod_due > 0:
        session.add(
            Payment(
                order_id=order.id,
                method=PaymentMethod.COD.value,
                purpose=PaymentPurpose.REMAINING_COD.value,
                amount=cod_due,
                status=PaymentStatus.PENDING.value,
            )
        )

    # 9. Initial status history + clear cart + admin notification
    await order_service.add_status_history(
        session,
        order_id=order.id,
        from_status=None,
        to_status=OrderStatus.PENDING.value,
        changed_by=user_id,
        note="Order placed via web checkout",
    )
    await cart_service.clear_cart(session, cart)

    try:
        await create_admin_notification(
            session,
            type="new_order",
            title=f"নতুন অর্ডার: {order.order_number}",
            body=f"{order.customer_name} ({order.customer_phone}) — ৳{total / 100:.0f}",
            link=f"/orders/{order.id}",
            role_key="admin",
        )
        for sku in low_stock_alerts:
            await create_admin_notification(
                session,
                type="low_stock",
                title=f"স্টক কম: {sku}",
                body=f"অর্ডার {order.order_number} এর পর {sku} এর স্টক সতর্কতা সীমায় নেমেছে।",
                link="/inventory",
                role_key="admin",
            )
    except Exception:
        # Never block checkout if admin notification table isn't initialized or fails
        pass

    await session.commit()
    await session.refresh(order)
    detail = await order_service.build_order_detail(session, order)
    return CheckoutSubmitResponse(order=detail, idempotent_replay=False)

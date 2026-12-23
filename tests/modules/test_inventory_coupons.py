"""Unit tests for Phase 4 modules: inventory and coupons."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.modules.coupons.enums import CouponAppliesTo, CouponDiscountType
from app.modules.coupons.exceptions import (
    CouponCodeExistsError,
    CouponInvalidError,
    CouponValidationError,
)
from app.modules.coupons.models import Coupon, CouponUsage
from app.modules.coupons.schemas import (
    CouponCreateRequest,
    CouponLineItem,
    CouponValidateRequest,
)
from app.modules.coupons.service import (
    calculate_coupon_discount,
    consume_coupon_locked,
    create_coupon,
    release_coupon_usage,
    validate_and_calculate,
    validate_coupon_public,
)
from app.modules.inventory.enums import StockMovementType
from app.modules.inventory.exceptions import (
    InsufficientStockError,
    InvalidInventoryAdjustmentError,
    VariantNotFoundError,
)
from app.modules.inventory.models import StockMovement
from app.modules.inventory.repository import VariantSnapshot
from app.modules.inventory.schemas import InventoryAdjustRequest
from app.modules.inventory.service import (
    adjust_stock,
    admin_adjust_inventory,
    commit_reserved_stock,
    release_stock,
    reserve_stock,
    restock_or_return,
)


def _variant(
    *,
    stock_quantity: int = 10,
    reserved_quantity: int = 2,
    low_stock_threshold: int = 5,
    allow_backorder: bool = False,
) -> VariantSnapshot:
    return VariantSnapshot(
        id=uuid.uuid4(),
        product_id=uuid.uuid4(),
        sku="IONA-BRK-BLK-54",
        title="Black / 54",
        stock_quantity=stock_quantity,
        reserved_quantity=reserved_quantity,
        low_stock_threshold=low_stock_threshold,
        allow_backorder=allow_backorder,
        is_active=True,
    )


def _coupon(
    *,
    code: str = "EID2026",
    discount_type: str = CouponDiscountType.PERCENTAGE.value,
    discount_value: int = 10,
    max_discount_amount: int | None = None,
    min_order_amount: int = 0,
    usage_limit_total: int | None = None,
    usage_limit_per_user: int | None = None,
    usage_count: int = 0,
    applies_to: str = CouponAppliesTo.ALL.value,
    category_ids: list[str] | None = None,
    product_ids: list[str] | None = None,
    is_active: bool = True,
    starts_delta: timedelta = timedelta(days=-1),
    expires_delta: timedelta = timedelta(days=7),
) -> Coupon:
    now = datetime.now(UTC)
    return Coupon(
        id=uuid.uuid4(),
        code=code,
        title="Eid Offer",
        title_bn="ঈদ অফার",
        discount_type=discount_type,
        discount_value=discount_value,
        max_discount_amount=max_discount_amount,
        min_order_amount=min_order_amount,
        usage_limit_total=usage_limit_total,
        usage_limit_per_user=usage_limit_per_user,
        usage_count=usage_count,
        applies_to=applies_to,
        category_ids=category_ids or [],
        product_ids=product_ids or [],
        starts_at=now + starts_delta,
        expires_at=now + expires_delta,
        is_active=is_active,
    )


# ---------------------------------------------------------------------------
# Inventory tests
# ---------------------------------------------------------------------------


class TestInventoryModule:
    async def test_reserve_stock_updates_reserved_and_triggers_low_stock(self) -> None:
        variant = _variant(stock_quantity=10, reserved_quantity=2, low_stock_threshold=5)
        session = AsyncMock()
        session.add = MagicMock()

        with patch(
            "app.modules.inventory.service._repo.lock_variant_for_update",
            new=AsyncMock(return_value=variant),
        ):
            new_stock, new_reserved, low_stock = await reserve_stock(
                session, variant.id, 3, reference_id="order-1"
            )

        assert new_stock == 10
        assert new_reserved == 5
        assert low_stock is True  # available dropped 8 -> 5 (<= threshold 5)
        movement = session.add.call_args.args[0]
        assert isinstance(movement, StockMovement)
        assert movement.type == StockMovementType.RESERVE.value
        assert movement.change == -3
        assert movement.stock_after == 10
        session.commit.assert_not_awaited()

    async def test_reserve_stock_rejects_when_insufficient_and_no_backorder(self) -> None:
        variant = _variant(stock_quantity=5, reserved_quantity=3, allow_backorder=False)
        session = AsyncMock()

        with (
            patch(
                "app.modules.inventory.service._repo.lock_variant_for_update",
                new=AsyncMock(return_value=variant),
            ),
            pytest.raises(InsufficientStockError),
        ):
            await reserve_stock(session, variant.id, 3)

    async def test_reserve_stock_allows_backorder(self) -> None:
        variant = _variant(stock_quantity=2, reserved_quantity=2, allow_backorder=True)
        session = AsyncMock()
        session.add = MagicMock()

        with patch(
            "app.modules.inventory.service._repo.lock_variant_for_update",
            new=AsyncMock(return_value=variant),
        ):
            new_stock, new_reserved, low_stock = await reserve_stock(session, variant.id, 4)

        assert new_stock == 2
        assert new_reserved == 6
        assert low_stock is False  # was already <= threshold (0 <= 5)

    async def test_release_stock_decrements_reserved_safely(self) -> None:
        variant = _variant(stock_quantity=10, reserved_quantity=2)
        session = AsyncMock()
        session.add = MagicMock()

        with patch(
            "app.modules.inventory.service._repo.lock_variant_for_update",
            new=AsyncMock(return_value=variant),
        ):
            new_stock, new_reserved, low_stock = await release_stock(session, variant.id, 5)

        assert new_stock == 10
        assert new_reserved == 0
        assert low_stock is False
        movement = session.add.call_args.args[0]
        assert movement.type == StockMovementType.RELEASE.value
        assert movement.change == 2

    async def test_commit_reserved_stock_deducts_stock_and_reserved(self) -> None:
        variant = _variant(stock_quantity=10, reserved_quantity=4, low_stock_threshold=5)
        session = AsyncMock()
        session.add = MagicMock()

        with patch(
            "app.modules.inventory.service._repo.lock_variant_for_update",
            new=AsyncMock(return_value=variant),
        ):
            new_stock, new_reserved, low_stock = await commit_reserved_stock(
                session, variant.id, 4, reference_id="order-42"
            )

        assert new_stock == 6
        assert new_reserved == 0
        assert low_stock is False  # available stayed 6 (> 5)
        movement = session.add.call_args.args[0]
        assert movement.type == StockMovementType.SALE.value
        assert movement.change == -4
        assert movement.stock_after == 6

    async def test_restock_or_return_adds_stock(self) -> None:
        variant = _variant(stock_quantity=3, reserved_quantity=1)
        session = AsyncMock()
        session.add = MagicMock()

        with patch(
            "app.modules.inventory.service._repo.lock_variant_for_update",
            new=AsyncMock(return_value=variant),
        ):
            new_stock, new_reserved, low_stock = await restock_or_return(
                session, variant.id, 7, movement_type=StockMovementType.RETURN
            )

        assert new_stock == 10
        assert new_reserved == 1
        assert low_stock is False
        movement = session.add.call_args.args[0]
        assert movement.type == StockMovementType.RETURN.value
        assert movement.change == 7
        assert movement.stock_after == 10

    async def test_adjust_stock_validation_and_negative_guard(self) -> None:
        variant = _variant(stock_quantity=4, reserved_quantity=0)
        session = AsyncMock()

        with (
            patch(
                "app.modules.inventory.service._repo.lock_variant_for_update",
                new=AsyncMock(return_value=variant),
            ),
            pytest.raises(InvalidInventoryAdjustmentError),
        ):
            await adjust_stock(session, variant.id, -5)

        with pytest.raises(InvalidInventoryAdjustmentError):
            await adjust_stock(
                session, variant.id, 2, movement_type=StockMovementType.DAMAGE
            )

        with (
            patch(
                "app.modules.inventory.service._repo.lock_variant_for_update",
                new=AsyncMock(return_value=None),
            ),
            pytest.raises(VariantNotFoundError),
        ):
            await adjust_stock(session, uuid.uuid4(), 1)

    async def test_admin_adjust_inventory_commits_and_returns_response(self) -> None:
        variant = _variant(stock_quantity=10, reserved_quantity=1, low_stock_threshold=5)
        session = AsyncMock()
        session.add = MagicMock()
        actor_id = uuid.uuid4()
        payload = InventoryAdjustRequest(
            variant_id=variant.id,
            change=-4,
            type=StockMovementType.DAMAGE,
            note="Damaged packaging",
        )

        with patch(
            "app.modules.inventory.service._repo.lock_variant_for_update",
            new=AsyncMock(return_value=variant),
        ):
            res = await admin_adjust_inventory(session, payload, actor_id=actor_id)

        assert res.stock_quantity == 6
        assert res.available_quantity == 5
        assert res.low_stock_triggered is True
        assert res.movement.created_by == actor_id
        session.commit.assert_awaited_once()


# ---------------------------------------------------------------------------
# Coupons tests
# ---------------------------------------------------------------------------


class TestCouponsModule:
    def test_calculate_percentage_with_cap_integer_math(self) -> None:
        c = _coupon(
            discount_type=CouponDiscountType.PERCENTAGE.value,
            discount_value=15,
            max_discount_amount=20_000,  # ৳200
        )
        # 15% of ৳2,000 (200,000 poisha) = 30,000 -> capped at 20,000
        calc = calculate_coupon_discount(c, subtotal=200_000, delivery_charge=10_000)
        assert calc.discount_amount == 20_000
        assert calc.delivery_discount == 0
        assert calc.free_delivery is False

        # 15% of ৳1,001 (100,100 poisha) = 15,015 (< cap)
        calc2 = calculate_coupon_discount(c, subtotal=100_100, delivery_charge=10_000)
        assert calc2.discount_amount == 15_015
        assert calc2.delivery_discount == 0

    def test_calculate_fixed_capped_by_eligible_subtotal(self) -> None:
        c = _coupon(
            discount_type=CouponDiscountType.FIXED.value,
            discount_value=50_000,  # ৳500
        )
        calc = calculate_coupon_discount(c, subtotal=30_000, delivery_charge=12_000)
        assert calc.discount_amount == 30_000
        assert calc.delivery_discount == 0
        assert calc.free_delivery is False

    def test_calculate_free_delivery_does_not_touch_subtotal(self) -> None:
        c = _coupon(
            discount_type=CouponDiscountType.FREE_DELIVERY.value,
            discount_value=0,
        )
        calc = calculate_coupon_discount(c, subtotal=150_000, delivery_charge=13_000)
        assert calc.discount_amount == 0
        assert calc.delivery_discount == 13_000
        assert calc.free_delivery is True
        assert calc.total_savings == 13_000

    def test_calculate_category_and_product_scoping(self) -> None:
        cat_a = uuid.uuid4()
        cat_b = uuid.uuid4()
        prod_1 = uuid.uuid4()
        prod_2 = uuid.uuid4()
        items = [
            CouponLineItem(product_id=prod_1, category_id=cat_a, line_total=100_000),
            CouponLineItem(product_id=prod_2, category_id=cat_b, line_total=200_000),
        ]

        cat_coupon = _coupon(
            discount_type=CouponDiscountType.PERCENTAGE.value,
            discount_value=10,
            applies_to=CouponAppliesTo.CATEGORIES.value,
            category_ids=[str(cat_a)],
        )
        calc_cat = calculate_coupon_discount(cat_coupon, subtotal=300_000, items=items)
        assert calc_cat.eligible_subtotal == 100_000
        assert calc_cat.discount_amount == 10_000

        prod_coupon = _coupon(
            discount_type=CouponDiscountType.FIXED.value,
            discount_value=25_000,
            applies_to=CouponAppliesTo.PRODUCTS.value,
            product_ids=[str(prod_2)],
        )
        calc_prod = calculate_coupon_discount(prod_coupon, subtotal=300_000, items=items)
        assert calc_prod.eligible_subtotal == 200_000
        assert calc_prod.discount_amount == 25_000

    async def test_validate_and_calculate_rejects_invalid_states(self) -> None:
        session = AsyncMock()

        expired = _coupon(
            starts_delta=timedelta(days=-10),
            expires_delta=timedelta(days=-1),
        )
        with (
            patch(
                "app.modules.coupons.service._repo.get_by_code",
                new=AsyncMock(return_value=expired),
            ),
            pytest.raises(CouponInvalidError) as exc_info,
        ):
            await validate_and_calculate(session, code="EID2026", subtotal=100_000)
        assert exc_info.value.code == "COUPON_EXPIRED"

        min_order = _coupon(min_order_amount=150_000)
        with (
            patch(
                "app.modules.coupons.service._repo.get_by_code",
                new=AsyncMock(return_value=min_order),
            ),
            pytest.raises(CouponInvalidError) as exc_info,
        ):
            await validate_and_calculate(session, code="EID2026", subtotal=100_000)
        assert exc_info.value.code == "COUPON_MIN_ORDER_NOT_MET"

        limit_hit = _coupon(usage_limit_total=5, usage_count=5)
        with (
            patch(
                "app.modules.coupons.service._repo.get_by_code",
                new=AsyncMock(return_value=limit_hit),
            ),
            pytest.raises(CouponInvalidError) as exc_info,
        ):
            await validate_and_calculate(session, code="EID2026", subtotal=100_000)
        assert exc_info.value.code == "COUPON_USAGE_LIMIT_REACHED"

    async def test_consume_coupon_locked_and_per_user_limit(self) -> None:
        coupon = _coupon(
            code="IONA10",
            discount_type=CouponDiscountType.PERCENTAGE.value,
            discount_value=10,
            usage_limit_total=10,
            usage_limit_per_user=1,
            usage_count=2,
        )
        order_id = uuid.uuid4()
        session = AsyncMock()
        session.add = MagicMock()

        with (
            patch(
                "app.modules.coupons.service._repo.get_by_code_for_update",
                new=AsyncMock(return_value=coupon),
            ),
            patch(
                "app.modules.coupons.service._repo.count_user_usages",
                new=AsyncMock(return_value=0),
            ),
        ):
            calc, usage = await consume_coupon_locked(
                session,
                code="iona10",
                subtotal=100_000,
                delivery_charge=8_000,
                order_id=order_id,
                phone="+8801712345678",
            )

        assert calc.discount_amount == 10_000
        assert coupon.usage_count == 3
        assert isinstance(usage, CouponUsage)
        assert usage.customer_phone == "01712345678"
        assert usage.discount_applied == 10_000
        session.commit.assert_not_awaited()

        # Second attempt by same user hits per-user limit
        with (
            patch(
                "app.modules.coupons.service._repo.get_by_code_for_update",
                new=AsyncMock(return_value=coupon),
            ),
            patch(
                "app.modules.coupons.service._repo.count_user_usages",
                new=AsyncMock(return_value=1),
            ),
            pytest.raises(CouponInvalidError) as exc_info,
        ):
            await consume_coupon_locked(
                session,
                code="IONA10",
                subtotal=100_000,
                phone="01712345678",
            )
        assert exc_info.value.code == "COUPON_USER_LIMIT_REACHED"

    async def test_release_coupon_usage_decrements_count(self) -> None:
        order_id = uuid.uuid4()
        coupon = _coupon(usage_count=3)
        usage = CouponUsage(
            coupon_id=coupon.id,
            order_id=order_id,
            customer_phone="01712345678",
            discount_applied=10_000,
        )
        session = AsyncMock()
        session.add = MagicMock()

        with (
            patch(
                "app.modules.coupons.service._repo.list_usages_by_order",
                new=AsyncMock(return_value=[usage]),
            ),
            patch(
                "app.modules.coupons.service._repo.get_by_id_for_update",
                new=AsyncMock(return_value=coupon),
            ),
        ):
            released = await release_coupon_usage(session, order_id=order_id)

        assert released == 1
        assert coupon.usage_count == 2
        session.delete.assert_awaited_once_with(usage)

    async def test_validate_coupon_public_returns_structured_response(self) -> None:
        session = AsyncMock()
        coupon = _coupon(code="FREEDEL", discount_type="free_delivery", discount_value=0)
        with patch(
            "app.modules.coupons.service._repo.get_by_code",
            new=AsyncMock(return_value=coupon),
        ):
            res = await validate_coupon_public(
                session,
                CouponValidateRequest(
                    code="freedel",
                    subtotal=120_000,
                    delivery_charge=10_000,
                ),
            )
        assert res.valid is True
        assert res.free_delivery is True
        assert res.delivery_discount == 10_000
        assert res.discount_amount == 0

    async def test_create_coupon_validates_rules_and_duplicate_code(self) -> None:
        now = datetime.now(UTC)
        session = AsyncMock()

        bad_pct = CouponCreateRequest(
            code="BAD150",
            title="Bad",
            title_bn="ভুল",
            discount_type=CouponDiscountType.PERCENTAGE,
            discount_value=150,
            starts_at=now,
            expires_at=now + timedelta(days=5),
        )
        with pytest.raises(CouponValidationError):
            await create_coupon(session, bad_pct)

        bad_free = CouponCreateRequest(
            code="BADFREE",
            title="Bad Free",
            title_bn="ভুল ফ্রি",
            discount_type=CouponDiscountType.FREE_DELIVERY,
            discount_value=100,
            starts_at=now,
            expires_at=now + timedelta(days=5),
        )
        with pytest.raises(CouponValidationError):
            await create_coupon(session, bad_free)

        dup = CouponCreateRequest(
            code="EID2026",
            title="Eid",
            title_bn="ঈদ",
            discount_type=CouponDiscountType.FIXED,
            discount_value=10_000,
            starts_at=now,
            expires_at=now + timedelta(days=5),
        )
        with (
            patch(
                "app.modules.coupons.service._repo.get_by_code",
                new=AsyncMock(return_value=_coupon(code="EID2026")),
            ),
            pytest.raises(CouponCodeExistsError),
        ):
            await create_coupon(session, dup)

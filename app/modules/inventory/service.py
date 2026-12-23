"""Transactional row-locked inventory service and admin operations."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.inventory.enums import StockMovementType
from app.modules.inventory.exceptions import (
    InsufficientStockError,
    InvalidInventoryAdjustmentError,
    VariantNotFoundError,
)
from app.modules.inventory.models import StockMovement
from app.modules.inventory.repository import InventoryRepository
from app.modules.inventory.schemas import (
    InventoryAdjustRequest,
    InventoryAdjustResponse,
    InventoryItemRead,
    StockMovementRead,
)
from app.shared.pagination import Page

_repo = InventoryRepository()


def _low_stock_crossed(prev_available: int, new_available: int, threshold: int) -> bool:
    """Return True only when available stock crosses down to/below threshold."""
    return prev_available > threshold >= new_available


def _assert_positive_quantity(quantity: int) -> None:
    if isinstance(quantity, bool) or quantity <= 0:
        raise InvalidInventoryAdjustmentError("পরিমাণ অবশ্যই শূন্যের বেশি হতে হবে।")


async def reserve_stock(
    session: AsyncSession,
    variant_id: uuid.UUID,
    quantity: int,
    *,
    reference_type: str | None = "order",
    reference_id: str | uuid.UUID | None = None,
    note: str | None = None,
    created_by: uuid.UUID | None = None,
) -> tuple[int, int, bool]:
    """Row-lock variant and reserve stock for a pending order (flushes, does NOT commit).

    Returns `(new_stock_quantity, new_reserved_quantity, low_stock_triggered)`.
    `stock_after` records the physical `stock_quantity` on the variant row.
    """
    _assert_positive_quantity(quantity)
    variant = await _repo.lock_variant_for_update(session, variant_id)
    if variant is None:
        raise VariantNotFoundError()

    prev_available = variant.stock_quantity - variant.reserved_quantity
    if not variant.allow_backorder and prev_available < quantity:
        raise InsufficientStockError(
            f"'{variant.sku}' ভ্যারিয়েন্টের পর্যাপ্ত স্টক নেই।",
            details={
                "variant_id": str(variant.id),
                "sku": variant.sku,
                "available": max(0, prev_available),
                "requested": quantity,
            },
        )

    new_stock = variant.stock_quantity
    new_reserved = variant.reserved_quantity + quantity
    await _repo.update_variant_stock(
        session,
        variant.id,
        stock_quantity=new_stock,
        reserved_quantity=new_reserved,
    )
    await _repo.create_movement(
        session,
        StockMovement(
            variant_id=variant.id,
            change=-quantity,
            type=StockMovementType.RESERVE.value,
            reference_type=reference_type,
            reference_id=str(reference_id) if reference_id is not None else None,
            note=note,
            created_by=created_by,
            stock_after=new_stock,
        ),
    )
    new_available = new_stock - new_reserved
    return new_stock, new_reserved, _low_stock_crossed(
        prev_available, new_available, variant.low_stock_threshold
    )


async def release_stock(
    session: AsyncSession,
    variant_id: uuid.UUID,
    quantity: int,
    *,
    reference_type: str | None = "order",
    reference_id: str | uuid.UUID | None = None,
    note: str | None = None,
    created_by: uuid.UUID | None = None,
) -> tuple[int, int, bool]:
    """Row-lock variant and release previously reserved stock (flushes, does NOT commit)."""
    _assert_positive_quantity(quantity)
    variant = await _repo.lock_variant_for_update(session, variant_id)
    if variant is None:
        raise VariantNotFoundError()

    released = min(variant.reserved_quantity, quantity)
    new_stock = variant.stock_quantity
    new_reserved = variant.reserved_quantity - released
    if released > 0:
        await _repo.update_variant_stock(
            session,
            variant.id,
            stock_quantity=new_stock,
            reserved_quantity=new_reserved,
        )
        await _repo.create_movement(
            session,
            StockMovement(
                variant_id=variant.id,
                change=released,
                type=StockMovementType.RELEASE.value,
                reference_type=reference_type,
                reference_id=str(reference_id) if reference_id is not None else None,
                note=note,
                created_by=created_by,
                stock_after=new_stock,
            ),
        )
    return new_stock, new_reserved, False


async def commit_reserved_stock(
    session: AsyncSession,
    variant_id: uuid.UUID,
    quantity: int,
    *,
    reference_type: str | None = "order",
    reference_id: str | uuid.UUID | None = None,
    note: str | None = None,
    created_by: uuid.UUID | None = None,
) -> tuple[int, int, bool]:
    """Deduct sold stock and decrement reserved count under row lock (flushes, does NOT commit)."""
    _assert_positive_quantity(quantity)
    variant = await _repo.lock_variant_for_update(session, variant_id)
    if variant is None:
        raise VariantNotFoundError()

    prev_available = variant.stock_quantity - variant.reserved_quantity
    if not variant.allow_backorder and variant.stock_quantity < quantity:
        raise InsufficientStockError(
            f"'{variant.sku}' ভ্যারিয়েন্টের পর্যাপ্ত স্টক নেই।",
            details={
                "variant_id": str(variant.id),
                "sku": variant.sku,
                "stock_quantity": variant.stock_quantity,
                "requested": quantity,
            },
        )

    new_reserved = max(0, variant.reserved_quantity - quantity)
    new_stock = max(0, variant.stock_quantity - quantity)
    await _repo.update_variant_stock(
        session,
        variant.id,
        stock_quantity=new_stock,
        reserved_quantity=new_reserved,
    )
    await _repo.create_movement(
        session,
        StockMovement(
            variant_id=variant.id,
            change=-quantity,
            type=StockMovementType.SALE.value,
            reference_type=reference_type,
            reference_id=str(reference_id) if reference_id is not None else None,
            note=note,
            created_by=created_by,
            stock_after=new_stock,
        ),
    )
    new_available = new_stock - new_reserved
    return new_stock, new_reserved, _low_stock_crossed(
        prev_available, new_available, variant.low_stock_threshold
    )


async def restock_or_return(
    session: AsyncSession,
    variant_id: uuid.UUID,
    quantity: int,
    *,
    movement_type: StockMovementType = StockMovementType.RESTOCK,
    reference_type: str | None = None,
    reference_id: str | uuid.UUID | None = None,
    note: str | None = None,
    created_by: uuid.UUID | None = None,
) -> tuple[int, int, bool]:
    """Add stock back via restock or customer return under row lock (flushes, does NOT commit)."""
    _assert_positive_quantity(quantity)
    if movement_type not in (StockMovementType.RESTOCK, StockMovementType.RETURN):
        raise InvalidInventoryAdjustmentError("শুধুমাত্র restock অথবা return ধরন গ্রহণযোগ্য।")

    variant = await _repo.lock_variant_for_update(session, variant_id)
    if variant is None:
        raise VariantNotFoundError()

    new_stock = variant.stock_quantity + quantity
    await _repo.update_variant_stock(
        session,
        variant.id,
        stock_quantity=new_stock,
        reserved_quantity=variant.reserved_quantity,
    )
    await _repo.create_movement(
        session,
        StockMovement(
            variant_id=variant.id,
            change=quantity,
            type=movement_type.value,
            reference_type=reference_type,
            reference_id=str(reference_id) if reference_id is not None else None,
            note=note,
            created_by=created_by,
            stock_after=new_stock,
        ),
    )
    return new_stock, variant.reserved_quantity, False


async def adjust_stock(
    session: AsyncSession,
    variant_id: uuid.UUID,
    change: int,
    *,
    movement_type: StockMovementType = StockMovementType.ADJUSTMENT,
    reference_type: str | None = "manual_adjustment",
    reference_id: str | uuid.UUID | None = None,
    note: str | None = None,
    created_by: uuid.UUID | None = None,
) -> tuple[int, int, bool]:
    """Apply a signed stock adjustment under row lock (flushes, does NOT commit)."""
    if isinstance(change, bool) or change == 0:
        raise InvalidInventoryAdjustmentError("স্টক পরিবর্তনের পরিমাণ শূন্য হতে পারবে না।")
    if movement_type == StockMovementType.DAMAGE and change > 0:
        raise InvalidInventoryAdjustmentError("damage স্টক পরিবর্তন অবশ্যই ঋণাত্মক হতে হবে।")
    if movement_type in (StockMovementType.RESTOCK, StockMovementType.RETURN) and change < 0:
        raise InvalidInventoryAdjustmentError(
            f"{movement_type.value} স্টক পরিবর্তন অবশ্যই ধনাত্মক হতে হবে।"
        )

    variant = await _repo.lock_variant_for_update(session, variant_id)
    if variant is None:
        raise VariantNotFoundError()

    prev_available = variant.stock_quantity - variant.reserved_quantity
    new_stock = variant.stock_quantity + change
    if new_stock < 0:
        raise InvalidInventoryAdjustmentError(
            "স্টকের পরিমাণ শূন্যের নিচে নামতে পারবে না।",
            details={
                "variant_id": str(variant.id),
                "current_stock": variant.stock_quantity,
                "requested_change": change,
            },
        )

    await _repo.update_variant_stock(
        session,
        variant.id,
        stock_quantity=new_stock,
        reserved_quantity=variant.reserved_quantity,
    )
    await _repo.create_movement(
        session,
        StockMovement(
            variant_id=variant.id,
            change=change,
            type=movement_type.value,
            reference_type=reference_type,
            reference_id=str(reference_id) if reference_id is not None else None,
            note=note,
            created_by=created_by,
            stock_after=new_stock,
        ),
    )
    new_available = new_stock - variant.reserved_quantity
    return new_stock, variant.reserved_quantity, _low_stock_crossed(
        prev_available, new_available, variant.low_stock_threshold
    )


async def list_inventory(
    session: AsyncSession,
    *,
    low_stock_only: bool = False,
    search: str | None = None,
    is_active: bool | None = None,
    page: int = 1,
    page_size: int = 20,
) -> Page[InventoryItemRead]:
    """List paginated variant inventory snapshot."""
    offset = (page - 1) * page_size
    items, total = await _repo.list_inventory(
        session,
        low_stock_only=low_stock_only,
        search=search,
        is_active=is_active,
        offset=offset,
        limit=page_size,
    )
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def list_variant_movements(
    session: AsyncSession,
    variant_id: uuid.UUID,
    *,
    page: int = 1,
    page_size: int = 20,
) -> Page[StockMovementRead]:
    """List paginated stock movements for a single variant."""
    if not await _repo.get_variant_exists(session, variant_id):
        raise VariantNotFoundError()
    offset = (page - 1) * page_size
    rows, total = await _repo.list_movements(session, variant_id, offset=offset, limit=page_size)
    items = [StockMovementRead.model_validate(row) for row in rows]
    return Page.create(items=items, total=total, page=page, page_size=page_size)


async def admin_adjust_inventory(
    session: AsyncSession,
    payload: InventoryAdjustRequest,
    *,
    actor_id: uuid.UUID | None = None,
) -> InventoryAdjustResponse:
    """Apply and commit an admin manual stock adjustment."""
    variant = await _repo.lock_variant_for_update(session, payload.variant_id)
    if variant is None:
        raise VariantNotFoundError()

    if payload.type == StockMovementType.DAMAGE and payload.change > 0:
        raise InvalidInventoryAdjustmentError("damage স্টক পরিবর্তন অবশ্যই ঋণাত্মক হতে হবে।")
    if payload.type in (StockMovementType.RESTOCK, StockMovementType.RETURN) and payload.change < 0:
        raise InvalidInventoryAdjustmentError(
            f"{payload.type.value} স্টক পরিবর্তন অবশ্যই ধনাত্মক হতে হবে।"
        )

    prev_available = variant.stock_quantity - variant.reserved_quantity
    new_stock = variant.stock_quantity + payload.change
    if new_stock < 0:
        raise InvalidInventoryAdjustmentError(
            "স্টকের পরিমাণ শূন্যের নিচে নামতে পারবে না।",
            details={
                "variant_id": str(variant.id),
                "current_stock": variant.stock_quantity,
                "requested_change": payload.change,
            },
        )

    await _repo.update_variant_stock(
        session,
        variant.id,
        stock_quantity=new_stock,
        reserved_quantity=variant.reserved_quantity,
    )
    movement = await _repo.create_movement(
        session,
        StockMovement(
            variant_id=variant.id,
            change=payload.change,
            type=payload.type.value,
            reference_type=payload.reference_type,
            reference_id=payload.reference_id,
            note=payload.note,
            created_by=actor_id,
            stock_after=new_stock,
        ),
    )
    await session.commit()

    new_available = new_stock - variant.reserved_quantity
    return InventoryAdjustResponse(
        variant_id=variant.id,
        sku=variant.sku,
        stock_quantity=new_stock,
        reserved_quantity=variant.reserved_quantity,
        available_quantity=new_available,
        low_stock_threshold=variant.low_stock_threshold,
        low_stock_triggered=_low_stock_crossed(
            prev_available, new_available, variant.low_stock_threshold
        ),
        movement=StockMovementRead.model_validate(movement),
    )

"""Repository for stock_movements and decoupled row-locked product_variants access."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.inventory.models import StockMovement
from app.modules.inventory.schemas import InventoryItemRead

# Standalone SQLAlchemy Core table references (NOT attached to SQLModel.metadata)
# so inventory can perform typed row-locked updates without importing `app.modules.catalog`.
_variants_tbl = sa.table(
    "product_variants",
    sa.column("id", sa.Uuid()),
    sa.column("product_id", sa.Uuid()),
    sa.column("sku", sa.String()),
    sa.column("title", sa.String()),
    sa.column("stock_quantity", sa.Integer()),
    sa.column("reserved_quantity", sa.Integer()),
    sa.column("low_stock_threshold", sa.Integer()),
    sa.column("allow_backorder", sa.Boolean()),
    sa.column("is_active", sa.Boolean()),
)

_products_tbl = sa.table(
    "products",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("name_bn", sa.String()),
    sa.column("deleted_at", sa.DateTime(timezone=True)),
)


@dataclass(frozen=True, slots=True)
class VariantSnapshot:
    """Minimal locked projection of a `product_variants` row."""

    id: uuid.UUID
    product_id: uuid.UUID
    sku: str
    title: str
    stock_quantity: int
    reserved_quantity: int
    low_stock_threshold: int
    allow_backorder: bool
    is_active: bool


class InventoryRepository:
    """Data access layer for `stock_movements` and variant stock counts."""

    async def lock_variant_for_update(
        self,
        session: AsyncSession,
        variant_id: uuid.UUID,
    ) -> VariantSnapshot | None:
        stmt = (
            select(
                _variants_tbl.c.id,
                _variants_tbl.c.product_id,
                _variants_tbl.c.sku,
                _variants_tbl.c.title,
                _variants_tbl.c.stock_quantity,
                _variants_tbl.c.reserved_quantity,
                _variants_tbl.c.low_stock_threshold,
                _variants_tbl.c.allow_backorder,
                _variants_tbl.c.is_active,
            )
            .where(_variants_tbl.c.id == variant_id)
            .with_for_update()
        )
        row = (await session.execute(stmt)).mappings().one_or_none()
        if row is None:
            return None
        return VariantSnapshot(
            id=row["id"],
            product_id=row["product_id"],
            sku=row["sku"],
            title=row["title"],
            stock_quantity=int(row["stock_quantity"]),
            reserved_quantity=int(row["reserved_quantity"]),
            low_stock_threshold=int(row["low_stock_threshold"]),
            allow_backorder=bool(row["allow_backorder"]),
            is_active=bool(row["is_active"]),
        )

    async def get_variant_exists(self, session: AsyncSession, variant_id: uuid.UUID) -> bool:
        stmt = select(_variants_tbl.c.id).where(_variants_tbl.c.id == variant_id)
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def update_variant_stock(
        self,
        session: AsyncSession,
        variant_id: uuid.UUID,
        *,
        stock_quantity: int,
        reserved_quantity: int,
    ) -> None:
        stmt = (
            update(_variants_tbl)
            .where(_variants_tbl.c.id == variant_id)
            .values(
                stock_quantity=stock_quantity,
                reserved_quantity=reserved_quantity,
            )
        )
        await session.execute(stmt)

    async def create_movement(
        self,
        session: AsyncSession,
        movement: StockMovement,
    ) -> StockMovement:
        session.add(movement)
        await session.flush()
        return movement

    async def list_inventory(
        self,
        session: AsyncSession,
        *,
        low_stock_only: bool = False,
        search: str | None = None,
        is_active: bool | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[InventoryItemRead], int]:
        available_expr = _variants_tbl.c.stock_quantity - _variants_tbl.c.reserved_quantity
        from_clause = _variants_tbl.join(
            _products_tbl,
            _variants_tbl.c.product_id == _products_tbl.c.id,
        )

        conditions: list[sa.ColumnElement[bool]] = [_products_tbl.c.deleted_at.is_(None)]
        if is_active is not None:
            conditions.append(_variants_tbl.c.is_active == is_active)
        if low_stock_only:
            conditions.append(available_expr <= _variants_tbl.c.low_stock_threshold)
        if search:
            pattern = f"%{search.strip()}%"
            conditions.append(
                or_(
                    _variants_tbl.c.sku.ilike(pattern),
                    _variants_tbl.c.title.ilike(pattern),
                    _products_tbl.c.name.ilike(pattern),
                    _products_tbl.c.name_bn.ilike(pattern),
                )
            )

        count_stmt = select(func.count()).select_from(from_clause).where(*conditions)
        data_stmt = (
            select(
                _variants_tbl.c.id.label("variant_id"),
                _variants_tbl.c.product_id,
                _products_tbl.c.name.label("product_name"),
                _products_tbl.c.name_bn.label("product_name_bn"),
                _variants_tbl.c.sku,
                _variants_tbl.c.title,
                _variants_tbl.c.stock_quantity,
                _variants_tbl.c.reserved_quantity,
                _variants_tbl.c.low_stock_threshold,
                _variants_tbl.c.allow_backorder,
                _variants_tbl.c.is_active,
            )
            .select_from(from_clause)
            .where(*conditions)
            .order_by(available_expr.asc(), _variants_tbl.c.sku.asc())
            .offset(offset)
            .limit(limit)
        )

        total = int((await session.execute(count_stmt)).scalar_one())
        rows = (await session.execute(data_stmt)).mappings().all()

        items: list[InventoryItemRead] = []
        for row in rows:
            stock_qty = int(row["stock_quantity"])
            reserved_qty = int(row["reserved_quantity"])
            available_qty = stock_qty - reserved_qty
            threshold = int(row["low_stock_threshold"])
            items.append(
                InventoryItemRead(
                    variant_id=row["variant_id"],
                    product_id=row["product_id"],
                    product_name=row["product_name"],
                    product_name_bn=row["product_name_bn"],
                    sku=row["sku"],
                    title=row["title"],
                    stock_quantity=stock_qty,
                    reserved_quantity=reserved_qty,
                    available_quantity=available_qty,
                    low_stock_threshold=threshold,
                    allow_backorder=bool(row["allow_backorder"]),
                    is_active=bool(row["is_active"]),
                    is_low_stock=available_qty <= threshold,
                )
            )
        return items, total

    async def list_movements(
        self,
        session: AsyncSession,
        variant_id: uuid.UUID,
        *,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[StockMovement], int]:
        count_stmt = (
            select(func.count())
            .select_from(StockMovement)
            .where(col(StockMovement.variant_id) == variant_id)
        )
        data_stmt = (
            select(StockMovement)
            .where(col(StockMovement.variant_id) == variant_id)
            .order_by(col(StockMovement.created_at).desc())
            .offset(offset)
            .limit(limit)
        )
        total = int((await session.execute(count_stmt)).scalar_one())
        rows = list((await session.execute(data_stmt)).scalars().all())
        return rows, total

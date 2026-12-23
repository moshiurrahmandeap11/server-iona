"""Async database repository for the catalog module."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.catalog.enums import ProductSort
from app.modules.catalog.models import (
    Category,
    Product,
    ProductImage,
    ProductOption,
    ProductOptionValue,
    ProductVariant,
    VariantOptionValue,
)
from app.shared.enums import ProductStatus


def _is_postgres(session: AsyncSession) -> bool:
    bind = session.get_bind()
    return bind is not None and bind.dialect.name == "postgresql"


def _search_condition(session: AsyncSession, query: str) -> sa.ColumnElement[bool]:
    pattern = f"%{query.strip()}%"
    fields = (
        col(Product.name),
        col(Product.name_bn),
        col(Product.short_description),
        col(Product.short_description_bn),
        col(Product.material),
        col(Product.material_bn),
        col(Product.slug),
    )
    clauses: list[sa.ColumnElement[bool]] = [col.ilike(pattern) for col in fields]
    if _is_postgres(session):
        # Use PostgreSQL `unaccent` (enabled on ionadb) for diacritic-insensitive matching
        clauses.append(
            sa.func.unaccent(col(Product.name)).ilike(sa.func.unaccent(pattern))
        )
        clauses.append(
            sa.func.unaccent(col(Product.name_bn)).ilike(sa.func.unaccent(pattern))
        )
    return sa.or_(*clauses)


def _option_filter_clause(option_aliases: tuple[str, ...], value: str) -> sa.ColumnElement[bool]:
    cleaned = value.strip()
    alias_lower = [alias.lower() for alias in option_aliases]
    return sa.exists(
        sa.select(1)
        .select_from(ProductVariant)
        .join(
            VariantOptionValue,
            col(VariantOptionValue.variant_id) == col(ProductVariant.id),
        )
        .join(
            ProductOptionValue,
            col(ProductOptionValue.id) == col(VariantOptionValue.option_value_id),
        )
        .join(
            ProductOption,
            col(ProductOption.id) == col(ProductOptionValue.option_id),
        )
        .where(
            col(ProductVariant.product_id) == col(Product.id),
            col(ProductVariant.is_active).is_(True),
            sa.or_(
                sa.func.lower(col(ProductOption.name)).in_(alias_lower),
                sa.func.lower(col(ProductOption.name_bn)).in_(alias_lower),
            ),
            sa.or_(
                sa.func.lower(col(ProductOptionValue.value)) == cleaned.lower(),
                sa.func.lower(col(ProductOptionValue.value_bn)) == cleaned.lower(),
            ),
        )
    )


class CatalogRepository:
    """Async SQLAlchemy repository for categories, products, options, variants, and images."""

    # ------------------------------------------------------------------
    # Categories
    # ------------------------------------------------------------------

    async def list_all_categories(
        self, session: AsyncSession, *, active_only: bool = False
    ) -> list[Category]:
        stmt = sa.select(Category)
        if active_only:
            stmt = stmt.where(col(Category.is_active).is_(True))
        stmt = stmt.order_by(col(Category.sort_order).asc(), col(Category.name).asc())
        return list((await session.execute(stmt)).scalars().all())

    async def get_category_by_id(
        self, session: AsyncSession, category_id: uuid.UUID
    ) -> Category | None:
        return await session.get(Category, category_id)

    async def get_categories_by_ids(
        self, session: AsyncSession, category_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, Category]:
        if not category_ids:
            return {}
        stmt = sa.select(Category).where(col(Category.id).in_(list(category_ids)))
        rows = (await session.execute(stmt)).scalars().all()
        return {row.id: row for row in rows}

    async def get_category_by_slug(
        self, session: AsyncSession, slug: str, *, active_only: bool = False
    ) -> Category | None:
        stmt = sa.select(Category).where(col(Category.slug) == slug)
        if active_only:
            stmt = stmt.where(col(Category.is_active).is_(True))
        return (await session.execute(stmt)).scalar_one_or_none()

    async def category_slug_exists(
        self,
        session: AsyncSession,
        slug: str,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> bool:
        stmt = sa.select(col(Category.id)).where(col(Category.slug) == slug)
        if exclude_id is not None:
            stmt = stmt.where(col(Category.id) != exclude_id)
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def category_has_children(
        self, session: AsyncSession, category_id: uuid.UUID
    ) -> bool:
        stmt = (
            sa.select(col(Category.id))
            .where(col(Category.parent_id) == category_id)
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def category_has_products(
        self, session: AsyncSession, category_id: uuid.UUID
    ) -> bool:
        stmt = (
            sa.select(col(Product.id))
            .where(
                col(Product.category_id) == category_id,
                col(Product.deleted_at).is_(None),
            )
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    async def create_category(self, session: AsyncSession, category: Category) -> Category:
        session.add(category)
        await session.flush()
        await session.refresh(category)
        return category

    async def delete_category(self, session: AsyncSession, category: Category) -> None:
        await session.delete(category)
        await session.flush()

    # ------------------------------------------------------------------
    # Products
    # ------------------------------------------------------------------

    async def get_product_by_id(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
        *,
        include_deleted: bool = False,
    ) -> Product | None:
        stmt = sa.select(Product).where(col(Product.id) == product_id)
        if not include_deleted:
            stmt = stmt.where(col(Product.deleted_at).is_(None))
        return (await session.execute(stmt)).scalar_one_or_none()

    async def get_product_by_slug(
        self,
        session: AsyncSession,
        slug: str,
        *,
        active_only: bool = True,
    ) -> Product | None:
        stmt = sa.select(Product).where(
            col(Product.slug) == slug,
            col(Product.deleted_at).is_(None),
        )
        if active_only:
            stmt = stmt.where(col(Product.status) == ProductStatus.ACTIVE.value)
        return (await session.execute(stmt)).scalar_one_or_none()

    async def product_slug_exists(
        self,
        session: AsyncSession,
        slug: str,
        *,
        exclude_id: uuid.UUID | None = None,
    ) -> bool:
        stmt = sa.select(col(Product.id)).where(col(Product.slug) == slug)
        if exclude_id is not None:
            stmt = stmt.where(col(Product.id) != exclude_id)
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def create_product(self, session: AsyncSession, product: Product) -> Product:
        session.add(product)
        await session.flush()
        await session.refresh(product)
        return product

    async def list_products(
        self,
        session: AsyncSession,
        *,
        category_ids: Sequence[uuid.UUID] | None = None,
        search: str | None = None,
        min_price: int | None = None,
        max_price: int | None = None,
        size: str | None = None,
        color: str | None = None,
        in_stock: bool | None = None,
        featured: bool | None = None,
        status: ProductStatus | None = None,
        active_only: bool = True,
        include_deleted: bool = False,
        sort: ProductSort = ProductSort.NEWEST,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[Product], int]:
        conditions: list[sa.ColumnElement[bool]] = []
        if not include_deleted:
            conditions.append(col(Product.deleted_at).is_(None))
        if active_only:
            conditions.append(col(Product.status) == ProductStatus.ACTIVE.value)
        elif status is not None:
            conditions.append(col(Product.status) == status.value)

        if category_ids is not None:
            if not category_ids:
                return [], 0
            conditions.append(col(Product.category_id).in_(list(category_ids)))
        if featured is not None:
            conditions.append(col(Product.is_featured).is_(featured))
        if search and search.strip():
            conditions.append(_search_condition(session, search))

        if min_price is not None or max_price is not None:
            price_expr = sa.func.coalesce(col(ProductVariant.price), col(Product.base_price))
            variant_price_checks: list[sa.ColumnElement[bool]] = [
                col(ProductVariant.product_id) == col(Product.id),
                col(ProductVariant.is_active).is_(True),
            ]
            base_price_checks: list[sa.ColumnElement[bool]] = [
                ~sa.exists(
                    sa.select(1)
                    .select_from(ProductVariant)
                    .where(
                        col(ProductVariant.product_id) == col(Product.id),
                        col(ProductVariant.is_active).is_(True),
                    )
                )
            ]
            if min_price is not None:
                variant_price_checks.append(price_expr >= min_price)
                base_price_checks.append(col(Product.base_price) >= min_price)
            if max_price is not None:
                variant_price_checks.append(price_expr <= max_price)
                base_price_checks.append(col(Product.base_price) <= max_price)
            conditions.append(
                sa.or_(
                    sa.exists(
                        sa.select(1).select_from(ProductVariant).where(*variant_price_checks)
                    ),
                    sa.and_(*base_price_checks),
                )
            )

        if size and size.strip():
            conditions.append(_option_filter_clause(("size", "সাইজ"), size))
        if color and color.strip():
            conditions.append(_option_filter_clause(("color", "colour", "রঙ", "রং"), color))

        if in_stock is True:
            conditions.append(
                sa.exists(
                    sa.select(1)
                    .select_from(ProductVariant)
                    .where(
                        col(ProductVariant.product_id) == col(Product.id),
                        col(ProductVariant.is_active).is_(True),
                        sa.or_(
                            (
                                col(ProductVariant.stock_quantity)
                                - col(ProductVariant.reserved_quantity)
                            )
                            > 0,
                            col(ProductVariant.allow_backorder).is_(True),
                        ),
                    )
                )
            )
        elif in_stock is False:
            conditions.append(
                ~sa.exists(
                    sa.select(1)
                    .select_from(ProductVariant)
                    .where(
                        col(ProductVariant.product_id) == col(Product.id),
                        col(ProductVariant.is_active).is_(True),
                        sa.or_(
                            (
                                col(ProductVariant.stock_quantity)
                                - col(ProductVariant.reserved_quantity)
                            )
                            > 0,
                            col(ProductVariant.allow_backorder).is_(True),
                        ),
                    )
                )
            )

        count_stmt = sa.select(sa.func.count()).select_from(Product)
        items_stmt = sa.select(Product)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
            items_stmt = items_stmt.where(*conditions)

        total = int((await session.execute(count_stmt)).scalar_one())

        if sort == ProductSort.PRICE_ASC:
            order_by = (col(Product.base_price).asc(), col(Product.created_at).desc())
        elif sort == ProductSort.PRICE_DESC:
            order_by = (col(Product.base_price).desc(), col(Product.created_at).desc())
        elif sort == ProductSort.POPULAR:
            order_by = (
                col(Product.rating_count).desc(),
                col(Product.rating_avg).desc(),
                col(Product.is_featured).desc(),
                col(Product.created_at).desc(),
            )
        else:
            order_by = (
                col(Product.published_at).desc().nulls_last(),
                col(Product.created_at).desc(),
            )

        items_stmt = items_stmt.order_by(*order_by, col(Product.id).desc()).offset(offset).limit(
            limit
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total

    async def get_products_by_ids(
        self,
        session: AsyncSession,
        product_ids: Sequence[uuid.UUID],
        *,
        include_deleted: bool = False,
    ) -> list[Product]:
        if not product_ids:
            return []
        stmt = sa.select(Product).where(col(Product.id).in_(list(product_ids)))
        if not include_deleted:
            stmt = stmt.where(col(Product.deleted_at).is_(None))
        return list((await session.execute(stmt)).scalars().all())

    async def get_related_products(
        self,
        session: AsyncSession,
        *,
        exclude_product_id: uuid.UUID,
        category_ids: Sequence[uuid.UUID],
        limit: int = 8,
    ) -> list[Product]:
        if not category_ids:
            return []
        stmt = (
            sa.select(Product)
            .where(
                col(Product.id) != exclude_product_id,
                col(Product.category_id).in_(list(category_ids)),
                col(Product.status) == ProductStatus.ACTIVE.value,
                col(Product.deleted_at).is_(None),
            )
            .order_by(
                col(Product.is_featured).desc(),
                col(Product.rating_count).desc(),
                col(Product.created_at).desc(),
            )
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_price_range(
        self,
        session: AsyncSession,
        *,
        category_ids: Sequence[uuid.UUID] | None = None,
    ) -> tuple[int, int]:
        conditions: list[sa.ColumnElement[bool]] = [
            col(Product.status) == ProductStatus.ACTIVE.value,
            col(Product.deleted_at).is_(None),
        ]
        if category_ids is not None:
            if not category_ids:
                return 0, 0
            conditions.append(col(Product.category_id).in_(list(category_ids)))
        stmt = sa.select(
            sa.func.min(col(Product.base_price)),
            sa.func.max(col(Product.base_price)),
        ).where(*conditions)
        min_val, max_val = (await session.execute(stmt)).one()
        return int(min_val or 0), int(max_val or 0)

    async def get_filter_option_rows(
        self,
        session: AsyncSession,
        *,
        category_ids: Sequence[uuid.UUID] | None = None,
    ) -> list[tuple[str, str, str, str, str | None, int]]:
        conditions: list[sa.ColumnElement[bool]] = [
            col(Product.status) == ProductStatus.ACTIVE.value,
            col(Product.deleted_at).is_(None),
            col(ProductVariant.is_active).is_(True),
        ]
        if category_ids is not None:
            if not category_ids:
                return []
            conditions.append(col(Product.category_id).in_(list(category_ids)))

        stmt = (
            sa.select(
                col(ProductOption.name),
                col(ProductOption.name_bn),
                col(ProductOptionValue.value),
                col(ProductOptionValue.value_bn),
                col(ProductOptionValue.color_hex),
                sa.func.count(sa.distinct(col(Product.id))),
            )
            .select_from(ProductOption)
            .join(Product, col(Product.id) == col(ProductOption.product_id))
            .join(
                ProductOptionValue,
                col(ProductOptionValue.option_id) == col(ProductOption.id),
            )
            .join(
                VariantOptionValue,
                col(VariantOptionValue.option_value_id) == col(ProductOptionValue.id),
            )
            .join(
                ProductVariant,
                col(ProductVariant.id) == col(VariantOptionValue.variant_id),
            )
            .where(*conditions)
            .group_by(
                col(ProductOption.name),
                col(ProductOption.name_bn),
                col(ProductOptionValue.value),
                col(ProductOptionValue.value_bn),
                col(ProductOptionValue.color_hex),
            )
            .order_by(col(ProductOption.name).asc(), col(ProductOptionValue.value).asc())
        )
        rows = (await session.execute(stmt)).all()
        return [(r[0], r[1], r[2], r[3], r[4], int(r[5])) for r in rows]

    # ------------------------------------------------------------------
    # Options, Option Values, Variants, Images
    # ------------------------------------------------------------------

    async def get_options_for_product(
        self, session: AsyncSession, product_id: uuid.UUID
    ) -> list[ProductOption]:
        stmt = (
            sa.select(ProductOption)
            .where(col(ProductOption.product_id) == product_id)
            .order_by(col(ProductOption.position).asc(), col(ProductOption.name).asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_option_values_for_options(
        self, session: AsyncSession, option_ids: Sequence[uuid.UUID]
    ) -> list[ProductOptionValue]:
        if not option_ids:
            return []
        stmt = (
            sa.select(ProductOptionValue)
            .where(col(ProductOptionValue.option_id).in_(list(option_ids)))
            .order_by(
                col(ProductOptionValue.position).asc(),
                col(ProductOptionValue.value).asc(),
            )
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_variants_for_products(
        self,
        session: AsyncSession,
        product_ids: Sequence[uuid.UUID],
        *,
        active_only: bool = False,
    ) -> list[ProductVariant]:
        if not product_ids:
            return []
        stmt = sa.select(ProductVariant).where(
            col(ProductVariant.product_id).in_(list(product_ids))
        )
        if active_only:
            stmt = stmt.where(col(ProductVariant.is_active).is_(True))
        stmt = stmt.order_by(
            col(ProductVariant.position).asc(), col(ProductVariant.sku).asc()
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_variant_by_id(
        self,
        session: AsyncSession,
        variant_id: uuid.UUID,
        *,
        for_update: bool = False,
    ) -> ProductVariant | None:
        stmt = sa.select(ProductVariant).where(col(ProductVariant.id) == variant_id)
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    async def sku_exists(
        self,
        session: AsyncSession,
        sku: str,
        *,
        exclude_variant_id: uuid.UUID | None = None,
    ) -> bool:
        stmt = sa.select(col(ProductVariant.id)).where(col(ProductVariant.sku) == sku)
        if exclude_variant_id is not None:
            stmt = stmt.where(col(ProductVariant.id) != exclude_variant_id)
        return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None

    async def get_variant_option_links(
        self, session: AsyncSession, variant_ids: Sequence[uuid.UUID]
    ) -> list[VariantOptionValue]:
        if not variant_ids:
            return []
        stmt = sa.select(VariantOptionValue).where(
            col(VariantOptionValue.variant_id).in_(list(variant_ids))
        )
        return list((await session.execute(stmt)).scalars().all())

    async def get_images_for_products(
        self, session: AsyncSession, product_ids: Sequence[uuid.UUID]
    ) -> list[ProductImage]:
        if not product_ids:
            return []
        stmt = (
            sa.select(ProductImage)
            .where(col(ProductImage.product_id).in_(list(product_ids)))
            .order_by(col(ProductImage.position).asc(), col(ProductImage.created_at).asc())
        )
        return list((await session.execute(stmt)).scalars().all())

    async def delete_options_for_product(
        self, session: AsyncSession, product_id: uuid.UUID
    ) -> None:
        options = await self.get_options_for_product(session, product_id)
        if not options:
            return
        option_ids = [opt.id for opt in options]
        val_ids_stmt = sa.select(col(ProductOptionValue.id)).where(
            col(ProductOptionValue.option_id).in_(option_ids)
        )
        val_ids = list((await session.execute(val_ids_stmt)).scalars().all())
        if val_ids:
            await session.execute(
                sa.delete(VariantOptionValue).where(
                    col(VariantOptionValue.option_value_id).in_(val_ids)
                )
            )
            await session.execute(
                sa.delete(ProductOptionValue).where(
                    col(ProductOptionValue.id).in_(val_ids)
                )
            )
        await session.execute(
            sa.delete(ProductOption).where(col(ProductOption.id).in_(option_ids))
        )
        await session.flush()

    async def delete_variant_links(
        self, session: AsyncSession, variant_ids: Sequence[uuid.UUID]
    ) -> None:
        if not variant_ids:
            return
        await session.execute(
            sa.delete(VariantOptionValue).where(
                col(VariantOptionValue.variant_id).in_(list(variant_ids))
            )
        )
        await session.flush()

    async def replace_product_images(
        self,
        session: AsyncSession,
        product_id: uuid.UUID,
        new_images: Sequence[ProductImage],
    ) -> list[ProductImage]:
        await session.execute(
            sa.delete(ProductImage).where(col(ProductImage.product_id) == product_id)
        )
        for img in new_images:
            session.add(img)
        await session.flush()
        return list(new_images)

    # ------------------------------------------------------------------
    # Media reference check
    # ------------------------------------------------------------------

    async def find_media_reference(
        self, session: AsyncSession, media_id: uuid.UUID
    ) -> str | None:
        cat_stmt = (
            sa.select(col(Category.id))
            .where(col(Category.image_id) == media_id)
            .limit(1)
        )
        if (await session.execute(cat_stmt)).scalar_one_or_none() is not None:
            return "category"

        img_stmt = (
            sa.select(col(ProductImage.id))
            .join(Product, col(Product.id) == col(ProductImage.product_id))
            .where(
                col(ProductImage.media_id) == media_id,
                col(Product.deleted_at).is_(None),
            )
            .limit(1)
        )
        if (await session.execute(img_stmt)).scalar_one_or_none() is not None:
            return "product_image"

        return None

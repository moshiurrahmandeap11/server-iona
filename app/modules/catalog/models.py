"""SQLModel table definitions for the bilingual catalog module."""

from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from sqlmodel import Field, SQLModel

from app.shared.base_model import BaseTable, SoftDeleteMixin
from app.shared.enums import ProductStatus


def _json_array_type() -> sa.JSON:
    """Use JSONB on PostgreSQL and standard JSON on other dialects (e.g., SQLite tests)."""
    return sa.JSON().with_variant(JSONB(), "postgresql")


class Category(BaseTable, table=True):
    """Hierarchical bilingual product category."""

    __tablename__ = "categories"  # type: ignore[assignment]

    parent_id: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    name: str = Field(max_length=150, nullable=False)
    name_bn: str = Field(max_length=150, nullable=False)
    slug: str = Field(
        sa_column=sa.Column(sa.String(160), nullable=False, unique=True, index=True)
    )
    description: str | None = Field(default=None, sa_column=sa.Column(sa.Text(), nullable=True))
    description_bn: str | None = Field(
        default=None, sa_column=sa.Column(sa.Text(), nullable=True)
    )
    image_id: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("media_files.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    sort_order: int = Field(default=0, index=True, nullable=False)
    is_active: bool = Field(default=True, index=True, nullable=False)
    seo_title: str | None = Field(default=None, max_length=160)
    seo_description: str | None = Field(default=None, max_length=320)


class Product(BaseTable, SoftDeleteMixin, table=True):
    """Bilingual product catalog entry (prices stored as integer poisha)."""

    __tablename__ = "products"  # type: ignore[assignment]
    __table_args__ = (
        sa.CheckConstraint("base_price >= 0", name="ck_products_base_price_nonneg"),
        sa.CheckConstraint(
            "compare_at_price IS NULL OR compare_at_price >= 0",
            name="ck_products_compare_price_nonneg",
        ),
        sa.CheckConstraint("rating_count >= 0", name="ck_products_rating_count_nonneg"),
        sa.CheckConstraint(
            "rating_avg >= 0 AND rating_avg <= 5",
            name="ck_products_rating_avg_range",
        ),
        sa.CheckConstraint(
            "weight_grams IS NULL OR weight_grams >= 0",
            name="ck_products_weight_nonneg",
        ),
    )

    category_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("categories.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    name: str = Field(max_length=200, nullable=False)
    name_bn: str = Field(max_length=200, nullable=False)
    slug: str = Field(
        sa_column=sa.Column(sa.String(220), nullable=False, unique=True, index=True)
    )
    short_description: str | None = Field(default=None, max_length=500)
    short_description_bn: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, sa_column=sa.Column(sa.Text(), nullable=True))
    description_bn: str | None = Field(
        default=None, sa_column=sa.Column(sa.Text(), nullable=True)
    )
    material: str | None = Field(default=None, max_length=200)
    material_bn: str | None = Field(default=None, max_length=200)
    care_instructions: str | None = Field(
        default=None, sa_column=sa.Column(sa.Text(), nullable=True)
    )
    care_instructions_bn: str | None = Field(
        default=None, sa_column=sa.Column(sa.Text(), nullable=True)
    )
    base_price: int = Field(nullable=False)  # integer poisha
    compare_at_price: int | None = Field(default=None)  # integer poisha
    cost_price: int | None = Field(default=None)  # integer poisha (admin/profit only)
    rating_avg: float = Field(default=0.0, nullable=False)
    rating_count: int = Field(default=0, nullable=False)
    status: str = Field(
        default=ProductStatus.DRAFT.value,
        sa_column=sa.Column(
            sa.String(20),
            nullable=False,
            default=ProductStatus.DRAFT.value,
            index=True,
        ),
    )
    is_featured: bool = Field(default=False, index=True, nullable=False)
    tags: list[str] = Field(
        default_factory=list,
        sa_column=sa.Column(_json_array_type(), nullable=False, default=list),
    )
    weight_grams: int | None = Field(default=None)
    published_at: datetime | None = Field(
        default=None,
        sa_type=sa.DateTime(timezone=True),  # type: ignore[arg-type]
        sa_column_kwargs={"nullable": True},
    )


class ProductOption(BaseTable, table=True):
    """Product option axis (e.g., Size / সাইজ, Color / রঙ)."""

    __tablename__ = "product_options"  # type: ignore[assignment]
    __table_args__ = (
        sa.UniqueConstraint("product_id", "name", name="uq_product_options_product_name"),
    )

    product_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    name: str = Field(max_length=80, nullable=False)
    name_bn: str = Field(max_length=80, nullable=False)
    position: int = Field(default=0, nullable=False)


class ProductOptionValue(BaseTable, table=True):
    """Allowed value for a product option (e.g., M / এম, Maroon / মেরুন)."""

    __tablename__ = "product_option_values"  # type: ignore[assignment]
    __table_args__ = (
        sa.UniqueConstraint("option_id", "value", name="uq_product_option_values_opt_val"),
    )

    option_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("product_options.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    value: str = Field(max_length=80, nullable=False)
    value_bn: str = Field(max_length=80, nullable=False)
    color_hex: str | None = Field(default=None, max_length=16)
    position: int = Field(default=0, nullable=False)


class ProductVariant(BaseTable, table=True):
    """Purchasable SKU variant with optional price override and inventory counts."""

    __tablename__ = "product_variants"  # type: ignore[assignment]
    __table_args__ = (
        sa.CheckConstraint("price IS NULL OR price >= 0", name="ck_variants_price_nonneg"),
        sa.CheckConstraint(
            "compare_at_price IS NULL OR compare_at_price >= 0",
            name="ck_variants_compare_price_nonneg",
        ),
        sa.CheckConstraint("stock_quantity >= 0", name="ck_variants_stock_nonneg"),
        sa.CheckConstraint("reserved_quantity >= 0", name="ck_variants_reserved_nonneg"),
        sa.CheckConstraint(
            "low_stock_threshold >= 0", name="ck_variants_low_stock_nonneg"
        ),
    )

    product_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    sku: str = Field(
        sa_column=sa.Column(sa.String(80), nullable=False, unique=True, index=True)
    )
    title: str = Field(max_length=200, nullable=False)
    price: int | None = Field(default=None)  # poisha; None falls back to product.base_price
    compare_at_price: int | None = Field(default=None)  # poisha
    cost_price: int | None = Field(default=None)  # poisha; None falls back to product.cost_price
    stock_quantity: int = Field(default=0, nullable=False)
    reserved_quantity: int = Field(default=0, nullable=False)
    low_stock_threshold: int = Field(default=5, nullable=False)
    allow_backorder: bool = Field(default=False, nullable=False)
    is_active: bool = Field(default=True, index=True, nullable=False)
    position: int = Field(default=0, nullable=False)


class VariantOptionValue(SQLModel, table=True):
    """Join table linking a variant to its chosen option values."""

    __tablename__ = "variant_option_values"  # type: ignore[assignment]

    variant_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        )
    )
    option_value_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("product_option_values.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
            index=True,
        )
    )


class ProductImage(BaseTable, table=True):
    """Ordered image gallery entry referencing `media_files`."""

    __tablename__ = "product_images"  # type: ignore[assignment]

    product_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        )
    )
    variant_id: uuid.UUID | None = Field(
        default=None,
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("product_variants.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
    )
    media_id: uuid.UUID = Field(
        sa_column=sa.Column(
            sa.Uuid(),
            sa.ForeignKey("media_files.id", ondelete="RESTRICT"),
            nullable=False,
            index=True,
        )
    )
    alt_text: str | None = Field(default=None, max_length=255)
    position: int = Field(default=0, nullable=False)

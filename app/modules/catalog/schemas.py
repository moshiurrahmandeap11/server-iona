"""Pydantic v2 request/response schemas for the catalog module."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.modules.catalog.enums import BulkProductAction
from app.modules.media.schemas import MediaSummary
from app.shared.enums import ProductStatus


def _clean_tags(value: Any) -> list[str]:
    if value is None:
        return []
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in value:
        tag = str(item).strip()
        if tag and tag.lower() not in seen:
            seen.add(tag.lower())
            cleaned.append(tag[:50])
    return cleaned


def _validate_color_hex(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    if not stripped.startswith("#"):
        stripped = f"#{stripped}"
    is_valid_hex = all(ch in "0123456789abcdefABCDEF" for ch in stripped[1:])
    if len(stripped) not in (4, 7) or not is_valid_hex:
        raise ValueError("Invalid hex color code (expected #RGB or #RRGGBB).")
    return stripped.upper()


# ---------------------------------------------------------------------------
# Category Schemas
# ---------------------------------------------------------------------------


class CategoryCreate(BaseModel):
    parent_id: uuid.UUID | None = None
    name: str = Field(min_length=1, max_length=150)
    name_bn: str = Field(min_length=1, max_length=150)
    slug: str | None = Field(default=None, max_length=160)
    description: str | None = None
    description_bn: str | None = None
    image_id: uuid.UUID | None = None
    sort_order: int = Field(default=0, ge=0)
    is_active: bool = True
    seo_title: str | None = Field(default=None, max_length=160)
    seo_description: str | None = Field(default=None, max_length=320)


class CategoryUpdate(BaseModel):
    parent_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=150)
    name_bn: str | None = Field(default=None, min_length=1, max_length=150)
    slug: str | None = Field(default=None, max_length=160)
    description: str | None = None
    description_bn: str | None = None
    image_id: uuid.UUID | None = None
    sort_order: int | None = Field(default=None, ge=0)
    is_active: bool | None = None
    seo_title: str | None = Field(default=None, max_length=160)
    seo_description: str | None = Field(default=None, max_length=320)


class CategoryReorderItem(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None = None
    sort_order: int = Field(ge=0)


class CategoryReorderRequest(BaseModel):
    items: list[CategoryReorderItem] = Field(min_length=1)


class CategorySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    parent_id: uuid.UUID | None = None
    name: str
    name_bn: str
    slug: str
    sort_order: int
    is_active: bool
    image: MediaSummary | None = None


class CategoryTreeNode(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None = None
    name: str
    name_bn: str
    slug: str
    description: str | None = None
    description_bn: str | None = None
    image_id: uuid.UUID | None = None
    image: MediaSummary | None = None
    sort_order: int
    is_active: bool
    seo_title: str | None = None
    seo_description: str | None = None
    children: list[CategoryTreeNode] = Field(default_factory=list)


class CategoryDetailResponse(BaseModel):
    id: uuid.UUID
    parent_id: uuid.UUID | None = None
    name: str
    name_bn: str
    slug: str
    description: str | None = None
    description_bn: str | None = None
    image_id: uuid.UUID | None = None
    image: MediaSummary | None = None
    sort_order: int
    is_active: bool
    seo_title: str | None = None
    seo_description: str | None = None
    children: list[CategorySummary] = Field(default_factory=list)
    breadcrumbs: list[CategorySummary] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Product Option & Variant Schemas
# ---------------------------------------------------------------------------


class ProductOptionValueInput(BaseModel):
    value: str = Field(min_length=1, max_length=80)
    value_bn: str = Field(min_length=1, max_length=80)
    color_hex: str | None = Field(default=None, max_length=16)
    position: int = Field(default=0, ge=0)

    @field_validator("color_hex")
    @classmethod
    def _normalize_color(cls, v: str | None) -> str | None:
        return _validate_color_hex(v)


class ProductOptionInput(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    name_bn: str = Field(min_length=1, max_length=80)
    position: int = Field(default=0, ge=0)
    values: list[ProductOptionValueInput] = Field(min_length=1)


class ProductOptionsReplaceRequest(BaseModel):
    options: list[ProductOptionInput] = Field(default_factory=list)


class ProductOptionValueResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    option_id: uuid.UUID
    value: str
    value_bn: str
    color_hex: str | None = None
    position: int


class ProductOptionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    name_bn: str
    position: int
    values: list[ProductOptionValueResponse] = Field(default_factory=list)


class ProductVariantUpdate(BaseModel):
    sku: str | None = Field(default=None, min_length=1, max_length=80)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    price: int | None = Field(default=None, ge=0)
    compare_at_price: int | None = Field(default=None, ge=0)
    cost_price: int | None = Field(default=None, ge=0)
    stock_quantity: int | None = Field(default=None, ge=0)
    low_stock_threshold: int | None = Field(default=None, ge=0)
    allow_backorder: bool | None = None
    is_active: bool | None = None
    position: int | None = Field(default=None, ge=0)


class VariantOptionSelection(BaseModel):
    option_id: uuid.UUID
    option_name: str
    option_name_bn: str
    value_id: uuid.UUID
    value: str
    value_bn: str
    color_hex: str | None = None


class ProductVariantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    sku: str
    title: str
    price: int | None = None
    effective_price: int
    compare_at_price: int | None = None
    effective_compare_at_price: int | None = None
    cost_price: int | None = None
    stock_quantity: int
    reserved_quantity: int
    available_stock: int
    low_stock_threshold: int
    allow_backorder: bool
    is_active: bool
    position: int
    option_value_ids: list[uuid.UUID] = Field(default_factory=list)
    option_values: list[VariantOptionSelection] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Product Image Schemas
# ---------------------------------------------------------------------------


class ProductImageInput(BaseModel):
    media_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    alt_text: str | None = Field(default=None, max_length=255)
    position: int = Field(default=0, ge=0)


class ProductImagesReplaceRequest(BaseModel):
    images: list[ProductImageInput] = Field(default_factory=list)


class ProductImageResponse(BaseModel):
    id: uuid.UUID
    product_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    media_id: uuid.UUID
    alt_text: str | None = None
    position: int
    media: MediaSummary | None = None


# ---------------------------------------------------------------------------
# Product Schemas
# ---------------------------------------------------------------------------


class ProductCreate(BaseModel):
    category_id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    name_bn: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=220)
    short_description: str | None = Field(default=None, max_length=500)
    short_description_bn: str | None = Field(default=None, max_length=500)
    description: str | None = None
    description_bn: str | None = None
    material: str | None = Field(default=None, max_length=200)
    material_bn: str | None = Field(default=None, max_length=200)
    care_instructions: str | None = None
    care_instructions_bn: str | None = None
    base_price: int = Field(ge=0)  # poisha
    compare_at_price: int | None = Field(default=None, ge=0)  # poisha
    cost_price: int | None = Field(default=None, ge=0)  # poisha
    status: ProductStatus = ProductStatus.DRAFT
    is_featured: bool = False
    tags: list[str] = Field(default_factory=list)
    weight_grams: int | None = Field(default=None, ge=0)
    sku: str | None = Field(default=None, max_length=80)
    initial_stock: int = Field(default=0, ge=0)
    low_stock_threshold: int = Field(default=5, ge=0)
    allow_backorder: bool = False

    @field_validator("tags", mode="before")
    @classmethod
    def _normalize_tags(cls, v: Any) -> list[str]:
        return _clean_tags(v)


class ProductUpdate(BaseModel):
    category_id: uuid.UUID | None = None
    name: str | None = Field(default=None, min_length=1, max_length=200)
    name_bn: str | None = Field(default=None, min_length=1, max_length=200)
    slug: str | None = Field(default=None, max_length=220)
    short_description: str | None = Field(default=None, max_length=500)
    short_description_bn: str | None = Field(default=None, max_length=500)
    description: str | None = None
    description_bn: str | None = None
    material: str | None = Field(default=None, max_length=200)
    material_bn: str | None = Field(default=None, max_length=200)
    care_instructions: str | None = None
    care_instructions_bn: str | None = None
    base_price: int | None = Field(default=None, ge=0)
    compare_at_price: int | None = Field(default=None, ge=0)
    cost_price: int | None = Field(default=None, ge=0)
    status: ProductStatus | None = None
    is_featured: bool | None = None
    tags: list[str] | None = None
    weight_grams: int | None = Field(default=None, ge=0)

    @field_validator("tags", mode="before")
    @classmethod
    def _normalize_tags(cls, v: Any) -> list[str] | None:
        if v is None:
            return None
        return _clean_tags(v)


class ProductBulkActionRequest(BaseModel):
    product_ids: list[uuid.UUID] = Field(min_length=1, max_length=100)
    action: BulkProductAction


class ProductBulkActionResponse(BaseModel):
    action: BulkProductAction
    affected_count: int
    message: str


class ProductListItem(BaseModel):
    id: uuid.UUID
    category_id: uuid.UUID
    category: CategorySummary | None = None
    name: str
    name_bn: str
    slug: str
    short_description: str | None = None
    short_description_bn: str | None = None
    base_price: int
    compare_at_price: int | None = None
    cost_price: int | None = None
    rating_avg: float
    rating_count: int
    status: str
    is_featured: bool
    tags: list[str] = Field(default_factory=list)
    in_stock: bool
    total_available_stock: int
    primary_image: MediaSummary | None = None
    published_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ProductDetailResponse(BaseModel):
    id: uuid.UUID
    category_id: uuid.UUID
    category: CategorySummary | None = None
    name: str
    name_bn: str
    slug: str
    short_description: str | None = None
    short_description_bn: str | None = None
    description: str | None = None
    description_bn: str | None = None
    material: str | None = None
    material_bn: str | None = None
    care_instructions: str | None = None
    care_instructions_bn: str | None = None
    base_price: int
    compare_at_price: int | None = None
    cost_price: int | None = None
    rating_avg: float
    rating_count: int
    status: str
    is_featured: bool
    tags: list[str] = Field(default_factory=list)
    weight_grams: int | None = None
    published_at: datetime | None = None
    deleted_at: datetime | None = None
    in_stock: bool
    total_available_stock: int
    options: list[ProductOptionResponse] = Field(default_factory=list)
    variants: list[ProductVariantResponse] = Field(default_factory=list)
    images: list[ProductImageResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


# ---------------------------------------------------------------------------
# Public Filters Schema
# ---------------------------------------------------------------------------


class FilterOptionValue(BaseModel):
    value: str
    value_bn: str
    color_hex: str | None = None
    product_count: int


class FilterOptionGroup(BaseModel):
    name: str
    name_bn: str
    values: list[FilterOptionValue] = Field(default_factory=list)


class ProductFiltersResponse(BaseModel):
    min_price: int
    max_price: int
    options: list[FilterOptionGroup] = Field(default_factory=list)
    categories: list[CategorySummary] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Cross-Module Snapshot Schema
# ---------------------------------------------------------------------------


class VariantOrderSnapshot(BaseModel):
    """Snapshot payload returned to cart/checkout/orders modules."""

    product_id: uuid.UUID
    product_name: str
    product_name_bn: str
    slug: str
    variant_id: uuid.UUID
    variant_title: str
    sku: str
    unit_price: int  # effective price in integer poisha
    unit_cost: int | None = None  # cost snapshot in integer poisha (admin/profit only)
    compare_at_price: int | None = None
    weight_grams: int | None = None
    image_url: str | None = None
    stock_quantity: int
    reserved_quantity: int
    available_stock: int
    allow_backorder: bool
    is_active: bool
    product_status: str

"""Bilingual (Bangla + English) product catalog module."""

from app.modules.catalog.enums import BulkProductAction, ProductSort, ProductStatus
from app.modules.catalog.models import (
    Category,
    Product,
    ProductImage,
    ProductOption,
    ProductOptionValue,
    ProductVariant,
    VariantOptionValue,
)
from app.modules.catalog.schemas import VariantOrderSnapshot
from app.modules.catalog.service import (
    CatalogService,
    available_stock,
    build_category_tree,
    collect_descendant_category_ids,
    compute_variant_combinations,
    effective_compare_at_price,
    effective_price,
    find_media_reference,
    generate_bilingual_slug,
    make_combination_signature,
    register_catalog_media_checker,
    sanitize_rich_text,
)

__all__ = [
    "BulkProductAction",
    "CatalogService",
    "Category",
    "Product",
    "ProductImage",
    "ProductOption",
    "ProductOptionValue",
    "ProductSort",
    "ProductStatus",
    "ProductVariant",
    "VariantOptionValue",
    "VariantOrderSnapshot",
    "available_stock",
    "build_category_tree",
    "collect_descendant_category_ids",
    "compute_variant_combinations",
    "effective_compare_at_price",
    "effective_price",
    "find_media_reference",
    "generate_bilingual_slug",
    "make_combination_signature",
    "register_catalog_media_checker",
    "sanitize_rich_text",
]

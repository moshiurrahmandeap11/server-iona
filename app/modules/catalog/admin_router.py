"""Admin API routes for managing bilingual categories, products, options, and variants."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.exceptions import ForbiddenError
from app.core.permissions import CurrentUser, has_permission, require_permission
from app.modules.catalog.enums import BulkProductAction, ProductSort
from app.modules.catalog.schemas import (
    CategoryCreate,
    CategoryDetailResponse,
    CategoryReorderRequest,
    CategorySummary,
    CategoryTreeNode,
    CategoryUpdate,
    ProductBulkActionRequest,
    ProductBulkActionResponse,
    ProductCreate,
    ProductDetailResponse,
    ProductImageResponse,
    ProductImagesReplaceRequest,
    ProductListItem,
    ProductOptionsReplaceRequest,
    ProductUpdate,
    ProductVariantResponse,
    ProductVariantUpdate,
)
from app.modules.catalog.service import CatalogService
from app.shared.enums import ProductStatus
from app.shared.pagination import Page
from app.shared.schemas import MessageResponse

admin_router = APIRouter(prefix="/admin", tags=["admin:catalog"])


def get_catalog_service() -> CatalogService:
    """Dependency provider for CatalogService."""
    return CatalogService()


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


@admin_router.get(
    "/categories",
    response_model=list[CategoryTreeNode] | list[CategorySummary],
    operation_id="admin_list_categories",
    summary="List all categories (tree or flat)",
)
async def admin_list_categories(
    tree: bool = Query(default=True),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("category:read")),
    service: CatalogService = Depends(get_catalog_service),
) -> list[CategoryTreeNode] | list[CategorySummary]:
    if tree:
        return await service.get_category_tree(session, include_inactive=True)
    return await service.list_categories_flat(session, include_inactive=True)


@admin_router.post(
    "/categories",
    response_model=CategoryDetailResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_category",
    summary="Create a bilingual category",
)
async def admin_create_category(
    payload: CategoryCreate,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("category:create")),
    service: CatalogService = Depends(get_catalog_service),
) -> CategoryDetailResponse:
    return await service.create_category(session, payload)


@admin_router.put(
    "/categories/reorder",
    response_model=list[CategoryTreeNode],
    operation_id="admin_reorder_categories",
    summary="Reorder and reparent categories",
)
async def admin_reorder_categories(
    payload: CategoryReorderRequest,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("category:update")),
    service: CatalogService = Depends(get_catalog_service),
) -> list[CategoryTreeNode]:
    return await service.reorder_categories(session, payload)


@admin_router.patch(
    "/categories/{category_id}",
    response_model=CategoryDetailResponse,
    operation_id="admin_update_category",
    summary="Update a category",
)
async def admin_update_category(
    category_id: uuid.UUID,
    payload: CategoryUpdate,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("category:update")),
    service: CatalogService = Depends(get_catalog_service),
) -> CategoryDetailResponse:
    return await service.update_category(session, category_id, payload)


@admin_router.delete(
    "/categories/{category_id}",
    response_model=MessageResponse,
    operation_id="admin_delete_category",
    summary="Delete a category",
)
async def admin_delete_category(
    category_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("category:delete")),
    service: CatalogService = Depends(get_catalog_service),
) -> MessageResponse:
    await service.delete_category(session, category_id)
    return MessageResponse(message="ক্যাটাগরিটি সফলভাবে মুছে ফেলা হয়েছে।")


# ---------------------------------------------------------------------------
# Products
# ---------------------------------------------------------------------------


@admin_router.get(
    "/products",
    response_model=Page[ProductListItem],
    operation_id="admin_list_products",
    summary="List products for admin management",
)
async def admin_list_products(
    product_status: ProductStatus | None = Query(default=None, alias="status"),
    category_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    is_featured: bool | None = Query(default=None),
    include_deleted: bool = Query(default=False),
    sort: ProductSort = Query(default=ProductSort.NEWEST),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:read")),
    service: CatalogService = Depends(get_catalog_service),
) -> Page[ProductListItem]:
    return await service.list_admin_products(
        session,
        status=product_status,
        category_id=category_id,
        q=q,
        is_featured=is_featured,
        include_deleted=include_deleted,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@admin_router.post(
    "/products",
    response_model=ProductDetailResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_product",
    summary="Create a bilingual product",
)
async def admin_create_product(
    payload: ProductCreate,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(require_permission("product:create")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    if payload.status == ProductStatus.ACTIVE and not (
        current_user.is_super_admin or has_permission(current_user.permissions, "product:publish")
    ):
        raise ForbiddenError("পণ্য সরাসরি প্রকাশ করার জন্য 'product:publish' অনুমতি প্রয়োজন।")
    return await service.create_product(session, payload)


@admin_router.post(
    "/products/bulk",
    response_model=ProductBulkActionResponse,
    operation_id="admin_bulk_products",
    summary="Run a bulk action on products",
)
async def admin_bulk_products(
    payload: ProductBulkActionRequest,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(require_permission("product:update")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductBulkActionResponse:
    if payload.action in {BulkProductAction.PUBLISH, BulkProductAction.UNPUBLISH} and not (
        current_user.is_super_admin or has_permission(current_user.permissions, "product:publish")
    ):
        raise ForbiddenError("পণ্য প্রকাশ বা অপ্রকাশ করার জন্য 'product:publish' অনুমতি প্রয়োজন।")
    if payload.action == BulkProductAction.DELETE and not (
        current_user.is_super_admin or has_permission(current_user.permissions, "product:delete")
    ):
        raise ForbiddenError("পণ্য মুছে ফেলার জন্য 'product:delete' অনুমতি প্রয়োজন।")
    return await service.bulk_action_products(session, payload.product_ids, payload.action)


@admin_router.get(
    "/products/{product_id}",
    response_model=ProductDetailResponse,
    operation_id="admin_get_product",
    summary="Get product details by ID",
)
async def admin_get_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:read")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    return await service.get_admin_product_by_id(session, product_id)


@admin_router.patch(
    "/products/{product_id}",
    response_model=ProductDetailResponse,
    operation_id="admin_update_product",
    summary="Update a product",
)
async def admin_update_product(
    product_id: uuid.UUID,
    payload: ProductUpdate,
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(require_permission("product:update")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    if payload.status == ProductStatus.ACTIVE and not (
        current_user.is_super_admin or has_permission(current_user.permissions, "product:publish")
    ):
        raise ForbiddenError("পণ্য প্রকাশ করার জন্য 'product:publish' অনুমতি প্রয়োজন।")
    return await service.update_product(session, product_id, payload)


@admin_router.delete(
    "/products/{product_id}",
    response_model=MessageResponse,
    operation_id="admin_delete_product",
    summary="Soft-delete a product",
)
async def admin_delete_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:delete")),
    service: CatalogService = Depends(get_catalog_service),
) -> MessageResponse:
    await service.delete_product(session, product_id)
    return MessageResponse(message="পণ্যটি সফলভাবে মুছে ফেলা হয়েছে।")


@admin_router.post(
    "/products/{product_id}/publish",
    response_model=ProductDetailResponse,
    operation_id="admin_publish_product",
    summary="Publish a product",
)
async def admin_publish_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:publish")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    return await service.publish_product(session, product_id)


@admin_router.post(
    "/products/{product_id}/unpublish",
    response_model=ProductDetailResponse,
    operation_id="admin_unpublish_product",
    summary="Unpublish a product back to draft",
)
async def admin_unpublish_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:publish")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    return await service.unpublish_product(session, product_id)


@admin_router.put(
    "/products/{product_id}/options",
    response_model=ProductDetailResponse,
    operation_id="admin_replace_product_options",
    summary="Replace options and auto-generate variant combinations",
)
async def admin_replace_product_options(
    product_id: uuid.UUID,
    payload: ProductOptionsReplaceRequest,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:update")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    return await service.replace_product_options(session, product_id, payload.options)


@admin_router.put(
    "/products/{product_id}/images",
    response_model=list[ProductImageResponse],
    operation_id="admin_replace_product_images",
    summary="Replace and reorder product images",
)
async def admin_replace_product_images(
    product_id: uuid.UUID,
    payload: ProductImagesReplaceRequest,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:update")),
    service: CatalogService = Depends(get_catalog_service),
) -> list[ProductImageResponse]:
    return await service.replace_product_images(session, product_id, payload.images)


@admin_router.post(
    "/products/{product_id}/duplicate",
    response_model=ProductDetailResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_duplicate_product",
    summary="Duplicate a product as draft",
)
async def admin_duplicate_product(
    product_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:create")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    return await service.duplicate_product(session, product_id)


# ---------------------------------------------------------------------------
# Variants
# ---------------------------------------------------------------------------


@admin_router.patch(
    "/variants/{variant_id}",
    response_model=ProductVariantResponse,
    operation_id="admin_update_variant",
    summary="Update a product variant",
)
async def admin_update_variant(
    variant_id: uuid.UUID,
    payload: ProductVariantUpdate,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("product:update")),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductVariantResponse:
    return await service.update_variant(session, variant_id, payload)

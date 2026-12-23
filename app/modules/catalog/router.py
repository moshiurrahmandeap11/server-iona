"""Public storefront API routes for the catalog module."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.modules.catalog.enums import ProductSort
from app.modules.catalog.schemas import (
    CategoryDetailResponse,
    CategoryTreeNode,
    ProductDetailResponse,
    ProductFiltersResponse,
    ProductListItem,
)
from app.modules.catalog.service import CatalogService
from app.shared.pagination import Page

router = APIRouter(tags=["catalog"])


def get_catalog_service() -> CatalogService:
    """Dependency provider for CatalogService."""
    return CatalogService()


@router.get(
    "/categories",
    response_model=list[CategoryTreeNode],
    operation_id="list_categories_tree",
    summary="List active categories as a tree",
)
async def list_categories(
    session: AsyncSession = Depends(get_session),
    service: CatalogService = Depends(get_catalog_service),
) -> list[CategoryTreeNode]:
    """Return the active bilingual category tree sorted by `sort_order`."""
    return await service.get_category_tree(session, include_inactive=False)


@router.get(
    "/categories/{slug}",
    response_model=CategoryDetailResponse,
    operation_id="get_category_by_slug",
    summary="Get active category details by slug",
)
async def get_category(
    slug: str,
    session: AsyncSession = Depends(get_session),
    service: CatalogService = Depends(get_catalog_service),
) -> CategoryDetailResponse:
    """Return a single active category with children and breadcrumbs."""
    return await service.get_category_by_slug(session, slug, active_only=True)


@router.get(
    "/products",
    response_model=Page[ProductListItem],
    operation_id="list_products",
    summary="Browse and search active products",
)
async def list_products(
    category: str | None = Query(default=None, description="Category slug or UUID"),
    q: str | None = Query(default=None, max_length=120, description="Search English or Bangla"),
    min_price: int | None = Query(default=None, ge=0, description="Minimum price in poisha"),
    max_price: int | None = Query(default=None, ge=0, description="Maximum price in poisha"),
    size: str | None = Query(default=None, max_length=40),
    color: str | None = Query(default=None, max_length=40),
    in_stock: bool | None = Query(default=None),
    featured: bool | None = Query(default=None),
    sort: ProductSort = Query(default=ProductSort.NEWEST),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    service: CatalogService = Depends(get_catalog_service),
) -> Page[ProductListItem]:
    """Filter, search, sort, and paginate active storefront products."""
    return await service.list_public_products(
        session,
        category=category,
        q=q,
        min_price=min_price,
        max_price=max_price,
        size=size,
        color=color,
        in_stock=in_stock,
        featured=featured,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/products/filters",
    response_model=ProductFiltersResponse,
    operation_id="get_product_filters",
    summary="Get available product filter facets",
)
async def get_product_filters(
    category: str | None = Query(default=None, description="Optional category slug or UUID"),
    session: AsyncSession = Depends(get_session),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductFiltersResponse:
    """Return available price bounds, option facets, and active categories."""
    return await service.get_public_filters(session, category=category)


@router.get(
    "/products/{slug}",
    response_model=ProductDetailResponse,
    operation_id="get_product_by_slug",
    summary="Get full active product details by slug",
)
async def get_product(
    slug: str,
    session: AsyncSession = Depends(get_session),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductDetailResponse:
    """Return full bilingual product details including options, variants, and images."""
    return await service.get_public_product_by_slug(session, slug)


@router.get(
    "/products/{slug}/related",
    response_model=list[ProductListItem],
    operation_id="get_related_products",
    summary="List related products",
)
async def get_related_products(
    slug: str,
    limit: int = Query(default=8, ge=1, le=24),
    session: AsyncSession = Depends(get_session),
    service: CatalogService = Depends(get_catalog_service),
) -> list[ProductListItem]:
    """Return active related products from the same category branch."""
    return await service.get_related_products(session, slug, limit=limit)

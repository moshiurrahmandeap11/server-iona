"""Admin API routes for dashboard summary and analytics reports."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.reports.schemas import (
    CouponsReportResponse,
    CustomersReportResponse,
    DashboardSummaryResponse,
    DeliveryReportResponse,
    OrdersReportResponse,
    PaymentsReportResponse,
    ProductsReportResponse,
    ProfitReportResponse,
    SalesGranularity,
    SalesReportResponse,
)
from app.modules.reports.service import ReportsService

admin_router = APIRouter(prefix="/admin", tags=["admin:reports"])


def get_reports_service() -> ReportsService:
    """Dependency provider for ReportsService."""
    return ReportsService()


@admin_router.get(
    "/dashboard/summary",
    response_model=DashboardSummaryResponse,
    operation_id="admin_dashboard_summary",
    summary="Get real-time dashboard KPI summary (Asia/Dhaka today)",
)
async def dashboard_summary(
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("dashboard:read")),
    service: ReportsService = Depends(get_reports_service),
) -> DashboardSummaryResponse:
    return await service.get_dashboard_summary(session)


@admin_router.get(
    "/reports/sales",
    response_model=SalesReportResponse,
    operation_id="admin_reports_sales",
    summary="Sales time-series report",
)
async def reports_sales(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    granularity: SalesGranularity = Query(default=SalesGranularity.DAY),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> SalesReportResponse:
    return await service.get_sales_report(
        session, from_date=from_date, to_date=to_date, granularity=granularity
    )


@admin_router.get(
    "/reports/products",
    response_model=ProductsReportResponse,
    operation_id="admin_reports_products",
    summary="Top-selling products and category sales report",
)
async def reports_products(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> ProductsReportResponse:
    return await service.get_products_report(
        session, from_date=from_date, to_date=to_date, limit=limit
    )


@admin_router.get(
    "/reports/orders",
    response_model=OrdersReportResponse,
    operation_id="admin_reports_orders",
    summary="Order status, source, return and cancel rate report",
)
async def reports_orders(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> OrdersReportResponse:
    return await service.get_orders_report(session, from_date=from_date, to_date=to_date)


@admin_router.get(
    "/reports/payments",
    response_model=PaymentsReportResponse,
    operation_id="admin_reports_payments",
    summary="bKash manual vs COD payments report",
)
async def reports_payments(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> PaymentsReportResponse:
    return await service.get_payments_report(session, from_date=from_date, to_date=to_date)


@admin_router.get(
    "/reports/coupons",
    response_model=CouponsReportResponse,
    operation_id="admin_reports_coupons",
    summary="Coupon usage and discount total report",
)
async def reports_coupons(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> CouponsReportResponse:
    return await service.get_coupons_report(session, from_date=from_date, to_date=to_date)


@admin_router.get(
    "/reports/customers",
    response_model=CustomersReportResponse,
    operation_id="admin_reports_customers",
    summary="New vs returning and top customers report",
)
async def reports_customers(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> CustomersReportResponse:
    return await service.get_customers_report(
        session, from_date=from_date, to_date=to_date, limit=limit
    )


@admin_router.get(
    "/reports/delivery",
    response_model=DeliveryReportResponse,
    operation_id="admin_reports_delivery",
    summary="Delivery zone charge vs actual courier fee report",
)
async def reports_delivery(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> DeliveryReportResponse:
    return await service.get_delivery_report(session, from_date=from_date, to_date=to_date)


@admin_router.get(
    "/reports/profit",
    response_model=ProfitReportResponse,
    operation_id="admin_reports_profit",
    summary="Gross profit, cost, and margin report (poisha)",
)
async def reports_profit(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("report:read")),
    service: ReportsService = Depends(get_reports_service),
) -> ProfitReportResponse:
    return await service.get_profit_report(session, from_date=from_date, to_date=to_date)

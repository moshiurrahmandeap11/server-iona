"""Read-only analytics and dashboard reporting module (integer poisha)."""

from app.modules.reports.schemas import (
    CouponsReportResponse,
    CustomersReportResponse,
    DashboardSummaryResponse,
    DeliveryReportResponse,
    OrdersReportResponse,
    PaymentsReportResponse,
    ProductsReportResponse,
    SalesGranularity,
    SalesReportResponse,
)
from app.modules.reports.service import (
    MAX_REPORT_RANGE_DAYS,
    ReportsService,
    compute_rate,
    dhaka_day_bounds_utc,
    resolve_report_date_range,
)

__all__ = [
    "MAX_REPORT_RANGE_DAYS",
    "CouponsReportResponse",
    "CustomersReportResponse",
    "DashboardSummaryResponse",
    "DeliveryReportResponse",
    "OrdersReportResponse",
    "PaymentsReportResponse",
    "ProductsReportResponse",
    "ReportsService",
    "SalesGranularity",
    "SalesReportResponse",
    "compute_rate",
    "dhaka_day_bounds_utc",
    "resolve_report_date_range",
]

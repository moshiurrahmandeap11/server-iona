"""Business logic and Asia/Dhaka date-range helpers for admin reports."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.exceptions import InvalidReportRangeError
from app.modules.reports.repository import ReportsRepository
from app.modules.reports.schemas import (
    CategorySalesRow,
    CouponReportRow,
    CouponsReportResponse,
    CustomersReportResponse,
    DashboardSummaryResponse,
    DeliveryReportResponse,
    DeliveryZoneReportRow,
    OrdersReportResponse,
    PaymentMethodSummaryRow,
    PaymentsReportResponse,
    PaymentStatusSummaryRow,
    ProductsReportResponse,
    ProfitReportResponse,
    SalesGranularity,
    SalesReportResponse,
    SalesSeriesPoint,
    SourceBreakdownRow,
    StatusBreakdownRow,
    TopCustomerRow,
    TopProductRow,
)

DHAKA_TZ = ZoneInfo("Asia/Dhaka")
MAX_REPORT_RANGE_DAYS = 366


def dhaka_day_bounds_utc(ref: datetime | None = None) -> tuple[date, datetime, datetime]:
    """Return `(dhaka_date, start_utc, end_utc_exclusive)` for the Asia/Dhaka calendar day."""
    local_now = (ref or datetime.now(UTC)).astimezone(DHAKA_TZ)
    today_dhaka = local_now.date()
    start_local = datetime.combine(today_dhaka, time.min, tzinfo=DHAKA_TZ)
    end_local = start_local + timedelta(days=1)
    return today_dhaka, start_local.astimezone(UTC), end_local.astimezone(UTC)


def resolve_report_date_range(
    from_date: date | None,
    to_date: date | None,
    *,
    default_days: int = 30,
    max_days: int = MAX_REPORT_RANGE_DAYS,
    ref: datetime | None = None,
) -> tuple[date, date, datetime, datetime]:
    """Validate and convert an inclusive Asia/Dhaka date range into `[start_utc, end_utc)`."""
    today_dhaka = (ref or datetime.now(UTC)).astimezone(DHAKA_TZ).date()
    end_d = to_date or today_dhaka
    start_d = from_date or (end_d - timedelta(days=default_days - 1))

    if start_d > end_d:
        raise InvalidReportRangeError(
            "শুরুর তারিখ শেষের তারিখের পরে হতে পারবে না।",
            details={"from_date": str(start_d), "to_date": str(end_d)},
        )

    span_days = (end_d - start_d).days + 1
    if span_days > max_days:
        raise InvalidReportRangeError(
            f"একবারে সর্বোচ্চ {max_days} দিনের রিপোর্ট দেখা যাবে।",
            details={"span_days": span_days, "max_days": max_days},
        )

    start_utc = datetime.combine(start_d, time.min, tzinfo=DHAKA_TZ).astimezone(UTC)
    end_utc = datetime.combine(end_d + timedelta(days=1), time.min, tzinfo=DHAKA_TZ).astimezone(
        UTC
    )
    return start_d, end_d, start_utc, end_utc


def compute_rate(part: int, total: int) -> float:
    """Compute a percentage rounded to 2 decimal places (0.0 when total is 0)."""
    if total <= 0:
        return 0.0
    return round((part / total) * 100.0, 2)


class ReportsService:
    """Read-only analytics service aggregating live PostgreSQL operational tables."""

    def __init__(self, *, repository: ReportsRepository | None = None) -> None:
        self.repository = repository or ReportsRepository()

    async def get_dashboard_summary(
        self, session: AsyncSession, *, ref: datetime | None = None
    ) -> DashboardSummaryResponse:
        today_dhaka, start_utc, end_utc = dhaka_day_bounds_utc(ref)
        counts = await self.repository.get_dashboard_counts(
            session, day_start_utc=start_utc, day_end_utc=end_utc
        )
        return DashboardSummaryResponse(date_dhaka=today_dhaka, **counts)

    async def get_sales_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        granularity: SalesGranularity = SalesGranularity.DAY,
    ) -> SalesReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)
        rows = await self.repository.get_sales_series(
            session, start_utc=start_utc, end_utc=end_utc, granularity=granularity
        )
        series = [
            SalesSeriesPoint(
                period=str(r["period"]),
                orders_count=int(r["orders_count"]),
                gross_subtotal=int(r["gross_subtotal"]),
                discounts=int(r["discounts"]),
                delivery_charges=int(r["delivery_charges"]),
                net_revenue=int(r["net_revenue"]),
                advance_total=int(r["advance_total"]),
                cod_total=int(r["cod_total"]),
            )
            for r in rows
        ]
        return SalesReportResponse(
            from_date=start_d,
            to_date=end_d,
            granularity=granularity,
            total_orders=sum(p.orders_count for p in series),
            total_subtotal=sum(p.gross_subtotal for p in series),
            total_discounts=sum(p.discounts for p in series),
            total_delivery_charges=sum(p.delivery_charges for p in series),
            total_revenue=sum(p.net_revenue for p in series),
            total_advance=sum(p.advance_total for p in series),
            total_cod=sum(p.cod_total for p in series),
            series=series,
        )

    async def get_products_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 20,
    ) -> ProductsReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)
        top_rows = await self.repository.get_top_products(
            session, start_utc=start_utc, end_utc=end_utc, limit=limit
        )
        cat_rows = await self.repository.get_category_breakdown(
            session, start_utc=start_utc, end_utc=end_utc
        )
        return ProductsReportResponse(
            from_date=start_d,
            to_date=end_d,
            top_products=[
                TopProductRow(
                    product_id=r["product_id"],
                    product_name=str(r["product_name"]),
                    product_name_bn=r["product_name_bn"],
                    units_sold=int(r["units_sold"]),
                    revenue=int(r["revenue"]),
                )
                for r in top_rows
            ],
            categories=[
                CategorySalesRow(
                    category_id=r["category_id"],
                    category_name=str(r["category_name"]),
                    category_name_bn=r["category_name_bn"],
                    units_sold=int(r["units_sold"]),
                    revenue=int(r["revenue"]),
                )
                for r in cat_rows
            ],
        )

    async def get_orders_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> OrdersReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)
        status_rows, source_rows = await self.repository.get_orders_breakdown(
            session, start_utc=start_utc, end_utc=end_utc
        )
        by_status = [
            StatusBreakdownRow(
                status=str(r["status"]),
                count=int(r["count"]),
                revenue=int(r["revenue"]),
            )
            for r in status_rows
        ]
        by_source = [
            SourceBreakdownRow(
                source=str(r["source"]),
                count=int(r["count"]),
                revenue=int(r["revenue"]),
            )
            for r in source_rows
        ]
        total_orders = sum(r.count for r in by_status)
        returned_count = sum(r.count for r in by_status if r.status == "returned")
        cancelled_count = sum(r.count for r in by_status if r.status == "cancelled")
        return OrdersReportResponse(
            from_date=start_d,
            to_date=end_d,
            total_orders=total_orders,
            returned_count=returned_count,
            cancelled_count=cancelled_count,
            return_rate=compute_rate(returned_count, total_orders),
            cancel_rate=compute_rate(cancelled_count, total_orders),
            by_status=by_status,
            by_source=by_source,
        )

    async def get_payments_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> PaymentsReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)
        rows = await self.repository.get_payments_breakdown(
            session, start_utc=start_utc, end_utc=end_utc
        )
        by_status = [
            PaymentStatusSummaryRow(
                method=str(r["method"]),
                status=str(r["status"]),
                count=int(r["count"]),
                amount=int(r["amount"]),
            )
            for r in rows
        ]
        method_totals: dict[str, tuple[int, int]] = defaultdict(lambda: (0, 0))
        verified_total = 0
        pending_total = 0
        rejected_total = 0
        collected_cod_total = 0

        for item in by_status:
            prev_cnt, prev_amt = method_totals[item.method]
            method_totals[item.method] = (prev_cnt + item.count, prev_amt + item.amount)
            if item.status == "verified":
                verified_total += item.amount
            elif item.status in {"pending", "pending_verification"}:
                pending_total += item.amount
            elif item.status == "rejected":
                rejected_total += item.amount
            elif item.method == "cod" and item.status == "collected":
                collected_cod_total += item.amount

        by_method = [
            PaymentMethodSummaryRow(method=m, count=cnt, amount=amt)
            for m, (cnt, amt) in sorted(method_totals.items())
        ]
        return PaymentsReportResponse(
            from_date=start_d,
            to_date=end_d,
            by_method=by_method,
            by_status=by_status,
            verified_total=verified_total,
            pending_total=pending_total,
            rejected_total=rejected_total,
            collected_cod_total=collected_cod_total,
        )

    async def get_coupons_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> CouponsReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)
        rows = await self.repository.get_coupons_breakdown(
            session, start_utc=start_utc, end_utc=end_utc
        )
        coupons = [
            CouponReportRow(
                coupon_id=r["coupon_id"],
                code=str(r["code"]),
                title=str(r["title"]),
                discount_type=str(r["discount_type"]),
                usage_count=int(r["usage_count"]),
                total_discount_applied=int(r["total_discount_applied"]),
            )
            for r in rows
        ]
        return CouponsReportResponse(
            from_date=start_d,
            to_date=end_d,
            total_uses=sum(c.usage_count for c in coupons),
            total_discount_applied=sum(c.total_discount_applied for c in coupons),
            coupons=coupons,
        )

    async def get_customers_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
        limit: int = 20,
    ) -> CustomersReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)
        new_cnt, ret_cnt, top_rows = await self.repository.get_customers_breakdown(
            session, start_utc=start_utc, end_utc=end_utc, limit=limit
        )
        return CustomersReportResponse(
            from_date=start_d,
            to_date=end_d,
            new_customers=new_cnt,
            returning_customers=ret_cnt,
            top_customers=[
                TopCustomerRow(
                    customer_phone=str(r["customer_phone"]),
                    customer_name=str(r["customer_name"]),
                    user_id=r["user_id"],
                    orders_count=int(r["orders_count"]),
                    total_spent=int(r["total_spent"]),
                )
                for r in top_rows
            ],
        )

    async def get_delivery_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> DeliveryReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)
        rows = await self.repository.get_delivery_breakdown(
            session, start_utc=start_utc, end_utc=end_utc
        )
        zones = [
            DeliveryZoneReportRow(
                shipping_zone_id=r["shipping_zone_id"],
                zone_name=str(r["zone_name"]),
                zone_name_bn=r["zone_name_bn"],
                orders_count=int(r["orders_count"]),
                collected_charge=int(r["collected_charge"]),
                actual_courier_fee=int(r["actual_courier_fee"]),
                net_delta=int(r["collected_charge"]) - int(r["actual_courier_fee"]),
            )
            for r in rows
        ]
        total_collected = sum(z.collected_charge for z in zones)
        total_actual = sum(z.actual_courier_fee for z in zones)
        return DeliveryReportResponse(
            from_date=start_d,
            to_date=end_d,
            total_collected_charge=total_collected,
            total_actual_courier_fee=total_actual,
            total_net_delta=total_collected - total_actual,
            zones=zones,
        )

    async def get_profit_report(
        self,
        session: AsyncSession,
        *,
        from_date: date | None = None,
        to_date: date | None = None,
    ) -> ProfitReportResponse:
        start_d, end_d, start_utc, end_utc = resolve_report_date_range(from_date, to_date)

        # Aggregate non-cancelled, non-returned orders' discounts
        order_row = (
            await session.execute(
                sa.text(
                    "SELECT COUNT(*) AS total_orders, "
                    "COALESCE(SUM(discount_total), 0) AS total_discounts "
                    "FROM orders "
                    "WHERE created_at >= :start_utc AND created_at < :end_utc "
                    "AND status NOT IN ('cancelled', 'returned')"
                ),
                {"start_utc": start_utc, "end_utc": end_utc},
            )
        ).mappings().one()

        # Aggregate item revenue & cost (prefer snapshot unit_cost, fall back to variant/product)
        item_row = (
            await session.execute(
                sa.text(
                    "SELECT "
                    "COALESCE(SUM(oi.line_total), 0) AS gross_goods_revenue, "
                    "COALESCE(SUM(CASE "
                    "  WHEN COALESCE(oi.unit_cost, pv.cost_price, p.cost_price) IS NOT NULL "
                    "  THEN COALESCE(oi.unit_cost, pv.cost_price, p.cost_price) * oi.quantity "
                    "  ELSE 0 END), 0) AS total_cost, "
                    "COALESCE(SUM(CASE "
                    "  WHEN COALESCE(oi.unit_cost, pv.cost_price, p.cost_price) IS NOT NULL "
                    "  THEN oi.quantity ELSE 0 END), 0) AS units_with_cost, "
                    "COALESCE(SUM(CASE "
                    "  WHEN COALESCE(oi.unit_cost, pv.cost_price, p.cost_price) IS NULL "
                    "  THEN oi.quantity ELSE 0 END), 0) AS units_missing_cost "
                    "FROM order_items oi "
                    "JOIN orders o ON o.id = oi.order_id "
                    "LEFT JOIN product_variants pv ON pv.id = oi.variant_id "
                    "LEFT JOIN products p ON p.id = oi.product_id "
                    "WHERE o.created_at >= :start_utc AND o.created_at < :end_utc "
                    "AND o.status NOT IN ('cancelled', 'returned')"
                ),
                {"start_utc": start_utc, "end_utc": end_utc},
            )
        ).mappings().one()

        total_orders = int(order_row["total_orders"] or 0)
        total_discounts = int(order_row["total_discounts"] or 0)
        gross_revenue = int(item_row["gross_goods_revenue"] or 0)
        total_cost = int(item_row["total_cost"] or 0)
        net_revenue = max(0, gross_revenue - total_discounts)
        gross_profit = net_revenue - total_cost
        margin_pct = round((gross_profit / net_revenue) * 100, 2) if net_revenue > 0 else 0.0

        units_with_cost = int(item_row["units_with_cost"] or 0)
        units_missing_cost = int(item_row["units_missing_cost"] or 0)
        is_cost_complete = units_missing_cost == 0
        cost_warning = (
            f"{units_missing_cost}টি ইউনিটে ক্রয়মূল্য (cost price) নেই; "
            "তাই সেগুলোর খরচ 0 ধরা হয়েছে এবং গ্রস প্রফিট/মার্জিন বেশি দেখাতে পারে।"
            if units_missing_cost > 0
            else None
        )

        return ProfitReportResponse(
            from_date=start_d,
            to_date=end_d,
            total_orders=total_orders,
            gross_goods_revenue=gross_revenue,
            total_discounts=total_discounts,
            net_goods_revenue=net_revenue,
            total_cost=total_cost,
            gross_profit=gross_profit,
            profit_margin_pct=margin_pct,
            units_with_cost=units_with_cost,
            units_missing_cost=units_missing_cost,
            is_cost_complete=is_cost_complete,
            cost_warning=cost_warning,
        )

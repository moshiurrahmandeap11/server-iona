"""Read-only parameterized SQL aggregations for admin dashboard & analytics reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reports.schemas import SalesGranularity

_ALLOWED_GRANULARITIES: dict[SalesGranularity, str] = {
    SalesGranularity.DAY: "day",
    SalesGranularity.WEEK: "week",
    SalesGranularity.MONTH: "month",
}


class ReportsRepository:
    """Executes read-only parameterized SQL aggregation queries (all money in integer poisha)."""

    async def get_dashboard_counts(
        self,
        session: AsyncSession,
        *,
        day_start_utc: datetime,
        day_end_utc: datetime,
    ) -> dict[str, int]:
        today_stmt = sa.text(
            "SELECT COUNT(*)::int AS cnt, "
            "COALESCE(SUM(CASE WHEN status <> 'cancelled' THEN total ELSE 0 END), 0)"
            "::bigint AS rev "
            "FROM orders "
            "WHERE created_at >= :start_utc AND created_at < :end_utc"
        )
        today_row = (
            await session.execute(
                today_stmt, {"start_utc": day_start_utc, "end_utc": day_end_utc}
            )
        ).first()
        today_orders = int(today_row[0]) if today_row else 0
        today_revenue = int(today_row[1]) if today_row else 0

        scalar_queries = {
            "pending_orders": "SELECT COUNT(*)::int FROM orders WHERE status = 'pending'",
            "unverified_bkash_payments": (
                "SELECT COUNT(*)::int FROM payments "
                "WHERE method = 'bkash_manual' AND status = 'pending_verification'"
            ),
            "low_stock_variants": (
                "SELECT COUNT(*)::int FROM product_variants "
                "WHERE is_active = TRUE "
                "AND (stock_quantity - reserved_quantity) <= low_stock_threshold"
            ),
            "open_support_threads": (
                "SELECT COUNT(*)::int FROM support_threads "
                "WHERE status IN ('open', 'pending_admin', 'waiting_customer')"
            ),
            "pending_reviews": (
                "SELECT COUNT(*)::int FROM product_reviews WHERE status = 'pending'"
            ),
        }
        result: dict[str, int] = {
            "today_orders": today_orders,
            "today_revenue": today_revenue,
        }
        for key, sql in scalar_queries.items():
            val = (await session.execute(sa.text(sql))).scalar_one_or_none()
            result[key] = int(val or 0)
        return result

    async def get_sales_series(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
        granularity: SalesGranularity,
    ) -> list[dict[str, Any]]:
        unit = _ALLOWED_GRANULARITIES[granularity]
        # `unit` comes exclusively from an internal allowlist dict, never raw user input.
        stmt = sa.text(
            f"SELECT TO_CHAR(DATE_TRUNC('{unit}', created_at AT TIME ZONE 'Asia/Dhaka'), "
            "CASE WHEN :unit = 'month' THEN 'YYYY-MM' ELSE 'YYYY-MM-DD' END) AS period, "
            "COUNT(*)::int AS orders_count, "
            "COALESCE(SUM(subtotal), 0)::bigint AS gross_subtotal, "
            "COALESCE(SUM(discount_total), 0)::bigint AS discounts, "
            "COALESCE(SUM(delivery_charge), 0)::bigint AS delivery_charges, "
            "COALESCE(SUM(total), 0)::bigint AS net_revenue, "
            "COALESCE(SUM(advance_required), 0)::bigint AS advance_total, "
            "COALESCE(SUM(cod_due), 0)::bigint AS cod_total "
            "FROM orders "
            "WHERE created_at >= :start_utc AND created_at < :end_utc "
            "  AND status <> 'cancelled' "
            f"GROUP BY DATE_TRUNC('{unit}', created_at AT TIME ZONE 'Asia/Dhaka') "
            f"ORDER BY DATE_TRUNC('{unit}', created_at AT TIME ZONE 'Asia/Dhaka') ASC"
        )
        rows = (
            await session.execute(
                stmt, {"unit": unit, "start_utc": start_utc, "end_utc": end_utc}
            )
        ).mappings().all()
        return [dict(r) for r in rows]

    async def get_top_products(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        stmt = sa.text(
            "SELECT p.id AS product_id, "
            "COALESCE(MAX(p.name), MAX(oi.product_name)) AS product_name, "
            "COALESCE(MAX(p.name_bn), MAX(oi.product_name_bn)) AS product_name_bn, "
            "COALESCE(SUM(oi.quantity), 0)::int AS units_sold, "
            "COALESCE(SUM(oi.line_total), 0)::bigint AS revenue "
            "FROM order_items oi "
            "JOIN orders o ON o.id = oi.order_id "
            "LEFT JOIN product_variants pv ON pv.id = oi.variant_id "
            "LEFT JOIN products p ON p.id = pv.product_id "
            "WHERE o.created_at >= :start_utc AND o.created_at < :end_utc "
            "  AND o.status NOT IN ('cancelled', 'returned') "
            "  AND p.id IS NOT NULL "
            "GROUP BY p.id "
            "ORDER BY revenue DESC, units_sold DESC "
            "LIMIT :limit"
        )
        rows = (
            await session.execute(
                stmt, {"start_utc": start_utc, "end_utc": end_utc, "limit": limit}
            )
        ).mappings().all()
        return [dict(r) for r in rows]

    async def get_category_breakdown(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, Any]]:
        stmt = sa.text(
            "SELECT c.id AS category_id, "
            "c.name AS category_name, "
            "c.name_bn AS category_name_bn, "
            "COALESCE(SUM(oi.quantity), 0)::int AS units_sold, "
            "COALESCE(SUM(oi.line_total), 0)::bigint AS revenue "
            "FROM order_items oi "
            "JOIN orders o ON o.id = oi.order_id "
            "JOIN product_variants pv ON pv.id = oi.variant_id "
            "JOIN products p ON p.id = pv.product_id "
            "JOIN categories c ON c.id = p.category_id "
            "WHERE o.created_at >= :start_utc AND o.created_at < :end_utc "
            "  AND o.status NOT IN ('cancelled', 'returned') "
            "GROUP BY c.id, c.name, c.name_bn "
            "ORDER BY revenue DESC"
        )
        rows = (
            await session.execute(stmt, {"start_utc": start_utc, "end_utc": end_utc})
        ).mappings().all()
        return [dict(r) for r in rows]

    async def get_orders_breakdown(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        status_stmt = sa.text(
            "SELECT status, COUNT(*)::int AS count, "
            "COALESCE(SUM(total), 0)::bigint AS revenue "
            "FROM orders "
            "WHERE created_at >= :start_utc AND created_at < :end_utc "
            "GROUP BY status ORDER BY count DESC"
        )
        source_stmt = sa.text(
            "SELECT source, COUNT(*)::int AS count, "
            "COALESCE(SUM(total), 0)::bigint AS revenue "
            "FROM orders "
            "WHERE created_at >= :start_utc AND created_at < :end_utc "
            "GROUP BY source ORDER BY count DESC"
        )
        params = {"start_utc": start_utc, "end_utc": end_utc}
        by_status = [dict(r) for r in (await session.execute(status_stmt, params)).mappings().all()]
        by_source = [dict(r) for r in (await session.execute(source_stmt, params)).mappings().all()]
        return by_status, by_source

    async def get_payments_breakdown(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, Any]]:
        stmt = sa.text(
            "SELECT method, status, COUNT(*)::int AS count, "
            "COALESCE(SUM(amount), 0)::bigint AS amount "
            "FROM payments "
            "WHERE created_at >= :start_utc AND created_at < :end_utc "
            "GROUP BY method, status "
            "ORDER BY method ASC, status ASC"
        )
        rows = (
            await session.execute(stmt, {"start_utc": start_utc, "end_utc": end_utc})
        ).mappings().all()
        return [dict(r) for r in rows]

    async def get_coupons_breakdown(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, Any]]:
        stmt = sa.text(
            "SELECT c.id AS coupon_id, c.code, c.title, c.discount_type, "
            "COUNT(cu.id)::int AS usage_count, "
            "COALESCE(SUM(cu.discount_applied), 0)::bigint AS total_discount_applied "
            "FROM coupon_usages cu "
            "JOIN coupons c ON c.id = cu.coupon_id "
            "WHERE cu.used_at >= :start_utc AND cu.used_at < :end_utc "
            "GROUP BY c.id, c.code, c.title, c.discount_type "
            "ORDER BY total_discount_applied DESC, usage_count DESC"
        )
        rows = (
            await session.execute(stmt, {"start_utc": start_utc, "end_utc": end_utc})
        ).mappings().all()
        return [dict(r) for r in rows]

    async def get_customers_breakdown(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
        limit: int = 20,
    ) -> tuple[int, int, list[dict[str, Any]]]:
        cohort_stmt = sa.text(
            "WITH period_customers AS ("
            "  SELECT customer_phone FROM orders "
            "  WHERE created_at >= :start_utc AND created_at < :end_utc "
            "    AND status <> 'cancelled' "
            "  GROUP BY customer_phone"
            "), first_orders AS ("
            "  SELECT customer_phone, MIN(created_at) AS first_at "
            "  FROM orders WHERE status <> 'cancelled' "
            "  GROUP BY customer_phone"
            ") "
            "SELECT "
            "COUNT(*) FILTER (WHERE fo.first_at >= :start_utc)::int AS new_cnt, "
            "COUNT(*) FILTER (WHERE fo.first_at < :start_utc)::int AS ret_cnt "
            "FROM period_customers pc "
            "JOIN first_orders fo ON fo.customer_phone = pc.customer_phone"
        )
        cohort_row = (
            await session.execute(cohort_stmt, {"start_utc": start_utc, "end_utc": end_utc})
        ).first()
        new_cnt = int(cohort_row[0] or 0) if cohort_row else 0
        ret_cnt = int(cohort_row[1] or 0) if cohort_row else 0

        top_stmt = sa.text(
            "SELECT customer_phone, MAX(customer_name) AS customer_name, "
            "MAX(user_id::text)::uuid AS user_id, "
            "COUNT(*)::int AS orders_count, "
            "COALESCE(SUM(total), 0)::bigint AS total_spent "
            "FROM orders "
            "WHERE created_at >= :start_utc AND created_at < :end_utc "
            "  AND status <> 'cancelled' "
            "GROUP BY customer_phone "
            "ORDER BY total_spent DESC, orders_count DESC "
            "LIMIT :limit"
        )
        top_rows = (
            await session.execute(
                top_stmt, {"start_utc": start_utc, "end_utc": end_utc, "limit": limit}
            )
        ).mappings().all()
        return new_cnt, ret_cnt, [dict(r) for r in top_rows]

    async def get_delivery_breakdown(
        self,
        session: AsyncSession,
        *,
        start_utc: datetime,
        end_utc: datetime,
    ) -> list[dict[str, Any]]:
        stmt = sa.text(
            "SELECT o.shipping_zone_id, "
            "COALESCE(sz.name, 'Unassigned') AS zone_name, "
            "sz.name_bn AS zone_name_bn, "
            "COUNT(DISTINCT o.id)::int AS orders_count, "
            "COALESCE(SUM(o.delivery_charge), 0)::bigint AS collected_charge, "
            "COALESCE(SUM(s.delivery_fee), 0)::bigint AS actual_courier_fee "
            "FROM orders o "
            "LEFT JOIN shipping_zones sz ON sz.id = o.shipping_zone_id "
            "LEFT JOIN shipments s ON s.order_id = o.id "
            "WHERE o.created_at >= :start_utc AND o.created_at < :end_utc "
            "  AND o.status <> 'cancelled' "
            "GROUP BY o.shipping_zone_id, sz.name, sz.name_bn "
            "ORDER BY orders_count DESC"
        )
        rows = (
            await session.execute(stmt, {"start_utc": start_utc, "end_utc": end_utc})
        ).mappings().all()
        return [dict(r) for r in rows]

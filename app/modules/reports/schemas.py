"""Pydantic v2 response schemas for dashboard summary and analytics reports."""

from __future__ import annotations

import uuid
from datetime import date
from enum import StrEnum

from pydantic import BaseModel, Field


class SalesGranularity(StrEnum):
    DAY = "day"
    WEEK = "week"
    MONTH = "month"


class DashboardSummaryResponse(BaseModel):
    date_dhaka: date
    today_orders: int = 0
    today_revenue: int = 0  # poisha
    pending_orders: int = 0
    unverified_bkash_payments: int = 0
    low_stock_variants: int = 0
    open_support_threads: int = 0
    pending_reviews: int = 0


class SalesSeriesPoint(BaseModel):
    period: str
    orders_count: int = 0
    gross_subtotal: int = 0  # poisha
    discounts: int = 0  # poisha
    delivery_charges: int = 0  # poisha
    net_revenue: int = 0  # poisha
    advance_total: int = 0  # poisha
    cod_total: int = 0  # poisha


class SalesReportResponse(BaseModel):
    from_date: date
    to_date: date
    granularity: SalesGranularity
    total_orders: int = 0
    total_subtotal: int = 0
    total_discounts: int = 0
    total_delivery_charges: int = 0
    total_revenue: int = 0
    total_advance: int = 0
    total_cod: int = 0
    series: list[SalesSeriesPoint] = Field(default_factory=list)


class TopProductRow(BaseModel):
    product_id: uuid.UUID
    product_name: str
    product_name_bn: str | None = None
    units_sold: int = 0
    revenue: int = 0  # poisha


class CategorySalesRow(BaseModel):
    category_id: uuid.UUID
    category_name: str
    category_name_bn: str | None = None
    units_sold: int = 0
    revenue: int = 0  # poisha


class ProductsReportResponse(BaseModel):
    from_date: date
    to_date: date
    top_products: list[TopProductRow] = Field(default_factory=list)
    categories: list[CategorySalesRow] = Field(default_factory=list)


class StatusBreakdownRow(BaseModel):
    status: str
    count: int = 0
    revenue: int = 0  # poisha


class SourceBreakdownRow(BaseModel):
    source: str
    count: int = 0
    revenue: int = 0  # poisha


class OrdersReportResponse(BaseModel):
    from_date: date
    to_date: date
    total_orders: int = 0
    returned_count: int = 0
    cancelled_count: int = 0
    return_rate: float = 0.0  # percentage 0..100
    cancel_rate: float = 0.0  # percentage 0..100
    by_status: list[StatusBreakdownRow] = Field(default_factory=list)
    by_source: list[SourceBreakdownRow] = Field(default_factory=list)


class PaymentMethodSummaryRow(BaseModel):
    method: str
    count: int = 0
    amount: int = 0  # poisha


class PaymentStatusSummaryRow(BaseModel):
    method: str
    status: str
    count: int = 0
    amount: int = 0  # poisha


class PaymentsReportResponse(BaseModel):
    from_date: date
    to_date: date
    by_method: list[PaymentMethodSummaryRow] = Field(default_factory=list)
    by_status: list[PaymentStatusSummaryRow] = Field(default_factory=list)
    verified_total: int = 0
    pending_total: int = 0
    rejected_total: int = 0
    collected_cod_total: int = 0


class CouponReportRow(BaseModel):
    coupon_id: uuid.UUID
    code: str
    title: str
    discount_type: str
    usage_count: int = 0
    total_discount_applied: int = 0  # poisha


class CouponsReportResponse(BaseModel):
    from_date: date
    to_date: date
    total_uses: int = 0
    total_discount_applied: int = 0
    coupons: list[CouponReportRow] = Field(default_factory=list)


class TopCustomerRow(BaseModel):
    customer_phone: str
    customer_name: str
    user_id: uuid.UUID | None = None
    orders_count: int = 0
    total_spent: int = 0  # poisha


class CustomersReportResponse(BaseModel):
    from_date: date
    to_date: date
    new_customers: int = 0
    returning_customers: int = 0
    top_customers: list[TopCustomerRow] = Field(default_factory=list)


class DeliveryZoneReportRow(BaseModel):
    shipping_zone_id: uuid.UUID | None = None
    zone_name: str
    zone_name_bn: str | None = None
    orders_count: int = 0
    collected_charge: int = 0  # poisha
    actual_courier_fee: int = 0  # poisha
    net_delta: int = 0  # collected_charge - actual_courier_fee


class DeliveryReportResponse(BaseModel):
    from_date: date
    to_date: date
    total_collected_charge: int = 0
    total_actual_courier_fee: int = 0
    total_net_delta: int = 0
    zones: list[DeliveryZoneReportRow] = Field(default_factory=list)


class ProfitReportResponse(BaseModel):
    from_date: date
    to_date: date
    total_orders: int = 0
    gross_goods_revenue: int = 0  # poisha (sum of order_items.line_total)
    total_discounts: int = 0  # poisha (sum of orders.discount_total)
    net_goods_revenue: int = 0  # poisha (gross_goods_revenue - total_discounts)
    total_cost: int = 0  # poisha (sum of effective unit_cost * quantity)
    gross_profit: int = 0  # poisha (net_goods_revenue - total_cost)
    profit_margin_pct: float = 0.0  # percentage 0..100
    units_with_cost: int = 0
    units_missing_cost: int = 0
    is_cost_complete: bool = True
    cost_warning: str | None = None

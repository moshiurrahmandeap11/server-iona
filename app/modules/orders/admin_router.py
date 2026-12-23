"""Admin HTTP routes for orders, manual phone/FB orders, contact logs, CSV, invoices."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.orders import repository as order_repo
from app.modules.orders import service as order_service
from app.modules.orders.enums import OrderStatus
from app.modules.orders.exceptions import OrderNotFoundError
from app.modules.orders.schemas import (
    AdminBulkStatusRequest,
    AdminBulkStatusResponse,
    AdminContactLogRequest,
    AdminManualOrderCreateRequest,
    AdminOrderPatchRequest,
    AdminOrderStatusRequest,
    OrderDetailRead,
    OrderSummaryRead,
)
from app.shared.pagination import Page

router = APIRouter(prefix="/admin/orders", tags=["admin-orders"])


@router.get(
    "",
    response_model=Page[OrderSummaryRead],
    operation_id="admin_list_orders",
    summary="List orders with filters",
)
async def admin_list_orders(
    search: str | None = Query(default=None, max_length=120),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    payment_status: str | None = Query(default=None, max_length=32),
    source: str | None = Query(default=None, max_length=24),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _actor: CurrentUser = Depends(require_permission("order:read")),
    session: AsyncSession = Depends(get_session),
) -> Page[OrderSummaryRead]:
    return await order_service.list_admin_orders(
        session,
        search=search,
        status=status_filter,
        payment_status=payment_status,
        source=source,
        created_from=created_from,
        created_to=created_to,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/export",
    operation_id="admin_export_orders_csv",
    summary="Export orders as CSV",
)
async def admin_export_orders_csv(
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    payment_status: str | None = Query(default=None, max_length=32),
    source: str | None = Query(default=None, max_length=24),
    _actor: CurrentUser = Depends(require_permission("order:export")),
    session: AsyncSession = Depends(get_session),
) -> Response:
    csv_data = await order_service.export_orders_csv(
        session, status=status_filter, payment_status=payment_status, source=source
    )
    return Response(
        content=csv_data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="iona-orders.csv"'},
    )


@router.post(
    "/bulk-status",
    response_model=AdminBulkStatusResponse,
    operation_id="admin_bulk_update_order_status",
    summary="Bulk transition status for multiple orders",
)
async def admin_bulk_status(
    payload: AdminBulkStatusRequest,
    actor: CurrentUser = Depends(require_permission("order:update")),
    session: AsyncSession = Depends(get_session),
) -> AdminBulkStatusResponse:
    return await order_service.bulk_update_order_status(
        session, actor_id=actor.id, payload=payload
    )


@router.post(
    "",
    response_model=OrderDetailRead,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_create_manual_order",
    summary="Create a manual order from phone, Facebook, or admin panel",
)
async def admin_create_manual_order(
    payload: AdminManualOrderCreateRequest,
    actor: CurrentUser = Depends(require_permission("order:create")),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    return await order_service.create_manual_order(
        session, actor_id=actor.id, payload=payload
    )


@router.get(
    "/{order_id}",
    response_model=OrderDetailRead,
    operation_id="admin_get_order",
    summary="Get full order details",
)
async def admin_get_order(
    order_id: UUID,
    _actor: CurrentUser = Depends(require_permission("order:read")),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    return await order_service.get_admin_order(session, order_id)


@router.patch(
    "/{order_id}",
    response_model=OrderDetailRead,
    operation_id="admin_patch_order",
    summary="Update internal note or external reference",
)
async def admin_patch_order(
    order_id: UUID,
    payload: AdminOrderPatchRequest,
    actor: CurrentUser = Depends(require_permission("order:update")),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    return await order_service.patch_admin_order(
        session, actor_id=actor.id, order_id=order_id, payload=payload
    )


@router.post(
    "/{order_id}/status",
    response_model=OrderDetailRead,
    operation_id="admin_update_order_status",
    summary="Transition order status through the strict state machine",
)
async def admin_update_order_status(
    order_id: UUID,
    payload: AdminOrderStatusRequest,
    actor: CurrentUser = Depends(require_permission("order:update")),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    order = await order_repo.get_order_by_id(session, order_id)
    if order is None:
        raise OrderNotFoundError()
    updated = await order_service.transition_order_status(
        session,
        order,
        payload.status,
        actor_id=actor.id,
        note=payload.note,
    )
    return await order_service.build_order_detail(session, updated)


@router.post(
    "/{order_id}/cancel",
    response_model=OrderDetailRead,
    operation_id="admin_cancel_order",
    summary="Cancel an order and release stock/coupon usage",
)
async def admin_cancel_order(
    order_id: UUID,
    payload: AdminContactLogRequest,
    actor: CurrentUser = Depends(require_permission("order:cancel")),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    order = await order_repo.get_order_by_id(session, order_id)
    if order is None:
        raise OrderNotFoundError()
    updated = await order_service.transition_order_status(
        session,
        order,
        OrderStatus.CANCELLED,
        actor_id=actor.id,
        note=payload.note,
    )
    return await order_service.build_order_detail(session, updated)


@router.post(
    "/{order_id}/contact",
    response_model=OrderDetailRead,
    operation_id="admin_log_order_contact",
    summary="Log a call/WhatsApp contact attempt for unverified bKash follow-up",
)
async def admin_log_contact(
    order_id: UUID,
    payload: AdminContactLogRequest,
    actor: CurrentUser = Depends(require_permission("order:update")),
    session: AsyncSession = Depends(get_session),
) -> OrderDetailRead:
    return await order_service.log_contact_attempt(
        session, actor_id=actor.id, order_id=order_id, note=payload.note
    )


@router.get(
    "/{order_id}/invoice",
    operation_id="admin_get_order_invoice",
    summary="Get order invoice as JSON or HTML",
)
async def admin_get_invoice(
    order_id: UUID,
    format: str = Query(default="json", pattern="^(json|html)$"),
    _actor: CurrentUser = Depends(require_permission("order:read")),
    session: AsyncSession = Depends(get_session),
) -> Any:
    order = await order_repo.get_order_by_id(session, order_id)
    if order is None:
        raise OrderNotFoundError()
    items = await order_repo.list_items_for_order(session, order.id)
    if format == "html":
        return HTMLResponse(content=order_service.render_invoice_html(order, items))
    return order_service.build_invoice_payload(order, items)

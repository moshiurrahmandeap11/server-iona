"""RBAC-guarded operational admin chatbot tools (orders, shipping, support).

Reuses existing repository/service layers and records an audit log entry with
``after={"via": "admin_ai_copilot", ...}`` on every mutating operation.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.modules.audit.service import record_audit
from app.modules.chatbot.admin.tools import AdminToolContext
from app.modules.orders import repository as order_repo
from app.modules.orders import service as order_service
from app.modules.orders.enums import OrderStatus
from app.modules.orders.exceptions import InvalidOrderTransitionError
from app.modules.shipping import repository as ship_repo
from app.modules.shipping.enums import ShipmentStatus
from app.modules.support.enums import SupportSenderType, SupportThreadStatus
from app.modules.support.models import SupportMessage
from app.modules.support.repository import SupportRepository
from app.shared.base_model import utc_now

_support_repo = SupportRepository()

_CONFIRM_REQUIRED_STATUSES = frozenset({OrderStatus.CANCELLED.value, OrderStatus.RETURNED.value})


class UpdateOrderStatusArgs(BaseModel):
    order_number: str = Field(min_length=2, max_length=32)
    to_status: str = Field(min_length=2, max_length=32)
    note: str | None = Field(default=None, max_length=1000)
    confirm: bool = Field(default=False)


class AddOrderNoteArgs(BaseModel):
    order_number: str = Field(min_length=2, max_length=32)
    note: str = Field(min_length=1, max_length=2000)


class LogOrderContactArgs(BaseModel):
    order_number: str = Field(min_length=2, max_length=32)
    note: str | None = Field(default=None, max_length=1000)


class UpdateShipmentStatusArgs(BaseModel):
    order_number: str = Field(min_length=2, max_length=32)
    status: str | None = Field(default=None, max_length=32)
    tracking_code: str | None = Field(default=None, max_length=120)
    tracking_url: str | None = Field(default=None, max_length=500)


class ReplySupportThreadArgs(BaseModel):
    thread_id: str = Field(min_length=8, max_length=64)
    body: str = Field(min_length=1, max_length=4000)


class UpdateSupportStatusArgs(BaseModel):
    thread_id: str = Field(min_length=8, max_length=64)
    status: str = Field(min_length=2, max_length=32)


async def _tool_update_order_status(
    ctx: AdminToolContext,
    args: UpdateOrderStatusArgs,
) -> dict[str, Any]:
    order = await order_repo.get_order_by_number(ctx.session, args.order_number)
    if order is None:
        return {
            "error": "ORDER_NOT_FOUND",
            "order_number": args.order_number.strip().upper(),
            "message": "Order not found.",
        }

    normalized_status = args.to_status.strip().lower()
    try:
        target_status = OrderStatus(normalized_status)
    except ValueError:
        return {
            "error": "INVALID_ORDER_STATUS",
            "to_status": args.to_status,
            "valid_statuses": [s.value for s in OrderStatus],
            "message": f"Invalid order status: '{args.to_status}'.",
        }

    if target_status.value in _CONFIRM_REQUIRED_STATUSES and not args.confirm:
        return {
            "needs_confirmation": True,
            "order_number": order.order_number,
            "current_status": order.status,
            "target_status": target_status.value,
            "message": "Please confirm before cancelling/returning.",
        }

    from_status = order.status
    note = args.note.strip() if args.note and args.note.strip() else None
    try:
        await order_service.transition_order_status(
            ctx.session,
            order,
            target_status,
            actor_id=ctx.user.id,
            note=note,
            commit=False,
        )
    except InvalidOrderTransitionError as exc:
        await ctx.session.rollback()
        return {
            "error": exc.code,
            "order_number": order.order_number,
            "current_status": from_status,
            "target_status": target_status.value,
            "message": exc.message,
        }

    await record_audit(
        ctx.session,
        actor_id=ctx.user.id,
        action="order.status_changed",
        entity_type="order",
        entity_id=order.id,
        before={"status": from_status},
        after={
            "order_number": order.order_number,
            "status": order.status,
            "note": note,
            "via": "admin_ai_copilot",
        },
    )
    await ctx.session.commit()
    await ctx.session.refresh(order)

    return {
        "order_number": order.order_number,
        "previous_status": from_status,
        "status": order.status,
        "note": note,
    }


async def _tool_add_order_note(
    ctx: AdminToolContext,
    args: AddOrderNoteArgs,
) -> dict[str, Any]:
    order = await order_repo.get_order_by_number(ctx.session, args.order_number)
    if order is None:
        return {
            "error": "ORDER_NOT_FOUND",
            "order_number": args.order_number.strip().upper(),
            "message": "Order not found.",
        }

    cleaned_note = args.note.strip()
    if not cleaned_note:
        return {
            "error": "EMPTY_NOTE",
            "order_number": order.order_number,
            "message": "Note cannot be empty.",
        }

    now = utc_now()
    prev_note = order.internal_note
    stamp = now.strftime("%Y-%m-%d %H:%M UTC")
    entry = f"[{stamp}] {cleaned_note}"
    order.internal_note = f"{prev_note}\n{entry}".strip() if prev_note else entry
    order.updated_at = now
    ctx.session.add(order)

    await record_audit(
        ctx.session,
        actor_id=ctx.user.id,
        action="order.note_added",
        entity_type="order",
        entity_id=order.id,
        before={"internal_note": prev_note},
        after={
            "order_number": order.order_number,
            "note": cleaned_note,
            "internal_note": order.internal_note,
            "via": "admin_ai_copilot",
        },
    )
    await ctx.session.commit()
    await ctx.session.refresh(order)

    return {
        "order_number": order.order_number,
        "internal_note": order.internal_note,
    }


async def _tool_log_order_contact(
    ctx: AdminToolContext,
    args: LogOrderContactArgs,
) -> dict[str, Any]:
    order = await order_repo.get_order_by_number(ctx.session, args.order_number)
    if order is None:
        return {
            "error": "ORDER_NOT_FOUND",
            "order_number": args.order_number.strip().upper(),
            "message": "Order not found.",
        }

    now = utc_now()
    prev_attempts = order.contact_attempts
    order.contact_attempts += 1
    order.last_contacted_at = now

    cleaned_note = args.note.strip() if args.note and args.note.strip() else None
    if cleaned_note:
        stamp = now.strftime("%Y-%m-%d %H:%M UTC")
        entry = f"[{stamp} — Contact #{order.contact_attempts}] {cleaned_note}"
        order.internal_note = (
            f"{order.internal_note}\n{entry}".strip() if order.internal_note else entry
        )

    order.updated_at = now
    ctx.session.add(order)

    await record_audit(
        ctx.session,
        actor_id=ctx.user.id,
        action="order.contact_logged",
        entity_type="order",
        entity_id=order.id,
        before={"contact_attempts": prev_attempts},
        after={
            "order_number": order.order_number,
            "contact_attempts": order.contact_attempts,
            "last_contacted_at": now.isoformat(),
            "note": cleaned_note,
            "via": "admin_ai_copilot",
        },
    )
    await ctx.session.commit()
    await ctx.session.refresh(order)

    return {
        "order_number": order.order_number,
        "contact_attempts": order.contact_attempts,
        "last_contacted_at": order.last_contacted_at.isoformat()
        if order.last_contacted_at
        else None,
        "internal_note": order.internal_note,
    }


async def _tool_update_shipment_status(
    ctx: AdminToolContext,
    args: UpdateShipmentStatusArgs,
) -> dict[str, Any]:
    order = await order_repo.get_order_by_number(ctx.session, args.order_number)
    if order is None:
        return {
            "error": "ORDER_NOT_FOUND",
            "order_number": args.order_number.strip().upper(),
            "message": "Order not found.",
        }

    shipment = await ship_repo.get_shipment_by_order(ctx.session, order.id)
    if shipment is None:
        return {
            "error": "SHIPMENT_NOT_FOUND",
            "order_number": order.order_number,
            "message": "No shipment exists for this order.",
        }

    if args.status is None and args.tracking_code is None and args.tracking_url is None:
        return {
            "error": "NO_UPDATES_PROVIDED",
            "order_number": order.order_number,
            "message": "Provide status, tracking_code, or tracking_url to update.",
        }

    target_status: ShipmentStatus | None = None
    if args.status is not None:
        try:
            target_status = ShipmentStatus(args.status.strip().lower())
        except ValueError:
            return {
                "error": "INVALID_SHIPMENT_STATUS",
                "status": args.status,
                "valid_statuses": [s.value for s in ShipmentStatus],
                "message": f"Invalid shipment status: '{args.status}'.",
            }

    now = utc_now()
    before = {
        "status": shipment.status,
        "tracking_code": shipment.tracking_code,
        "tracking_url": shipment.tracking_url,
    }
    changed: dict[str, Any] = {}

    if target_status is not None:
        shipment.status = target_status.value
        changed["status"] = target_status.value
        if target_status == ShipmentStatus.DELIVERED and shipment.delivered_at is None:
            shipment.delivered_at = now
            changed["delivered_at"] = now.isoformat()

    if args.tracking_code is not None:
        shipment.tracking_code = args.tracking_code.strip() or None
        changed["tracking_code"] = shipment.tracking_code

    if args.tracking_url is not None:
        shipment.tracking_url = args.tracking_url.strip() or None
        changed["tracking_url"] = shipment.tracking_url

    shipment.updated_at = now
    ctx.session.add(shipment)

    await record_audit(
        ctx.session,
        actor_id=ctx.user.id,
        action="shipment.updated",
        entity_type="shipment",
        entity_id=shipment.id,
        before=before,
        after={
            **changed,
            "order_number": order.order_number,
            "via": "admin_ai_copilot",
        },
    )
    await ctx.session.commit()
    await ctx.session.refresh(shipment)

    return {
        "order_number": order.order_number,
        "shipment_id": str(shipment.id),
        "courier_name": shipment.courier_name,
        "status": shipment.status,
        "tracking_code": shipment.tracking_code,
        "tracking_url": shipment.tracking_url,
        "delivered_at": shipment.delivered_at.isoformat() if shipment.delivered_at else None,
    }


def _parse_thread_id(raw_id: str) -> UUID | None:
    try:
        return UUID(raw_id.strip())
    except ValueError:
        return None


async def _tool_reply_support_thread(
    ctx: AdminToolContext,
    args: ReplySupportThreadArgs,
) -> dict[str, Any]:
    thread_uuid = _parse_thread_id(args.thread_id)
    if thread_uuid is None:
        return {
            "error": "INVALID_THREAD_ID",
            "thread_id": args.thread_id,
            "message": "Invalid support thread UUID.",
        }

    thread = await _support_repo.get_thread_by_id(ctx.session, thread_uuid)
    if thread is None:
        return {
            "error": "THREAD_NOT_FOUND",
            "thread_id": args.thread_id,
            "message": "Support thread not found.",
        }

    cleaned_body = args.body.strip()
    if not cleaned_body:
        return {
            "error": "EMPTY_REPLY_BODY",
            "thread_id": str(thread.id),
            "message": "Reply body cannot be empty.",
        }

    now = utc_now()
    msg = SupportMessage(
        thread_id=thread.id,
        sender_type=SupportSenderType.ADMIN.value,
        sender_id=ctx.user.id,
        body=cleaned_body,
        attachments=[],
    )
    saved_msg = await _support_repo.create_message(ctx.session, msg)

    prev_status = thread.status
    if thread.assigned_to is None:
        thread.assigned_to = ctx.user.id
    thread.status = SupportThreadStatus.WAITING_CUSTOMER.value
    thread.last_message_at = now
    thread.unread_by_admin = 0
    thread.unread_by_customer += 1
    thread.updated_at = now
    ctx.session.add(thread)

    await record_audit(
        ctx.session,
        actor_id=ctx.user.id,
        action="support.reply_sent",
        entity_type="support_thread",
        entity_id=thread.id,
        before={"status": prev_status},
        after={
            "message_id": str(saved_msg.id),
            "body_preview": cleaned_body[:120],
            "status": thread.status,
            "via": "admin_ai_copilot",
        },
    )
    await ctx.session.commit()
    await ctx.session.refresh(thread)

    return {
        "thread_id": str(thread.id),
        "message_id": str(saved_msg.id),
        "sender_type": saved_msg.sender_type,
        "status": thread.status,
        "last_message_at": thread.last_message_at.isoformat(),
    }


async def _tool_update_support_status(
    ctx: AdminToolContext,
    args: UpdateSupportStatusArgs,
) -> dict[str, Any]:
    thread_uuid = _parse_thread_id(args.thread_id)
    if thread_uuid is None:
        return {
            "error": "INVALID_THREAD_ID",
            "thread_id": args.thread_id,
            "message": "Invalid support thread UUID.",
        }

    try:
        target_status = SupportThreadStatus(args.status.strip().lower())
    except ValueError:
        return {
            "error": "INVALID_SUPPORT_STATUS",
            "status": args.status,
            "valid_statuses": [s.value for s in SupportThreadStatus],
            "message": f"Invalid support thread status: '{args.status}'.",
        }

    thread = await _support_repo.get_thread_by_id(ctx.session, thread_uuid)
    if thread is None:
        return {
            "error": "THREAD_NOT_FOUND",
            "thread_id": args.thread_id,
            "message": "Support thread not found.",
        }

    prev_status = thread.status
    thread.status = target_status.value
    thread.updated_at = utc_now()
    ctx.session.add(thread)

    await record_audit(
        ctx.session,
        actor_id=ctx.user.id,
        action="support.status_updated",
        entity_type="support_thread",
        entity_id=thread.id,
        before={"status": prev_status},
        after={
            "status": thread.status,
            "via": "admin_ai_copilot",
        },
    )
    await ctx.session.commit()
    await ctx.session.refresh(thread)

    return {
        "thread_id": str(thread.id),
        "previous_status": prev_status,
        "status": thread.status,
    }


_OpsToolHandler = Callable[[AdminToolContext, Any], Awaitable[dict[str, Any]]]

OPS_TOOL_PERMISSIONS: dict[str, str] = {
    "update_order_status": "order:update",
    "add_order_note": "order:update",
    "log_order_contact": "order:update",
    "update_shipment_status": "shipment:update",
    "reply_support_thread": "support:reply",
    "update_support_status": "support:reply",
}

OPS_TOOLS: dict[str, tuple[type[BaseModel], _OpsToolHandler]] = {
    "update_order_status": (UpdateOrderStatusArgs, _tool_update_order_status),
    "add_order_note": (AddOrderNoteArgs, _tool_add_order_note),
    "log_order_contact": (LogOrderContactArgs, _tool_log_order_contact),
    "update_shipment_status": (UpdateShipmentStatusArgs, _tool_update_shipment_status),
    "reply_support_thread": (ReplySupportThreadArgs, _tool_reply_support_thread),
    "update_support_status": (UpdateSupportStatusArgs, _tool_update_support_status),
}

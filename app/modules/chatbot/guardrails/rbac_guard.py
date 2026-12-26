"""Strict Python-enforced RBAC guard for admin chatbot tools (plan §24 layer 6)."""

from __future__ import annotations

from app.core.permissions import CurrentUser, has_permission
from app.modules.chatbot.exceptions import ToolPermissionDeniedError

# Every admin chatbot tool maps deterministically to its required permission code.
# LLM NEVER decides authorization; Python verifies this before execution.
# NOTE: ZERO write tools exist for payments, auth, rbac, or settings.
ADMIN_TOOL_PERMISSIONS: dict[str, str] = {
    # Read-only analytics & lookups
    "sales_summary": "report:read",
    "profit_summary": "report:read",
    "list_orders": "order:read",
    "pending_bkash_verifications": "payment:read",
    "low_stock_items": "inventory:read",
    "top_products": "report:read",
    "open_support_threads": "support:read",
    "customer_lookup": "user:read",
    # Operational tools (orders, shipping, support)
    "update_order_status": "order:update",
    "add_order_note": "order:update",
    "log_order_contact": "order:update",
    "update_shipment_status": "shipment:update",
    "reply_support_thread": "support:reply",
    "update_support_status": "support:reply",
    # Catalog, inventory, coupon, and review tools
    "list_categories": "category:read",
    "create_category": "category:create",
    "update_category": "category:update",
    "list_products": "product:read",
    "update_product": "product:update",
    "delete_product": "product:delete",
    "update_variant_stock": "inventory:adjust",
    "list_coupons": "coupon:read",
    "create_coupon": "coupon:create",
    "toggle_coupon": "coupon:update",
    "delete_coupon": "coupon:delete",
    "list_pending_reviews": "review:moderate",
    "moderate_review": "review:moderate",
}


def enforce_tool_permission(user: CurrentUser, tool_name: str) -> str:
    """Verify `user` holds the required permission for `tool_name` before executing it."""
    required = ADMIN_TOOL_PERMISSIONS.get(tool_name)
    if required is None:
        raise ToolPermissionDeniedError(
            f"অজানা বা অননুমোদিত টুল: '{tool_name}'।",
            details={"tool": tool_name},
        )
    if user.is_super_admin or has_permission(user.permissions, required):
        return required

    raise ToolPermissionDeniedError(
        "এই তথ্যটি দেখার অনুমতি আপনার নেই।",
        details={"tool": tool_name, "required_permission": required},
    )

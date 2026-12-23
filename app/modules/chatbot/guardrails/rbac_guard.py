"""Strict Python-enforced RBAC guard for admin chatbot tools (plan §24 layer 6)."""

from __future__ import annotations

from app.core.permissions import CurrentUser, has_permission
from app.modules.chatbot.exceptions import ToolPermissionDeniedError

# Every admin chatbot tool maps deterministically to its required permission code.
# LLM NEVER decides authorization; Python verifies this before execution.
ADMIN_TOOL_PERMISSIONS: dict[str, str] = {
    "sales_summary": "report:read",
    "list_orders": "order:read",
    "pending_bkash_verifications": "payment:read",
    "low_stock_items": "inventory:read",
    "top_products": "report:read",
    "open_support_threads": "support:read",
    "customer_lookup": "user:read",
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

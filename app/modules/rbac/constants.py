"""Canonical RBAC permission catalog and default system roles (plan section 11)."""

from __future__ import annotations

from dataclasses import dataclass

SUPER_ADMIN_ROLE_KEY = "super_admin"
WILDCARD_PERMISSION = "*"


@dataclass(frozen=True, slots=True)
class PermissionSpec:
    key: str
    resource: str
    action: str
    description: str


@dataclass(frozen=True, slots=True)
class RoleSpec:
    key: str
    name: str
    description: str
    is_system: bool
    is_staff: bool
    permissions: tuple[str, ...]


PERMISSION_SPECS: tuple[PermissionSpec, ...] = (
    # Dashboard
    PermissionSpec("dashboard:read", "dashboard", "read", "View admin dashboard overview"),
    # Product
    PermissionSpec("product:read", "product", "read", "View products in admin"),
    PermissionSpec("product:create", "product", "create", "Create new products"),
    PermissionSpec("product:update", "product", "update", "Update existing products"),
    PermissionSpec("product:delete", "product", "delete", "Delete/archive products"),
    PermissionSpec("product:publish", "product", "publish", "Publish or unpublish products"),
    # Category
    PermissionSpec("category:read", "category", "read", "View categories in admin"),
    PermissionSpec("category:create", "category", "create", "Create categories"),
    PermissionSpec("category:update", "category", "update", "Update categories"),
    PermissionSpec("category:delete", "category", "delete", "Delete categories"),
    # Media
    PermissionSpec("media:upload", "media", "upload", "Upload media assets"),
    PermissionSpec("media:delete", "media", "delete", "Delete media assets"),
    # Inventory
    PermissionSpec("inventory:read", "inventory", "read", "View stock levels and movements"),
    PermissionSpec("inventory:adjust", "inventory", "adjust", "Adjust inventory quantities"),
    # Coupon
    PermissionSpec("coupon:read", "coupon", "read", "View coupons and usage logs"),
    PermissionSpec("coupon:create", "coupon", "create", "Create discount coupons"),
    PermissionSpec("coupon:update", "coupon", "update", "Update discount coupons"),
    PermissionSpec("coupon:delete", "coupon", "delete", "Delete discount coupons"),
    # Order
    PermissionSpec("order:read", "order", "read", "View orders"),
    PermissionSpec("order:create", "order", "create", "Create manual orders (phone/Facebook)"),
    PermissionSpec("order:update", "order", "update", "Update order status and notes"),
    PermissionSpec("order:cancel", "order", "cancel", "Cancel orders"),
    PermissionSpec("order:export", "order", "export", "Export order reports"),
    # Payment
    PermissionSpec("payment:read", "payment", "read", "View payment records"),
    PermissionSpec("payment:verify", "payment", "verify", "Verify or reject bKash payments"),
    PermissionSpec("payment:refund", "payment", "refund", "Mark payments as refunded"),
    # Shipment
    PermissionSpec("shipment:read", "shipment", "read", "View shipments and tracking events"),
    PermissionSpec("shipment:create", "shipment", "create", "Create manual courier shipments"),
    PermissionSpec("shipment:update", "shipment", "update", "Update shipment status and events"),
    # Review
    PermissionSpec("review:read", "review", "read", "View product reviews"),
    PermissionSpec("review:moderate", "review", "moderate", "Approve, reject, or reply to reviews"),
    PermissionSpec("review:delete", "review", "delete", "Delete product reviews"),
    # Support
    PermissionSpec("support:read", "support", "read", "View customer support inbox"),
    PermissionSpec("support:reply", "support", "reply", "Reply to customer support threads"),
    PermissionSpec("support:assign", "support", "assign", "Assign support threads to staff"),
    PermissionSpec("support:close", "support", "close", "Resolve or close support threads"),
    # User
    PermissionSpec("user:read", "user", "read", "View user accounts"),
    PermissionSpec("user:update", "user", "update", "Update user status"),
    # Role
    PermissionSpec("role:read", "role", "read", "View roles and permissions"),
    PermissionSpec("role:manage", "role", "manage", "Create, update, and delete roles"),
    PermissionSpec("role:assign", "role", "assign", "Assign roles to users"),
    # Settings
    PermissionSpec("settings:read", "settings", "read", "View admin site settings"),
    PermissionSpec("settings:update", "settings", "update", "Update site settings"),
    # Report & Audit
    PermissionSpec("report:read", "report", "read", "View business and financial reports"),
    PermissionSpec("audit:read", "audit", "read", "View append-only audit logs"),
    # Chatbot
    PermissionSpec("chatbot:use", "chatbot", "use", "Use admin AI chatbot"),
    PermissionSpec(
        "chatbot:manage", "chatbot", "manage", "Manage chatbot knowledge base and rules"
    ),
)

ALL_PERMISSION_KEYS: frozenset[str] = frozenset(spec.key for spec in PERMISSION_SPECS)

_ADMIN_PERMISSIONS: tuple[str, ...] = tuple(
    spec.key for spec in PERMISSION_SPECS if spec.key != "role:manage"
)

_MODERATOR_PERMISSIONS: tuple[str, ...] = (
    "dashboard:read",
    "product:read",
    "category:read",
    "inventory:read",
    "coupon:read",
    "order:read",
    "order:create",
    "order:update",
    "order:cancel",
    "payment:read",
    "payment:verify",
    "shipment:read",
    "shipment:create",
    "shipment:update",
    "review:read",
    "review:moderate",
    "support:read",
    "support:reply",
    "support:assign",
    "support:close",
    "user:read",
    "chatbot:use",
)

_EDITOR_PERMISSIONS: tuple[str, ...] = (
    "dashboard:read",
    "product:read",
    "product:create",
    "product:update",
    "product:delete",
    "product:publish",
    "category:read",
    "category:create",
    "category:update",
    "category:delete",
    "media:upload",
    "media:delete",
    "inventory:read",
    "coupon:read",
    "coupon:create",
    "coupon:update",
    "review:read",
    "chatbot:use",
)

_VIEWER_PERMISSIONS: tuple[str, ...] = (
    "dashboard:read",
    "product:read",
    "category:read",
    "inventory:read",
    "coupon:read",
    "order:read",
    "payment:read",
    "shipment:read",
    "review:read",
    "support:read",
    "user:read",
    "role:read",
    "settings:read",
    "report:read",
    "audit:read",
    "chatbot:use",
)

DEFAULT_ROLES: tuple[RoleSpec, ...] = (
    RoleSpec(
        key="super_admin",
        name="Super Admin",
        description="Full unrestricted system access including role management.",
        is_system=True,
        is_staff=True,
        permissions=tuple(spec.key for spec in PERMISSION_SPECS),
    ),
    RoleSpec(
        key="admin",
        name="Admin",
        description="Operational administrator with store, order, payment, and user management.",
        is_system=True,
        is_staff=True,
        permissions=_ADMIN_PERMISSIONS,
    ),
    RoleSpec(
        key="moderator",
        name="Moderator",
        description="Handles orders, bKash verification, shipments, reviews, and support chat.",
        is_system=True,
        is_staff=True,
        permissions=_MODERATOR_PERMISSIONS,
    ),
    RoleSpec(
        key="editor",
        name="Editor",
        description="Manages catalog products, categories, media assets, and coupons.",
        is_system=True,
        is_staff=True,
        permissions=_EDITOR_PERMISSIONS,
    ),
    RoleSpec(
        key="viewer",
        name="Viewer",
        description="Read-only access to admin dashboards, orders, and reports.",
        is_system=True,
        is_staff=True,
        permissions=_VIEWER_PERMISSIONS,
    ),
)

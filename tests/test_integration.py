"""Full-app integration tests: metadata, route uniqueness, RBAC coverage, OpenAPI."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from app.core.config import settings
from app.core.permissions import (
    get_current_user,
    require_staff,
)
from app.db.registry import target_metadata
from app.main import create_app


def _iter_effective_api_routes(app: FastAPI) -> list[Any]:
    """Flatten both direct APIRoutes and FastAPI `_IncludedRouter` lazy entries."""
    flattened: list[Any] = []
    for route in app.routes:
        if isinstance(route, APIRoute):
            flattened.append(route)
        elif hasattr(route, "effective_route_contexts"):
            flattened.extend(route.effective_route_contexts())
    return flattened


def _collect_dependency_calls(dependant: Dependant) -> list[object]:
    """Recursively collect every dependency callable attached to a route."""
    calls: list[object] = []
    for dep in dependant.dependencies:
        if dep.call is not None:
            calls.append(dep.call)
        calls.extend(_collect_dependency_calls(dep))
    return calls


def _has_auth_dependency(route: Any) -> bool:
    """Return True if a route enforces authentication/staff/permission via FastAPI Depends."""
    calls = _collect_dependency_calls(route.dependant)
    for call in calls:
        if call in (get_current_user, require_staff):
            return True
        name = getattr(call, "__qualname__", "") or getattr(call, "__name__", "")
        if any(
            marker in name
            for marker in (
                "require_permission",
                "require_any_permission",
                "require_all_permissions",
                "require_staff",
                "get_current_user",
            )
        ):
            return True
    return False


class TestFullAppIntegration:
    def test_all_expected_tables_registered_in_metadata(self) -> None:
        table_names = set(target_metadata.tables.keys())
        expected = {
            # users, auth, rbac
            "users",
            "addresses",
            "roles",
            "permissions",
            "role_permissions",
            "user_roles",
            "oauth_accounts",
            "sessions",
            "auth_tokens",
            # media & catalog
            "media_files",
            "categories",
            "products",
            "product_options",
            "product_option_values",
            "product_variants",
            "variant_option_values",
            "product_images",
            # settings, notifications, audit, wishlist
            "site_settings",
            "notifications",
            "email_logs",
            "audit_logs",
            "wishlist_items",
            # inventory, coupons, reviews
            "stock_movements",
            "coupons",
            "coupon_usages",
            "product_reviews",
            # cart, checkout, orders, payments, shipping
            "carts",
            "cart_items",
            "shipping_zones",
            "orders",
            "order_items",
            "order_status_history",
            "payments",
            "shipments",
            "shipment_events",
            # support, chatbot
            "support_threads",
            "support_messages",
            "knowledge_documents",
            "knowledge_chunks",
            "chat_conversations",
            "chat_messages",
        }
        missing = expected - table_names
        assert not missing, f"Missing tables from SQLModel.metadata: {sorted(missing)}"

    def test_no_duplicate_route_paths_or_operation_ids(self) -> None:
        app = create_app()
        method_path_counts: Counter[tuple[str, str]] = Counter()
        op_id_counts: Counter[str] = Counter()

        for route in _iter_effective_api_routes(app):
            for method in route.methods or set():
                if method == "HEAD":
                    continue
                method_path_counts[(method, route.path)] += 1
            if route.operation_id:
                op_id_counts[route.operation_id] += 1

        dup_routes = {k: v for k, v in method_path_counts.items() if v > 1}
        dup_ops = {k: v for k, v in op_id_counts.items() if v > 1}
        assert not dup_routes, f"Duplicate (method, path) routes: {dup_routes}"
        assert not dup_ops, f"Duplicate operation_ids: {dup_ops}"

    def test_every_admin_route_has_auth_or_permission_dependency(self) -> None:
        app = create_app()
        admin_routes = [
            route
            for route in _iter_effective_api_routes(app)
            if route.path.startswith("/api/v1/admin/")
        ]
        assert len(admin_routes) >= 70

        unprotected = [
            f"{sorted(route.methods or ())} {route.path}"
            for route in admin_routes
            if not _has_auth_dependency(route)
        ]
        assert not unprotected, f"Unprotected admin routes found: {unprotected}"

    def test_static_routes_precede_dynamic_siblings(self) -> None:
        app = create_app()
        api_paths = [
            (method, route.path)
            for route in _iter_effective_api_routes(app)
            for method in (route.methods or set())
        ]

        def _index_of(method: str, path: str) -> int:
            return api_paths.index((method, path))

        assert _index_of("GET", "/api/v1/products/filters") < _index_of(
            "GET", "/api/v1/products/{slug}"
        )
        assert _index_of("PUT", "/api/v1/admin/categories/reorder") < _index_of(
            "PATCH", "/api/v1/admin/categories/{category_id}"
        )
        assert _index_of("GET", "/api/v1/admin/orders/export") < _index_of(
            "GET", "/api/v1/admin/orders/{order_id}"
        )
        assert _index_of("POST", "/api/v1/admin/orders/bulk-status") < _index_of(
            "GET", "/api/v1/admin/orders/{order_id}"
        )
        assert _index_of("GET", "/api/v1/admin/payments/pending-verification") < _index_of(
            "POST", "/api/v1/admin/payments/{payment_id}/verify"
        )

    def test_openapi_schema_generates_cleanly(self) -> None:
        app = create_app()
        schema = app.openapi()
        assert schema["info"]["title"] == settings.APP_NAME
        assert len(schema["paths"]) >= 120
        assert "/api/v1/settings/public" in schema["paths"]
        assert "/api/v1/checkout" in schema["paths"]
        assert "/api/v1/chat/conversations/{conversation_id}/messages" in schema["paths"]
        assert "/api/v1/support/threads" in schema["paths"]
        assert "/api/v1/admin/dashboard/summary" in schema["paths"]

    async def test_unauthenticated_admin_routes_return_401(self) -> None:
        from httpx import ASGITransport, AsyncClient

        app = create_app()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            for path in (
                "/api/v1/admin/settings",
                "/api/v1/admin/notifications",
                "/api/v1/admin/audit-logs",
                "/api/v1/admin/inventory",
                "/api/v1/admin/coupons",
                "/api/v1/admin/orders",
                "/api/v1/admin/payments/pending-verification",
                "/api/v1/admin/reviews",
                "/api/v1/admin/support/threads",
                "/api/v1/admin/dashboard/summary",
                "/api/v1/admin/chat/logs",
            ):
                resp = await client.get(path)
                assert resp.status_code == 401, f"{path} returned {resp.status_code}"

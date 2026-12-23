"""API v1 root router mounting all domain module routers."""

from fastapi import APIRouter

from app.modules.audit.admin_router import router as audit_admin_router
from app.modules.auth.router import router as auth_router
from app.modules.cart.router import router as cart_router
from app.modules.catalog.admin_router import admin_router as catalog_admin_router
from app.modules.catalog.router import router as catalog_router
from app.modules.chatbot.admin_router import router as chatbot_admin_router
from app.modules.chatbot.router import router as chatbot_router
from app.modules.checkout.admin_router import router as checkout_admin_router
from app.modules.checkout.router import router as checkout_router
from app.modules.coupons.admin_router import router as coupons_admin_router
from app.modules.coupons.router import router as coupons_router
from app.modules.inventory.admin_router import router as inventory_admin_router
from app.modules.media.admin_router import admin_router as media_admin_router
from app.modules.notifications.admin_router import router as notifications_admin_router
from app.modules.orders.admin_router import router as orders_admin_router
from app.modules.orders.router import router as orders_router
from app.modules.payments.admin_router import router as payments_admin_router
from app.modules.payments.router import router as payments_router
from app.modules.rbac.router import router as rbac_router
from app.modules.reports.admin_router import admin_router as reports_admin_router
from app.modules.reviews.admin_router import admin_router as reviews_admin_router
from app.modules.reviews.router import router as reviews_router
from app.modules.settings.admin_router import router as settings_admin_router
from app.modules.settings.router import router as settings_router
from app.modules.shipping.admin_router import router as shipping_admin_router
from app.modules.support.admin_router import admin_router as support_admin_router
from app.modules.support.router import router as support_router
from app.modules.tracking.router import router as tracking_router
from app.modules.users.admin_router import router as users_admin_router
from app.modules.users.router import router as users_router
from app.modules.wishlist.router import router as wishlist_router

api_router = APIRouter(prefix="/api/v1")

# Auth, Users & RBAC
api_router.include_router(auth_router)
api_router.include_router(users_router)
api_router.include_router(users_admin_router)
api_router.include_router(rbac_router)

# Catalog, Media, Inventory, Coupons & Reviews
api_router.include_router(media_admin_router)
api_router.include_router(catalog_router)
api_router.include_router(catalog_admin_router)
api_router.include_router(inventory_admin_router)
api_router.include_router(coupons_router)
api_router.include_router(coupons_admin_router)
api_router.include_router(reviews_router)
api_router.include_router(reviews_admin_router)

# Cart, Checkout, Orders, Payments, Shipping, Tracking & Wishlist
api_router.include_router(cart_router)
api_router.include_router(checkout_router)
api_router.include_router(checkout_admin_router)
api_router.include_router(orders_router)
api_router.include_router(orders_admin_router)
api_router.include_router(payments_router)
api_router.include_router(payments_admin_router)
api_router.include_router(shipping_admin_router)
api_router.include_router(tracking_router)
api_router.include_router(wishlist_router)

# Settings, Notifications, Support, Chatbot, Audit & Reports
api_router.include_router(settings_router)
api_router.include_router(settings_admin_router)
api_router.include_router(notifications_admin_router)
api_router.include_router(support_router)
api_router.include_router(support_admin_router)
api_router.include_router(chatbot_router)
api_router.include_router(chatbot_admin_router)
api_router.include_router(audit_admin_router)
api_router.include_router(reports_admin_router)


@api_router.get(
    "/meta",
    tags=["system"],
    operation_id="get_api_meta",
    summary="API v1 metadata",
)
async def get_api_meta() -> dict[str, str]:
    """Return lightweight API v1 status metadata."""
    return {"api_version": "v1", "service": "server-iona"}

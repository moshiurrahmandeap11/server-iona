"""Default site settings and explicit public allowlist (plan §26)."""

from __future__ import annotations

from typing import Any

CACHE_KEY_ALL = "settings:all"
CACHE_TTL_SECONDS = 300

DEFAULT_SETTINGS: dict[str, Any] = {
    # Store identity & contact (Netrokona, Bangladesh)
    "store.name": "Iona",
    "store.name_bn": "আয়না",
    "store.phone": "01700000000",
    "store.email": "support@iona.bd",
    "store.address": "নেত্রকোনা সদর, নেত্রকোনা, বাংলাদেশ",
    "store.social": {
        "facebook": "",
        "instagram": "",
        "whatsapp": "",
        "youtube": "",
    },
    # bKash Personal (Send Money) advance payment
    "payment.bkash.enabled": True,
    "payment.bkash.number": "01700000000",
    "payment.bkash.account_type": "personal",
    "payment.bkash.instructions_bn": (
        "উপরের বিকাশ পার্সোনাল নম্বরে Send Money করে আপনার সেন্ডার নম্বর এবং "
        "Transaction ID (TrxID) প্রদান করুন।"
    ),
    "payment.bkash.instructions_en": (
        "Send Money to the bKash Personal number above and provide your sender "
        "number and Transaction ID (TrxID)."
    ),
    # Cash on Delivery (COD requires delivery charge advance by default)
    "payment.cod.enabled": True,
    "payment.cod.require_delivery_advance": True,
    "payment.cod.max_order_amount": 5_000_000,  # poisha (৳50,000)
    # Reviews moderation
    "reviews.require_approval": True,
    # Support alerts (internal — NEVER exposed publicly)
    "support.alert_email": "",
    "support.alert_cooldown_minutes": 15,
    # AI Chatbot
    "chatbot.customer.enabled": True,
    "chatbot.daily_token_limit": 100_000,  # internal — NEVER exposed publicly
}

# Explicit allowlist of keys safe to expose via GET /api/v1/settings/public.
# Internal/admin keys (e.g. support.alert_email, support.alert_cooldown_minutes,
# chatbot.daily_token_limit) must never be added here.
PUBLIC_SETTING_KEYS: frozenset[str] = frozenset(
    {
        "store.name",
        "store.name_bn",
        "store.phone",
        "store.email",
        "store.address",
        "store.social",
        "payment.bkash.enabled",
        "payment.bkash.number",
        "payment.bkash.account_type",
        "payment.bkash.instructions_bn",
        "payment.bkash.instructions_en",
        "payment.cod.enabled",
        "payment.cod.require_delivery_advance",
        "payment.cod.max_order_amount",
        "reviews.require_approval",
        "chatbot.customer.enabled",
    }
)

BOOL_SETTING_KEYS: frozenset[str] = frozenset(
    {
        "payment.bkash.enabled",
        "payment.cod.enabled",
        "payment.cod.require_delivery_advance",
        "reviews.require_approval",
        "chatbot.customer.enabled",
    }
)

INT_SETTING_KEYS: frozenset[str] = frozenset(
    {
        "payment.cod.max_order_amount",
        "support.alert_cooldown_minutes",
        "chatbot.daily_token_limit",
    }
)

PHONE_SETTING_KEYS: frozenset[str] = frozenset(
    {
        "payment.bkash.number",
        "store.phone",
    }
)

EMAIL_SETTING_KEYS: frozenset[str] = frozenset(
    {
        "store.email",
        "support.alert_email",
    }
)

ALLOWED_BKASH_ACCOUNT_TYPES: frozenset[str] = frozenset({"personal", "merchant", "agent"})

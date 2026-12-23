"""Unit tests for Wave 3B modules: settings, notifications, audit, and wishlist."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.exc import IntegrityError

from app.modules.audit import admin_router as audit_admin_router
from app.modules.audit import repository as audit_repository
from app.modules.audit.exceptions import InvalidAuditFilterError
from app.modules.audit.models import AuditLog
from app.modules.audit.service import list_audit_logs, record_audit, redact_sensitive_data
from app.modules.notifications import email_client
from app.modules.notifications.exceptions import (
    NotificationNotFoundError,
    NotificationTemplateError,
)
from app.modules.notifications.models import EmailLog, Notification
from app.modules.notifications.service import (
    create_admin_notification,
    list_for_staff,
    mark_all_read,
    mark_read,
    render_email_template,
    send_templated_email,
    unread_count,
)
from app.modules.settings.defaults import (
    CACHE_KEY_ALL,
    DEFAULT_SETTINGS,
    PUBLIC_SETTING_KEYS,
)
from app.modules.settings.exceptions import InvalidSettingKeyError, InvalidSettingValueError
from app.modules.settings.models import SiteSetting
from app.modules.settings.service import (
    get_all_settings,
    get_bkash_config,
    get_public_settings,
    get_setting,
    update_settings,
)
from app.modules.wishlist.exceptions import WishlistItemNotFoundError
from app.modules.wishlist.models import WishlistItem
from app.modules.wishlist.service import (
    add_to_wishlist,
    list_wishlist,
    remove_from_wishlist,
)


def _scalar_result(value: object) -> MagicMock:
    result = MagicMock()
    result.scalar_one.return_value = value
    result.scalar_one_or_none.return_value = value
    return result


def _scalars_list_result(items: list[object]) -> MagicMock:
    result = MagicMock()
    scalars = MagicMock()
    scalars.all.return_value = items
    result.scalars.return_value = scalars
    return result


# ---------------------------------------------------------------------------
# Settings tests
# ---------------------------------------------------------------------------


class TestSettingsModule:
    def test_defaults_cover_plan_section_26(self) -> None:
        required_keys = {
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
            "support.alert_email",
            "support.alert_cooldown_minutes",
            "chatbot.customer.enabled",
            "chatbot.daily_token_limit",
        }
        assert required_keys.issubset(DEFAULT_SETTINGS.keys())
        assert "নেত্রকোনা" in DEFAULT_SETTINGS["store.address"]
        assert DEFAULT_SETTINGS["payment.bkash.account_type"] == "personal"
        assert DEFAULT_SETTINGS["payment.cod.require_delivery_advance"] is True
        assert DEFAULT_SETTINGS["reviews.require_approval"] is True
        assert DEFAULT_SETTINGS["support.alert_cooldown_minutes"] == 15
        assert DEFAULT_SETTINGS["chatbot.customer.enabled"] is True

    def test_public_allowlist_excludes_internal_keys(self) -> None:
        internal_keys = {
            "support.alert_email",
            "support.alert_cooldown_minutes",
            "chatbot.daily_token_limit",
        }
        assert PUBLIC_SETTING_KEYS.isdisjoint(internal_keys)
        assert PUBLIC_SETTING_KEYS.issubset(DEFAULT_SETTINGS.keys())

    async def test_get_public_settings_filters_internal_keys(self) -> None:
        session = AsyncMock()
        cached_payload = dict(DEFAULT_SETTINGS)
        cached_payload["support.alert_email"] = "secret-admin@iona.bd"
        cached_payload["chatbot.daily_token_limit"] = 999999

        fake_redis = AsyncMock()
        fake_redis.get.return_value = json.dumps(cached_payload)

        with patch("app.modules.settings.service.get_redis", return_value=fake_redis):
            public = await get_public_settings(session)

        assert "support.alert_email" not in public
        assert "support.alert_cooldown_minutes" not in public
        assert "chatbot.daily_token_limit" not in public
        assert public["payment.bkash.account_type"] == "personal"
        assert "store.address" in public
        session.execute.assert_not_awaited()

    async def test_redis_unavailable_falls_back_to_db(self) -> None:
        session = AsyncMock()
        row = SiteSetting(
            key="payment.bkash.number",
            value="01712345678",
            updated_at=datetime.now(UTC),
        )
        session.execute.return_value = _scalars_list_result([row])

        failing_redis = AsyncMock()
        failing_redis.get.side_effect = RuntimeError("redis down")
        failing_redis.set.side_effect = RuntimeError("redis down")

        with patch("app.modules.settings.service.get_redis", return_value=failing_redis):
            all_settings = await get_all_settings(session)
            bkash = await get_bkash_config(session)
            cooldown = await get_setting(session, "support.alert_cooldown_minutes")

        assert all_settings["payment.bkash.number"] == "01712345678"
        assert bkash.number == "01712345678"
        assert bkash.account_type == "personal"
        assert cooldown == 15

    async def test_update_settings_normalizes_bkash_number_and_invalidates_cache(self) -> None:
        session = AsyncMock()
        session.get.return_value = None
        session.add = MagicMock()
        session.execute.return_value = _scalars_list_result([])
        actor_id = uuid.uuid4()

        fake_redis = AsyncMock()
        with patch("app.modules.settings.service.get_redis", return_value=fake_redis):
            await update_settings(
                session,
                {"payment.bkash.number": "+880 1712-345678"},
                updated_by=actor_id,
            )

        added_row = session.add.call_args.args[0]
        assert isinstance(added_row, SiteSetting)
        assert added_row.value == "01712345678"
        assert added_row.updated_by == actor_id
        session.commit.assert_awaited_once()
        fake_redis.delete.assert_awaited_once_with(CACHE_KEY_ALL)

    async def test_update_settings_accepts_bengali_digits_for_bkash(self) -> None:
        session = AsyncMock()
        session.get.return_value = None
        session.add = MagicMock()
        session.execute.return_value = _scalars_list_result([])

        with patch("app.modules.settings.service.get_redis", return_value=None):
            await update_settings(
                session,
                {"payment.bkash.number": "০১৭১২৩৪৫৬৭৮"},
            )

        added_row = session.add.call_args.args[0]
        assert added_row.value == "01712345678"

    @pytest.mark.parametrize(
        "bad_updates",
        [
            {"payment.bkash.number": "12345"},
            {"payment.bkash.number": "02123456789"},
            {"payment.bkash.account_type": "invalid_type"},
            {"payment.bkash.enabled": "yes"},
            {"support.alert_cooldown_minutes": -5},
            {"support.alert_cooldown_minutes": True},
            {"support.alert_email": "not-an-email"},
        ],
    )
    async def test_update_settings_rejects_invalid_values(
        self, bad_updates: dict[str, object]
    ) -> None:
        session = AsyncMock()
        with pytest.raises(InvalidSettingValueError):
            await update_settings(session, bad_updates)
        session.commit.assert_not_awaited()

    async def test_update_settings_rejects_unknown_key(self) -> None:
        session = AsyncMock()
        with pytest.raises(InvalidSettingKeyError):
            await update_settings(session, {"unknown.secret.key": "oops"})


# ---------------------------------------------------------------------------
# Notifications tests
# ---------------------------------------------------------------------------


class TestNotificationsModule:
    @pytest.mark.parametrize(
        ("template_name", "context", "expected_snippets"),
        [
            ("base.html", {}, ["Iona", "নেত্রকোনা"]),
            (
                "verify_email.html",
                {
                    "customer_name": "রহিমা",
                    "verify_url": "https://iona.bd/verify?t=abc",
                    "expires_hours": 24,
                },
                ["রহিমা", "https://iona.bd/verify?t=abc", "ইমেইল ভেরিফাই"],
            ),
            (
                "reset_password.html",
                {
                    "customer_name": "করিম",
                    "reset_url": "https://iona.bd/reset?t=xyz",
                    "expires_minutes": 30,
                },
                ["করিম", "https://iona.bd/reset?t=xyz", "পাসওয়ার্ড রিসেট"],
            ),
            (
                "order_confirmation.html",
                {
                    "customer_name": "সুমাইয়া",
                    "order_number": "IONA-261223-AB12",
                    "items": [
                        {
                            "product_name": "Silk Borka",
                            "product_name_bn": "সিল্ক বোরকা",
                            "variant_title": "Black / 54",
                            "quantity": 1,
                            "line_total": 180000,
                            "line_total_display": "৳১,৮০০",
                        }
                    ],
                    "subtotal_display": "৳১,৮০০",
                    "delivery_charge_display": "৳৬০",
                    "total_display": "৳১,৮৬০",
                    "advance_required_display": "৳৬০",
                    "cod_due_display": "৳১,৮০০",
                    "track_url": "https://iona.bd/track",
                },
                ["সুমাইয়া", "IONA-261223-AB12", "সিল্ক বোরকা", "৳১,৮৬০"],
            ),
            (
                "order_status.html",
                {
                    "customer_name": "তানজিনা",
                    "order_number": "IONA-261223-CD34",
                    "status": "shipped",
                    "status_label_bn": "কুরিয়ারে পাঠানো হয়েছে",
                    "courier_name": "Pathao",
                    "tracking_code": "PT123456",
                    "track_url": "https://iona.bd/track",
                },
                ["IONA-261223-CD34", "কুরিয়ারে পাঠানো হয়েছে", "PT123456"],
            ),
            (
                "bkash_verified.html",
                {
                    "customer_name": "নুসরাত",
                    "order_number": "IONA-261223-EF56",
                    "amount_display": "৳১০০",
                    "bkash_trx_id": "9AB12CD34E",
                    "track_url": "https://iona.bd/track",
                },
                ["IONA-261223-EF56", "9AB12CD34E", "যাচাই হয়েছে"],
            ),
            (
                "bkash_rejected.html",
                {
                    "customer_name": "ফারজানা",
                    "order_number": "IONA-261223-GH78",
                    "bkash_trx_id": "WRONG123",
                    "rejection_reason": "TrxID পাওয়া যায়নি",
                    "retry_url": "https://iona.bd/retry",
                },
                ["IONA-261223-GH78", "WRONG123", "TrxID পাওয়া যায়নি", "বাতিল করা হয়নি"],
            ),
            (
                "support_admin_alert.html",
                {
                    "thread_id": "thr-999",
                    "customer_name": "আফরোজা আক্তার",
                    "customer_phone": "01711223344",
                    "customer_email": "afroja@example.com",
                    "order_number": "IONA-261223-JK90",
                    "subject": "সাইজ পরিবর্তন",
                    "message_snippet": "আমি ৫২ সাইজের বদলে ৫৪ নিতে চাই।",
                },
                [
                    "আফরোজা আক্তার",
                    "01711223344",
                    "afroja@example.com",
                    "IONA-261223-JK90",
                    "আমি ৫২ সাইজের বদলে ৫৪ নিতে চাই।",
                    "admin.iona.bd/support/thr-999",
                ],
            ),
            (
                "support_customer_reply.html",
                {
                    "customer_name": "আফরোজা",
                    "order_number": "IONA-261223-JK90",
                    "reply_snippet": "জ্বী আপু, আমরা ৫৪ সাইজ পাঠিয়ে দেব।",
                    "thread_url": "https://iona.bd/support/thr-999",
                },
                ["আফরোজা", "IONA-261223-JK90", "আমরা ৫৪ সাইজ পাঠিয়ে দেব।"],
            ),
        ],
    )
    def test_all_9_templates_render_bengali_content(
        self,
        template_name: str,
        context: dict[str, object],
        expected_snippets: list[str],
    ) -> None:
        html = render_email_template(template_name, context)
        for snippet in expected_snippets:
            assert snippet in html

    def test_template_autoescapes_user_html(self) -> None:
        html = render_email_template(
            "support_admin_alert.html",
            {
                "thread_id": "thr-1",
                "customer_name": "<script>alert(1)</script>",
                "message_snippet": "<b>injected</b>",
            },
        )
        assert "<script>" not in html
        assert "&lt;script&gt;" in html
        assert "<b>injected</b>" not in html

    def test_invalid_template_name_rejected(self) -> None:
        with pytest.raises(NotificationTemplateError):
            render_email_template("../base.html", {})

    async def test_email_client_dev_fallback_when_api_key_empty(self) -> None:
        fake_settings = SimpleNamespace(
            RESEND_API_KEY="",
            EMAIL_FROM="Iona <no-reply@moshiur.pro>",
        )
        with (
            patch.object(email_client, "settings", fake_settings),
            patch.object(email_client, "_send_via_resend_sync") as mock_sync,
        ):
            result = await email_client.send_email(
                to="user@example.com",
                subject="টেস্ট",
                html="<p>হ্যালো</p>",
            )

        assert result.success is True
        assert result.status == "sent"
        assert result.dry_run is True
        mock_sync.assert_not_called()

    async def test_email_client_resend_success_uses_moshiur_sender(self) -> None:
        fake_settings = SimpleNamespace(
            RESEND_API_KEY="re_test_key_123",
            EMAIL_FROM="Iona <no-reply@moshiur.pro>",
        )
        with (
            patch.object(email_client, "settings", fake_settings),
            patch.object(
                email_client,
                "_send_via_resend_sync",
                return_value={"id": "msg_abc123"},
            ) as mock_sync,
        ):
            result = await email_client.send_email(
                to="admin@iona.bd",
                subject="Support Alert",
                html="<p>New chat</p>",
            )

        assert result.success is True
        assert result.status == "sent"
        assert result.dry_run is False
        assert result.provider_message_id == "msg_abc123"
        payload_sent = mock_sync.call_args.args[0]
        assert payload_sent["from"] == "Iona <no-reply@moshiur.pro>"
        assert payload_sent["to"] == ["admin@iona.bd"]

    async def test_email_client_retries_and_handles_failure(self) -> None:
        fake_settings = SimpleNamespace(
            RESEND_API_KEY="re_test_key_123",
            EMAIL_FROM="Iona <no-reply@moshiur.pro>",
        )
        with (
            patch.object(email_client, "settings", fake_settings),
            patch.object(
                email_client,
                "_send_via_resend_sync",
                side_effect=RuntimeError("Resend timeout"),
            ) as mock_sync,
        ):
            result = await email_client.send_email(
                to="admin@iona.bd",
                subject="Support Alert",
                html="<p>New chat</p>",
            )

        assert result.success is False
        assert result.status == "failed"
        assert result.error == "Resend timeout"
        assert mock_sync.call_count == 3

    async def test_send_templated_email_logs_email_log(self) -> None:
        session = AsyncMock()
        session.add = MagicMock()
        mock_result = email_client.EmailSendResult(
            success=True,
            status="sent",
            provider_message_id="re_msg_42",
        )
        with patch(
            "app.modules.notifications.service.send_email",
            new=AsyncMock(return_value=mock_result),
        ):
            result, log_row = await send_templated_email(
                session,
                to_email="admin@iona.bd",
                template="support_admin_alert",
                subject="নতুন সাপোর্ট চ্যাট",
                context={
                    "thread_id": "t-123",
                    "customer_name": "মিনা",
                    "message_snippet": "সাহায্য চাই",
                },
            )

        assert result.provider_message_id == "re_msg_42"
        assert isinstance(log_row, EmailLog)
        assert log_row.status == "sent"
        assert log_row.template == "support_admin_alert.html"
        assert log_row.provider_message_id == "re_msg_42"
        session.commit.assert_awaited_once()

    async def test_admin_notification_service_lifecycle(self) -> None:
        staff_id = uuid.uuid4()
        notif = Notification(
            user_id=None,
            role_key="admin",
            type="support_chat",
            title="নতুন সাপোর্ট চ্যাট",
            body="মিনা মেসেজ দিয়েছেন",
            link="/support/t-123",
        )
        session = AsyncMock()
        session.add = MagicMock()

        created = await create_admin_notification(
            session,
            type="support_chat",
            title="নতুন সাপোর্ট চ্যাট",
            body="মিনা মেসেজ দিয়েছেন",
            link="/support/t-123",
            role_key="admin",
        )
        assert created.type == "support_chat"
        assert created.read_at is None

        session.execute.side_effect = [
            _scalar_result(1),
            _scalars_list_result([notif]),
        ]
        page = await list_for_staff(
            session,
            user_id=staff_id,
            role_keys=("admin",),
            unread_only=True,
        )
        assert page.total == 1
        assert page.items[0].is_read is False

        session.execute.side_effect = [_scalar_result(3)]
        assert await unread_count(session, user_id=staff_id, role_keys=("admin",)) == 3

        session.execute.side_effect = [_scalar_result(notif)]
        read_item = await mark_read(
            session,
            notif.id,
            user_id=staff_id,
            role_keys=("admin",),
        )
        assert read_item.is_read is True

        session.execute.side_effect = [_scalar_result(None)]
        with pytest.raises(NotificationNotFoundError):
            await mark_read(
                session,
                uuid.uuid4(),
                user_id=staff_id,
                role_keys=("admin",),
            )

        update_res = MagicMock()
        update_res.rowcount = 2
        session.execute.side_effect = [update_res]
        updated = await mark_all_read(session, user_id=staff_id, role_keys=("admin",))
        assert updated == 2


# ---------------------------------------------------------------------------
# Audit tests
# ---------------------------------------------------------------------------


class TestAuditModule:
    def test_redact_sensitive_data_masks_nested_secrets(self) -> None:
        raw = {
            "email": "admin@iona.bd",
            "password": "super-secret-password",
            "nested": {
                "api_key": "re_12345",
                "refresh_token": "rt_xyz",
                "bkash_number": "01712345678",
                "items": [
                    {"Authorization": "Bearer secret", "name": "Borka"},
                    {"client_secret": "cs_999", "cookie": "iona_at=abc"},
                ],
            },
        }
        redacted = redact_sensitive_data(raw)
        assert redacted["email"] == "admin@iona.bd"
        assert redacted["password"] == "[REDACTED]"
        assert redacted["nested"]["api_key"] == "[REDACTED]"
        assert redacted["nested"]["refresh_token"] == "[REDACTED]"
        assert redacted["nested"]["bkash_number"] == "01712345678"
        assert redacted["nested"]["items"][0]["Authorization"] == "[REDACTED]"
        assert redacted["nested"]["items"][0]["name"] == "Borka"
        assert redacted["nested"]["items"][1]["client_secret"] == "[REDACTED]"
        assert redacted["nested"]["items"][1]["cookie"] == "[REDACTED]"
        # Original dict must not be mutated
        assert raw["password"] == "super-secret-password"

    async def test_record_audit_redacts_and_flushes_without_commit(self) -> None:
        session = AsyncMock()
        session.add = MagicMock()
        actor_id = uuid.uuid4()
        entity_uuid = uuid.uuid4()

        entry = await record_audit(
            session,
            actor_id,
            "settings.updated",
            "site_settings",
            entity_uuid,
            before={"password_hash": "old_hash", "enabled": False},
            after={"password_hash": "new_hash", "enabled": True, "resend_api_key": "re_abc"},
            ip_address="127.0.0.1",
            user_agent="x" * 1500,
        )

        assert isinstance(entry, AuditLog)
        assert entry.actor_id == actor_id
        assert entry.entity_id == str(entity_uuid)
        assert entry.before == {"password_hash": "[REDACTED]", "enabled": False}
        assert entry.after == {
            "password_hash": "[REDACTED]",
            "enabled": True,
            "resend_api_key": "[REDACTED]",
        }
        assert entry.user_agent is not None and len(entry.user_agent) == 1000
        session.flush.assert_awaited_once()
        session.commit.assert_not_awaited()

    def test_audit_module_is_append_only(self) -> None:
        repo_methods = {
            name
            for name in dir(audit_repository.AuditRepository)
            if not name.startswith("_")
        }
        assert "update" not in repo_methods
        assert "delete" not in repo_methods

        http_methods = {
            method
            for route in audit_admin_router.router.routes
            for method in getattr(route, "methods", set())
        }
        assert http_methods == {"GET"}

    async def test_list_audit_logs_rejects_inverted_date_range(self) -> None:
        session = AsyncMock()
        with pytest.raises(InvalidAuditFilterError):
            await list_audit_logs(
                session,
                date_from=datetime(2026, 12, 25, tzinfo=UTC),
                date_to=datetime(2026, 12, 20, tzinfo=UTC),
            )


# ---------------------------------------------------------------------------
# Wishlist tests
# ---------------------------------------------------------------------------


class TestWishlistModule:
    async def test_add_to_wishlist_is_idempotent(self) -> None:
        user_id = uuid.uuid4()
        product_id = uuid.uuid4()
        session = AsyncMock()
        session.add = MagicMock()

        # First call: does not exist -> creates
        session.execute.return_value = _scalar_result(None)
        item1, created1 = await add_to_wishlist(session, user_id, product_id)
        assert created1 is True
        assert item1.user_id == user_id
        assert item1.product_id == product_id
        session.commit.assert_awaited_once()

        # Second call: already exists -> returns existing, no duplicate insert
        existing = WishlistItem(id=item1.id, user_id=user_id, product_id=product_id)
        session.execute.return_value = _scalar_result(existing)
        item2, created2 = await add_to_wishlist(session, user_id, product_id)
        assert created2 is False
        assert item2.id == item1.id
        assert session.add.call_count == 1

    async def test_add_to_wishlist_handles_unique_constraint_race(self) -> None:
        user_id = uuid.uuid4()
        product_id = uuid.uuid4()
        existing = WishlistItem(user_id=user_id, product_id=product_id)
        session = AsyncMock()
        session.add = MagicMock()
        session.flush.side_effect = IntegrityError("dup", {}, Exception("unique violation"))
        session.execute.side_effect = [
            _scalar_result(None),
            _scalar_result(existing),
        ]

        item, created = await add_to_wishlist(session, user_id, product_id)
        assert created is False
        assert item.id == existing.id
        session.rollback.assert_awaited_once()

    async def test_remove_from_wishlist_enforces_ownership(self) -> None:
        owner_id = uuid.uuid4()
        product_id = uuid.uuid4()
        session = AsyncMock()

        # Not present for requester (e.g. owned by someone else)
        session.execute.return_value = _scalar_result(None)
        with pytest.raises(WishlistItemNotFoundError):
            await remove_from_wishlist(session, uuid.uuid4(), product_id)
        session.delete.assert_not_awaited()

        # Present for owner -> deletes and commits
        owned = WishlistItem(user_id=owner_id, product_id=product_id)
        session.execute.return_value = _scalar_result(owned)
        await remove_from_wishlist(session, owner_id, product_id)
        session.delete.assert_awaited_once_with(owned)
        session.commit.assert_awaited_once()

    async def test_list_wishlist_returns_user_items(self) -> None:
        user_id = uuid.uuid4()
        items = [
            WishlistItem(user_id=user_id, product_id=uuid.uuid4()),
            WishlistItem(user_id=user_id, product_id=uuid.uuid4()),
        ]
        session = AsyncMock()
        session.execute.return_value = _scalars_list_result(items)

        res = await list_wishlist(session, user_id)
        assert res.total == 2
        assert len(res.items) == 2
        assert all(i.user_id == user_id for i in res.items)

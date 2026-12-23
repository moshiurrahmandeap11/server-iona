"""Tests for reports aggregations/bounds, ARQ worker jobs/crons, and deploy templates."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.core.database import get_session
from app.core.exceptions import register_exception_handlers
from app.core.permissions import CurrentUser, get_current_user
from app.modules.notifications.email_client import EmailSendResult
from app.modules.reports.admin_router import (
    admin_router as reports_admin_router,
)
from app.modules.reports.admin_router import (
    get_reports_service,
)
from app.modules.reports.exceptions import InvalidReportRangeError
from app.modules.reports.schemas import DashboardSummaryResponse, SalesGranularity
from app.modules.reports.service import (
    ReportsService,
    compute_rate,
    dhaka_day_bounds_utc,
    resolve_report_date_range,
)
from app.shared.ids import uuid7
from app.workers.jobs import (
    embed_document_job,
    embed_product_job,
    enqueue_job,
    link_guest_orders_job,
    notify_admins_job,
    send_email_job,
    send_support_alert_email_job,
)
from app.workers.main import WorkerSettings


def _make_staff(permissions: frozenset[str]) -> CurrentUser:
    return CurrentUser(
        id=uuid7(),
        email="admin@iona.bd",
        full_name="Admin User",
        phone="01712345678",
        roles=frozenset({"admin"}),
        permissions=permissions,
        is_staff=True,
        is_super_admin=False,
        perm_ver=1,
    )


def _fake_session_factory(session: object) -> MagicMock:
    @asynccontextmanager
    async def _ctx():  # type: ignore[no-untyped-def]
        yield session

    factory = MagicMock()
    factory.side_effect = _ctx
    return factory


# ---------------------------------------------------------------------------
# Reports date bounds & service tests
# ---------------------------------------------------------------------------


def test_dhaka_day_bounds_utc_crosses_midnight_correctly() -> None:
    # 2026-12-23 19:30 UTC == 2026-12-24 01:30 Asia/Dhaka (UTC+6)
    ref = datetime(2026, 12, 23, 19, 30, tzinfo=UTC)
    today_dhaka, start_utc, end_utc = dhaka_day_bounds_utc(ref)
    assert today_dhaka == date(2026, 12, 24)
    assert start_utc == datetime(2026, 12, 23, 18, 0, tzinfo=UTC)
    assert end_utc == datetime(2026, 12, 24, 18, 0, tzinfo=UTC)


def test_resolve_report_date_range_validation() -> None:
    ref = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)  # 16:00 Dhaka
    start_d, end_d, start_utc, end_utc = resolve_report_date_range(None, None, ref=ref)
    assert end_d == date(2026, 12, 23)
    assert (end_d - start_d).days + 1 == 30
    assert start_utc < end_utc

    # Exact 366 days inclusive allowed
    resolve_report_date_range(date(2026, 1, 1), date(2027, 1, 1))

    # Reversed range rejected
    with pytest.raises(InvalidReportRangeError):
        resolve_report_date_range(date(2026, 12, 20), date(2026, 12, 10))

    # > 366 days rejected
    with pytest.raises(InvalidReportRangeError):
        resolve_report_date_range(date(2025, 1, 1), date(2026, 1, 5))


def test_compute_rate() -> None:
    assert compute_rate(0, 0) == 0.0
    assert compute_rate(3, 12) == 25.0
    assert compute_rate(1, 3) == 33.33


async def test_reports_service_aggregations_and_integer_poisha() -> None:
    repo = MagicMock()
    repo.get_dashboard_counts = AsyncMock(
        return_value={
            "today_orders": 8,
            "today_revenue": 1450000,
            "pending_orders": 3,
            "unverified_bkash_payments": 2,
            "low_stock_variants": 5,
            "open_support_threads": 1,
            "pending_reviews": 4,
        }
    )
    repo.get_sales_series = AsyncMock(
        return_value=[
            {
                "period": "2026-12-22",
                "orders_count": 2,
                "gross_subtotal": 400000,
                "discounts": 20000,
                "delivery_charges": 18000,
                "net_revenue": 398000,
                "advance_total": 18000,
                "cod_total": 380000,
            },
            {
                "period": "2026-12-23",
                "orders_count": 1,
                "gross_subtotal": 200000,
                "discounts": 0,
                "delivery_charges": 6000,
                "net_revenue": 206000,
                "advance_total": 6000,
                "cod_total": 200000,
            },
        ]
    )
    repo.get_orders_breakdown = AsyncMock(
        return_value=(
            [
                {"status": "delivered", "count": 7, "revenue": 1000000},
                {"status": "returned", "count": 1, "revenue": 150000},
                {"status": "cancelled", "count": 2, "revenue": 300000},
            ],
            [
                {"source": "web", "count": 6, "revenue": 900000},
                {"source": "facebook", "count": 4, "revenue": 550000},
            ],
        )
    )
    repo.get_payments_breakdown = AsyncMock(
        return_value=[
            {"method": "bkash_manual", "status": "verified", "count": 5, "amount": 50000},
            {
                "method": "bkash_manual",
                "status": "pending_verification",
                "count": 2,
                "amount": 20000,
            },
            {"method": "bkash_manual", "status": "rejected", "count": 1, "amount": 10000},
            {"method": "cod", "status": "collected", "count": 4, "amount": 750000},
        ]
    )
    repo.get_delivery_breakdown = AsyncMock(
        return_value=[
            {
                "shipping_zone_id": uuid7(),
                "zone_name": "Netrokona Sadar",
                "zone_name_bn": "নেত্রকোনা সদর",
                "orders_count": 10,
                "collected_charge": 60000,
                "actual_courier_fee": 45000,
            }
        ]
    )

    session = MagicMock()
    svc = ReportsService(repository=repo)

    summary = await svc.get_dashboard_summary(session)
    assert summary.today_orders == 8
    assert summary.today_revenue == 1450000
    assert isinstance(summary.today_revenue, int)

    sales = await svc.get_sales_report(
        session,
        from_date=date(2026, 12, 22),
        to_date=date(2026, 12, 23),
        granularity=SalesGranularity.DAY,
    )
    assert sales.total_orders == 3
    assert sales.total_revenue == 604000
    assert sales.total_advance == 24000
    assert sales.total_cod == 580000

    orders = await svc.get_orders_report(
        session, from_date=date(2026, 12, 1), to_date=date(2026, 12, 23)
    )
    assert orders.total_orders == 10
    assert orders.return_rate == 10.0
    assert orders.cancel_rate == 20.0

    payments = await svc.get_payments_report(
        session, from_date=date(2026, 12, 1), to_date=date(2026, 12, 23)
    )
    assert payments.verified_total == 50000
    assert payments.pending_total == 20000
    assert payments.rejected_total == 10000
    assert payments.collected_cod_total == 750000

    delivery = await svc.get_delivery_report(
        session, from_date=date(2026, 12, 1), to_date=date(2026, 12, 23)
    )
    assert delivery.total_net_delta == 15000


async def test_reports_route_permissions() -> None:
    app = FastAPI()
    register_exception_handlers(app)
    app.include_router(reports_admin_router, prefix="/api/v1")

    async def _fake_session() -> object:
        yield MagicMock()

    fake_svc = MagicMock()
    fake_svc.get_dashboard_summary = AsyncMock(
        return_value=DashboardSummaryResponse(date_dhaka=date(2026, 12, 23))
    )
    app.dependency_overrides[get_session] = _fake_session
    app.dependency_overrides[get_reports_service] = lambda: fake_svc

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as client:
        assert (await client.get("/api/v1/admin/dashboard/summary")).status_code == 401

        app.dependency_overrides[get_current_user] = lambda: _make_staff(
            frozenset({"dashboard:read"})
        )
        assert (await client.get("/api/v1/admin/dashboard/summary")).status_code == 200
        assert (await client.get("/api/v1/admin/reports/sales")).status_code == 403

        app.dependency_overrides[get_current_user] = lambda: _make_staff(
            frozenset({"report:read"})
        )
        assert (await client.get("/api/v1/admin/dashboard/summary")).status_code == 403


# ---------------------------------------------------------------------------
# ARQ WorkerSettings & jobs tests
# ---------------------------------------------------------------------------


def test_worker_settings_has_no_bkash_auto_cancel_cron() -> None:
    fn_names = {fn.__name__ for fn in WorkerSettings.functions}
    assert {
        "ping_job",
        "send_email_job",
        "send_support_alert_email_job",
        "notify_admins_job",
        "embed_product_job",
        "embed_document_job",
        "link_guest_orders_job",
    }.issubset(fn_names)

    cron_names = [job.coroutine.__name__ for job in WorkerSettings.cron_jobs]
    assert set(cron_names) == {
        "cleanup_expired_carts",
        "cleanup_expired_sessions_tokens",
        "low_stock_digest",
    }
    # CRITICAL business rule: unverified bKash payments are NEVER auto-cancelled.
    for name in cron_names:
        assert "cancel" not in name.lower()
        assert "bkash" not in name.lower()


async def test_enqueue_job_fails_gracefully_without_redis() -> None:
    assert await enqueue_job("ping_job", redis_url="") is False

    with patch("app.workers.jobs.create_pool", side_effect=ConnectionError("refused")):
        ok = await enqueue_job("send_email_job", redis_url="redis://127.0.0.1:6399/0")
        assert ok is False

    fake_pool = MagicMock()
    fake_pool.enqueue_job = AsyncMock()
    fake_pool.aclose = AsyncMock()
    with patch("app.workers.jobs.create_pool", return_value=fake_pool):
        ok = await enqueue_job("ping_job", redis_url="redis://127.0.0.1:6379/0")
        assert ok is True
        fake_pool.enqueue_job.assert_awaited_once_with("ping_job")
        fake_pool.aclose.assert_awaited_once()


async def test_worker_jobs_execution_and_dynamic_imports() -> None:
    fake_session = MagicMock()
    fake_session.commit = AsyncMock()
    fake_factory = _fake_session_factory(fake_session)
    send_result = EmailSendResult(
        success=True, status="sent", provider_message_id="msg_1", error=None
    )
    fake_notif = MagicMock(id=uuid7())

    with (
        patch("app.workers.jobs.get_session_factory", return_value=fake_factory),
        patch(
            "app.workers.jobs.send_templated_email",
            new_callable=AsyncMock,
            return_value=(send_result, None),
        ) as mock_send,
        patch(
            "app.workers.jobs.get_setting",
            new_callable=AsyncMock,
            return_value="alerts@iona.bd",
        ),
        patch(
            "app.workers.jobs.create_admin_notification",
            new_callable=AsyncMock,
            return_value=fake_notif,
        ) as mock_notify,
    ):
        email_res = await send_email_job(
            {},
            to_email="c@example.com",
            template="order_confirmation.html",
            subject="Confirmed",
            context={},
        )
        assert email_res["status"] == "sent"

        alert_res = await send_support_alert_email_job(
            {},
            thread_id=str(uuid7()),
            customer_name="Ayesha",
            subject="Help",
            message_snippet="Need help with my order",
        )
        assert alert_res["status"] == "sent"
        assert mock_send.await_count == 2

        notif_res = await notify_admins_job(
            {}, type="order_new", title="New Order", body="Order placed"
        )
        assert notif_res["notification_id"] == str(fake_notif.id)
        mock_notify.assert_awaited_once()

    # Dynamic-import jobs gracefully skip when target module isn't present yet
    with patch("app.workers.jobs.importlib.import_module", side_effect=ModuleNotFoundError):
        assert (await embed_product_job({}, str(uuid.uuid4())))["status"] == "skipped"
        assert (await embed_document_job({}, str(uuid.uuid4())))["status"] == "skipped"
        assert (
            await link_guest_orders_job({}, str(uuid.uuid4()), "user@example.com")
        )["status"] == "skipped"

    # Real cross-module signature tests for embed_product/embed_document/link_guest_orders
    from app.modules.chatbot.models import KnowledgeDocument
    from app.modules.chatbot.rag import indexer
    from app.modules.orders import service as orders_service

    prod_id = uuid7()
    doc_id = uuid7()
    user_id = uuid7()
    fake_doc = KnowledgeDocument(
        id=doc_id,
        type="faq",
        title="Shipping",
        title_bn="ডেলিভারি",
        content="নেত্রকোনা থেকে ডেলিভারি।",
    )
    fake_session.get = AsyncMock(return_value=fake_doc)

    with (
        patch("app.workers.jobs.get_session_factory", return_value=fake_factory),
        patch.object(indexer, "index_product", new_callable=AsyncMock) as mock_idx_prod,
        patch.object(
            indexer, "index_knowledge_document", new_callable=AsyncMock
        ) as mock_idx_doc,
        patch.object(
            orders_service,
            "link_guest_orders_by_email",
            new_callable=AsyncMock,
            return_value=2,
        ) as mock_link,
    ):
        assert (await embed_product_job({}, str(prod_id)))["status"] == "indexed"
        mock_idx_prod.assert_awaited_once_with(fake_session, prod_id)

        assert (await embed_document_job({}, str(doc_id)))["status"] == "indexed"
        fake_session.get.assert_awaited_once_with(KnowledgeDocument, doc_id)
        mock_idx_doc.assert_awaited_once_with(fake_session, fake_doc)

        # Missing document skips gracefully
        fake_session.get = AsyncMock(return_value=None)
        assert (await embed_document_job({}, str(uuid7())))["status"] == "skipped"

        link_res = await link_guest_orders_job({}, str(user_id), "guest@iona.bd")
        assert link_res == {"status": "ok", "linked_count": 2}
        mock_link.assert_awaited_once_with(
            fake_session, user_id=user_id, verified_email="guest@iona.bd"
        )


# ---------------------------------------------------------------------------
# Deploy templates sanity checks
# ---------------------------------------------------------------------------


def test_deploy_templates_sse_and_backup_safety() -> None:
    deploy_dir = Path(__file__).resolve().parents[2] / "deploy"
    nginx_conf = (deploy_dir / "nginx-api.iona.bd.conf").read_text(encoding="utf-8")
    assert "proxy_buffering off;" in nginx_conf
    assert "X-Accel-Buffering no" in nginx_conf
    assert "chat|admin/chat|support|admin/support" in nginx_conf

    backup_sh = (deploy_dir / "backup_ionadb.sh").read_text(encoding="utf-8")
    assert "5433" in backup_sh
    assert "pg_dump" in backup_sh
    assert "PGPASSWORD=" not in backup_sh  # never hardcode passwords

    api_unit = (deploy_dir / "server-iona-api.service").read_text(encoding="utf-8")
    worker_unit = (deploy_dir / "server-iona-worker.service").read_text(encoding="utf-8")
    assert "uvicorn.workers.UvicornWorker" in api_unit
    assert "arq app.workers.main.WorkerSettings" in worker_unit

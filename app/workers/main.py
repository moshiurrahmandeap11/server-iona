"""ARQ WorkerSettings entrypoint.

Run on VPS via:
    arq app.workers.main.WorkerSettings

CRITICAL: There is intentionally NO auto-cancel cron for unverified bKash payments.
"""

from __future__ import annotations

from typing import Any, ClassVar

from arq.connections import RedisSettings
from arq.cron import cron

from app.core.config import settings
from app.core.database import close_db, init_db
from app.core.logging import configure_logging, get_logger
from app.workers.cron import (
    cleanup_expired_carts,
    cleanup_expired_sessions_tokens,
    low_stock_digest,
)
from app.workers.jobs import (
    embed_document_job,
    embed_product_job,
    enqueue_job,
    link_guest_orders_job,
    notify_admins_job,
    send_email_job,
    send_support_alert_email_job,
)

logger = get_logger(__name__)


async def startup(_ctx: dict[str, Any]) -> None:
    """Initialize logging and database pool when the worker starts."""
    configure_logging(level=settings.LOG_LEVEL, json_logs=settings.is_production)
    init_db()
    logger.info("arq_worker_started", env=settings.APP_ENV)


async def shutdown(_ctx: dict[str, Any]) -> None:
    """Dispose database pool cleanly when the worker stops."""
    await close_db()
    logger.info("arq_worker_stopped")


async def ping_job(_ctx: dict[str, Any]) -> str:
    """Simple health-check job for verifying worker execution."""
    return "pong"


class WorkerSettings:
    """ARQ worker configuration for Redis 7.0.15."""

    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    functions: ClassVar[list[Any]] = [
        ping_job,
        send_email_job,
        send_support_alert_email_job,
        notify_admins_job,
        embed_product_job,
        embed_document_job,
        link_guest_orders_job,
    ]
    # ARQ cron hours are evaluated in UTC (Asia/Dhaka = UTC+6):
    # - 21:00 UTC = 03:00 Asia/Dhaka (cart cleanup)
    # - 21:15 UTC = 03:15 Asia/Dhaka (session/token cleanup)
    # - 03:00 UTC = 09:00 Asia/Dhaka (morning low-stock digest)
    cron_jobs: ClassVar[list[Any]] = [
        cron(cleanup_expired_carts, hour=21, minute=0),
        cron(cleanup_expired_sessions_tokens, hour=21, minute=15),
        cron(low_stock_digest, hour=3, minute=0),
    ]
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 10
    job_timeout = 120


__all__ = [
    "WorkerSettings",
    "enqueue_job",
    "ping_job",
    "shutdown",
    "startup",
]

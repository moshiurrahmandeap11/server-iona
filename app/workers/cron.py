"""Scheduled cron jobs for ARQ worker.

Note: Unverified bKash payments are NEVER auto-cancelled. Staff contact customers manually.
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa

from app.core.database import get_session_factory
from app.core.logging import get_logger
from app.modules.notifications.service import create_admin_notification

logger = get_logger(__name__)


async def cleanup_expired_carts(ctx: dict[str, Any]) -> int:
    """Delete expired guest shopping carts (never touches active logged-in carts)."""
    _ = ctx
    factory = get_session_factory()
    async with factory() as session:
        result = await session.execute(
            sa.text(
                "DELETE FROM carts "
                "WHERE user_id IS NULL AND expires_at IS NOT NULL AND expires_at < NOW()"
            )
        )
        await session.commit()
        deleted = int(result.rowcount or 0)  # type: ignore[attr-defined]
    logger.info("cron_cleanup_expired_carts_done", deleted_count=deleted)
    return deleted


async def cleanup_expired_sessions_tokens(ctx: dict[str, Any]) -> dict[str, int]:
    """Purge expired refresh sessions and expired/used auth tokens."""
    _ = ctx
    factory = get_session_factory()
    async with factory() as session:
        sess_res = await session.execute(
            sa.text(
                "DELETE FROM sessions "
                "WHERE expires_at < NOW() "
                "OR (revoked_at IS NOT NULL AND revoked_at < NOW() - INTERVAL '30 days')"
            )
        )
        tok_res = await session.execute(
            sa.text(
                "DELETE FROM auth_tokens "
                "WHERE expires_at < NOW() "
                "OR (used_at IS NOT NULL AND used_at < NOW() - INTERVAL '7 days')"
            )
        )
        await session.commit()
        deleted_sessions = int(sess_res.rowcount or 0)  # type: ignore[attr-defined]
        deleted_tokens = int(tok_res.rowcount or 0)  # type: ignore[attr-defined]
    logger.info(
        "cron_cleanup_expired_sessions_tokens_done",
        deleted_sessions=deleted_sessions,
        deleted_tokens=deleted_tokens,
    )
    return {"sessions": deleted_sessions, "auth_tokens": deleted_tokens}


async def low_stock_digest(ctx: dict[str, Any]) -> int:
    """Send morning in-app digest notification when active variants hit low-stock threshold."""
    _ = ctx
    factory = get_session_factory()
    async with factory() as session:
        rows = (
            await session.execute(
                sa.text(
                    "SELECT p.name_bn, p.name, pv.sku, "
                    "(pv.stock_quantity - pv.reserved_quantity) AS available, "
                    "pv.low_stock_threshold "
                    "FROM product_variants pv "
                    "JOIN products p ON p.id = pv.product_id "
                    "WHERE pv.is_active = TRUE "
                    "  AND p.deleted_at IS NULL "
                    "  AND (pv.stock_quantity - pv.reserved_quantity) <= pv.low_stock_threshold "
                    "ORDER BY available ASC "
                    "LIMIT 20"
                )
            )
        ).all()
        count = len(rows)
        if count > 0:
            preview = ", ".join(f"{r[2]} ({int(r[3])})" for r in rows[:5])
            await create_admin_notification(
                session,
                type="low_stock_digest",
                title=f"লো-স্টক ডাইজেস্ট: {count}টি ভ্যারিয়েন্ট",
                body=f"স্টক কম থাকা ভ্যারিয়েন্টসমূহ: {preview}",
                link="/inventory?low_stock=true",
            )
            await session.commit()
    logger.info("cron_low_stock_digest_done", low_stock_count=count)
    return count

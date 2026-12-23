"""Async Redis client lifecycle management and readiness check."""

from __future__ import annotations

from typing import cast

from redis.asyncio import Redis

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_redis_client: Redis | None = None


async def init_redis(redis_url: str | None = None) -> Redis | None:
    """Create and briefly verify an async Redis client.

    Never crashes startup if Redis is unreachable (e.g., local dev without Redis);
    logs a warning and keeps the client instance so subsequent checks/calls can retry.
    """
    global _redis_client
    url = (redis_url if redis_url is not None else settings.REDIS_URL).strip()
    if not url:
        logger.warning("redis_url_not_configured")
        return None

    client = Redis.from_url(
        url,
        encoding="utf-8",
        decode_responses=True,
        socket_connect_timeout=2.0,
        socket_timeout=2.0,
        health_check_interval=30,
    )
    _redis_client = client
    try:
        await cast(object, client.ping())  # type: ignore[misc]
        logger.info("redis_connected")
    except Exception as exc:
        logger.warning("redis_unavailable_at_startup", error=str(exc))
    return _redis_client


async def close_redis() -> None:
    """Close the global async Redis client."""
    global _redis_client
    if _redis_client is not None:
        try:
            await _redis_client.aclose()
        except Exception as exc:
            logger.warning("redis_close_failed", error=str(exc))
        finally:
            _redis_client = None


def get_redis() -> Redis | None:
    """Return the active async Redis client if initialized."""
    return _redis_client


async def check_redis() -> tuple[bool, str | None]:
    """Ping Redis and return (ok, error_message)."""
    client = _redis_client
    if client is None:
        return False, "Redis client is not initialized"
    try:
        pong = await cast(object, client.ping())  # type: ignore[misc]
        if pong:
            return True, None
        return False, "Redis ping returned falsy response"
    except Exception as exc:
        return False, str(exc)

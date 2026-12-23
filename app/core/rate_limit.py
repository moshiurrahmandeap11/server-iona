"""Redis-backed fixed-window rate limiting dependency (fails open in dev if Redis unavailable)."""

from __future__ import annotations

import time
from collections.abc import Callable, Coroutine
from typing import Any

from fastapi import Request, Response

from app.core.config import settings
from app.core.exceptions import RateLimitError
from app.core.logging import get_logger
from app.core.redis import get_redis

logger = get_logger(__name__)


def get_client_ip(request: Request) -> str:
    """Extract client IP address, honoring first hop of X-Forwarded-For."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def rate_limit(
    *,
    scope: str,
    limit: int,
    window_seconds: int = 60,
    key_func: Callable[[Request], str] | None = None,
) -> Callable[[Request, Response], Coroutine[Any, Any, None]]:
    """Create a FastAPI dependency enforcing a Redis fixed-window rate limit."""

    async def _dependency(request: Request, response: Response) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return

        client = get_redis()
        if client is None:
            if not settings.is_production:
                logger.warning("rate_limit_skipped_no_redis", scope=scope)
            return

        identifier = key_func(request) if key_func is not None else get_client_ip(request)
        bucket = int(time.time() // window_seconds)
        redis_key = f"rl:{scope}:{identifier}:{bucket}"
        reset_after = window_seconds - (int(time.time()) % window_seconds)

        try:
            async with client.pipeline(transaction=True) as pipe:
                pipe.incr(redis_key)
                pipe.expire(redis_key, window_seconds + 1)
                results = await pipe.execute()
            current_count = int(results[0])
        except Exception as exc:
            logger.warning(
                "rate_limit_redis_error_fail_open",
                scope=scope,
                error=str(exc),
            )
            return

        remaining = max(0, limit - current_count)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        response.headers["X-RateLimit-Reset"] = str(reset_after)

        if current_count > limit:
            raise RateLimitError(
                details={"retry_after": reset_after, "scope": scope},
                headers={"Retry-After": str(reset_after)},
            )

    return _dependency

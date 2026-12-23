"""SSE event streaming broker for live support chat (Redis pub/sub + in-memory fallback)."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

from fastapi.responses import StreamingResponse

from app.core.logging import get_logger
from app.core.redis import get_redis

logger = get_logger(__name__)

SSE_HEARTBEAT_SECONDS = 15.0
SSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def support_channel_name(thread_id: uuid.UUID) -> str:
    """Canonical Redis pub/sub channel name for a support thread."""
    return f"support:thread:{thread_id}"


def format_sse_event(event: str, data: dict[str, Any]) -> str:
    """Serialize a named SSE event frame."""
    encoded = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {encoded}\n\n"


def format_sse_heartbeat() -> str:
    """Return a lightweight SSE comment heartbeat to keep proxies/connections alive."""
    return ": heartbeat\n\n"


class SupportEventBroker:
    """Publishes and streams support thread events via Redis pub/sub or in-memory queues."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[tuple[str, dict[str, Any]]]]] = defaultdict(
            set
        )

    def _local_publish(self, channel: str, event: str, data: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(channel, ())):
            try:
                queue.put_nowait((event, data))
            except asyncio.QueueFull:
                logger.warning("support_sse_queue_full", channel=channel)

    async def publish(
        self, thread_id: uuid.UUID, event: str, data: dict[str, Any]
    ) -> None:
        """Publish an event to Redis pub/sub (falling back to in-memory local fan-out)."""
        channel = support_channel_name(thread_id)
        payload = json.dumps({"event": event, "data": data}, ensure_ascii=False, default=str)

        redis_client = get_redis()
        if redis_client is not None:
            try:
                await redis_client.publish(channel, payload)
                # Also fan out locally if any in-process test/fallback subscriber exists.
                if self._subscribers.get(channel):
                    self._local_publish(channel, event, data)
                return
            except Exception as exc:
                logger.warning("support_sse_redis_publish_failed", channel=channel, error=str(exc))

        self._local_publish(channel, event, data)

    async def subscribe(
        self,
        thread_id: uuid.UUID,
        *,
        heartbeat_seconds: float = SSE_HEARTBEAT_SECONDS,
        max_events: int | None = None,
    ) -> AsyncIterator[str]:
        """Yield formatted SSE frames for a thread with heartbeat and clean teardown."""
        channel = support_channel_name(thread_id)
        emitted = 0

        # Emit initial meta frame immediately so clients know stream is live.
        yield format_sse_event("connected", {"thread_id": str(thread_id)})

        redis_client = get_redis()
        if redis_client is not None:
            pubsub = redis_client.pubsub()
            try:
                await pubsub.subscribe(channel)
                loop = asyncio.get_running_loop()
                last_activity = loop.time()
                while max_events is None or emitted < max_events:
                    raw_msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if raw_msg and raw_msg.get("type") == "message":
                        raw_data = raw_msg.get("data")
                        try:
                            parsed = json.loads(raw_data) if isinstance(raw_data, str) else {}
                            ev = str(parsed.get("event") or "message")
                            raw_body = parsed.get("data")
                            body: dict[str, Any] = raw_body if isinstance(raw_body, dict) else {}
                        except Exception:
                            ev, body = "message", {"raw": str(raw_data)}
                        yield format_sse_event(ev, body)
                        emitted += 1
                        last_activity = loop.time()
                    elif loop.time() - last_activity >= heartbeat_seconds:
                        yield format_sse_heartbeat()
                        last_activity = loop.time()
                return
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "support_sse_redis_subscribe_fallback", channel=channel, error=str(exc)
                )
            finally:
                try:
                    await pubsub.unsubscribe(channel)
                    await pubsub.aclose()
                except Exception:
                    pass

        # In-memory asyncio.Queue fallback (dev without Redis / unit tests)
        queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue(maxsize=100)
        self._subscribers[channel].add(queue)
        try:
            while max_events is None or emitted < max_events:
                try:
                    event, data = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                    yield format_sse_event(event, data)
                    emitted += 1
                except TimeoutError:
                    yield format_sse_heartbeat()
        finally:
            self._subscribers[channel].discard(queue)
            if not self._subscribers[channel]:
                self._subscribers.pop(channel, None)


support_broker = SupportEventBroker()


def build_sse_response(stream: AsyncIterator[str]) -> StreamingResponse:
    """Wrap an async SSE frame iterator in a StreamingResponse with anti-buffering headers."""
    return StreamingResponse(
        stream,
        media_type="text/event-stream",
        headers=dict(SSE_HEADERS),
    )

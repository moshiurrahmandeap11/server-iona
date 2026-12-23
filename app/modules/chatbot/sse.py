"""SSE (Server-Sent Events) formatting helpers for chatbot streaming (plan §24 layer 8)."""

from __future__ import annotations

import json
from typing import Any

SSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def format_sse_event(event: str, data: dict[str, Any]) -> str:
    """Format a single SSE frame with JSON payload."""
    payload = json.dumps(data, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {payload}\n\n"


def sse_meta(*, conversation_id: str, message_id: str) -> str:
    return format_sse_event(
        "meta",
        {"conversation_id": conversation_id, "message_id": message_id},
    )


def sse_status(step: str) -> str:
    return format_sse_event("status", {"step": step})


def sse_token(text: str) -> str:
    return format_sse_event("token", {"text": text})


def sse_cards(payload: dict[str, Any]) -> str:
    return format_sse_event("cards", payload)


def sse_done(*, tokens_in: int, tokens_out: int, latency_ms: int) -> str:
    return format_sse_event(
        "done",
        {
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "latency_ms": latency_ms,
        },
    )


def sse_error(*, code: str, message: str) -> str:
    return format_sse_event("error", {"code": code, "message": message})

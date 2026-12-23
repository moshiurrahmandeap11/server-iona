"""Input sanitization, length limits, rate limits, and daily token budget guard."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.logging import get_logger
from app.core.redis import get_redis
from app.modules.chatbot.exceptions import (
    ChatInputInvalidError,
    ChatRateLimitError,
    ChatTokenBudgetExceededError,
)

logger = get_logger(__name__)

MAX_INPUT_LENGTH = 1000
GUEST_RATE_LIMIT_PER_MIN = 10
GUEST_RATE_LIMIT_PER_DAY = 60

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_REPEATED_CHAR_RE = re.compile(r"(.)\1{25,}")
_PROFANITY_PATTERNS = (
    re.compile(r"\b(fuck|shit|bastard|motherfucker)\b", re.IGNORECASE),
)


@dataclass(frozen=True, slots=True)
class InputCheckResult:
    cleaned_text: str
    flags: tuple[str, ...] = field(default_factory=tuple)


def sanitize_and_validate_input(raw_text: str) -> InputCheckResult:
    """Strip control bytes, enforce length <= 1000, and flag spam/profanity."""
    if not isinstance(raw_text, str):
        raise ChatInputInvalidError()

    cleaned = _CONTROL_CHARS_RE.sub("", raw_text).strip()
    if not cleaned:
        raise ChatInputInvalidError("বার্তাটি খালি রাখা যাবে না।")

    if len(cleaned) > MAX_INPUT_LENGTH:
        raise ChatInputInvalidError(
            f"বার্তাটি সর্বোচ্চ {MAX_INPUT_LENGTH} অক্ষরের মধ্যে হতে হবে।",
            details={"max_length": MAX_INPUT_LENGTH, "received": len(cleaned)},
        )

    flags: list[str] = []
    if _REPEATED_CHAR_RE.search(cleaned):
        flags.append("input_spam_repeated_chars")
    if any(pat.search(cleaned) for pat in _PROFANITY_PATTERNS):
        flags.append("input_profanity")

    return InputCheckResult(cleaned_text=cleaned, flags=tuple(flags))


async def check_chat_rate_limit(
    actor_key: str,
    *,
    per_minute: int = GUEST_RATE_LIMIT_PER_MIN,
    per_day: int = GUEST_RATE_LIMIT_PER_DAY,
) -> None:
    """Enforce sliding minute/day Redis rate limits (fails open if Redis unavailable)."""
    client = get_redis()
    if client is None:
        return

    try:
        min_key = f"chat:rl:min:{actor_key}"
        day_key = f"chat:rl:day:{actor_key}"

        min_count = await client.incr(min_key)
        if min_count == 1:
            await client.expire(min_key, 60)
        if min_count > per_minute:
            raise ChatRateLimitError(
                "এক মিনিটে অনেক বেশি বার্তা পাঠানো হয়েছে। অনুগ্রহ করে একটু অপেক্ষা করুন।"
            )

        day_count = await client.incr(day_key)
        if day_count == 1:
            await client.expire(day_key, 86400)
        if day_count > per_day:
            raise ChatRateLimitError(
                "আজকের বার্তা পাঠানোর সীমা শেষ হয়ে গেছে। অনুগ্রহ করে আগামীকাল চেষ্টা করুন।"
            )
    except ChatRateLimitError:
        raise
    except Exception as exc:
        logger.warning("chat_rate_limit_check_failed", error=str(exc))


async def check_and_add_daily_tokens(
    *,
    daily_limit: int,
    tokens_used: int = 0,
) -> int:
    """Track global daily chatbot token consumption in Redis against `chatbot.daily_token_limit`."""
    if daily_limit <= 0:
        return 0
    client = get_redis()
    if client is None:
        return 0

    try:
        key = "chat:tokens:daily"
        if tokens_used > 0:
            total = await client.incrby(key, tokens_used)
            if total == tokens_used:
                await client.expire(key, 86400)
            return int(total)

        raw = await client.get(key)
        current = int(raw) if raw else 0
        if current >= daily_limit:
            raise ChatTokenBudgetExceededError()
        return current
    except ChatTokenBudgetExceededError:
        raise
    except Exception as exc:
        logger.warning("chat_token_budget_check_failed", error=str(exc))
        return 0

"""Identifier generators: RFC 9562 UUIDv7, order numbers, and secure tokens."""

from __future__ import annotations

import os
import secrets
import time
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

DHAKA_TZ = ZoneInfo("Asia/Dhaka")
# Excludes ambiguous characters (0, O, 1, I) for human-readable order numbers
_ORDER_CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def uuid7() -> uuid.UUID:
    """Generate a time-ordered RFC 9562 UUIDv7 using only the Python standard library."""
    timestamp_ms = time.time_ns() // 1_000_000
    rand_bytes = os.urandom(10)

    # 48-bit Unix epoch milliseconds
    ts_bytes = timestamp_ms.to_bytes(6, byteorder="big")
    # 4-bit version (0b0111) + 12-bit rand_a
    rand_a = int.from_bytes(rand_bytes[:2], byteorder="big") & 0x0FFF
    ver_rand_a = ((0x7 << 12) | rand_a).to_bytes(2, byteorder="big")
    # 2-bit variant (0b10) + 62-bit rand_b
    rand_b_int = int.from_bytes(rand_bytes[2:10], byteorder="big") & ((1 << 62) - 1)
    var_rand_b = ((0b10 << 62) | rand_b_int).to_bytes(8, byteorder="big")

    return uuid.UUID(bytes=ts_bytes + ver_rand_a + var_rand_b)


def generate_order_number(now: datetime | None = None) -> str:
    """Generate a unique-style human-readable order number: IONA-YYMMDD-XXXX."""
    ref = (now or datetime.now(DHAKA_TZ)).astimezone(DHAKA_TZ)
    date_part = ref.strftime("%y%m%d")
    suffix = "".join(secrets.choice(_ORDER_CODE_ALPHABET) for _ in range(4))
    return f"IONA-{date_part}-{suffix}"


def generate_token(nbytes: int = 32) -> str:
    """Generate a URL-safe cryptographically secure opaque token."""
    return secrets.token_urlsafe(nbytes)

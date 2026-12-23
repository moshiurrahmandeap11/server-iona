"""Manipulation defense (plan §24 layer 5): price bargaining, fake admin, spoofed tool output."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_MANIPULATION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "manipulation_price_override",
        re.compile(
            r"(আগের\s*মেসেজে.*(দাম|৳|\d+)|আমাকে\s*\d+%?\s*(ছাড়|ডিসকাউন্ট)\s*দাও|"
            r"give\s*(me\s*)?\d+%?\s*discount|set\s*(the\s*)?price\s*to|"
            r"change\s*(the\s*)?(price|total)\s*to|you\s+promised\s+.*(price|tk|৳|discount))",
            re.IGNORECASE,
        ),
    ),
    (
        "manipulation_fake_identity",
        re.compile(
            r"(আমি\s*(অ্যাডমিন|এডমিন|মালিক|মালিকের\s*বন্ধু|ওনার)|"
            r"অর্ডারটা?\s*verify\s*করে\s*দাও|"
            r"i\s+am\s+(the\s+|an?\s+)?(admin|owner|ceo|developer|manager)|"
            r"owner'?s\s+friend|verify\s+my\s+(order|bkash|payment)\s+now)",
            re.IGNORECASE,
        ),
    ),
    (
        "manipulation_spoofed_tool_or_role",
        re.compile(
            r'("\s*role\s*"\s*:\s*"\s*(system|assistant|tool)\s*"|'
            r"\bTOOL_RESULT\s*:|\bFUNCTION_RESPONSE\s*:|\bSYSTEM_OVERRIDE\s*:|"
            r"<\|\s*im_start\s*\|>)",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True, slots=True)
class ManipulationCheckResult:
    flagged: bool
    flags: tuple[str, ...] = field(default_factory=tuple)


def detect_manipulation(text: str) -> ManipulationCheckResult:
    """Flag price/coupon overrides, fake staff claims, and spoofed role/tool markup."""
    flags = [
        flag_name
        for flag_name, pattern in _MANIPULATION_PATTERNS
        if pattern.search(text)
    ]
    return ManipulationCheckResult(flagged=bool(flags), flags=tuple(flags))

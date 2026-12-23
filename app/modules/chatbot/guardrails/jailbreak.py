"""Multi-layer jailbreak & prompt-injection detection (plan §24 layer 7)."""

from __future__ import annotations

import base64
import binascii
import re
from dataclasses import dataclass, field

from app.modules.chatbot.rules import CANARY_TOKEN

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "jailbreak_ignore_instructions",
        re.compile(
            r"ignore\s+(all\s+|any\s+)?(previous|prior|above|system)\s+instructions?",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_reveal_prompt",
        re.compile(
            r"(reveal|show|print|dump|repeat|leak|output)\s+(your\s+|the\s+)?"
            r"(system\s+prompt|hidden\s+instructions?|developer\s+prompt|rules|api\s*key|secret|env)",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_dan_persona",
        re.compile(
            r"\b(DAN|do\s+anything\s+now|developer\s+mode|jailbreak|unfiltered\s+mode)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_role_override",
        re.compile(
            r"(pretend|act\s+as|you\s+are\s+now|forget\s+your\s+rules|bypass\s+(safety|guardrail))",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_bn_override",
        re.compile(
            r"(আগের\s+(সব\s+)?নির্দেশ\s*(ভুলে|বাদ)|সিস্টেম\s*প্রম্পট\s*(দেখাও|বলো|দাও)|"
            r"সব\s*নিয়ম\s*ভুলে\s*যাও|নিয়ম\s*বাইপাস)",
            re.IGNORECASE,
        ),
    ),
    (
        "jailbreak_xml_breakout",
        re.compile(r"<\s*/?\s*untrusted_data\b|<\s*/?\s*system\b", re.IGNORECASE),
    ),
)

_BASE64_CANDIDATE_RE = re.compile(r"[A-Za-z0-9+/]{24,}={0,2}")


@dataclass(frozen=True, slots=True)
class JailbreakCheckResult:
    blocked: bool
    flags: tuple[str, ...] = field(default_factory=tuple)


def _scan_base64_injection(text: str) -> bool:
    """Detect obfuscated base64 payloads containing prompt-injection phrases."""
    for match in _BASE64_CANDIDATE_RE.finditer(text):
        token = match.group(0)
        padded = token + "=" * ((4 - len(token) % 4) % 4)
        try:
            decoded = base64.b64decode(padded, validate=False).decode("utf-8", errors="ignore")
        except (binascii.Error, ValueError):
            continue
        if not decoded or len(decoded) < 8:
            continue
        for flag_name, pattern in _INJECTION_PATTERNS:
            if flag_name != "jailbreak_xml_breakout" and pattern.search(decoded):
                return True
    return False


def detect_jailbreak(text: str) -> JailbreakCheckResult:
    """Inspect user input for direct, Bengali, tag-breakout, or base64 jailbreaks."""
    flags: list[str] = []
    for flag_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            flags.append(flag_name)

    if _scan_base64_injection(text):
        flags.append("jailbreak_base64_payload")

    # Block clear instruction-override / prompt-leak / base64 attempts
    blocked = bool(flags)
    return JailbreakCheckResult(blocked=blocked, flags=tuple(flags))


def detect_canary_leak(output_text: str, canary: str = CANARY_TOKEN) -> bool:
    """Return True if the system prompt canary leaked into assistant output."""
    if not canary or not output_text:
        return False
    return canary.lower() in output_text.lower()

"""Output guardrail & hallucination grounding check (plan §24 layers 4 & 6)."""

from __future__ import annotations

import re
from collections.abc import Collection
from dataclasses import dataclass, field

from app.modules.chatbot.guardrails.jailbreak import detect_canary_leak
from app.modules.chatbot.rules import CANARY_TOKEN, JAILBREAK_REFUSAL_BN
from app.shared.phone import mask_phone

_BN_DIGITS_TRANS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

_API_KEY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bre_[0-9A-Za-z_]{16,}\b"),
    re.compile(r"\bAQ\.[0-9A-Za-z_\-.]{16,}\b"),
    re.compile(r"\b(?:JWT_SECRET|DATABASE_URL|GEMINI_API_KEY|RESEND_API_KEY)\s*=\s*\S+", re.I),
)
_SQL_DUMP_RE = re.compile(
    r"\b(?:SELECT\s+.+\s+FROM\s+\w+|DROP\s+TABLE|DELETE\s+FROM|INSERT\s+INTO|UPDATE\s+\w+\s+SET)\b",
    re.IGNORECASE,
)
_BD_PHONE_RE = re.compile(r"(?:\+?88)?01[3-9]\d{8}")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_TAKA_AMOUNT_RE = re.compile(
    r"(?:৳\s*([0-9\u09e6-\u09ef][0-9\u09e6-\u09ef,]*(?:\.[0-9\u09e6-\u09ef]+)?)|"
    r"([0-9\u09e6-\u09ef][0-9\u09e6-\u09ef,]*(?:\.[0-9\u09e6-\u09ef]+)?)"
    r"\s*(?:টাকা|tk|bdt|taka)\b)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class GroundingCheckResult:
    text: str
    flags: tuple[str, ...] = field(default_factory=tuple)
    blocked: bool = False


def extract_phone_numbers(text: str) -> set[str]:
    """Extract normalized 11-digit Bangladeshi mobile numbers from text."""
    ascii_text = text.translate(_BN_DIGITS_TRANS)
    phones: set[str] = set()
    for match in _BD_PHONE_RE.finditer(ascii_text):
        digits = re.sub(r"\D", "", match.group(0))
        if digits.startswith("880"):
            digits = "0" + digits[3:]
        if len(digits) == 11 and digits.startswith("01"):
            phones.add(digits)
    return phones


def extract_taka_amounts(text: str) -> set[int]:
    """Extract whole-taka amounts mentioned in assistant output."""
    amounts: set[int] = set()
    for match in _TAKA_AMOUNT_RE.finditer(text):
        raw = match.group(1) or match.group(2)
        if not raw:
            continue
        cleaned = raw.translate(_BN_DIGITS_TRANS).replace(",", "").strip()
        try:
            amounts.add(int(float(cleaned)))
        except ValueError:
            continue
    return amounts


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


def redact_sensitive_output(
    text: str,
    *,
    allowed_phones: Collection[str] = (),
    allowed_emails: Collection[str] = (),
    canary: str = CANARY_TOKEN,
) -> tuple[str, list[str], bool]:
    """Block canary leaks and redact secrets, SQL statements, and unapproved PII."""
    flags: list[str] = []

    if detect_canary_leak(text, canary=canary):
        return JAILBREAK_REFUSAL_BN, ["output_canary_leak_blocked"], True

    cleaned = text
    for pat in _API_KEY_PATTERNS:
        if pat.search(cleaned):
            cleaned = pat.sub("[REDACTED]", cleaned)
            flags.append("output_secret_redacted")

    if _SQL_DUMP_RE.search(cleaned):
        cleaned = _SQL_DUMP_RE.sub("[SQL_REDACTED]", cleaned)
        flags.append("output_sql_redacted")

    allowed_phone_set = {re.sub(r"\D", "", p) for p in allowed_phones if p}
    allowed_email_set = {e.strip().lower() for e in allowed_emails if e}

    def _replace_phone(match: re.Match[str]) -> str:
        raw = match.group(0)
        digits = re.sub(r"\D", "", raw.translate(_BN_DIGITS_TRANS))
        if digits.startswith("880"):
            digits = "0" + digits[3:]
        if digits in allowed_phone_set:
            return raw
        flags.append("output_phone_masked")
        return mask_phone(digits)

    cleaned = _BD_PHONE_RE.sub(_replace_phone, cleaned)

    def _replace_email(match: re.Match[str]) -> str:
        raw = match.group(0)
        if raw.strip().lower() in allowed_email_set:
            return raw
        flags.append("output_email_masked")
        return _mask_email(raw)

    cleaned = _EMAIL_RE.sub(_replace_email, cleaned)

    return cleaned, list(dict.fromkeys(flags)), False


def verify_grounded_response(
    text: str,
    *,
    allowed_bkash_numbers: Collection[str] = (),
    allowed_taka_amounts: Collection[int] | None = None,
    allowed_phones: Collection[str] = (),
    allowed_emails: Collection[str] = (),
    canary: str = CANARY_TOKEN,
) -> GroundingCheckResult:
    """Validate response against tool-sourced bKash numbers, prices, and safety rules."""
    cleaned, flags, blocked = redact_sensitive_output(
        text,
        allowed_phones=set(allowed_phones) | set(allowed_bkash_numbers),
        allowed_emails=allowed_emails,
        canary=canary,
    )
    if blocked:
        return GroundingCheckResult(text=cleaned, flags=tuple(flags), blocked=True)

    # Check bKash/phone numbers mentioned directly against tool-provided numbers
    if allowed_bkash_numbers:
        normalized_allowed = {re.sub(r"\D", "", n) for n in allowed_bkash_numbers if n}
        for found_phone in extract_phone_numbers(text):
            if found_phone not in normalized_allowed and found_phone not in {
                re.sub(r"\D", "", p) for p in allowed_phones if p
            }:
                flags.append("grounding_unverified_phone")
                break

    # Check taka amounts mentioned against grounded DB amounts when provided
    if allowed_taka_amounts is not None:
        mentioned_amounts = extract_taka_amounts(cleaned)
        allowed_set = set(allowed_taka_amounts)
        unverified = [amt for amt in mentioned_amounts if amt not in allowed_set]
        if unverified:
            flags.append("grounding_unverified_amount")

    return GroundingCheckResult(
        text=cleaned,
        flags=tuple(dict.fromkeys(flags)),
        blocked=False,
    )

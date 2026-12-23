"""English and Unicode-safe slug generation."""

from __future__ import annotations

import re
import unicodedata

_ASCII_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_WHITESPACE_DASH_RE = re.compile(r"[-\s_]+", flags=re.UNICODE)


def _keep_unicode_char(ch: str) -> bool:
    """Keep letters, digits, combining marks (e.g. Bengali vowel signs), spaces, and hyphens."""
    if ch in (" ", "-", "_"):
        return True
    return unicodedata.category(ch)[0] in ("L", "N", "M")


def slugify(text: str, *, allow_unicode: bool = False, max_length: int = 120) -> str:
    """Convert text into a URL-safe slug.

    With `allow_unicode=False`, transliterates accented Latin characters to ASCII.
    With `allow_unicode=True`, preserves Unicode word characters (e.g., Bengali).
    """
    value = (text or "").strip()
    if not value:
        return ""

    if allow_unicode:
        value = unicodedata.normalize("NFC", value).lower()
        value = "".join(ch for ch in value if _keep_unicode_char(ch))
        value = _WHITESPACE_DASH_RE.sub("-", value).strip("-")
    else:
        value = (
            unicodedata.normalize("NFKD", value)
            .encode("ascii", "ignore")
            .decode("ascii")
            .lower()
        )
        value = _ASCII_NON_ALNUM_RE.sub("-", value).strip("-")

    if max_length > 0 and len(value) > max_length:
        value = value[:max_length].rstrip("-")
    return value

"""Business logic and Redis-cached accessors for site settings."""

from __future__ import annotations

import json
import re
import uuid
from copy import deepcopy
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.redis import get_redis
from app.modules.settings.defaults import (
    ALLOWED_BKASH_ACCOUNT_TYPES,
    BOOL_SETTING_KEYS,
    CACHE_KEY_ALL,
    CACHE_TTL_SECONDS,
    DEFAULT_SETTINGS,
    EMAIL_SETTING_KEYS,
    INT_SETTING_KEYS,
    PHONE_SETTING_KEYS,
    PUBLIC_SETTING_KEYS,
)
from app.modules.settings.exceptions import InvalidSettingKeyError, InvalidSettingValueError
from app.modules.settings.repository import SettingsRepository
from app.modules.settings.schemas import (
    AdminSettingsResponse,
    BkashConfig,
    SettingItemRead,
)
from app.shared.phone import normalize_bd_phone

logger = get_logger(__name__)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_repo = SettingsRepository()


def _merge_with_defaults(overrides: dict[str, Any]) -> dict[str, Any]:
    merged = deepcopy(DEFAULT_SETTINGS)
    for key, value in overrides.items():
        merged[key] = value
    return merged


def _validate_setting_value(key: str, value: Any) -> Any:
    if key not in DEFAULT_SETTINGS:
        raise InvalidSettingKeyError(
            f"অজানা সেটিং কী: '{key}'।",
            details={"key": key},
        )

    if key in BOOL_SETTING_KEYS:
        if not isinstance(value, bool):
            raise InvalidSettingValueError(
                f"'{key}' সেটিংয়ের মান অবশ্যই true বা false হতে হবে।",
                details={"key": key},
            )
        return value

    if key in INT_SETTING_KEYS:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise InvalidSettingValueError(
                f"'{key}' সেটিংয়ের মান অবশ্যই অঋণাত্মক পূর্ণসংখ্যা হতে হবে।",
                details={"key": key},
            )
        return value

    if key in PHONE_SETTING_KEYS:
        if not isinstance(value, str):
            raise InvalidSettingValueError(
                f"'{key}' সেটিংয়ে একটি সঠিক বাংলাদেশি মোবাইল নম্বর দিন।",
                details={"key": key},
            )
        try:
            return normalize_bd_phone(value)
        except ValueError as exc:
            raise InvalidSettingValueError(
                str(exc),
                details={"key": key},
            ) from exc

    if key == "payment.bkash.account_type":
        if not isinstance(value, str) or value.strip().lower() not in ALLOWED_BKASH_ACCOUNT_TYPES:
            raise InvalidSettingValueError(
                "বিকাশ অ্যাকাউন্টের ধরন অবশ্যই personal, merchant অথবা agent হতে হবে।",
                details={"key": key, "allowed": sorted(ALLOWED_BKASH_ACCOUNT_TYPES)},
            )
        return value.strip().lower()

    if key in EMAIL_SETTING_KEYS:
        if not isinstance(value, str):
            raise InvalidSettingValueError(
                f"'{key}' সেটিংয়ে একটি সঠিক ইমেইল ঠিকানা দিন।",
                details={"key": key},
            )
        cleaned = value.strip()
        if cleaned and not _EMAIL_RE.match(cleaned):
            raise InvalidSettingValueError(
                f"'{key}' সেটিংয়ের ইমেইল ঠিকানাটি সঠিক নয়।",
                details={"key": key},
            )
        return cleaned

    if key == "store.social":
        if not isinstance(value, dict):
            raise InvalidSettingValueError(
                "'store.social' সেটিং অবশ্যই একটি অবজেক্ট হতে হবে।",
                details={"key": key},
            )
        return {str(k): str(v) if v is not None else "" for k, v in value.items()}

    if not isinstance(value, str):
        raise InvalidSettingValueError(
            f"'{key}' সেটিংয়ের মান অবশ্যই টেক্সট হতে হবে।",
            details={"key": key},
        )
    return value.strip()


async def _read_settings_cache() -> dict[str, Any] | None:
    client = get_redis()
    if client is None:
        return None
    try:
        raw = await client.get(CACHE_KEY_ALL)
        if not raw:
            return None
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return _merge_with_defaults(parsed)
    except Exception as exc:
        logger.warning("settings_cache_read_failed", error=str(exc))
    return None


async def _write_settings_cache(data: dict[str, Any]) -> None:
    client = get_redis()
    if client is None:
        return
    try:
        await client.set(CACHE_KEY_ALL, json.dumps(data, ensure_ascii=False), ex=CACHE_TTL_SECONDS)
    except Exception as exc:
        logger.warning("settings_cache_write_failed", error=str(exc))


async def invalidate_settings_cache() -> None:
    """Remove cached site settings from Redis (fails gracefully if Redis is unavailable)."""
    client = get_redis()
    if client is None:
        return
    try:
        await client.delete(CACHE_KEY_ALL)
    except Exception as exc:
        logger.warning("settings_cache_invalidate_failed", error=str(exc))


async def get_all_settings(
    session: AsyncSession,
    *,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Return merged default + DB settings, using Redis cache when available."""
    if use_cache:
        cached = await _read_settings_cache()
        if cached is not None:
            return cached

    rows = await _repo.list_all(session)
    overrides = {row.key: row.value for row in rows}
    merged = _merge_with_defaults(overrides)

    if use_cache:
        await _write_settings_cache(merged)
    return merged


async def get_public_settings(session: AsyncSession) -> dict[str, Any]:
    """Return only explicitly allowlisted public settings."""
    all_settings = await get_all_settings(session, use_cache=True)
    return {key: all_settings[key] for key in sorted(PUBLIC_SETTING_KEYS) if key in all_settings}


async def get_setting(
    session: AsyncSession,
    key: str,
    default: Any = None,
) -> Any:
    """Convenience helper to fetch a single setting value with fallback."""
    all_settings = await get_all_settings(session, use_cache=True)
    if key in all_settings:
        return all_settings[key]
    if default is not None:
        return default
    return deepcopy(DEFAULT_SETTINGS.get(key))


async def get_bkash_config(session: AsyncSession) -> BkashConfig:
    """Return typed bKash Personal payment configuration."""
    all_settings = await get_all_settings(session, use_cache=True)
    return BkashConfig(
        enabled=bool(all_settings.get("payment.bkash.enabled", True)),
        number=str(all_settings.get("payment.bkash.number", "")),
        account_type=str(all_settings.get("payment.bkash.account_type", "personal")),
        instructions_bn=str(all_settings.get("payment.bkash.instructions_bn", "")),
        instructions_en=str(all_settings.get("payment.bkash.instructions_en", "")),
    )


async def list_admin_settings(session: AsyncSession) -> AdminSettingsResponse:
    """Return all settings plus DB row metadata for admin management."""
    rows = await _repo.list_all(session)
    by_key = {row.key: row for row in rows}
    merged = _merge_with_defaults({row.key: row.value for row in rows})

    items: list[SettingItemRead] = []
    for key in sorted(merged.keys()):
        row = by_key.get(key)
        items.append(
            SettingItemRead(
                key=key,
                value=merged[key],
                updated_by=row.updated_by if row is not None else None,
                updated_at=row.updated_at if row is not None else None,
            )
        )
    return AdminSettingsResponse(settings=merged, items=items)


async def update_settings(
    session: AsyncSession,
    updates: dict[str, Any],
    *,
    updated_by: uuid.UUID | None = None,
) -> AdminSettingsResponse:
    """Validate, persist, commit, and invalidate cached site settings."""
    validated: dict[str, Any] = {}
    for key, raw_value in updates.items():
        validated[key] = _validate_setting_value(key, raw_value)

    await _repo.upsert_many(session, validated, updated_by=updated_by)
    await session.commit()
    await invalidate_settings_cache()
    return await list_admin_settings(session)

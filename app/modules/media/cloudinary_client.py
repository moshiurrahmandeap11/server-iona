"""Async wrapper around Cloudinary uploader SDK and transformation URL builder."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from io import BytesIO
from typing import Any
from urllib.parse import quote

import cloudinary
import cloudinary.uploader

from app.core.config import settings
from app.core.logging import get_logger
from app.modules.media.exceptions import (
    CloudinaryNotConfiguredError,
    MediaDeleteError,
    MediaUploadError,
)

logger = get_logger(__name__)

# Responsive Cloudinary widths with automatic format & quality optimization.
TRANSFORMATION_PRESETS: dict[str, str] = {
    "thumb": "c_limit,w_300,f_auto,q_auto",
    "medium": "c_limit,w_800,f_auto,q_auto",
    "large": "c_limit,w_1600,f_auto,q_auto",
}


@dataclass(frozen=True, slots=True)
class CloudinaryUploadResult:
    """Normalized Cloudinary upload response."""

    public_id: str
    url: str
    secure_url: str
    format: str
    bytes: int
    width: int
    height: int


def build_variant_urls(
    public_id: str,
    *,
    cloud_name: str | None = None,
    secure_url: str | None = None,
) -> dict[str, str]:
    """Build responsive Cloudinary URLs (`thumb`, `medium`, `large`) with `f_auto,q_auto`."""
    # Prefer inserting transformations directly into an existing Cloudinary delivery URL
    # so URLs stay valid even when cloud_name changes or in tests.
    if secure_url and "/image/upload/" in secure_url:
        prefix, suffix = secure_url.split("/image/upload/", 1)
        return {
            name: f"{prefix}/image/upload/{transform}/{suffix}"
            for name, transform in TRANSFORMATION_PRESETS.items()
        }

    resolved_cloud = (cloud_name or settings.CLOUDINARY_CLOUD_NAME or "").strip()
    if resolved_cloud:
        encoded_id = quote(public_id.lstrip("/"), safe="/")
        return {
            name: f"https://res.cloudinary.com/{resolved_cloud}/image/upload/{transform}/{encoded_id}"
            for name, transform in TRANSFORMATION_PRESETS.items()
        }

    fallback = secure_url or public_id
    return {name: fallback for name in TRANSFORMATION_PRESETS}


class CloudinaryClient:
    """Thin async adapter over the synchronous Cloudinary Python SDK."""

    def __init__(
        self,
        *,
        cloud_name: str | None = None,
        api_key: str | None = None,
        api_secret: str | None = None,
    ) -> None:
        self._cloud_name = cloud_name if cloud_name is not None else settings.CLOUDINARY_CLOUD_NAME
        self._api_key = api_key if api_key is not None else settings.CLOUDINARY_API_KEY
        self._api_secret = api_secret if api_secret is not None else settings.CLOUDINARY_API_SECRET

    def _ensure_configured(self) -> None:
        if not (self._cloud_name and self._api_key and self._api_secret):
            raise CloudinaryNotConfiguredError()
        cloudinary.config(
            cloud_name=self._cloud_name,
            api_key=self._api_key,
            api_secret=self._api_secret,
            secure=True,
        )

    def _upload_sync(
        self,
        data: bytes,
        *,
        folder: str,
        public_id: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        self._ensure_configured()
        options: dict[str, Any] = {
            "folder": folder,
            "resource_type": "image",
            "overwrite": False,
            "unique_filename": True,
            "use_filename": False,
        }
        if public_id:
            options["public_id"] = public_id
        if tags:
            options["tags"] = tags
        return cloudinary.uploader.upload(BytesIO(data), **options)

    def _destroy_sync(self, public_id: str) -> dict[str, Any]:
        self._ensure_configured()
        return cloudinary.uploader.destroy(
            public_id,
            resource_type="image",
            invalidate=True,
        )

    async def upload_image(
        self,
        data: bytes,
        *,
        folder: str,
        public_id: str | None = None,
        tags: list[str] | None = None,
    ) -> CloudinaryUploadResult:
        """Upload validated image bytes to Cloudinary off the event loop."""
        self._ensure_configured()
        try:
            result = await asyncio.to_thread(
                self._upload_sync,
                data,
                folder=folder,
                public_id=public_id,
                tags=tags,
            )
        except CloudinaryNotConfiguredError:
            raise
        except Exception as exc:
            logger.exception("cloudinary_upload_failed", folder=folder, error=str(exc))
            raise MediaUploadError(details={"reason": str(exc)}) from exc

        uploaded_public_id = str(result.get("public_id") or "")
        secure_url = str(result.get("secure_url") or "")
        url = str(result.get("url") or secure_url)
        if not uploaded_public_id or not secure_url:
            raise MediaUploadError(
                details={"reason": "Cloudinary response missing public_id or secure_url"}
            )

        return CloudinaryUploadResult(
            public_id=uploaded_public_id,
            url=url,
            secure_url=secure_url,
            format=str(result.get("format") or "").lower(),
            bytes=int(result.get("bytes") or len(data)),
            width=int(result.get("width") or 0),
            height=int(result.get("height") or 0),
        )

    async def destroy_image(self, public_id: str) -> bool:
        """Delete an image from Cloudinary off the event loop.

        Returns True when destroyed or already absent ('not found').
        """
        self._ensure_configured()
        try:
            result = await asyncio.to_thread(self._destroy_sync, public_id)
        except CloudinaryNotConfiguredError:
            raise
        except Exception as exc:
            logger.exception("cloudinary_destroy_failed", public_id=public_id, error=str(exc))
            raise MediaDeleteError(details={"reason": str(exc)}) from exc

        outcome = str(result.get("result") or "").lower()
        if outcome in {"ok", "not found"}:
            return True
        logger.warning("cloudinary_destroy_unexpected_result", public_id=public_id, outcome=outcome)
        raise MediaDeleteError(details={"result": outcome})

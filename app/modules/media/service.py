"""Business logic for media validation, Cloudinary upload, listing, and safe deletion."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from io import BytesIO

from PIL import Image, UnidentifiedImageError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.modules.media.cloudinary_client import CloudinaryClient
from app.modules.media.exceptions import (
    ImageTooLargeError,
    InvalidImageError,
    InvalidMediaFolderError,
    MediaInUseError,
    MediaNotFoundError,
)
from app.modules.media.models import MediaFile, MediaFolder
from app.modules.media.repository import MediaRepository
from app.modules.media.schemas import MediaFileResponse
from app.shared.pagination import Page

logger = get_logger(__name__)

MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_DIMENSION = 10_000  # Guard against decompression bombs

# Pillow format name -> (normalized extension, MIME type)
ALLOWED_IMAGE_FORMATS: dict[str, tuple[str, str]] = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}

_ALLOWED_FOLDERS: frozenset[str] = frozenset(folder.value for folder in MediaFolder)

# Cross-module callback signature returning a descriptive usage label if referenced, else None.
MediaReferenceChecker = Callable[[AsyncSession, uuid.UUID], Awaitable[str | None]]
_reference_checkers: list[MediaReferenceChecker] = []


def register_media_reference_checker(checker: MediaReferenceChecker) -> None:
    """Register a callback preventing deletion of media referenced by another module."""
    if checker not in _reference_checkers:
        _reference_checkers.append(checker)


def unregister_media_reference_checker(checker: MediaReferenceChecker) -> None:
    """Remove a previously registered reference checker."""
    if checker in _reference_checkers:
        _reference_checkers.remove(checker)


def clear_media_reference_checkers() -> None:
    """Clear all registered reference checkers (mainly for tests)."""
    _reference_checkers.clear()


@dataclass(frozen=True, slots=True)
class ValidatedImage:
    """Result of validating uploaded image bytes via Pillow."""

    format: str
    mime_type: str
    width: int
    height: int
    size_bytes: int


def validate_image_bytes(
    data: bytes,
    *,
    max_size_bytes: int = MAX_IMAGE_SIZE_BYTES,
) -> ValidatedImage:
    """Validate real image content using Pillow.

    Rejects empty payloads, files larger than 5 MB, spoofed extensions, corrupted streams,
    and formats outside JPEG/PNG/WEBP.
    """
    if not data:
        raise InvalidImageError("ছবির ফাইলটি খালি। অনুগ্রহ করে একটি বৈধ ছবি নির্বাচন করুন।")
    size_bytes = len(data)
    if size_bytes > max_size_bytes:
        raise ImageTooLargeError(details={"max_bytes": max_size_bytes, "size_bytes": size_bytes})

    try:
        # Step 1: verify file integrity and real format (catches spoofed/corrupt bytes)
        with Image.open(BytesIO(data)) as img:
            detected_format = (img.format or "").upper()
            if detected_format not in ALLOWED_IMAGE_FORMATS:
                raise InvalidImageError(
                    details={"detected_format": detected_format or "unknown"}
                )
            img.verify()

        # Step 2: re-open after verify() to read reliable dimensions
        with Image.open(BytesIO(data)) as img:
            width, height = img.size
            if (
                width <= 0
                or height <= 0
                or width > MAX_IMAGE_DIMENSION
                or height > MAX_IMAGE_DIMENSION
            ):
                raise InvalidImageError(
                    "ছবির মাপ অনুমোদিত সীমার বাইরে।",
                    details={"width": width, "height": height},
                )
            # Force decoding pixel headers/data to catch truncated payloads
            img.load()
    except InvalidImageError:
        raise
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise InvalidImageError(details={"reason": str(exc)}) from exc

    norm_format, mime_type = ALLOWED_IMAGE_FORMATS[detected_format]
    return ValidatedImage(
        format=norm_format,
        mime_type=mime_type,
        width=width,
        height=height,
        size_bytes=size_bytes,
    )


def normalize_folder(folder: str | MediaFolder) -> str:
    """Validate and normalize a Cloudinary folder path."""
    value = folder.value if isinstance(folder, MediaFolder) else str(folder).strip().strip("/")
    if value not in _ALLOWED_FOLDERS:
        raise InvalidMediaFolderError(
            details={"folder": value, "allowed": sorted(_ALLOWED_FOLDERS)}
        )
    return value


class MediaService:
    """Orchestrates image validation, Cloudinary persistence, and DB metadata management."""

    def __init__(
        self,
        *,
        repository: MediaRepository | None = None,
        cloudinary_client: CloudinaryClient | None = None,
        reference_checkers: Sequence[MediaReferenceChecker] | None = None,
    ) -> None:
        self.repository = repository or MediaRepository()
        self.cloudinary_client = cloudinary_client or CloudinaryClient()
        self._explicit_checkers = reference_checkers

    def _get_checkers(self) -> Sequence[MediaReferenceChecker]:
        if self._explicit_checkers is not None:
            return self._explicit_checkers
        return _reference_checkers

    async def upload_image(
        self,
        session: AsyncSession,
        *,
        data: bytes,
        folder: str | MediaFolder,
        alt_text: str | None = None,
        uploaded_by: uuid.UUID | None = None,
    ) -> MediaFileResponse:
        """Validate image content, upload to Cloudinary, and persist metadata row."""
        normalized_folder = normalize_folder(folder)
        validated = await asyncio.to_thread(validate_image_bytes, data)

        upload_result = await self.cloudinary_client.upload_image(
            data,
            folder=normalized_folder,
        )

        cleaned_alt = alt_text.strip()[:255] if alt_text and alt_text.strip() else None
        media = MediaFile(
            provider="cloudinary",
            public_id=upload_result.public_id,
            url=upload_result.url,
            secure_url=upload_result.secure_url,
            format=upload_result.format or validated.format,
            mime_type=validated.mime_type,
            size_bytes=upload_result.bytes or validated.size_bytes,
            width=upload_result.width or validated.width,
            height=upload_result.height or validated.height,
            alt_text=cleaned_alt,
            folder=normalized_folder,
            uploaded_by=uploaded_by,
        )
        try:
            saved = await self.repository.create(session, media)
            await session.commit()
        except Exception:
            await session.rollback()
            # Best-effort cleanup of orphaned Cloudinary object
            try:
                await self.cloudinary_client.destroy_image(upload_result.public_id)
            except Exception as cleanup_exc:
                logger.warning(
                    "cloudinary_orphan_cleanup_failed",
                    public_id=upload_result.public_id,
                    error=str(cleanup_exc),
                )
            raise

        return MediaFileResponse.from_model(saved)

    async def list_media(
        self,
        session: AsyncSession,
        *,
        folder: str | None = None,
        q: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> Page[MediaFileResponse]:
        """Return a paginated list of uploaded media files."""
        normalized_folder = normalize_folder(folder) if folder else None
        offset = (page - 1) * page_size
        items, total = await self.repository.list_media(
            session,
            folder=normalized_folder,
            search=q,
            offset=offset,
            limit=page_size,
        )
        return Page.create(
            items=[MediaFileResponse.from_model(item) for item in items],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def get_by_id(self, session: AsyncSession, media_id: uuid.UUID) -> MediaFile | None:
        """Fetch raw media row for other modules."""
        return await self.repository.get_by_id(session, media_id)

    async def get_by_ids(
        self, session: AsyncSession, media_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, MediaFile]:
        """Fetch multiple media rows keyed by UUID for other modules."""
        rows = await self.repository.get_by_ids(session, media_ids)
        return {row.id: row for row in rows}

    async def delete_media(self, session: AsyncSession, media_id: uuid.UUID) -> None:
        """Safely delete a media file if it is not referenced by any module."""
        media = await self.repository.get_by_id(session, media_id)
        if media is None:
            raise MediaNotFoundError()

        for checker in self._get_checkers():
            reason = await checker(session, media_id)
            if reason:
                raise MediaInUseError(
                    details={"media_id": str(media_id), "used_by": reason}
                )

        # Remove from Cloudinary first so we don't lose track of orphaned cloud assets.
        await self.cloudinary_client.destroy_image(media.public_id)
        await self.repository.delete(session, media)
        await session.commit()

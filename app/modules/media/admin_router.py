"""Admin API routes for Cloudinary media management."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.core.permissions import CurrentUser, require_permission
from app.modules.media.exceptions import ImageTooLargeError
from app.modules.media.models import MediaFolder
from app.modules.media.schemas import MediaFileResponse
from app.modules.media.service import MAX_IMAGE_SIZE_BYTES, MediaService
from app.shared.pagination import Page
from app.shared.schemas import MessageResponse

admin_router = APIRouter(prefix="/admin/media", tags=["admin:media"])


def get_media_service() -> MediaService:
    """Dependency provider for MediaService (easy to override in tests)."""
    return MediaService()


@admin_router.post(
    "",
    response_model=MediaFileResponse,
    status_code=status.HTTP_201_CREATED,
    operation_id="admin_upload_media",
    summary="Upload an image to Cloudinary",
)
async def upload_media(
    file: UploadFile = File(...),
    folder: MediaFolder = Form(default=MediaFolder.PRODUCTS),
    alt_text: str | None = Form(default=None, max_length=255),
    session: AsyncSession = Depends(get_session),
    current_user: CurrentUser = Depends(require_permission("media:upload")),
    service: MediaService = Depends(get_media_service),
) -> MediaFileResponse:
    """Validate and upload an image (JPEG/PNG/WEBP, max 5 MB) to Cloudinary."""
    # Read up to limit + 1 bytes to reject oversized payloads without buffering unbounded memory.
    data = await file.read(MAX_IMAGE_SIZE_BYTES + 1)
    if len(data) > MAX_IMAGE_SIZE_BYTES:
        raise ImageTooLargeError(details={"max_bytes": MAX_IMAGE_SIZE_BYTES})
    return await service.upload_image(
        session,
        data=data,
        folder=folder,
        alt_text=alt_text,
        uploaded_by=current_user.id,
    )


@admin_router.get(
    "",
    response_model=Page[MediaFileResponse],
    operation_id="admin_list_media",
    summary="List uploaded media files",
)
async def list_media(
    folder: MediaFolder | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("media:upload")),
    service: MediaService = Depends(get_media_service),
) -> Page[MediaFileResponse]:
    """Return paginated media library assets with optional folder and search filters."""
    return await service.list_media(
        session,
        folder=folder.value if folder else None,
        q=q,
        page=page,
        page_size=page_size,
    )


@admin_router.delete(
    "/{media_id}",
    response_model=MessageResponse,
    operation_id="admin_delete_media",
    summary="Delete a media file",
)
async def delete_media(
    media_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    _current_user: CurrentUser = Depends(require_permission("media:delete")),
    service: MediaService = Depends(get_media_service),
) -> MessageResponse:
    """Delete an unreferenced media file from Cloudinary and the database."""
    await service.delete_media(session, media_id)
    return MessageResponse(message="ছবিটি সফলভাবে মুছে ফেলা হয়েছে।")

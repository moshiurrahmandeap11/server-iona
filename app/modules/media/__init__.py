"""Media module (Cloudinary-backed image storage)."""

from app.modules.media.cloudinary_client import (
    CloudinaryClient,
    CloudinaryUploadResult,
    build_variant_urls,
)
from app.modules.media.models import MediaFile, MediaFolder
from app.modules.media.schemas import MediaFileResponse, MediaSummary, MediaVariants
from app.modules.media.service import (
    ALLOWED_IMAGE_FORMATS,
    MAX_IMAGE_SIZE_BYTES,
    MediaReferenceChecker,
    MediaService,
    ValidatedImage,
    clear_media_reference_checkers,
    register_media_reference_checker,
    unregister_media_reference_checker,
    validate_image_bytes,
)

__all__ = [
    "ALLOWED_IMAGE_FORMATS",
    "MAX_IMAGE_SIZE_BYTES",
    "CloudinaryClient",
    "CloudinaryUploadResult",
    "MediaFile",
    "MediaFileResponse",
    "MediaFolder",
    "MediaReferenceChecker",
    "MediaService",
    "MediaSummary",
    "MediaVariants",
    "ValidatedImage",
    "build_variant_urls",
    "clear_media_reference_checkers",
    "register_media_reference_checker",
    "unregister_media_reference_checker",
    "validate_image_bytes",
]

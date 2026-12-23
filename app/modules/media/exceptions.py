"""Domain exceptions for the media module (Bengali messages, English codes)."""

from __future__ import annotations

from app.core.exceptions import (
    ConflictError,
    ExternalServiceError,
    NotFoundError,
    ServiceUnavailableError,
    ValidationError,
)


class MediaNotFoundError(NotFoundError):
    default_code = "MEDIA_NOT_FOUND"
    default_message = "অনুরোধকৃত মিডিয়া ফাইলটি পাওয়া যায়নি।"


class InvalidImageError(ValidationError):
    default_code = "INVALID_IMAGE"
    default_message = "সঠিক ছবি আপলোড করুন। শুধু JPEG, PNG বা WEBP ফরম্যাট অনুমোদিত।"


class ImageTooLargeError(ValidationError):
    default_code = "IMAGE_TOO_LARGE"
    default_message = "ছবির আকার সর্বোচ্চ ৫ মেগাবাইটের মধ্যে হতে হবে।"


class InvalidMediaFolderError(ValidationError):
    default_code = "INVALID_MEDIA_FOLDER"
    default_message = "অনুমোদিত ফোল্ডার নির্বাচন করুন (iona/products, iona/categories, iona/reviews)।"


class MediaInUseError(ConflictError):
    default_code = "MEDIA_IN_USE"
    default_message = "এই ছবিটি অন্য পণ্য বা ক্যাটাগরিতে ব্যবহৃত হচ্ছে, তাই মুছে ফেলা যাবে না।"


class CloudinaryNotConfiguredError(ServiceUnavailableError):
    default_code = "MEDIA_STORAGE_NOT_CONFIGURED"
    default_message = "ছবি আপলোড সেবা বর্তমানে কনফিগার করা হয়নি।"


class MediaUploadError(ExternalServiceError):
    default_code = "MEDIA_UPLOAD_FAILED"
    default_message = "ছবি আপলোড করা যায়নি। অনুগ্রহ করে কিছুক্ষণ পর আবার চেষ্টা করুন।"


class MediaDeleteError(ExternalServiceError):
    default_code = "MEDIA_DELETE_FAILED"
    default_message = "ক্লাউড স্টোরেজ থেকে ছবিটি মুছে ফেলা যায়নি। অনুগ্রহ করে আবার চেষ্টা করুন।"

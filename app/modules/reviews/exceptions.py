"""Domain exceptions for the reviews module (Bengali messages, English codes)."""

from __future__ import annotations

from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError, ValidationError


class ReviewNotFoundError(NotFoundError):
    default_code = "REVIEW_NOT_FOUND"
    default_message = "অনুরোধকৃত রিভিউটি পাওয়া যায়নি।"


class ReviewProductNotFoundError(NotFoundError):
    default_code = "PRODUCT_NOT_FOUND"
    default_message = "অনুরোধকৃত পণ্যটি পাওয়া যায়নি।"


class ReviewPermissionError(ForbiddenError):
    default_code = "REVIEW_FORBIDDEN"
    default_message = "শুধুমাত্র নিজের রিভিউ পরিবর্তন বা মুছে ফেলা যাবে।"


class DuplicateReviewError(ConflictError):
    default_code = "REVIEW_ALREADY_EXISTS"
    default_message = "এই পণ্যের জন্য আপনি ইতিমধ্যে একটি রিভিউ দিয়েছেন।"


class InvalidReviewImageError(ValidationError):
    default_code = "INVALID_REVIEW_IMAGE"
    default_message = "সর্বোচ্চ ৩টি বৈধ ছবির লিংক (http/https) যুক্ত করা যাবে।"

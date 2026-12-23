"""Domain exceptions for the catalog module (Bengali messages, English codes)."""

from __future__ import annotations

from app.core.exceptions import ConflictError, NotFoundError, ValidationError


class CategoryNotFoundError(NotFoundError):
    default_code = "CATEGORY_NOT_FOUND"
    default_message = "অনুরোধকৃত ক্যাটাগরিটি পাওয়া যায়নি।"


class CategorySlugExistsError(ConflictError):
    default_code = "CATEGORY_SLUG_EXISTS"
    default_message = "এই স্লাগের একটি ক্যাটাগরি ইতিমধ্যে রয়েছে।"


class CategoryCycleError(ValidationError):
    default_code = "CATEGORY_CYCLE"
    default_message = "ক্যাটাগরিটিকে নিজের বা নিজের সাব-ক্যাটাগরির অধীনে রাখা যাবে না।"


class CategoryHasChildrenError(ConflictError):
    default_code = "CATEGORY_HAS_CHILDREN"
    default_message = "এই ক্যাটাগরির অধীনে সাব-ক্যাটাগরি রয়েছে, তাই এটি মুছে ফেলা যাবে না।"


class CategoryHasProductsError(ConflictError):
    default_code = "CATEGORY_HAS_PRODUCTS"
    default_message = "এই ক্যাটাগরিতে পণ্য রয়েছে, তাই এটি মুছে ফেলা যাবে না।"


class ProductNotFoundError(NotFoundError):
    default_code = "PRODUCT_NOT_FOUND"
    default_message = "অনুরোধকৃত পণ্যটি পাওয়া যায়নি।"


class ProductSlugExistsError(ConflictError):
    default_code = "PRODUCT_SLUG_EXISTS"
    default_message = "এই স্লাগের একটি পণ্য ইতিমধ্যে রয়েছে।"


class VariantNotFoundError(NotFoundError):
    default_code = "VARIANT_NOT_FOUND"
    default_message = "অনুরোধকৃত ভ্যারিয়েন্টটি পাওয়া যায়নি।"


class DuplicateSkuError(ConflictError):
    default_code = "DUPLICATE_SKU"
    default_message = "এই SKU ইতিমধ্যে অন্য ভ্যারিয়েন্টে ব্যবহৃত হয়েছে।"


class InvalidOptionConfigError(ValidationError):
    default_code = "INVALID_OPTION_CONFIG"
    default_message = "পণ্যের অপশন ও ভ্যালুগুলো সঠিকভাবে প্রদান করুন।"


class InvalidPriceRangeError(ValidationError):
    default_code = "INVALID_PRICE_RANGE"
    default_message = "সর্বনিম্ন মূল্য সর্বোচ্চ মূল্যের চেয়ে বেশি হতে পারবে না।"


class ReferencedMediaNotFoundError(ValidationError):
    default_code = "MEDIA_NOT_FOUND"
    default_message = "নির্বাচিত একটি বা একাধিক ছবি মিডিয়া লাইব্রেরিতে পাওয়া যায়নি।"

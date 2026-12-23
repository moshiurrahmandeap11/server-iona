"""Domain exceptions for the payments module."""

from __future__ import annotations

from app.core.exceptions import BadRequestError, ConflictError, NotFoundError


class PaymentNotFoundError(NotFoundError):
    default_code = "PAYMENT_NOT_FOUND"
    default_message = "পেমেন্ট তথ্যটি পাওয়া যায়নি।"


class DuplicateTrxIdError(ConflictError):
    default_code = "DUPLICATE_TRX_ID"
    default_message = "এই বিকাশ TrxID টি ইতিমধ্যে ব্যবহৃত হয়েছে। সঠিক TrxID দিন।"


class InvalidTrxIdError(BadRequestError):
    default_code = "INVALID_TRX_ID"
    default_message = "বিকাশ TrxID টি সঠিক নয়। শুধুমাত্র ইংরেজি অক্ষর ও সংখ্যা ব্যবহার করুন।"


class InvalidPaymentStateError(BadRequestError):
    default_code = "INVALID_PAYMENT_STATE"
    default_message = "পেমেন্টের বর্তমান অবস্থায় এই কাজটি করা যাবে না।"

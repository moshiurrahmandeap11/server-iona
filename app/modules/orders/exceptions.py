"""Domain exceptions for the orders module."""

from __future__ import annotations

from app.core.exceptions import BadRequestError, NotFoundError


class OrderNotFoundError(NotFoundError):
    default_code = "ORDER_NOT_FOUND"
    default_message = "অর্ডারটি পাওয়া যায়নি।"


class InvalidOrderTransitionError(BadRequestError):
    default_code = "INVALID_ORDER_TRANSITION"
    default_message = "অর্ডারের বর্তমান অবস্থা থেকে এই পরিবর্তনটি অনুমোদিত নয়।"


class OrderCannotBeCancelledError(BadRequestError):
    default_code = "ORDER_CANNOT_BE_CANCELLED"
    default_message = "শুধুমাত্র অপেক্ষমাণ (pending) অর্ডার গ্রাহক নিজে বাতিল করতে পারবেন।"

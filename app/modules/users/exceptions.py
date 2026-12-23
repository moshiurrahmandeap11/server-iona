"""Domain exceptions for the users module."""

from __future__ import annotations

from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ForbiddenError,
    NotFoundError,
)


class UserNotFoundError(NotFoundError):
    default_code = "USER_NOT_FOUND"
    default_message = "ব্যবহারকারীকে পাওয়া যায়নি।"


class AddressNotFoundError(NotFoundError):
    default_code = "ADDRESS_NOT_FOUND"
    default_message = "ঠিকানাটি পাওয়া যায়নি।"


class EmailAlreadyExistsError(ConflictError):
    default_code = "EMAIL_ALREADY_EXISTS"
    default_message = "এই ইমেইলটি ইতিমধ্যে নিবন্ধিত আছে।"


class InvalidCurrentPasswordError(BadRequestError):
    default_code = "INVALID_CURRENT_PASSWORD"
    default_message = "বর্তমান পাসওয়ার্ডটি সঠিক নয়।"


class PasswordNotSetError(BadRequestError):
    default_code = "PASSWORD_NOT_SET"
    default_message = "এই অ্যাকাউন্টে কোনো পাসওয়ার্ড সেট করা নেই। অনুগ্রহ করে পাসওয়ার্ড রিসেট ব্যবহার করুন।"


class CannotModifySelfStatusError(ForbiddenError):
    default_code = "CANNOT_MODIFY_SELF_STATUS"
    default_message = "আপনি নিজের অ্যাকাউন্টের অবস্থা পরিবর্তন করতে পারবেন না।"

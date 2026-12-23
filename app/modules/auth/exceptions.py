"""Domain exceptions for the auth module."""

from __future__ import annotations

from app.core.exceptions import (
    BadRequestError,
    ConflictError,
    ExternalServiceError,
    NotFoundError,
    UnauthorizedError,
)


class InvalidCredentialsError(UnauthorizedError):
    default_code = "INVALID_CREDENTIALS"
    default_message = "ইমেইল অথবা পাসওয়ার্ড সঠিক নয়।"


class AccountSuspendedError(UnauthorizedError):
    default_code = "ACCOUNT_SUSPENDED"
    default_message = "আপনার অ্যাকাউন্টটি স্থগিত বা নিষ্ক্রিয় করা হয়েছে।"


class EmailAlreadyRegisteredError(ConflictError):
    default_code = "EMAIL_ALREADY_EXISTS"
    default_message = "এই ইমেইলটি ইতিমধ্যে নিবন্ধিত আছে।"


class InvalidRefreshTokenError(UnauthorizedError):
    default_code = "INVALID_REFRESH_TOKEN"
    default_message = "সেশনের মেয়াদ শেষ অথবা টোকেনটি সঠিক নয়। অনুগ্রহ করে আবার লগইন করুন।"


class RefreshTokenReuseError(UnauthorizedError):
    default_code = "REFRESH_TOKEN_REUSE_DETECTED"
    default_message = "সন্দেহজনক সেশন ব্যবহার শনাক্ত হয়েছে। নিরাপত্তার জন্য সব সেশন বাতিল করা হয়েছে।"


class InvalidAuthTokenError(BadRequestError):
    default_code = "INVALID_AUTH_TOKEN"
    default_message = "লিংকটি সঠিক নয়, ব্যবহৃত হয়ে গেছে অথবা এর মেয়াদ শেষ হয়ে গেছে।"


class SessionNotFoundError(NotFoundError):
    default_code = "SESSION_NOT_FOUND"
    default_message = "সেশনটি পাওয়া যায়নি।"


class OAuthStateError(BadRequestError):
    default_code = "OAUTH_STATE_INVALID"
    default_message = "Google লগইন যাচাইকরণ ব্যর্থ হয়েছে অথবা সময় শেষ হয়ে গেছে। আবার চেষ্টা করুন।"


class OAuthRedirectNotAllowedError(BadRequestError):
    default_code = "OAUTH_REDIRECT_NOT_ALLOWED"
    default_message = "অনুমোদিত নয় এমন রিডাইরেক্ট ঠিকানা দেওয়া হয়েছে।"


class OAuthNotConfiguredError(BadRequestError):
    default_code = "OAUTH_NOT_CONFIGURED"
    default_message = "Google লগইন বর্তমানে কনফিগার করা নেই।"


class OAuthProviderError(ExternalServiceError):
    default_code = "OAUTH_PROVIDER_ERROR"
    default_message = "Google থেকে তথ্য যাচাই করা যায়নি। অনুগ্রহ করে আবার চেষ্টা করুন।"

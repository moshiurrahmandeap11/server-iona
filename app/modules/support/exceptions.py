"""Domain exceptions for the live support module (Bengali messages, English codes)."""

from __future__ import annotations

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError


class SupportThreadNotFoundError(NotFoundError):
    default_code = "SUPPORT_THREAD_NOT_FOUND"
    default_message = "অনুরোধকৃত সাপোর্ট চ্যাটটি পাওয়া যায়নি।"


class SupportAccessDeniedError(ForbiddenError):
    default_code = "SUPPORT_ACCESS_DENIED"
    default_message = "এই সাপোর্ট চ্যাটটি দেখার বা বার্তা পাঠানোর অনুমতি আপনার নেই।"


class SupportThreadClosedError(ValidationError):
    default_code = "SUPPORT_THREAD_CLOSED"
    default_message = "এই সাপোর্ট চ্যাটটি বন্ধ করে দেওয়া হয়েছে। অনুগ্রহ করে নতুন চ্যাট শুরু করুন।"


class SupportPhoneInvalidError(ValidationError):
    default_code = "INVALID_PHONE"
    default_message = "সঠিক ১১ ডিজিটের বাংলাদেশি মোবাইল নম্বর দিন (যেমন: 017XXXXXXXX)।"

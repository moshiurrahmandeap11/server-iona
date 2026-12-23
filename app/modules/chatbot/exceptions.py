"""Domain exceptions for the chatbot module (Bengali message, English code)."""

from __future__ import annotations

from app.core.exceptions import ForbiddenError, NotFoundError, RateLimitError, ValidationError


class ConversationNotFoundError(NotFoundError):
    default_code = "CHAT_CONVERSATION_NOT_FOUND"
    default_message = "চ্যাট কথোপকথনটি পাওয়া যায়নি।"


class ChatMessageNotFoundError(NotFoundError):
    default_code = "CHAT_MESSAGE_NOT_FOUND"
    default_message = "চ্যাট মেসেজটি পাওয়া যায়নি।"


class KnowledgeDocumentNotFoundError(NotFoundError):
    default_code = "KNOWLEDGE_DOCUMENT_NOT_FOUND"
    default_message = "নলেজ ডকুমেন্টটি পাওয়া যায়নি।"


class ChatInputInvalidError(ValidationError):
    default_code = "CHAT_INPUT_INVALID"
    default_message = "বার্তাটি সঠিক নয়। অনুগ্রহ করে সংক্ষিপ্ত ও স্পষ্টভাবে লিখুন।"


class ChatRateLimitError(RateLimitError):
    default_code = "CHAT_RATE_LIMITED"
    default_message = "অনেক বেশি বার্তা পাঠানো হয়েছে। অনুগ্রহ করে কিছুক্ষণ পর আবার চেষ্টা করুন।"


class ChatDisabledError(ForbiddenError):
    default_code = "CHATBOT_DISABLED"
    default_message = "এই মুহূর্তে এআই চ্যাটবটটি সাময়িকভাবে বন্ধ আছে। অনুগ্রহ করে সাপোর্টে যোগাযোগ করুন।"


class ToolPermissionDeniedError(ForbiddenError):
    default_code = "CHAT_TOOL_PERMISSION_DENIED"
    default_message = "এই তথ্যটি দেখার অনুমতি আপনার নেই।"


class ChatTokenBudgetExceededError(RateLimitError):
    default_code = "CHAT_DAILY_TOKEN_LIMIT_EXCEEDED"
    default_message = "আজকের এআই চ্যাট সীমা পূর্ণ হয়েছে। অনুগ্রহ করে আগামীকাল আবার চেষ্টা করুন।"

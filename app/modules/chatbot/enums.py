"""Enums for the AI chatbot module."""

from __future__ import annotations

from enum import StrEnum


class BotType(StrEnum):
    CUSTOMER = "customer"
    ADMIN = "admin"


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ChatFeedback(StrEnum):
    UP = "up"
    DOWN = "down"


class ConversationStatus(StrEnum):
    ACTIVE = "active"
    FLAGGED = "flagged"
    CLOSED = "closed"


class KnowledgeDocType(StrEnum):
    FAQ = "faq"
    POLICY = "policy"
    SIZE_GUIDE = "size_guide"
    CUSTOM = "custom"


class KnowledgeSourceType(StrEnum):
    PRODUCT = "product"
    DOCUMENT = "document"

"""Pydantic schemas for authentication and session management."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.modules.users.schemas import UserProfileResponse
from app.shared.phone import normalize_bd_phone


class RegisterRequest(BaseModel):
    """Email/password registration payload."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=150)
    phone: str | None = Field(default=None, max_length=25)

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return str(value).strip().lower()

    @field_validator("full_name", mode="before")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        return str(value).strip()

    @field_validator("phone", mode="before")
    @classmethod
    def _clean_phone(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = str(value).strip()
        if not stripped:
            return None
        return normalize_bd_phone(stripped)


class LoginRequest(BaseModel):
    """Email/password login payload."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return str(value).strip().lower()


class AuthResponse(BaseModel):
    """Response returned on register, login, and token refresh."""

    user: UserProfileResponse
    csrf_token: str


class CsrfResponse(BaseModel):
    """CSRF double-submit token response."""

    csrf_token: str


class VerifyEmailRequest(BaseModel):
    """Email verification token submission."""

    token: str = Field(min_length=16, max_length=512)


class ResendVerificationRequest(BaseModel):
    """Request to resend an email verification link."""

    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return str(value).strip().lower()


class ForgotPasswordRequest(BaseModel):
    """Request to initiate password reset."""

    email: EmailStr

    @field_validator("email", mode="before")
    @classmethod
    def _clean_email(cls, value: str) -> str:
        return str(value).strip().lower()


class ResetPasswordRequest(BaseModel):
    """Password reset submission with one-time token."""

    token: str = Field(min_length=16, max_length=512)
    new_password: str = Field(min_length=8, max_length=128)


class SessionResponse(BaseModel):
    """Active refresh-token session visible to its owner."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_agent: str | None = None
    ip_address: str | None = None
    expires_at: datetime
    last_used_at: datetime | None = None
    created_at: datetime
    is_current: bool = False


class GoogleStartResponse(BaseModel):
    """Authorization URL payload returned when starting Google OAuth."""

    authorization_url: str
    state: str

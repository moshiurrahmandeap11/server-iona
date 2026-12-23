"""Application exception hierarchy and unified FastAPI error handlers.

All API errors follow the contract:
    {"error": {"code": "<ENGLISH>", "message": "<বাংলা>", "details": ..., "request_id": ...}}
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger, request_id_ctx

logger = get_logger(__name__)


class AppError(Exception):
    """Base application exception with HTTP status code, English code, and Bengali message."""

    status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR
    default_code: str = "INTERNAL_ERROR"
    default_message: str = "একটি অভ্যন্তরীণ সমস্যা হয়েছে। অনুগ্রহ করে পরে আবার চেষ্টা করুন।"

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status_code: int | None = None,
        details: Any = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.code = code or self.default_code
        if status_code is not None:
            self.status_code = status_code
        self.details = details
        self.headers = headers
        super().__init__(self.message)


class BadRequestError(AppError):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "BAD_REQUEST"
    default_message = "অনুরোধটি সঠিক নয়।"


class UnauthorizedError(AppError):
    status_code = status.HTTP_401_UNAUTHORIZED
    default_code = "UNAUTHORIZED"
    default_message = "অনুগ্রহ করে প্রথমে লগইন করুন।"


class ForbiddenError(AppError):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "FORBIDDEN"
    default_message = "এই কাজটি করার অনুমতি আপনার নেই।"


class NotFoundError(AppError):
    status_code = status.HTTP_404_NOT_FOUND
    default_code = "NOT_FOUND"
    default_message = "অনুরোধকৃত তথ্যটি পাওয়া যায়নি।"


class ConflictError(AppError):
    status_code = status.HTTP_409_CONFLICT
    default_code = "CONFLICT"
    default_message = "এই তথ্যটি ইতিমধ্যে বিদ্যমান অথবা দ্বন্দ্ব তৈরি হয়েছে।"


class ValidationError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    default_code = "VALIDATION_ERROR"
    default_message = "প্রদত্ত তথ্য সঠিক নয়।"


class RateLimitError(AppError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_code = "RATE_LIMITED"
    default_message = "অনেক বেশি অনুরোধ পাঠানো হয়েছে। অনুগ্রহ করে কিছুক্ষণ পর আবার চেষ্টা করুন।"


class ExternalServiceError(AppError):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_code = "EXTERNAL_SERVICE_ERROR"
    default_message = "বাইরের সেবায় সাময়িক সমস্যা হয়েছে। অনুগ্রহ করে আবার চেষ্টা করুন।"


class ServiceUnavailableError(AppError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "SERVICE_UNAVAILABLE"
    default_message = "সেবাটি সাময়িকভাবে অনুপলব্ধ।"


_HTTP_STATUS_MAP: dict[int, tuple[str, str]] = {
    400: ("BAD_REQUEST", "অনুরোধটি সঠিক নয়।"),
    401: ("UNAUTHORIZED", "অনুগ্রহ করে প্রথমে লগইন করুন।"),
    403: ("FORBIDDEN", "এই কাজটি করার অনুমতি আপনার নেই।"),
    404: ("NOT_FOUND", "অনুরোধকৃত তথ্যটি পাওয়া যায়নি।"),
    405: ("METHOD_NOT_ALLOWED", "এই HTTP মেথডটি অনুমোদিত নয়।"),
    409: ("CONFLICT", "এই তথ্যটি ইতিমধ্যে বিদ্যমান।"),
    413: ("PAYLOAD_TOO_LARGE", "পাঠানো ফাইলের আকার নির্ধারিত সীমার বেশি।"),
    422: ("VALIDATION_ERROR", "প্রদত্ত তথ্য সঠিক নয়।"),
    429: ("RATE_LIMITED", "অনেক বেশি অনুরোধ পাঠানো হয়েছে। অনুগ্রহ করে কিছুক্ষণ পর আবার চেষ্টা করুন।"),
}


def build_error_payload(
    *,
    code: str,
    message: str,
    details: Any = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """Build unified error envelope dictionary."""
    return {
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "request_id": request_id if request_id is not None else request_id_ctx.get(),
        }
    }


def error_response(
    *,
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """Return a JSONResponse formatted with the unified error envelope."""
    return JSONResponse(
        status_code=status_code,
        content=build_error_payload(code=code, message=message, details=details),
        headers=headers,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register global FastAPI exception handlers."""

    @app.exception_handler(AppError)
    async def _handle_app_error(_request: Request, exc: AppError) -> JSONResponse:
        return error_response(
            status_code=exc.status_code,
            code=exc.code,
            message=exc.message,
            details=exc.details,
            headers=exc.headers,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _handle_http_exception(
        _request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        default_code, default_msg = _HTTP_STATUS_MAP.get(
            exc.status_code,
            ("HTTP_ERROR", "একটি ত্রুটি ঘটেছে।"),
        )
        detail = exc.detail if isinstance(exc.detail, str) and exc.detail != "Not Found" else None
        return error_response(
            status_code=exc.status_code,
            code=default_code,
            message=default_msg,
            details={"reason": detail} if detail else None,
            headers=dict(exc.headers) if exc.headers else None,
        )

    @app.exception_handler(RequestValidationError)
    async def _handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        formatted_errors = []
        for err in exc.errors():
            loc = ".".join(str(part) for part in err.get("loc", ()) if part != "body")
            formatted_errors.append(
                {
                    "field": loc or None,
                    "type": err.get("type"),
                    "message": err.get("msg"),
                }
            )
        return error_response(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message="প্রদত্ত তথ্য সঠিক নয়। অনুগ্রহ করে সব ঘর সঠিকভাবে পূরণ করুন।",
            details=formatted_errors,
        )

    @app.exception_handler(Exception)
    async def _handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled_exception",
            path=request.url.path,
            method=request.method,
            error=str(exc),
        )
        return error_response(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_ERROR",
            message="একটি অভ্যন্তরীণ সমস্যা হয়েছে। অনুগ্রহ করে পরে আবার চেষ্টা করুন।",
        )

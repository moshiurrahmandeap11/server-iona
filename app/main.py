"""FastAPI application factory for server-iona."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.v1 import api_router
from app.core.config import settings
from app.core.database import check_database, close_db, init_db
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import (
    CSRFAndOriginMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.core.redis import check_redis, close_redis, init_redis

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Manage startup and shutdown of database and Redis pools."""
    configure_logging(level=settings.LOG_LEVEL, json_logs=settings.is_production)
    init_db()
    await init_redis()
    logger.info("app_started", env=settings.APP_ENV, origins=settings.allowed_origins)
    try:
        yield
    finally:
        await close_redis()
        await close_db()
        logger.info("app_stopped")


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        description=(
            "Iona e-commerce backend API (borka, bangles & crafts — Netrokona, Bangladesh)."
        ),
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
        lifespan=lifespan,
    )

    # Exception handlers (unified Bengali error envelope)
    register_exception_handlers(application)

    # Middleware stack (added inner-to-outer; last added runs first)
    application.add_middleware(CSRFAndOriginMiddleware)
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-CSRF-Token",
            "X-Request-ID",
            "Idempotency-Key",
        ],
        expose_headers=["X-Request-ID", "X-RateLimit-Limit", "X-RateLimit-Remaining"],
    )
    application.add_middleware(RequestContextMiddleware)

    # Monitoring endpoints
    @application.get(
        "/health",
        tags=["monitoring"],
        operation_id="health_check",
        summary="Liveness probe",
    )
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "server-iona", "env": settings.APP_ENV}

    @application.get(
        "/ready",
        tags=["monitoring"],
        operation_id="readiness_check",
        summary="Readiness probe (DB & Redis)",
    )
    async def ready() -> JSONResponse:
        db_ok, db_err = await check_database()
        redis_ok, redis_err = await check_redis()

        checks = {
            "database": {"status": "ok" if db_ok else "error", "error": db_err},
            "redis": {"status": "ok" if redis_ok else "error", "error": redis_err},
        }
        overall_ok = db_ok and redis_ok
        code = status.HTTP_200_OK if overall_ok else status.HTTP_503_SERVICE_UNAVAILABLE
        return JSONResponse(
            status_code=code,
            content={"status": "ready" if overall_ok else "degraded", "checks": checks},
        )

    # Register DB/Redis CurrentUser loader, RBAC resolver, media checker & auth email adapter
    from app.modules.auth import service as auth_service
    from app.modules.catalog.service import register_catalog_media_checker
    from app.modules.notifications.service import send_templated_email
    from app.modules.users.dependencies import wire_auth_dependencies

    async def _send_auth_email(
        *,
        kind: str,
        to_email: str,
        full_name: str,
        action_url: str,
        token: str,
    ) -> None:
        del token
        if kind == "email_verify":
            template = "verify_email.html"
            subject = "Iona (আয়না) — আপনার ইমেইল ভেরিফাই করুন"
            context: dict[str, object] = {
                "customer_name": full_name,
                "verify_url": action_url,
                "expires_hours": 24,
            }
        else:
            template = "reset_password.html"
            subject = "Iona (আয়না) — পাসওয়ার্ড রিসেট করুন"
            context = {
                "customer_name": full_name,
                "reset_url": action_url,
                "expires_minutes": 60,
            }

        try:
            await send_templated_email(
                None,
                to_email=to_email,
                template=template,
                subject=subject,
                context=context,
            )
        except Exception as exc:
            logger.warning("auth_email_dispatch_failed", kind=kind, error=str(exc))

    wire_auth_dependencies()
    register_catalog_media_checker()
    # Do not overwrite an already-registered sender (e.g. test doubles)
    if auth_service._auth_email_sender is None:
        auth_service.register_auth_email_sender(_send_auth_email)

    # API v1 routes
    application.include_router(api_router)

    return application


app = create_app()

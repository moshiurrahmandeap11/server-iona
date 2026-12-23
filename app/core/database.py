"""Async SQLAlchemy engine, session factory, and FastAPI database dependency."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def create_engine_for_url(database_url: str, *, echo: bool = False) -> AsyncEngine:
    """Create a configured async SQLAlchemy engine."""
    return create_async_engine(
        database_url,
        echo=echo,
        pool_size=10,
        max_overflow=10,
        pool_pre_ping=True,
        pool_recycle=1800,
    )


def init_db(database_url: str | None = None) -> AsyncEngine | None:
    """Initialize the global async engine and session factory."""
    global _engine, _session_factory
    url = (database_url if database_url is not None else settings.async_database_url).strip()
    if not url:
        logger.warning("database_url_not_configured")
        return None
    if _engine is None:
        _engine = create_engine_for_url(url, echo=settings.DEBUG and settings.is_development)
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
    return _engine


def get_engine() -> AsyncEngine | None:
    """Return the active async engine, initializing lazily if needed."""
    if _engine is None and settings.async_database_url:
        return init_db()
    return _engine


def get_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the active async session factory."""
    if _session_factory is None:
        init_db()
    if _session_factory is None:
        raise RuntimeError("Database is not configured. Set DATABASE_URL in environment.")
    return _session_factory


async def close_db() -> None:
    """Dispose the global database engine cleanly."""
    global _engine, _session_factory
    if _engine is not None:
        await _engine.dispose()
        _engine = None
        _session_factory = None


async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI dependency yielding an async SQLAlchemy/SQLModel session."""
    factory = get_session_factory()
    async with factory() as session:
        yield session


async def check_database() -> tuple[bool, str | None]:
    """Execute a lightweight read-only ping against PostgreSQL."""
    engine = get_engine()
    if engine is None:
        return False, "DATABASE_URL is not configured"
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:
        logger.warning("database_health_check_failed", error=str(exc))
        return False, str(exc)

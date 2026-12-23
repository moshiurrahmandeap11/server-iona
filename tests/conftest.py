"""Shared pytest fixtures for server-iona tests."""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from app.main import create_app


class _SamplePayload(BaseModel):
    phone: str
    quantity: int


@pytest.fixture
def test_app() -> FastAPI:
    """Create a fresh FastAPI application instance with a probe route for validation tests."""
    app = create_app()

    @app.post("/api/v1/_test/validate")
    async def _validate_probe(payload: _SamplePayload) -> dict[str, object]:
        return {"ok": True, "quantity": payload.quantity}

    return app


@pytest.fixture
async def client(test_app: FastAPI) -> AsyncIterator[AsyncClient]:
    """Provide an HTTPX AsyncClient wired directly to the ASGI app (no external DB/Redis)."""
    transport = ASGITransport(app=test_app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as async_client:
        yield async_client

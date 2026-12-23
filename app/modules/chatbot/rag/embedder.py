"""Gemini embedding client (768 dims) with cosine similarity helper."""

from __future__ import annotations

import asyncio
import math

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

EMBEDDING_DIM = 768


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two equal-length vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def _embed_sync(*, api_key: str, model: str, text: str) -> list[float]:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    response = client.models.embed_content(
        model=model,
        contents=text,
        config=types.EmbedContentConfig(output_dimensionality=EMBEDDING_DIM),
    )
    embeddings = getattr(response, "embeddings", None) or []
    if not embeddings:
        return []
    values = getattr(embeddings[0], "values", None) or []
    return [float(v) for v in values]


class GeminiEmbedder:
    """Async Gemini embedding wrapper; returns None when API key is unset."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self._api_key = (api_key if api_key is not None else settings.GEMINI_API_KEY).strip()
        self._model = (model if model is not None else settings.GEMINI_EMBEDDING_MODEL).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def embed_text(self, text: str) -> list[float] | None:
        if not self._api_key or not text.strip():
            return None
        try:
            vec = await asyncio.to_thread(
                _embed_sync,
                api_key=self._api_key,
                model=self._model,
                text=text.strip(),
            )
            return vec if len(vec) == EMBEDDING_DIM else None
        except Exception as exc:
            logger.warning("chatbot_embedding_failed", model=self._model, error=str(exc))
            return None

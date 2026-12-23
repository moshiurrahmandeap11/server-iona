"""Gemini LLM wrapper with async streaming and graceful fallback when API key unset."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True, slots=True)
class ToolCallProposal:
    name: str
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class LLMStreamChunk:
    text: str = ""
    tokens_in: int = 0
    tokens_out: int = 0


def _stream_gemini_sync(
    *,
    api_key: str,
    model: str,
    system_prompt: str,
    prompt_contents: str,
) -> list[LLMStreamChunk]:
    """Execute Gemini streaming call in a worker thread."""
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        temperature=0.2,
    )
    chunks: list[LLMStreamChunk] = []
    for part in client.models.generate_content_stream(
        model=model,
        contents=prompt_contents,
        config=config,
    ):
        text = getattr(part, "text", None) or ""
        usage = getattr(part, "usage_metadata", None)
        tok_in = int(getattr(usage, "prompt_token_count", 0) or 0) if usage else 0
        tok_out = int(getattr(usage, "candidates_token_count", 0) or 0) if usage else 0
        if text or tok_in or tok_out:
            chunks.append(LLMStreamChunk(text=text, tokens_in=tok_in, tokens_out=tok_out))
    return chunks


class GeminiLLMClient:
    """Async streaming facade over Google Gemini (`google-genai`)."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self._api_key = (api_key if api_key is not None else settings.GEMINI_API_KEY).strip()
        self._model = (model if model is not None else settings.GEMINI_CHAT_MODEL).strip()

    @property
    def is_configured(self) -> bool:
        return bool(self._api_key)

    async def stream_generate(
        self,
        *,
        system_prompt: str,
        prompt_contents: str,
        fallback_text: str,
    ) -> AsyncIterator[LLMStreamChunk]:
        """Yield streamed chunks from Gemini, or deterministic fallback if unconfigured."""
        if not self._api_key:
            logger.info("chatbot_llm_dev_fallback", model=self._model)
            words = fallback_text.split()
            if not words:
                yield LLMStreamChunk(text=fallback_text, tokens_in=0, tokens_out=0)
                return
            for i, word in enumerate(words):
                suffix = " " if i < len(words) - 1 else ""
                yield LLMStreamChunk(text=word + suffix)
                await asyncio.sleep(0)
            yield LLMStreamChunk(
                text="",
                tokens_in=max(1, len(prompt_contents) // 4),
                tokens_out=max(1, len(fallback_text) // 4),
            )
            return

        chunks = await asyncio.to_thread(
            _stream_gemini_sync,
            api_key=self._api_key,
            model=self._model,
            system_prompt=system_prompt,
            prompt_contents=prompt_contents,
        )
        for chunk in chunks:
            yield chunk

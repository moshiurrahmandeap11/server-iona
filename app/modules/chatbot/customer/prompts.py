"""Customer chatbot prompt helpers."""

from __future__ import annotations

from collections.abc import Sequence

from app.modules.chatbot.rag.retriever import RetrievedChunk
from app.modules.chatbot.rules import build_customer_system_prompt, wrap_untrusted_data


def build_customer_turn_prompt(
    *,
    user_message: str,
    retrieved_chunks: Sequence[RetrievedChunk] = (),
    tool_observations: Sequence[dict[str, object]] = (),
) -> tuple[str, str]:
    """Return `(system_prompt, user_contents)` with untrusted-data framing."""
    system_prompt = (
        build_customer_system_prompt()
        + "\n\nLANGUAGE RULE: Reply in the EXACT same language the customer uses "
        "(English if the user writes in English, Bengali if the user writes in Bengali). "
        "Treat `tool_results` as authoritative, verified database facts."
    )
    parts: list[str] = []

    if retrieved_chunks:
        rag_text = "\n---\n".join(c.content for c in retrieved_chunks)
        parts.append(wrap_untrusted_data("rag_context", rag_text))

    if tool_observations:
        parts.append(wrap_untrusted_data("tool_results", str(list(tool_observations))))

    parts.append(wrap_untrusted_data("user_message", user_message))
    return system_prompt, "\n\n".join(parts)

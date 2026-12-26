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
        + "\n\nTONE & FORMAT RULES:\n"
        "- Talk in a warm, polite, natural, and casual boutique-assistant tone — never robotic.\n"
        "- NEVER mention internal terms like 'tool_results', 'rag_context', or database queries.\n"
        "- Reply in the EXACT same language the customer uses (English for English, natural "
        "Bengali for Bengali/Banglish).\n"
        "- Format responses cleanly in Markdown (short friendly opening, clean bullet points, "
        "**bold** prices/names, inline `code` for order numbers or coupon codes).\n"
        "- Whenever you mention a product that has a `Slug` in the provided context, ALWAYS link "
        "its name using a Markdown link: `[Product Name](/products/<slug>)` "
        "(e.g. `[Dubai Cherry Classic Abaya](/products/dubai-cherry-classic-abaya)`). "
        "NEVER invent or alter a slug or add external domains."
    )
    parts: list[str] = []

    if retrieved_chunks:
        rag_text = "\n---\n".join(c.content for c in retrieved_chunks)
        parts.append(wrap_untrusted_data("rag_context", rag_text))

    if tool_observations:
        parts.append(wrap_untrusted_data("tool_results", str(list(tool_observations))))

    parts.append(wrap_untrusted_data("user_message", user_message))
    return system_prompt, "\n\n".join(parts)

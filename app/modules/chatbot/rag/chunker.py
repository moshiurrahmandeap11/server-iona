"""Bilingual chunking helpers for products and store knowledge documents."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from app.modules.chatbot.enums import KnowledgeSourceType
from app.shared.money import format_bdt


@dataclass(frozen=True, slots=True)
class KnowledgeChunkDraft:
    """Unpersisted text chunk ready for embedding and DB storage."""

    source_type: str
    source_id: uuid.UUID
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


def chunk_product(
    *,
    product_id: uuid.UUID,
    name: str,
    name_bn: str,
    slug: str,
    base_price_poisha: int,
    category_id: uuid.UUID | None = None,
    category_name: str | None = None,
    category_name_bn: str | None = None,
    material: str | None = None,
    material_bn: str | None = None,
    short_description: str | None = None,
    short_description_bn: str | None = None,
    in_stock: bool = True,
    variants_summary: list[str] | None = None,
) -> list[KnowledgeChunkDraft]:
    """Produce a concise bilingual RAG chunk for a catalog product."""
    lines = [
        f"Product: {name} | পণ্য: {name_bn}",
        f"Slug: {slug}",
        f"Price: {format_bdt(base_price_poisha)}",
        f"Stock: {'In stock (স্টকে আছে)' if in_stock else 'Out of stock (স্টক শেষ)'}",
    ]
    if category_name or category_name_bn:
        lines.append(f"Category: {category_name or ''} / {category_name_bn or ''}".strip(" /"))
    if material or material_bn:
        lines.append(f"Material: {material or ''} / {material_bn or ''}".strip(" /"))
    if short_description or short_description_bn:
        desc = " | ".join(p for p in (short_description, short_description_bn) if p)
        lines.append(f"Details: {desc}")
    if variants_summary:
        lines.append("Variants: " + ", ".join(variants_summary[:12]))

    metadata: dict[str, Any] = {
        "source_type": KnowledgeSourceType.PRODUCT.value,
        "source_id": str(product_id),
        "slug": slug,
        "category_id": str(category_id) if category_id else None,
        "price": base_price_poisha,
        "in_stock": in_stock,
    }
    return [
        KnowledgeChunkDraft(
            source_type=KnowledgeSourceType.PRODUCT.value,
            source_id=product_id,
            content="\n".join(lines),
            metadata=metadata,
        )
    ]


def chunk_document(
    *,
    document_id: uuid.UUID,
    doc_type: str,
    title: str,
    title_bn: str,
    content: str,
    max_chars: int = 800,
    overlap_chars: int = 120,
) -> list[KnowledgeChunkDraft]:
    """Split a bilingual knowledge document into overlapping paragraph chunks."""
    header = f"{title} | {title_bn} ({doc_type})"
    cleaned = content.strip()
    if not cleaned:
        return []

    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    chunks: list[KnowledgeChunkDraft] = []
    current = ""

    def _flush(body: str, index: int) -> None:
        chunks.append(
            KnowledgeChunkDraft(
                source_type=KnowledgeSourceType.DOCUMENT.value,
                source_id=document_id,
                content=f"{header}\n{body}",
                metadata={
                    "source_type": KnowledgeSourceType.DOCUMENT.value,
                    "source_id": str(document_id),
                    "doc_type": doc_type,
                    "title": title,
                    "title_bn": title_bn,
                    "chunk_index": index,
                },
            )
        )

    for para in paragraphs:
        if len(para) > max_chars:
            if current:
                _flush(current, len(chunks))
                current = ""
            start = 0
            while start < len(para):
                end = min(len(para), start + max_chars)
                _flush(para[start:end].strip(), len(chunks))
                if end >= len(para):
                    break
                start = max(0, end - overlap_chars)
            continue

        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= max_chars:
            current = candidate
        else:
            _flush(current, len(chunks))
            tail = current[-overlap_chars:].strip() if overlap_chars > 0 else ""
            current = (
                f"{tail}\n\n{para}"
                if tail and len(tail) + len(para) + 2 <= max_chars
                else para
            )

    if current:
        _flush(current, len(chunks))

    return chunks

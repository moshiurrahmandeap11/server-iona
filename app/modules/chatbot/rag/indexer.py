"""RAG indexing helpers for products and knowledge documents."""

from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.chatbot.enums import KnowledgeSourceType
from app.modules.chatbot.models import KnowledgeChunk, KnowledgeDocument
from app.modules.chatbot.rag.chunker import chunk_document, chunk_product
from app.modules.chatbot.rag.embedder import GeminiEmbedder

# Decoupled read-only table references (no cross-module catalog import).
_products_tbl = sa.table(
    "products",
    sa.column("id", sa.Uuid()),
    sa.column("category_id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("name_bn", sa.String()),
    sa.column("slug", sa.String()),
    sa.column("base_price", sa.Integer()),
    sa.column("material", sa.String()),
    sa.column("material_bn", sa.String()),
    sa.column("short_description", sa.String()),
    sa.column("short_description_bn", sa.String()),
    sa.column("status", sa.String()),
    sa.column("deleted_at", sa.DateTime(timezone=True)),
)
_categories_tbl = sa.table(
    "categories",
    sa.column("id", sa.Uuid()),
    sa.column("name", sa.String()),
    sa.column("name_bn", sa.String()),
)
_variants_tbl = sa.table(
    "product_variants",
    sa.column("product_id", sa.Uuid()),
    sa.column("title", sa.String()),
    sa.column("stock_quantity", sa.Integer()),
    sa.column("reserved_quantity", sa.Integer()),
    sa.column("allow_backorder", sa.Boolean()),
    sa.column("is_active", sa.Boolean()),
)


async def _replace_chunks(
    session: AsyncSession,
    *,
    source_type: str,
    source_id: uuid.UUID,
    drafts: list,
    embedder: GeminiEmbedder,
) -> int:
    await session.execute(
        delete(KnowledgeChunk).where(
            col(KnowledgeChunk.source_type) == source_type,
            col(KnowledgeChunk.source_id) == source_id,
        )
    )
    created = 0
    for draft in drafts:
        embedding = await embedder.embed_text(draft.content)
        session.add(
            KnowledgeChunk(
                source_type=draft.source_type,
                source_id=draft.source_id,
                content=draft.content,
                embedding=embedding,
                metadata_=draft.metadata,
            )
        )
        created += 1
    await session.flush()
    return created


async def index_knowledge_document(
    session: AsyncSession,
    document: KnowledgeDocument,
    *,
    embedder: GeminiEmbedder | None = None,
) -> int:
    """Re-chunk and re-embed a single knowledge document (deletes chunks if inactive)."""
    active_embedder = embedder or GeminiEmbedder()
    if not document.is_active:
        return await _replace_chunks(
            session,
            source_type=KnowledgeSourceType.DOCUMENT.value,
            source_id=document.id,
            drafts=[],
            embedder=active_embedder,
        )
    drafts = chunk_document(
        document_id=document.id,
        doc_type=document.type,
        title=document.title,
        title_bn=document.title_bn,
        content=document.content,
    )
    return await _replace_chunks(
        session,
        source_type=KnowledgeSourceType.DOCUMENT.value,
        source_id=document.id,
        drafts=drafts,
        embedder=active_embedder,
    )


async def index_product(
    session: AsyncSession,
    product_id: uuid.UUID,
    *,
    embedder: GeminiEmbedder | None = None,
) -> int:
    """Re-chunk and re-embed a single active catalog product."""
    active_embedder = embedder or GeminiEmbedder()
    prod_stmt = (
        select(
            _products_tbl.c.id,
            _products_tbl.c.category_id,
            _products_tbl.c.name,
            _products_tbl.c.name_bn,
            _products_tbl.c.slug,
            _products_tbl.c.base_price,
            _products_tbl.c.material,
            _products_tbl.c.material_bn,
            _products_tbl.c.short_description,
            _products_tbl.c.short_description_bn,
            _products_tbl.c.status,
            _products_tbl.c.deleted_at,
        )
        .where(_products_tbl.c.id == product_id)
    )
    prod = (await session.execute(prod_stmt)).mappings().one_or_none()
    if prod is None or prod["deleted_at"] is not None or prod["status"] != "active":
        return await _replace_chunks(
            session,
            source_type=KnowledgeSourceType.PRODUCT.value,
            source_id=product_id,
            drafts=[],
            embedder=active_embedder,
        )

    cat = None
    if prod["category_id"] is not None:
        cat_stmt = select(_categories_tbl.c.name, _categories_tbl.c.name_bn).where(
            _categories_tbl.c.id == prod["category_id"]
        )
        cat = (await session.execute(cat_stmt)).mappings().one_or_none()

    var_stmt = select(
        _variants_tbl.c.title,
        _variants_tbl.c.stock_quantity,
        _variants_tbl.c.reserved_quantity,
        _variants_tbl.c.allow_backorder,
    ).where(
        _variants_tbl.c.product_id == product_id,
        _variants_tbl.c.is_active.is_(True),
    )
    variants = (await session.execute(var_stmt)).mappings().all()
    in_stock = any(
        bool(v["allow_backorder"]) or (int(v["stock_quantity"]) - int(v["reserved_quantity"])) > 0
        for v in variants
    )
    variants_summary = [str(v["title"]) for v in variants]

    drafts = chunk_product(
        product_id=prod["id"],
        name=prod["name"],
        name_bn=prod["name_bn"],
        slug=prod["slug"],
        base_price_poisha=int(prod["base_price"]),
        category_id=prod["category_id"],
        category_name=cat["name"] if cat else None,
        category_name_bn=cat["name_bn"] if cat else None,
        material=prod["material"],
        material_bn=prod["material_bn"],
        short_description=prod["short_description"],
        short_description_bn=prod["short_description_bn"],
        in_stock=in_stock,
        variants_summary=variants_summary,
    )
    return await _replace_chunks(
        session,
        source_type=KnowledgeSourceType.PRODUCT.value,
        source_id=product_id,
        drafts=drafts,
        embedder=active_embedder,
    )


async def reindex_all(
    session: AsyncSession,
    *,
    embedder: GeminiEmbedder | None = None,
) -> tuple[int, int, int]:
    """Reindex all active knowledge documents and active products.

    Returns `(documents_indexed, products_indexed, chunks_created)`.
    """
    active_embedder = embedder or GeminiEmbedder()
    doc_stmt = select(KnowledgeDocument).where(col(KnowledgeDocument.is_active).is_(True))
    docs = list((await session.execute(doc_stmt)).scalars().all())
    chunks_created = 0
    for doc in docs:
        chunks_created += await index_knowledge_document(session, doc, embedder=active_embedder)

    prod_ids = list(
        (
            await session.execute(
                select(_products_tbl.c.id).where(
                    _products_tbl.c.status == "active",
                    _products_tbl.c.deleted_at.is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    for pid in prod_ids:
        chunks_created += await index_product(session, pid, embedder=active_embedder)

    await session.commit()
    return len(docs), len(prod_ids), chunks_created

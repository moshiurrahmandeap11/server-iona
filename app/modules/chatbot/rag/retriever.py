"""Hybrid RAG retriever: pgvector cosine + keyword/pg_trgm fused with RRF."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from app.modules.chatbot.models import KnowledgeChunk
from app.modules.chatbot.rag.embedder import GeminiEmbedder, cosine_similarity

MIN_SIMILARITY_THRESHOLD = 0.35
RRF_K = 60


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    id: uuid.UUID
    source_type: str
    source_id: uuid.UUID
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    score: float = 0.0
    vector_similarity: float = 0.0


def reciprocal_rank_fusion(
    *rankings: Sequence[tuple[uuid.UUID, float]],
    k: int = RRF_K,
) -> list[tuple[uuid.UUID, float]]:
    """Fuse multiple ranked ID lists using Reciprocal Rank Fusion (RRF)."""
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        for rank, (item_id, _raw_score) in enumerate(ranking, start=1):
            scores[item_id] = scores.get(item_id, 0.0) + (1.0 / (k + rank))
    return sorted(scores.items(), key=lambda pair: pair[1], reverse=True)


def _keyword_score(query: str, content: str) -> float:
    tokens = [tok for tok in query.lower().split() if len(tok) >= 2]
    if not tokens:
        return 0.0
    haystack = content.lower()
    hits = sum(1 for tok in tokens if tok in haystack)
    return hits / len(tokens)


class HybridRetriever:
    """Combines vector similarity (pgvector) and keyword matching via RRF."""

    def __init__(
        self,
        *,
        embedder: GeminiEmbedder | None = None,
        min_similarity: float = MIN_SIMILARITY_THRESHOLD,
    ) -> None:
        self._embedder = embedder or GeminiEmbedder()
        self._min_similarity = min_similarity

    async def retrieve(
        self,
        session: AsyncSession,
        query: str,
        *,
        top_k: int = 6,
    ) -> list[RetrievedChunk]:
        cleaned = query.strip()
        if not cleaned:
            return []

        query_vec = await self._embedder.embed_text(cleaned)
        by_id: dict[uuid.UUID, KnowledgeChunk] = {}
        vector_sims: dict[uuid.UUID, float] = {}
        vector_ranking: list[tuple[uuid.UUID, float]] = []
        keyword_ranking: list[tuple[uuid.UUID, float]] = []

        # 1. Keyword / ILIKE candidate search (works across PostgreSQL & SQLite tests)
        tokens = [tok for tok in cleaned.split() if len(tok) >= 2][:6]
        if tokens:
            kw_stmt = (
                select(KnowledgeChunk)
                .where(or_(*(col(KnowledgeChunk.content).ilike(f"%{t}%") for t in tokens)))
                .limit(top_k * 4)
            )
            kw_rows = list((await session.execute(kw_stmt)).scalars().all())
            scored_kw: list[tuple[uuid.UUID, float]] = []
            for row in kw_rows:
                kw_s = _keyword_score(cleaned, row.content)
                if kw_s >= self._min_similarity:
                    by_id[row.id] = row
                    scored_kw.append((row.id, kw_s))
            scored_kw.sort(key=lambda pair: pair[1], reverse=True)
            keyword_ranking = scored_kw

        # 2. Vector similarity search via pgvector (on PostgreSQL)
        if query_vec is not None:
            try:
                dialect = session.get_bind().dialect.name
            except Exception:
                dialect = ""
            if dialect == "postgresql":
                distance_expr = KnowledgeChunk.embedding.cosine_distance(query_vec)  # type: ignore[union-attr]
                vec_stmt = (
                    select(KnowledgeChunk, (1.0 - distance_expr).label("similarity"))
                    .where(col(KnowledgeChunk.embedding).is_not(None))
                    .order_by(distance_expr.asc())
                    .limit(top_k * 4)
                )
                for row, sim in (await session.execute(vec_stmt)).all():
                    sim_f = float(sim or 0.0)
                    if sim_f >= self._min_similarity:
                        by_id[row.id] = row
                        vector_sims[row.id] = sim_f
                        vector_ranking.append((row.id, sim_f))
            else:
                # Non-Postgres fallback (in-memory cosine)
                all_stmt = (
                    select(KnowledgeChunk)
                    .where(col(KnowledgeChunk.embedding).is_not(None))
                    .limit(500)
                )
                scored_vec: list[tuple[uuid.UUID, float]] = []
                for row in (await session.execute(all_stmt)).scalars().all():
                    emb = row.embedding
                    if emb is not None:
                        sim_f = cosine_similarity(query_vec, list(emb))
                        if sim_f >= self._min_similarity:
                            by_id[row.id] = row
                            vector_sims[row.id] = sim_f
                            scored_vec.append((row.id, sim_f))
                scored_vec.sort(key=lambda pair: pair[1], reverse=True)
                vector_ranking = scored_vec

        if not vector_ranking and not keyword_ranking:
            return []

        fused = reciprocal_rank_fusion(vector_ranking, keyword_ranking)
        results: list[RetrievedChunk] = []
        for chunk_id, rrf_score in fused[:top_k]:
            chunk = by_id.get(chunk_id)
            if chunk is None:
                continue
            results.append(
                RetrievedChunk(
                    id=chunk.id,
                    source_type=chunk.source_type,
                    source_id=chunk.source_id,
                    content=chunk.content,
                    metadata=dict(chunk.metadata_ or {}),
                    score=rrf_score,
                    vector_similarity=vector_sims.get(chunk_id, 0.0),
                )
            )
        return results

    async def count_chunks(self, session: AsyncSession) -> int:
        stmt = select(func.count()).select_from(KnowledgeChunk)
        return int((await session.execute(stmt)).scalar_one())

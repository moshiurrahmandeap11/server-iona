"""Hybrid RAG pipeline (chunker, Gemini embedder, RRF retriever, indexer)."""

from app.modules.chatbot.rag.chunker import KnowledgeChunkDraft, chunk_document, chunk_product
from app.modules.chatbot.rag.embedder import EMBEDDING_DIM, GeminiEmbedder, cosine_similarity
from app.modules.chatbot.rag.indexer import (
    index_knowledge_document,
    index_product,
    reindex_all,
)
from app.modules.chatbot.rag.retriever import (
    MIN_SIMILARITY_THRESHOLD,
    HybridRetriever,
    RetrievedChunk,
    reciprocal_rank_fusion,
)

__all__ = [
    "EMBEDDING_DIM",
    "MIN_SIMILARITY_THRESHOLD",
    "GeminiEmbedder",
    "HybridRetriever",
    "KnowledgeChunkDraft",
    "RetrievedChunk",
    "chunk_document",
    "chunk_product",
    "cosine_similarity",
    "index_knowledge_document",
    "index_product",
    "reciprocal_rank_fusion",
    "reindex_all",
]

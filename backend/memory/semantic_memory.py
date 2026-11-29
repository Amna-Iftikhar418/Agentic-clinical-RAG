"""Persistent semantic memory isolated by authenticated user and role.

Embeddings are generated locally with FastEmbed and stored as JSON in PostgreSQL,
so no third-party vector database or pgvector extension is required.
"""
import logging
import os
import math
from functools import lru_cache

from sqlalchemy import select, desc

from backend.models.agent_semantic_memory import AgentSemanticMemory

logger = logging.getLogger(__name__)
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
SIMILARITY_THRESHOLD = float(os.getenv("SEMANTIC_MEMORY_THRESHOLD", "0.42"))


@lru_cache(maxsize=1)
def _embedder():
    from fastembed import TextEmbedding
    return TextEmbedding(model_name=EMBEDDING_MODEL)


def embed_text(text: str) -> list[float]:
    cleaned = (text or "").strip()
    if not cleaned:
        return []
    vector = next(_embedder().embed([cleaned]))
    return [float(value) for value in vector]


def _cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    left_norm = math.sqrt(sum(a * a for a in left))
    right_norm = math.sqrt(sum(b * b for b in right))
    return dot / (left_norm * right_norm) if left_norm and right_norm else 0.0


def remember(db, *, user_id: int, role: str, thread_id: str, text: str) -> None:
    text = (text or "").strip()
    if len(text) < 20:
        return
    vector = embed_text(text)
    if not vector:
        return
    db.add(AgentSemanticMemory(
        user_id=user_id,
        role=role,
        thread_id=thread_id,
        memory_text=text[:5000],
        embedding=vector,
    ))
    # The caller owns the transaction so transcript, semantic and episodic
    # records can be committed atomically with the conversation existence check.
    db.flush()


def recall(db, *, user_id: int, role: str, query: str, limit: int = 4) -> list[str]:
    query_vector = embed_text(query)
    if not query_vector:
        return []
    rows = list(db.scalars(
        select(AgentSemanticMemory)
        .where(
            AgentSemanticMemory.user_id == user_id,
            AgentSemanticMemory.role == role,
        )
        .order_by(desc(AgentSemanticMemory.created_at), desc(AgentSemanticMemory.id))
        .limit(2000)
    ).all())
    ranked = sorted(
        (( _cosine(query_vector, row.embedding or []), row) for row in rows),
        key=lambda pair: pair[0],
        reverse=True,
    )
    return [
        row.memory_text
        for score, row in ranked
        if score >= SIMILARITY_THRESHOLD
    ][:limit]


def delete_thread_memories(db, *, user_id: int, role: str, thread_id: str) -> None:
    rows = db.scalars(select(AgentSemanticMemory).where(
        AgentSemanticMemory.user_id == user_id,
        AgentSemanticMemory.role == role,
        AgentSemanticMemory.thread_id == thread_id,
    )).all()
    for row in rows:
        db.delete(row)

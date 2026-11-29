"""Persistent semantic memory isolated by authenticated user and role.

Embeddings are generated locally with FastEmbed and stored as JSON in PostgreSQL,
so no third-party vector database or pgvector extension is required.
"""
import logging
import math
import os
import re
from functools import lru_cache

from sqlalchemy import delete, desc, select

from backend.models.agent_semantic_memory import AgentSemanticMemory

logger = logging.getLogger(__name__)
EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
SIMILARITY_THRESHOLD = float(os.getenv("SEMANTIC_MEMORY_THRESHOLD", "0.42"))
MAX_MEMORY_CHARS = int(os.getenv("SEMANTIC_MEMORY_MAX_CHARS", "5000"))
RECALL_SCAN_LIMIT = int(os.getenv("SEMANTIC_MEMORY_RECALL_SCAN_LIMIT", "2000"))
PER_USER_MEMORY_LIMIT = int(os.getenv("SEMANTIC_MEMORY_PER_USER_LIMIT", "500"))
DEDUP_SIMILARITY = float(os.getenv("SEMANTIC_MEMORY_DEDUP_SIMILARITY", "0.97"))

_EMAIL_RE = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.I)
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d\s().-]{7,}\d)")
_LONG_ID_RE = re.compile(r"\b\d{6,}\b")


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


def _normalize_memory_text(text: str) -> str:
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return ""
    text = _EMAIL_RE.sub("[redacted-email]", text)
    text = _PHONE_RE.sub("[redacted-phone]", text)
    text = _LONG_ID_RE.sub("[redacted-id]", text)
    return text[:MAX_MEMORY_CHARS]


def _enforce_user_memory_limit(db, *, user_id: int, role: str) -> None:
    if PER_USER_MEMORY_LIMIT <= 0:
        return
    rows = list(
        db.scalars(
            select(AgentSemanticMemory)
            .where(
                AgentSemanticMemory.user_id == user_id,
                AgentSemanticMemory.role == role,
            )
            .order_by(desc(AgentSemanticMemory.created_at), desc(AgentSemanticMemory.id))
            .offset(PER_USER_MEMORY_LIMIT)
        ).all()
    )
    for row in rows:
        db.delete(row)


def remember(db, *, user_id: int, role: str, thread_id: str, text: str) -> None:
    text = _normalize_memory_text(text)
    if len(text) < 20:
        return
    vector = embed_text(text)
    if not vector:
        return

    recent_rows = list(
        db.scalars(
            select(AgentSemanticMemory)
            .where(
                AgentSemanticMemory.user_id == user_id,
                AgentSemanticMemory.role == role,
            )
            .order_by(desc(AgentSemanticMemory.created_at), desc(AgentSemanticMemory.id))
            .limit(50)
        ).all()
    )
    for row in recent_rows:
        existing = (row.memory_text or "").strip()
        if not existing:
            continue
        if existing.lower() == text.lower():
            return
        if _cosine(vector, row.embedding or []) >= DEDUP_SIMILARITY:
            # Keep the newest text/timestamp when the user restates the same fact.
            row.thread_id = thread_id
            row.memory_text = text
            row.embedding = vector
            db.flush()
            return

    db.add(AgentSemanticMemory(
        user_id=user_id,
        role=role,
        thread_id=thread_id,
        memory_text=text,
        embedding=vector,
    ))
    db.flush()
    _enforce_user_memory_limit(db, user_id=user_id, role=role)
    # The caller owns the transaction so transcript, semantic and episodic
    # records can be committed atomically with the conversation existence check.
    db.flush()


def recall(db, *, user_id: int, role: str, query: str, limit: int = 4) -> list[str]:
    query_vector = embed_text(query)
    if not query_vector or limit <= 0:
        return []
    rows = list(db.scalars(
        select(AgentSemanticMemory)
        .where(
            AgentSemanticMemory.user_id == user_id,
            AgentSemanticMemory.role == role,
        )
        .order_by(desc(AgentSemanticMemory.created_at), desc(AgentSemanticMemory.id))
        .limit(max(RECALL_SCAN_LIMIT, limit))
    ).all())
    ranked = sorted(
        ((_cosine(query_vector, row.embedding or []), row) for row in rows),
        key=lambda pair: pair[0],
        reverse=True,
    )
    seen: set[str] = set()
    results: list[str] = []
    for score, row in ranked:
        if score < SIMILARITY_THRESHOLD:
            continue
        text = (row.memory_text or "").strip()
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        results.append(text)
        if len(results) >= limit:
            break
    return results


def delete_thread_memories(db, *, user_id: int, role: str, thread_id: str) -> None:
    db.execute(
        delete(AgentSemanticMemory).where(
            AgentSemanticMemory.user_id == user_id,
            AgentSemanticMemory.role == role,
            AgentSemanticMemory.thread_id == thread_id,
        )
    )
    db.flush()

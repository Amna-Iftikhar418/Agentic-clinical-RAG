import os

os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.config.database import Base
from backend.models.agent_semantic_memory import AgentSemanticMemory
from backend.models.auth_user import AuthUser
from backend.models.patient import Patient


def _db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    return engine, Session()


def test_semantic_remember_redacts_dedupes_and_limits(monkeypatch):
    import backend.memory.semantic_memory as semantic_memory

    vectors = {
        "User stated/requested: My email is person@example.com and phone +923001234567": [1.0, 0.0],
        "User stated/requested: My email is [redacted-email] and phone [redacted-phone]": [1.0, 0.0],
        "User stated/requested: I need a cleaning appointment": [0.0, 1.0],
        "User stated/requested: I need a whitening appointment": [0.0, 0.9],
    }

    def fake_embed(text):
        return vectors.get(text, [0.5, 0.5])

    monkeypatch.setattr(semantic_memory, "embed_text", fake_embed)
    monkeypatch.setattr(semantic_memory, "PER_USER_MEMORY_LIMIT", 2)
    monkeypatch.setattr(semantic_memory, "DEDUP_SIMILARITY", 0.99)

    engine, db = _db()
    try:
        patient = Patient(full_name="Test", phone="+923001234567")
        db.add(patient)
        db.flush()
        user = AuthUser(email="sem@example.com", password_hash="x", role="patient", patient_id=patient.id)
        db.add(user)
        db.flush()

        semantic_memory.remember(db, user_id=user.id, role="patient", thread_id="t1", text="User stated/requested: My email is person@example.com and phone +923001234567")
        semantic_memory.remember(db, user_id=user.id, role="patient", thread_id="t2", text="User stated/requested: My email is [redacted-email] and phone [redacted-phone]")
        semantic_memory.remember(db, user_id=user.id, role="patient", thread_id="t1", text="User stated/requested: I need a cleaning appointment")
        semantic_memory.remember(db, user_id=user.id, role="patient", thread_id="t1", text="User stated/requested: I need a whitening appointment")
        db.commit()

        rows = list(db.scalars(select(AgentSemanticMemory).where(AgentSemanticMemory.user_id == user.id).order_by(AgentSemanticMemory.id)).all())
        assert len(rows) == 2
        assert all("[redacted-email]" in r.memory_text or "appointment" in r.memory_text for r in rows)
        assert all("person@example.com" not in r.memory_text for r in rows)
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_semantic_recall_filters_by_threshold_and_dedupes(monkeypatch):
    import backend.memory.semantic_memory as semantic_memory

    def fake_embed(text):
        mapping = {
            "need cleaning": [1.0, 0.0],
            "User stated/requested: cleaning": [0.99, 0.01],
            "User stated/requested: cleaning duplicate": [0.98, 0.02],
            "User stated/requested: billing question": [0.0, 1.0],
        }
        return mapping[text]

    monkeypatch.setattr(semantic_memory, "embed_text", fake_embed)
    monkeypatch.setattr(semantic_memory, "SIMILARITY_THRESHOLD", 0.5)

    engine, db = _db()
    try:
        user = AuthUser(email="sem2@example.com", password_hash="x", role="patient")
        db.add(user)
        db.flush()
        db.add_all([
            AgentSemanticMemory(user_id=user.id, role="patient", thread_id="t1", memory_text="User stated/requested: cleaning", embedding=[0.99, 0.01]),
            AgentSemanticMemory(user_id=user.id, role="patient", thread_id="t2", memory_text="User stated/requested: cleaning", embedding=[0.98, 0.02]),
            AgentSemanticMemory(user_id=user.id, role="patient", thread_id="t3", memory_text="User stated/requested: billing question", embedding=[0.0, 1.0]),
        ])
        db.commit()

        results = semantic_memory.recall(db, user_id=user.id, role="patient", query="need cleaning", limit=4)
        assert results == ["User stated/requested: cleaning"]
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()

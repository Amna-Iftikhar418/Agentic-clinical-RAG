import os
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
from types import SimpleNamespace

from backend.memory.episodic_memory import format_episode_context, recent_episodes


def test_episode_context_marks_records_as_historical_and_requires_live_recheck():
    episode = SimpleNamespace(
        event_type="find_available_slots",
        success=False,
        user_request="Find Dr Adnan tomorrow at 2 PM",
        outcome={"slots": [], "message": "Requested slot unavailable"},
    )
    context = format_episode_context([episode])

    assert "RELEVANT PAST ROLE-SCOPED EXPERIENCES" in context
    assert "Requested slot unavailable" in context
    assert "historical context" in context
    assert "re-check current database availability" in context


def test_tool_execution_is_persisted_with_authenticated_account_scope():
    import os
    os.environ.setdefault("GROQ_API_KEY", "test-key")
    os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from backend.config.database import Base
    from backend.models.auth_user import AuthUser
    from backend.models.patient import Patient
    from backend.models.agent_episode import AgentEpisode
    from backend.memory.episodic_memory import record_tool_episodes

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        patient = Patient(full_name="Test Patient", phone="+923001234567")
        db.add(patient)
        db.flush()
        user = AuthUser(
            email="episode@example.com",
            password_hash="test-hash",
            role="patient",
            patient_id=patient.id,
        )
        db.add(user)
        db.flush()
        messages = [
            SimpleNamespace(type="ai", tool_calls=[{
                "name": "find_available_slots",
                "args": {"date": "tomorrow"},
                "id": "call-1",
                "type": "tool_call",
            }]),
            SimpleNamespace(
                type="tool",
                content='{"success": false, "error": "Requested slot unavailable"}',
                tool_call_id="call-1",
                name="find_available_slots",
            ),
        ]
        count = record_tool_episodes(
            db,
            user_id=user.id,
            role="patient",
            patient_id=patient.id,
            thread_id="thread-episode-test",
            user_request="Find a slot tomorrow",
            result_messages=messages,
        )
        db.commit()
        episode = db.scalar(select(AgentEpisode).where(AgentEpisode.thread_id == "thread-episode-test"))
        assert count == 1
        assert episode.user_id == user.id
        assert episode.role == "patient"
        assert episode.patient_id == patient.id
        assert episode.success is False
        assert episode.outcome["error"] == "Requested slot unavailable"
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_recent_episodes_prefers_query_relevant_same_account_records():
    import os
    os.environ.setdefault("GROQ_API_KEY", "test-key")
    os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from backend.config.database import Base
    from backend.models.agent_episode import AgentEpisode
    from backend.models.auth_user import AuthUser
    from backend.models.patient import Patient

    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    try:
        patient = Patient(full_name="Test Patient", phone="+923001234567")
        db.add(patient)
        db.flush()
        user = AuthUser(email="episode2@example.com", password_hash="x", role="patient", patient_id=patient.id)
        db.add(user)
        db.flush()
        db.add_all([
            AgentEpisode(
                user_id=user.id, role="patient", patient_id=patient.id, thread_id="t1",
                event_type="book_my_appointment", user_request="Book cleaning tomorrow",
                action_arguments={"date": "tomorrow"}, outcome={"success": True}, success=True,
            ),
            AgentEpisode(
                user_id=user.id, role="patient", patient_id=patient.id, thread_id="t1",
                event_type="find_available_slots", user_request="Find slot for Dr Adnan",
                action_arguments={"dentist_name": "Adnan"}, outcome={"slots": []}, success=False,
            ),
        ])
        db.commit()

        episodes = recent_episodes(db, user_id=user.id, role="patient", patient_id=patient.id, query="available slot Adnan", limit=1)
        assert len(episodes) == 1
        assert episodes[0].event_type == "find_available_slots"
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()

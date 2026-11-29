import os
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")

from types import SimpleNamespace
import pytest
from fastapi import HTTPException

from backend.routes import auth


class FakeDB:
    def __init__(self, user, person):
        self.user = user
        self.person = person

    def scalar(self, statement):
        return self.user

    def get(self, model, key):
        if model is auth.AuthUser:
            return self.user
        return self.person


def test_conversational_email_never_issues_auth_token():
    user = SimpleNamespace(id=8, email="patient@example.com", role="patient", patient_id=3, dentist_id=None)
    person = SimpleNamespace(active=True, full_name="Test Patient")
    db = FakeDB(user, person)
    result = auth.registration_assistant(
        auth.AssistantIn(
            message="patient@example.com",
            history=[{"role": "assistant", "content": "What is your registered email address? Login"}],
        ),
        db,
    )
    assert result["action"] == "prompt_secure_login"
    assert "token" not in result
    assert "password" in result["reply"].lower()


def test_auth_secret_rejects_placeholder(monkeypatch):
    monkeypatch.setattr(auth.settings, "auth_secret", "generate-at-least-32-random-characters-and-keep-it-private")
    with pytest.raises(RuntimeError, match="AUTH_SECRET"):
        auth.validate_auth_secret()


def test_bearer_header_is_required():
    with pytest.raises(HTTPException) as exc:
        auth.bearer_token(None)
    assert exc.value.status_code == 401


def test_existing_token_is_rejected_after_linked_patient_is_deactivated(monkeypatch):
    monkeypatch.setattr(auth.settings, "auth_secret", "test-secret-with-at-least-32-characters-long")
    user = SimpleNamespace(id=8, role="patient", patient_id=3, dentist_id=None)
    inactive_person = SimpleNamespace(active=False)
    token = auth._token(user)
    with pytest.raises(HTTPException) as exc:
        auth.current_user(token, FakeDB(user, inactive_person))
    assert exc.value.status_code == 403
    assert "inactive" in exc.value.detail.lower()


def test_existing_token_is_accepted_while_linked_account_is_active(monkeypatch):
    monkeypatch.setattr(auth.settings, "auth_secret", "test-secret-with-at-least-32-characters-long")
    user = SimpleNamespace(id=8, role="patient", patient_id=3, dentist_id=None)
    active_person = SimpleNamespace(active=True)
    token = auth._token(user)
    assert auth.current_user(token, FakeDB(user, active_person)) is user

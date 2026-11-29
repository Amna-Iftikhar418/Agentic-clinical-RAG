import os
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from backend.routes import auth
from backend.routes.chat import _identity


class FakeDB:
    def __init__(self, user, person=None):
        self.user = user
        self.person = person
    def get(self, model, key):
        return self.user if model is auth.AuthUser else self.person


def test_admin_identity_has_no_patient_or_dentist_scope():
    admin = SimpleNamespace(id=1, role="admin", patient_id=None, dentist_id=None)
    assert _identity(admin) == {"role": "admin", "patient_id": None, "dentist_id": None}


def test_admin_token_does_not_require_patient_or_dentist_record(monkeypatch):
    monkeypatch.setattr(auth.settings, "auth_secret", "test-secret-with-at-least-32-characters-long")
    admin = SimpleNamespace(id=1, role="admin", patient_id=None, dentist_id=None, password_hash="hash-v1")
    token = auth._token(admin)
    assert auth.current_user(token, FakeDB(admin)) is admin


def test_password_change_invalidates_previously_issued_token(monkeypatch):
    monkeypatch.setattr(auth.settings, "auth_secret", "test-secret-with-at-least-32-characters-long")
    user = SimpleNamespace(id=8, role="patient", patient_id=3, dentist_id=None, password_hash="hash-v1")
    token = auth._token(user)
    user.password_hash = "hash-v2"
    with pytest.raises(HTTPException) as exc:
        auth.current_user(token, FakeDB(user, SimpleNamespace(active=True)))
    assert exc.value.status_code == 401


def test_pending_dentist_is_not_authenticated(monkeypatch):
    monkeypatch.setattr(auth.settings, "auth_secret", "test-secret-with-at-least-32-characters-long")
    dentist_user = SimpleNamespace(id=9, role="doctor", patient_id=None, dentist_id=4, password_hash="hash-v1")
    token = auth._token(dentist_user)
    pending = SimpleNamespace(active=False, approval_status="pending")
    with pytest.raises(HTTPException) as exc:
        auth.current_user(token, FakeDB(dentist_user, pending))
    assert exc.value.status_code == 403
    assert "approval" in exc.value.detail.lower()

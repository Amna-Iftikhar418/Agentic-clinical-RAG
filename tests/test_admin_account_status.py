import os
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from backend.routes import admin


class FakeDB:
    def __init__(self, dentist=None, patient=None):
        self.records = {admin.Dentist: dentist, admin.Patient: patient}
        self.added = []
        self.commits = 0

    def get(self, model, record_id):
        record = self.records.get(model)
        return record if record is not None and record.id == record_id else None

    def add(self, value):
        self.added.append(value)

    def commit(self):
        self.commits += 1

    def refresh(self, value):
        return None


def test_admin_can_deactivate_dentist_and_audit_is_written(monkeypatch):
    dentist = SimpleNamespace(id=7, active=True, approval_status="approved")
    admin_user = SimpleNamespace(id=1, role="admin")
    db = FakeDB(dentist=dentist)
    monkeypatch.setattr(admin, "require_admin", lambda authorization, db: admin_user)

    result = admin.deactivate_dentist(7, admin.StatusChangeIn(reason="Staff leave"), None, db)

    assert result["active"] is False
    assert dentist.active is False
    assert db.commits == 1
    assert db.added[0].action == "dentist.deactivate"
    assert "Staff leave" in db.added[0].details


def test_admin_can_reactivate_patient_and_audit_is_written(monkeypatch):
    patient = SimpleNamespace(id=11, active=False)
    admin_user = SimpleNamespace(id=1, role="admin")
    db = FakeDB(patient=patient)
    monkeypatch.setattr(admin, "require_admin", lambda authorization, db: admin_user)

    result = admin.activate_patient(11, admin.StatusChangeIn(reason="Verified"), None, db)

    assert result["active"] is True
    assert patient.active is True
    assert db.added[0].action == "patient.activate"
    assert "Verified" in db.added[0].details


def test_unapproved_dentist_cannot_be_activated(monkeypatch):
    dentist = SimpleNamespace(id=8, active=False, approval_status="pending")
    admin_user = SimpleNamespace(id=1, role="admin")
    db = FakeDB(dentist=dentist)
    monkeypatch.setattr(admin, "require_admin", lambda authorization, db: admin_user)

    with pytest.raises(HTTPException) as exc:
        admin.activate_dentist(8, admin.StatusChangeIn(), None, db)

    assert exc.value.status_code == 409
    assert dentist.active is False
    assert db.commits == 0

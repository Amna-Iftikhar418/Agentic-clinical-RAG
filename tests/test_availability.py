import pytest
import os
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
os.environ.setdefault("GROQ_API_KEY", "test-key")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test.db")
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from backend.config.database import Base
from backend.models import Patient, Dentist, DentistSchedule
from backend.services.availability_service import check_slot, find_slots, CLINIC_TZ

@pytest.fixture
def db():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine, autoflush=False)
    session = Session()
    yield session
    session.close(); Base.metadata.drop_all(engine); engine.dispose()


def _future_weekday():
    d = datetime.now(CLINIC_TZ).date() + timedelta(days=1)
    return d

def _dentist(db, name, weekday):
    d = Dentist(full_name=name, specialization="Endodontist", active=True)
    db.add(d); db.flush()
    db.add(DentistSchedule(dentist_id=d.id, weekday=weekday, start_time=time(9), end_time=time(17), slot_minutes=30, active=True))
    db.commit(); return d

def test_check_slot_converts_utc_to_lahore(db):
    day = _future_weekday(); dentist = _dentist(db, "Dr A", day.weekday())
    # 10:00 UTC is 15:00 in Lahore and must be checked as 15:00.
    ok, _, _ = check_slot(db, dentist.id, datetime.combine(day, time(10), tzinfo=ZoneInfo("UTC")))
    assert ok
    # 04:30 UTC is 09:30 Lahore and is a valid half-hour slot.
    ok, _, _ = check_slot(db, dentist.id, datetime.combine(day, time(4, 30), tzinfo=ZoneInfo("UTC")))
    assert ok

def test_check_slot_rejects_seconds(db):
    day = _future_weekday(); dentist = _dentist(db, "Dr A", day.weekday())
    ok, message, _ = check_slot(db, dentist.id, datetime.combine(day, time(9, 0, 30), tzinfo=CLINIC_TZ))
    assert not ok and "whole-minute" in message

def test_find_slots_skips_past_and_interleaves_dentists(db):
    day = _future_weekday()
    a = _dentist(db, "Dr A", day.weekday())
    b = _dentist(db, "Dr B", day.weekday())
    # A start time earlier today is normalized/skipped rather than raising.
    earlier_today = datetime.now(CLINIC_TZ).replace(hour=8, minute=0, second=0, microsecond=0)
    slots = find_slots(db, "Endodontist", earlier_today, limit=8)
    assert len(slots) == 8
    assert {s["dentist_id"] for s in slots} == {a.id, b.id}
    assert all(datetime.fromisoformat(s["start_at"]).utcoffset().total_seconds() == 5 * 3600 for s in slots)

def test_schedule_validation_rejects_bad_weekday_and_duration(db):
    from backend.services.dentist_service import create_schedule
    from backend.schemas.dentist import DentistCreate
    from datetime import time
    from backend.services.dentist_service import create_dentist
    dentist = create_dentist(db, DentistCreate(full_name="Dr Test", specialization="General"))
    with pytest.raises(ValueError):
        create_schedule(db, dentist.id, 9, time(9), time(17), 30)
    with pytest.raises(ValueError):
        create_schedule(db, dentist.id, 0, time(9), time(17), 45)

def test_phone_formats_normalize_to_same_value():
    from backend.schemas.patient import normalize_phone
    assert normalize_phone("03001234567") == normalize_phone("+923001234567")


def test_exact_date_search_does_not_return_other_days(db):
    requested_day = _future_weekday()
    dentist = _dentist(db, "Dr Exact", requested_day.weekday())
    requested_start = datetime.combine(requested_day, time(14), tzinfo=CLINIC_TZ)
    slots = find_slots(
        db,
        start_at=requested_start,
        limit=20,
        dentist_id=dentist.id,
        exact_date=True,
    )
    assert slots
    assert {slot["date"] for slot in slots} == {requested_day.isoformat()}
    assert all(slot["time_24h"] >= "14:00" for slot in slots)
    assert all(slot["time_12h"].endswith(("PM", "AM")) for slot in slots)


def test_default_search_does_not_skip_morning_slots_on_next_workday(db):
    # Configure the next weekday as a working day and ensure default search
    # starts from the current moment rather than tomorrow at the current clock.
    today = datetime.now(CLINIC_TZ).date()
    target_day = today + timedelta(days=1)
    dentist = _dentist(db, "Dr Morning", target_day.weekday())
    slots = find_slots(db, dentist_id=dentist.id, limit=3)
    assert slots
    assert slots[0]["date"] == target_day.isoformat()
    assert slots[0]["time_24h"] == "09:00"

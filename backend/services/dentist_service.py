from sqlalchemy import select
from backend.models.dentist import Dentist
from backend.models.dentist_schedule import DentistSchedule
from backend.services.activity_service import log_activity

def _audit(db, action, details):
    try: log_activity(db, action, "success", details)
    except Exception: db.rollback()

def create_dentist(db, data):
    try:
        obj = Dentist(**data.model_dump()); db.add(obj); db.commit(); db.refresh(obj)
        _audit(db, "dentist.create", f"Created dentist #{obj.id}"); return obj
    except Exception as exc:
        db.rollback()
        try: log_activity(db, "dentist.create", "failed", str(exc))
        except Exception: db.rollback()
        raise

def list_dentists(db):
    return list(db.scalars(select(Dentist).where(
        Dentist.active.is_(True),
        Dentist.approval_status == "approved",
    ).order_by(Dentist.full_name)).all())

def create_schedule(db, dentist_id, weekday, start_time, end_time, slot_minutes=30):
    try:
        dentist = db.get(Dentist, dentist_id)
        if not dentist: raise ValueError("Dentist not found")
        if not dentist.active or dentist.approval_status != "approved":
            raise ValueError("Dentist account is not approved and active.")
        if not isinstance(weekday, int) or not 0 <= weekday <= 6: raise ValueError("Weekday must be between 0 (Monday) and 6 (Sunday).")
        if start_time.tzinfo is not None and start_time.utcoffset() is not None: raise ValueError("Schedule times must be timezone-naive local clinic times.")
        if end_time.tzinfo is not None and end_time.utcoffset() is not None: raise ValueError("Schedule times must be timezone-naive local clinic times.")
        if not isinstance(slot_minutes, int) or not 10 <= slot_minutes <= 240: raise ValueError("Slot duration must be between 10 and 240 minutes.")
        duration = (end_time.hour * 60 + end_time.minute) - (start_time.hour * 60 + start_time.minute)
        if duration <= 0 or duration % slot_minutes: raise ValueError("Working duration must be positive and divisible by slot duration.")
        row = db.scalar(select(DentistSchedule).where(DentistSchedule.dentist_id == dentist_id, DentistSchedule.weekday == weekday))
        if row:
            row.start_time = start_time; row.end_time = end_time; row.slot_minutes = slot_minutes; row.active = True
        else:
            row = DentistSchedule(dentist_id=dentist_id, weekday=weekday, start_time=start_time, end_time=end_time, slot_minutes=slot_minutes); db.add(row)
        db.commit(); db.refresh(row); _audit(db, "dentist.schedule.update", f"Updated schedule #{row.id} for dentist #{dentist_id}"); return row
    except Exception as exc:
        db.rollback()
        try: log_activity(db, "dentist.schedule.update", "failed", str(exc))
        except Exception: db.rollback()
        raise
def deactivate_dentist(db, dentist_id):
    dentist = db.get(Dentist, dentist_id)
    if not dentist: raise ValueError("Dentist not found")
    dentist.active = False; db.commit(); db.refresh(dentist)
    _audit(db, "dentist.deactivate", f"Deactivated dentist #{dentist.id}"); return dentist

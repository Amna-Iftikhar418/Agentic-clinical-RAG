from sqlalchemy import select, text
from backend.models.appointment import Appointment
from backend.models.patient import Patient
from backend.services.availability_service import check_slot, CLINIC_TZ
from backend.services.activity_service import log_activity

def _lock_dentist(db, dentist_id):
    # PostgreSQL serializes all booking and rescheduling writes per dentist.
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": int(dentist_id)})

def _audit(db, action, status, details):
    try:
        log_activity(db, action, status, details)
    except Exception:
        # Audit availability must not turn a committed business operation into
        # a false failure response. Production deployments should alert on this.
        db.rollback()

def book_appointment(db, patient_id, dentist_id, start_at, reason):
    try:
        if not db.get(Patient, patient_id):
            raise ValueError("Patient not found. Register the patient first.")
        _lock_dentist(db, dentist_id)
        ok, msg, end_at = check_slot(db, dentist_id, start_at)
        if not ok: raise ValueError(msg)
        local_start = start_at.replace(tzinfo=CLINIC_TZ) if start_at.tzinfo is None else start_at.astimezone(CLINIC_TZ)
        obj = Appointment(patient_id=patient_id, dentist_id=dentist_id,
                          start_at=local_start.replace(tzinfo=None) if db.bind.dialect.name == "sqlite" else local_start,
                          end_at=end_at.replace(tzinfo=None) if db.bind.dialect.name == "sqlite" else end_at,
                          reason=reason, status="booked")
        db.add(obj); db.commit(); db.refresh(obj)
        _audit(db, "appointment.book", "success", f"Appointment #{obj.id} booked")
        return obj
    except Exception as exc:
        db.rollback(); _audit(db, "appointment.book", "failed", str(exc)); raise

def list_appointments(db, patient_id, upcoming_only=False):
    from datetime import datetime
    from zoneinfo import ZoneInfo
    stmt = select(Appointment).where(Appointment.patient_id == patient_id).order_by(Appointment.start_at)
    if upcoming_only:
        now_local = datetime.now(ZoneInfo("Asia/Karachi"))
        if db.bind.dialect.name == "sqlite": now_local = now_local.replace(tzinfo=None)
        stmt = stmt.where(Appointment.start_at >= now_local, Appointment.status == "booked")
    return list(db.scalars(stmt).all())

def get_appointment(db, appointment_id):
    obj = db.get(Appointment, appointment_id)
    if not obj: raise ValueError("Appointment not found.")
    return obj

def cancel_appointment(db, appointment_id, patient_id):
    try:
        if not patient_id: raise ValueError("Patient ownership is required.")
        obj = get_appointment(db, appointment_id)
        if obj.patient_id != patient_id: raise ValueError("This appointment does not belong to the supplied patient.")
        if obj.status != "booked": raise ValueError(f"Appointment is already {obj.status}.")
        obj.status = "cancelled"; db.commit(); db.refresh(obj)
        _audit(db, "appointment.cancel", "success", f"Cancelled appointment #{obj.id}")
        return obj
    except Exception as exc:
        db.rollback(); _audit(db, "appointment.cancel", "failed", str(exc)); raise

def reschedule_appointment(db, appointment_id, new_start, patient_id):
    try:
        if not patient_id: raise ValueError("Patient ownership is required.")
        obj = get_appointment(db, appointment_id)
        if obj.patient_id != patient_id: raise ValueError("This appointment does not belong to the supplied patient.")
        if obj.status != "booked": raise ValueError("Only booked appointments can be rescheduled.")
        _lock_dentist(db, obj.dentist_id)
        old_status = obj.status; obj.status = "rescheduling"; db.flush()
        ok, msg, new_end = check_slot(db, obj.dentist_id, new_start)
        if not ok: raise ValueError(msg)
        local_start = new_start.replace(tzinfo=CLINIC_TZ) if new_start.tzinfo is None else new_start.astimezone(CLINIC_TZ)
        if db.bind.dialect.name == "sqlite":
            obj.start_at = local_start.replace(tzinfo=None); obj.end_at = new_end.replace(tzinfo=None)
        else:
            obj.start_at = local_start; obj.end_at = new_end
        obj.status = old_status; db.commit(); db.refresh(obj)
        _audit(db, "appointment.reschedule", "success", f"Rescheduled appointment #{obj.id}")
        return obj
    except Exception as exc:
        db.rollback(); _audit(db, "appointment.reschedule", "failed", str(exc)); raise

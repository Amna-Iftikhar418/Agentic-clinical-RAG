from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from backend.models.patient import Patient
from backend.services.activity_service import log_activity

def _audit(db, action, status, detail):
    try: log_activity(db, action, status, detail)
    except Exception: db.rollback()

def create_patient(db, data):
    if db.scalar(select(Patient).where(Patient.phone == data.phone)):
        raise ValueError("A patient with this phone number already exists.")
    if data.email and db.scalar(select(Patient).where(func.lower(Patient.email) == str(data.email).lower())):
        raise ValueError("A patient with this email already exists.")
    obj = Patient(**data.model_dump()); db.add(obj)
    try: db.commit(); db.refresh(obj)
    except IntegrityError:
        db.rollback(); _audit(db, "patient.create", "failed", "Duplicate patient contact details")
        raise ValueError("A patient with these contact details already exists.")
    _audit(db, "patient.create", "success", f"Created patient #{obj.id}")
    return obj

def list_patients(db):
    return list(db.scalars(select(Patient).where(Patient.active.is_(True)).order_by(Patient.id.desc())).all())

def get_patient(db, patient_id):
    obj = db.get(Patient, patient_id)
    if not obj or not obj.active: raise ValueError("Patient not found or inactive.")
    return obj

def update_patient(db, patient_id, data):
    try:
        obj = get_patient(db, patient_id)
        values = data.model_dump(exclude_unset=True)
        phone, email = values.get("phone"), values.get("email")
        if phone and db.scalar(select(Patient).where(Patient.phone == phone, Patient.id != patient_id)):
            raise ValueError("A patient with this phone number already exists.")
        if email and db.scalar(select(Patient).where(func.lower(Patient.email) == str(email).lower(), Patient.id != patient_id)):
            raise ValueError("A patient with this email already exists.")
        for key, value in values.items():
            if value is not None: setattr(obj, key, str(value) if key == "email" else value)
        db.commit(); db.refresh(obj)
        _audit(db, "patient.update", "success", f"Updated patient #{obj.id}")
        return obj
    except Exception as exc:
        db.rollback(); _audit(db, "patient.update", "failed", str(exc)); raise

def deactivate_patient(db, patient_id):
    try:
        obj = get_patient(db, patient_id); obj.active = False; db.commit(); db.refresh(obj)
        _audit(db, "patient.deactivate", "success", f"Deactivated patient #{obj.id}")
        return obj
    except Exception as exc:
        db.rollback(); _audit(db, "patient.deactivate", "failed", str(exc)); raise

"""Patient endpoints protected by authenticated role and record ownership."""
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config.database import get_db
from backend.models.appointment import Appointment
from backend.models.patient import Patient
from backend.routes.auth import bearer_token, current_user
from backend.schemas.patient import PatientCreate, PatientUpdate, PatientOut, PatientListOut
from backend.services import patient_service

router = APIRouter(prefix="/patients", tags=["Patients"])


def _doctor_has_patient_appointment(db: Session, dentist_id: int, patient_id: int) -> bool:
    return db.scalar(select(Appointment.id).where(
        Appointment.dentist_id == dentist_id,
        Appointment.patient_id == patient_id,
        Appointment.status == "booked",
    ).limit(1)) is not None


@router.post("", response_model=PatientOut)
def create(
    data: PatientCreate,
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user = current_user(bearer_token(authorization), db)
    if user.role != "doctor" or not user.dentist_id:
        raise HTTPException(403, "Only an authenticated doctor can create a clinic patient record.")
    try:
        return patient_service.create_patient(db, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.get("", response_model=list[PatientListOut])
def listing(
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user = current_user(bearer_token(authorization), db)
    if user.role == "patient" and user.patient_id:
        return list(db.scalars(select(Patient).where(
            Patient.id == user.patient_id,
            Patient.active.is_(True),
        )).all())
    if user.role == "doctor" and user.dentist_id:
        # A doctor sees only patients who have an appointment with that doctor.
        return list(db.scalars(
            select(Patient)
            .join(Appointment, Appointment.patient_id == Patient.id)
            .where(
                Appointment.dentist_id == user.dentist_id,
                Patient.active.is_(True),
            )
            .distinct()
            .order_by(Patient.id.desc())
        ).all())
    raise HTTPException(403, "This account cannot access patient records.")


@router.patch("/{patient_id}", response_model=PatientOut)
def update(
    patient_id: int,
    data: PatientUpdate,
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user = current_user(bearer_token(authorization), db)
    is_owner = user.role == "patient" and user.patient_id == patient_id
    is_treating_doctor = (
        user.role == "doctor"
        and user.dentist_id is not None
        and _doctor_has_patient_appointment(db, user.dentist_id, patient_id)
    )
    if not (is_owner or is_treating_doctor):
        raise HTTPException(403, "You can update only your own patient profile or a patient assigned to your care.")
    try:
        return patient_service.update_patient(db, patient_id, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/{patient_id}/deactivate")
def deactivate(
    patient_id: int,
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user = current_user(bearer_token(authorization), db)
    if user.role != "admin":
        raise HTTPException(403, "Only the clinic administrator can change patient account status.")
    raise HTTPException(400, "Use the Admin account-management endpoint.")

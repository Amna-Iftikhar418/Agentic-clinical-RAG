from fastapi import APIRouter, Depends, HTTPException, Query, Header
from sqlalchemy.orm import Session
from backend.config.database import get_db
from backend.schemas.appointment import AppointmentCreate, AppointmentReschedule, AppointmentOut
from backend.services import appointment_service
from backend.routes.auth import current_user, bearer_token
router = APIRouter(prefix="/appointments", tags=["Appointments"])

@router.post("", response_model=AppointmentOut)
def book(data: AppointmentCreate, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user=current_user(bearer_token(authorization),db)
    if user.role != "patient" or user.patient_id != data.patient_id: raise HTTPException(403,"Patients can book only for their own account.")
    try: return appointment_service.book_appointment(db, data.patient_id, data.dentist_id, data.start_at, data.reason)
    except ValueError as exc: raise HTTPException(400, str(exc))

@router.get("", response_model=list[AppointmentOut])
def listing(patient_id: int = Query(gt=0), upcoming: bool = False, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user=current_user(bearer_token(authorization),db)
    if user.role != "patient" or user.patient_id != patient_id: raise HTTPException(403,"You can view only your own appointments.")
    return appointment_service.list_appointments(db, patient_id, upcoming)

@router.delete("/{appointment_id}", response_model=AppointmentOut)
def cancel(appointment_id: int, patient_id: int = Query(gt=0), authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user=current_user(bearer_token(authorization),db)
    if user.role != "patient" or user.patient_id != patient_id: raise HTTPException(403,"You can cancel only your own appointments.")
    try: return appointment_service.cancel_appointment(db, appointment_id, patient_id)
    except ValueError as exc: raise HTTPException(400, str(exc))

@router.patch("/{appointment_id}/reschedule", response_model=AppointmentOut)
def reschedule(appointment_id: int, data: AppointmentReschedule, patient_id: int = Query(gt=0), authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user=current_user(bearer_token(authorization),db)
    if user.role != "patient" or user.patient_id != patient_id: raise HTTPException(403,"You can reschedule only your own appointments.")
    try: return appointment_service.reschedule_appointment(db, appointment_id, data.start_at, patient_id)
    except ValueError as exc: raise HTTPException(400, str(exc))

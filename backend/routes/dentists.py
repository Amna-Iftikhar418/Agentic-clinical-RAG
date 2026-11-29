from datetime import time
from fastapi import APIRouter,Depends,HTTPException,Query,Header
from sqlalchemy.orm import Session
from backend.config.database import get_db
from backend.schemas.dentist import DentistCreate,DentistOut
from backend.services import dentist_service
from backend.routes.auth import current_user, bearer_token
router=APIRouter(prefix="/dentists",tags=["Dentists"])
@router.post("",response_model=DentistOut)
def create(data:DentistCreate, authorization:str|None=Header(None), db:Session=Depends(get_db)):
    current_user(bearer_token(authorization), db)
    # There is no administrator role in this application. Do not let any
    # ordinary patient or doctor provision additional clinician identities.
    raise HTTPException(403, "Dentist account creation is restricted to a clinic administrator; no administrator role is configured.")

@router.get("",response_model=list[DentistOut])
def listing(authorization:str|None=Header(None), db:Session=Depends(get_db)):
    current_user(bearer_token(authorization), db)
    return dentist_service.list_dentists(db)
@router.put("/{dentist_id}/schedule")
def schedule(dentist_id:int,weekday:int,start_time:str,end_time:str,slot_minutes:int=30,authorization:str|None=Header(None),db:Session=Depends(get_db)):
    from backend.routes.auth import current_user, bearer_token
    user=current_user(bearer_token(authorization),db)
    if user.role != "doctor" or user.dentist_id != dentist_id: raise HTTPException(403,"You can update only your own availability.")
    try:
        row=dentist_service.create_schedule(db,dentist_id,weekday,time.fromisoformat(start_time),time.fromisoformat(end_time),slot_minutes)
        return {"id":row.id,"dentist_id":row.dentist_id,"weekday":row.weekday,"start_time":row.start_time.isoformat(),"end_time":row.end_time.isoformat(),"slot_minutes":row.slot_minutes}
    except ValueError as e: raise HTTPException(400,str(e))

@router.post("/{dentist_id}/deactivate")
def deactivate(dentist_id: int, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user = current_user(bearer_token(authorization), db)
    if user.role != "admin":
        raise HTTPException(403, "Only the clinic administrator can change dentist account status.")
    raise HTTPException(400, "Use the Admin account-management endpoint.")


@router.get("/{dentist_id}/appointments")
def dentist_appointments(dentist_id: int, limit: int = Query(200, ge=1, le=500), authorization: str | None = Header(None), db: Session = Depends(get_db)):
    from sqlalchemy import select
    from backend.routes.auth import current_user, bearer_token
    from backend.models.appointment import Appointment
    from backend.models.patient import Patient
    from fastapi import HTTPException
    user = current_user(bearer_token(authorization), db)
    if user.role != "doctor" or user.dentist_id != dentist_id:
        raise HTTPException(403, "You can only view your own clinic appointments.")
    rows = db.execute(
        select(Appointment, Patient)
        .join(Patient, Patient.id == Appointment.patient_id)
        .where(Appointment.dentist_id == dentist_id)
        .order_by(Appointment.start_at)
        .limit(limit)
    ).all()
    return [{"appointment_id":a.id,"patient_id":p.id,"patient_name":p.full_name,"patient_phone":p.phone,"start_at":a.start_at.isoformat(),"end_at":a.end_at.isoformat(),"reason":a.reason,"status":a.status} for a,p in rows]


@router.get("/{dentist_id}/schedule")
def my_schedule(dentist_id: int, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    from backend.routes.auth import current_user, bearer_token
    from backend.services.report_service import schedule_summary
    user = current_user(bearer_token(authorization), db)
    if user.role != "doctor" or user.dentist_id != dentist_id:
        raise HTTPException(403, "You can view only your own weekly availability.")
    return schedule_summary(db, dentist_id)


@router.get("/directory/available")
def available_doctors(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    from sqlalchemy import select
    from backend.routes.auth import current_user, bearer_token
    from backend.models.dentist import Dentist
    from backend.services.report_service import schedule_summary
    current_user(bearer_token(authorization), db)
    dentists = db.scalars(select(Dentist).where(
        Dentist.active.is_(True),
        Dentist.approval_status == "approved",
    ).order_by(Dentist.full_name)).all()
    return [{
        "dentist_id": dentist.id,
        "full_name": dentist.full_name,
        "specialization": dentist.specialization,
        "weekly_schedule": schedule_summary(db, dentist.id),
    } for dentist in dentists]

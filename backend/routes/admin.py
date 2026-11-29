"""Admin-only clinic management endpoints."""
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select, func, desc
from sqlalchemy.orm import Session
from backend.config.database import get_db
from backend.models.auth_user import AuthUser
from backend.models.dentist import Dentist
from backend.models.patient import Patient
from backend.models.appointment import Appointment
from backend.models.activity_log import ActivityLog
from backend.routes.auth import current_user, bearer_token, _hash

router = APIRouter(prefix="/admin", tags=["Admin"])

def require_admin(authorization: str | None, db: Session):
    user = current_user(bearer_token(authorization), db)
    if user.role != "admin":
        raise HTTPException(403, "Administrator privileges are required.")
    return user

class DentistAccountIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    specialization: str = Field(min_length=2, max_length=120)

class ApprovalIn(BaseModel):
    reason: str = Field(default="", max_length=500)

class AdminCredentialUpdate(BaseModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_email: EmailStr | None = None
    new_password: str | None = Field(default=None, min_length=12, max_length=128)
    new_full_name: str | None = Field(default=None, min_length=2, max_length=120)

@router.get("/overview")
def overview(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    require_admin(authorization, db)
    return {
        "patients": db.scalar(select(func.count(Patient.id))) or 0,
        "dentists": db.scalar(select(func.count(Dentist.id)).where(Dentist.approval_status == "approved", Dentist.active.is_(True))) or 0,
        "pending_dentists": db.scalar(select(func.count(Dentist.id)).where(Dentist.approval_status == "pending")) or 0,
        "appointments": db.scalar(select(func.count(Appointment.id))) or 0,
        "booked_appointments": db.scalar(select(func.count(Appointment.id)).where(Appointment.status == "booked")) or 0,
    }

@router.get("/dentists")
def dentists(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    require_admin(authorization, db)
    rows = db.scalars(select(Dentist).order_by(Dentist.full_name)).all()
    return [{"id": d.id, "full_name": d.full_name, "specialization": d.specialization, "active": d.active, "approval_status": d.approval_status} for d in rows]

@router.post("/dentists")
def create_dentist(data: DentistAccountIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    email = data.email.lower()
    if db.scalar(select(AuthUser).where(AuthUser.email == email)):
        raise HTTPException(409, "An account with this email already exists.")
    dentist = Dentist(full_name=data.full_name.strip(), specialization=data.specialization.strip(), active=True, approval_status="approved")
    db.add(dentist); db.flush()
    account = AuthUser(email=email, password_hash=_hash(data.password), role="doctor", dentist_id=dentist.id, display_name=data.full_name.strip())
    db.add(account); db.add(ActivityLog(action="dentist.create", status="success", details=f"Admin #{admin.id} created dentist #{dentist.id}"))
    db.commit()
    return {"success": True, "dentist_id": dentist.id, "email": email, "approval_status": dentist.approval_status}

@router.post("/dentists/{dentist_id}/approve")
def approve_dentist(dentist_id: int, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    dentist = db.get(Dentist, dentist_id)
    if not dentist: raise HTTPException(404, "Dentist not found.")
    dentist.approval_status = "approved"; dentist.active = True
    db.add(ActivityLog(action="dentist.approve", status="success", details=f"Admin #{admin.id} approved dentist #{dentist.id}"))
    db.commit()
    return {"success": True, "dentist_id": dentist.id, "approval_status": dentist.approval_status}

@router.post("/dentists/{dentist_id}/reject")
def reject_dentist(dentist_id: int, data: ApprovalIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    dentist = db.get(Dentist, dentist_id)
    if not dentist: raise HTTPException(404, "Dentist not found.")
    dentist.approval_status = "rejected"; dentist.active = False
    db.add(ActivityLog(action="dentist.reject", status="success", details=f"Admin #{admin.id} rejected dentist #{dentist.id}: {data.reason}"))
    db.commit()
    return {"success": True, "dentist_id": dentist.id, "approval_status": dentist.approval_status}





class StatusChangeIn(BaseModel):
    reason: str = Field(default="", max_length=500)


def _set_account_status(kind: str, record_id: int, active: bool, admin, db: Session, reason: str = ""):
    model = Dentist if kind == "dentist" else Patient
    record = db.get(model, record_id)
    if record is None:
        raise HTTPException(404, f"{kind.title()} not found.")
    if kind == "dentist" and record.approval_status != "approved" and active:
        raise HTTPException(409, "A dentist must be approved before activation.")
    if record.active == active:
        state = "already active" if active else "already inactive"
        raise HTTPException(409, f"This {kind} is {state}.")
    record.active = active
    action = f"{kind}.{'activate' if active else 'deactivate'}"
    detail = f"Admin #{admin.id} {action}d {kind} #{record_id}. Reason: {reason.strip() or 'Not provided'}"
    db.add(ActivityLog(action=action, status="success", details=detail))
    db.commit()
    db.refresh(record)
    return {
        "success": True,
        "id": record.id,
        "active": record.active,
        "status": "active" if record.active else "inactive",
    }


@router.post("/dentists/{dentist_id}/activate")
def activate_dentist(dentist_id: int, data: StatusChangeIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    return _set_account_status("dentist", dentist_id, True, admin, db, data.reason)


@router.post("/dentists/{dentist_id}/deactivate")
def deactivate_dentist(dentist_id: int, data: StatusChangeIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    return _set_account_status("dentist", dentist_id, False, admin, db, data.reason)


@router.post("/patients/{patient_id}/activate")
def activate_patient(patient_id: int, data: StatusChangeIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    return _set_account_status("patient", patient_id, True, admin, db, data.reason)


@router.post("/patients/{patient_id}/deactivate")
def deactivate_patient(patient_id: int, data: StatusChangeIn, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    return _set_account_status("patient", patient_id, False, admin, db, data.reason)


@router.get("/memory/health")
def memory_health(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    """Admin-only diagnostic: counts by role and an actual embedding smoke test."""
    require_admin(authorization, db)
    from backend.models.agent_semantic_memory import AgentSemanticMemory
    from backend.models.agent_episode import AgentEpisode
    from sqlalchemy import func
    semantic_counts = dict(db.execute(select(AgentSemanticMemory.role, func.count(AgentSemanticMemory.id)).group_by(AgentSemanticMemory.role)).all())
    episodic_counts = dict(db.execute(select(AgentEpisode.role, func.count(AgentEpisode.id)).group_by(AgentEpisode.role)).all())
    try:
        from backend.memory.semantic_memory import embed_text, EMBEDDING_MODEL
        vector = embed_text("Dental Clinic AI semantic memory diagnostic")
        embedding_status = "ok" if vector else "empty_embedding"
        embedding_dimensions = len(vector)
    except Exception as exc:
        embedding_status = f"error: {type(exc).__name__}: {str(exc)[:250]}"
        embedding_dimensions = 0
    return {"semantic_memory": {"status": embedding_status, "model": "BAAI/bge-small-en-v1.5", "dimensions": embedding_dimensions, "records_by_role": semantic_counts}, "episodic_memory": {"status": "database_query_ok", "records_by_role": episodic_counts}, "isolation_keys": ["user_id", "role", "thread_id"]}

@router.get("/patients")
def patients(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    require_admin(authorization, db)
    rows = db.scalars(select(Patient).order_by(Patient.full_name).limit(1000)).all()
    return [{"id": p.id, "full_name": p.full_name, "phone": p.phone, "email": p.email, "active": p.active} for p in rows]

@router.get("/reports")
def reports(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    require_admin(authorization, db)
    from backend.models.patient_report import PatientReport
    rows = db.scalars(select(PatientReport).order_by(desc(PatientReport.created_at)).limit(500)).all()
    return [{"id": r.id, "patient_id": r.patient_id, "filename": r.original_name, "created_at": r.created_at.isoformat() if r.created_at else None, "text_extracted": bool((r.extracted_text or "").strip())} for r in rows]

@router.get("/appointments")
def appointments(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    require_admin(authorization, db)
    rows = db.scalars(select(Appointment).order_by(desc(Appointment.start_at)).limit(500)).all()
    return [{"id": a.id, "patient_id": a.patient_id, "dentist_id": a.dentist_id, "start_at": a.start_at.isoformat(), "status": a.status, "reason": a.reason} for a in rows]

@router.get("/activity")
def activity(limit: int = 100, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    require_admin(authorization, db)
    rows = db.scalars(select(ActivityLog).order_by(desc(ActivityLog.created_at), desc(ActivityLog.id)).limit(max(1, min(limit, 500)))).all()
    return [{"id": r.id, "action": r.action, "status": r.status, "details": r.details, "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]

@router.put("/credentials")
def update_admin_credentials(data: AdminCredentialUpdate, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    admin = require_admin(authorization, db)
    from backend.routes.auth import _verify
    if not _verify(data.current_password, admin.password_hash):
        raise HTTPException(401, "Current password is incorrect.")
    if data.new_email:
        email = data.new_email.lower()
        duplicate = db.scalar(select(AuthUser).where(AuthUser.email == email, AuthUser.id != admin.id))
        if duplicate: raise HTTPException(409, "That email is already in use.")
        admin.email = email
    if data.new_password: admin.password_hash = _hash(data.new_password)
    if data.new_full_name: admin.display_name = data.new_full_name.strip()
    db.add(ActivityLog(action="admin.credentials.update", status="success", details=f"Admin #{admin.id} updated own credentials"))
    db.commit()
    return {"success": True, "email": admin.email, "full_name": admin.display_name}

"""Administrator-only audit log endpoint."""
from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import select, desc
from backend.config.database import get_db
from backend.models.activity_log import ActivityLog
from backend.routes.auth import bearer_token, current_user

router = APIRouter(prefix="/activity", tags=["Activity"])

@router.get("")
def listing(limit: int = 100, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user = current_user(bearer_token(authorization), db)
    if user.role != "admin":
        raise HTTPException(403, "Audit logs are restricted to the clinic administrator.")
    rows = db.scalars(select(ActivityLog).order_by(desc(ActivityLog.created_at), desc(ActivityLog.id)).limit(max(1, min(limit, 500)))).all()
    return [{"id": r.id, "action": r.action, "status": r.status, "details": r.details, "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]

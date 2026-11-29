"""Authenticated patient report upload and specialty recommendation endpoints."""
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, Header
from pathlib import Path

from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config.database import get_db
from backend.routes.auth import current_user, bearer_token
from backend.models.patient_report import PatientReport
from backend.models.appointment import Appointment
from backend.services import report_service

router = APIRouter(prefix="/reports", tags=["Patient Reports"])


def _can_access_report(user, report, db):
    if user.role == "patient" and user.patient_id == report.patient_id:
        return True
    if user.role == "doctor" and db.scalar(select(Appointment.id).where(
        Appointment.patient_id == report.patient_id,
        Appointment.dentist_id == user.dentist_id,
    ).limit(1)):
        return True
    return False


@router.post("")
async def upload_report(
    file: UploadFile = File(...),
    authorization: str | None = Header(None),
    db: Session = Depends(get_db),
):
    user = current_user(bearer_token(authorization), db)
    if user.role != "patient" or not user.patient_id:
        raise HTTPException(403, "Only patients can upload reports.")
    content = await file.read(report_service.MAX_REPORT_BYTES + 1)
    try:
        report = report_service.save_report(
            db,
            patient_id=user.patient_id,
            filename=file.filename or "report",
            content_type=file.content_type or "application/octet-stream",
            content=content,
        )
        return {
            "id": report.id,
            "filename": report.original_name,
            "created_at": report.created_at,
            "text_extracted": bool(report.extracted_text.strip()),
        }
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception:
        raise HTTPException(500, "Could not save or read this report. Please try another file.")


@router.get("")
def list_my_reports(authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user = current_user(bearer_token(authorization), db)
    if user.role != "patient" or not user.patient_id:
        raise HTTPException(403, "Only patients can list their uploaded reports.")
    rows = db.scalars(select(PatientReport).where(
        PatientReport.patient_id == user.patient_id
    ).order_by(PatientReport.created_at.desc())).all()
    return [{
        "id": row.id,
        "filename": row.original_name,
        "created_at": row.created_at,
        "text_extracted": bool(row.extracted_text.strip()),
    } for row in rows]


@router.get("/{report_id}/recommendations")
def report_recommendations(report_id: int, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user = current_user(bearer_token(authorization), db)
    report = db.get(PatientReport, report_id)
    if not report or user.role != "patient" or user.patient_id != report.patient_id:
        raise HTTPException(404, "Report not found.")
    return report_service.recommend_dentists(db, report)


@router.get("/{report_id}/download")
def download_report(report_id: int, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user = current_user(bearer_token(authorization), db)
    report = db.get(PatientReport, report_id)
    if not report or not _can_access_report(user, report, db):
        raise HTTPException(404, "Report not found.")
    if not Path(report.stored_path).is_file():
        raise HTTPException(404, "Report file is unavailable. Please upload the report again.")
    return FileResponse(report.stored_path, filename=report.original_name, media_type=report.content_type)


@router.get("/{report_id}")
def report_details(report_id: int, authorization: str | None = Header(None), db: Session = Depends(get_db)):
    user = current_user(bearer_token(authorization), db)
    report = db.get(PatientReport, report_id)
    if not report or not _can_access_report(user, report, db):
        raise HTTPException(404, "Report not found.")
    if not Path(report.stored_path).is_file():
        raise HTTPException(404, "Report file is unavailable. Please upload the report again.")
    return {
        "id": report.id,
        "filename": report.original_name,
        "extracted_text": report.extracted_text[:12000],
        "created_at": report.created_at,
    }

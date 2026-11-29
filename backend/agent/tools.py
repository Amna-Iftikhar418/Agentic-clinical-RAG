import json
from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.tools import tool

from backend.config.database import SessionLocal
from backend.services import (
    patient_service,
    dentist_service,
    availability_service,
    appointment_service,
)
from backend.schemas.patient import PatientCreate, PatientUpdate
from backend.utils.datetime_utils import parse_clinic_datetime

CLINIC_TZ = ZoneInfo("Asia/Karachi")


def _dump(payload):
    return json.dumps(payload, default=str)


def _parse_clinic_datetime(value: str) -> datetime:
    """Parse ISO datetime; naive values are interpreted in Asia/Karachi."""
    return parse_clinic_datetime(value)


def build_tools(patient_id: int):
    """Build tools scoped to the patient selected in the application."""

    @tool
    def resolve_clinic_datetime(date_time_text: str) -> str:
        """Resolve natural-language appointment date/time to Asia/Karachi ISO 8601. Use the user's original wording for tomorrow, next Friday, weekdays, etc. Refuses dates without an explicit time."""
        try:
            parsed = parse_clinic_datetime(date_time_text)
            return _dump({
                "success": True,
                "start_at": parsed.isoformat(),
                "timezone": "Asia/Karachi",
                "local_date": parsed.date().isoformat(),
                "local_time": parsed.strftime("%I:%M %p"),
            })
        except Exception as exc:
            return _dump({"success": False, "error": str(exc)})

    @tool
    def register_patient(full_name: str, phone: str, email: str = "", notes: str = "") -> str:
        """Register a new patient. Ask for full name and phone number if either is missing."""
        with SessionLocal() as db:
            try:
                payload = PatientCreate(
                    full_name=full_name,
                    phone=phone,
                    email=email or None,
                    notes=notes or None,
                )
                obj = patient_service.create_patient(db, payload)
                return _dump({
                    "success": True,
                    "patient_id": obj.id,
                    "full_name": obj.full_name,
                    "message": "Patient registered. Select this patient in the chat patient selector to manage their records.",
                })
            except Exception as exc:
                return _dump({"success": False, "error": str(exc)})

    @tool
    def get_my_patient() -> str:
        """Retrieve the profile belonging to the patient selected for this chat."""
        with SessionLocal() as db:
            try:
                patient = patient_service.get_patient(db, patient_id)
                return _dump({
                    "success": True,
                    "patient_id": patient.id,
                    "full_name": patient.full_name,
                    "phone": patient.phone,
                    "email": patient.email,
                })
            except Exception as exc:
                return _dump({"success": False, "error": str(exc)})

    @tool
    def update_my_patient(full_name: str = "", phone: str = "", email: str = "", notes: str = "") -> str:
        """Update only the profile belonging to the patient selected for this chat."""
        with SessionLocal() as db:
            try:
                values = {
                    key: value
                    for key, value in {
                        "full_name": full_name,
                        "phone": phone,
                        "email": email,
                        "notes": notes,
                    }.items()
                    if value != ""
                }
                obj = patient_service.update_patient(db, patient_id, PatientUpdate(**values))
                return _dump({"success": True, "patient_id": obj.id, "full_name": obj.full_name})
            except Exception as exc:
                return _dump({"success": False, "error": str(exc)})

    @tool
    def find_dentists(specialization: str = "") -> str:
        """List active dentists. This does NOT mean they have an appointment slot free right now.
        For appointment availability, use find_available_slots instead."""
        with SessionLocal() as db:
            dentists = dentist_service.list_dentists(db)
            if specialization:
                dentists = [
                    dentist for dentist in dentists
                    if specialization.lower() in dentist.specialization.lower()
                ]
            return _dump([
                {
                    "dentist_id": dentist.id,
                    "name": dentist.full_name,
                    "specialization": dentist.specialization,
                    "status": "active",
                }
                for dentist in dentists
            ])

    @tool
    def find_available_slots(
        dentist_id: int = 0,
        specialization: str = "",
        start_from: str = "",
        exact_date: bool = False,
        limit: int = 8,
    ) -> str:
        """Find real appointment slots from the database.

        Args:
            dentist_id: Use the exact dentist ID when the patient names a specific dentist; use 0 for any dentist.
            specialization: Optional specialty filter.
            start_from: Earliest requested clinic-local date/time in ISO 8601. Examples:
                '2026-11-27T00:00:00+05:00' for all slots on/after Nov 27,
                '2026-11-27T14:00:00+05:00' for slots from 2:00 PM on Nov 27.
                Convert phrases such as tomorrow, Friday, 27 November, 9 AM, and 2 PM using the current date/time in the system prompt.
            exact_date: Set true when the user asks for availability on one specific date/day. Do not silently search other dates in that case.
            limit: Maximum number of slots to return (1-20).
        """
        with SessionLocal() as db:
            try:
                start_at = _parse_clinic_datetime(start_from) if start_from else None
                rows = availability_service.find_slots(
                    db,
                    specialization or None,
                    start_at,
                    max(1, min(limit, 20)),
                    dentist_id=dentist_id or None,
                    exact_date=exact_date,
                )
                return _dump({
                    "requested_date_only": bool(exact_date),
                    "timezone": "Asia/Karachi",
                    "slots": rows,
                })
            except Exception as exc:
                return _dump({"success": False, "error": str(exc)})

    @tool
    def book_my_appointment(dentist_id: int, start_at: str, reason: str = "General consultation") -> str:
        """Book an appointment for the selected patient.

        start_at MUST be an ISO 8601 datetime with the Asia/Karachi offset, e.g.
        '2026-11-30T14:00:00+05:00'. Convert natural language dates and times to this
        exact format. Never invent or assume a date/time. First verify the requested
        slot with find_available_slots. If required date or time is missing/ambiguous,
        ask the patient before calling this tool.
        """
        with SessionLocal() as db:
            try:
                obj = appointment_service.book_appointment(
                    db,
                    patient_id,
                    dentist_id,
                    _parse_clinic_datetime(start_at),
                    reason,
                )
                return _dump({
                    "success": True,
                    "appointment_id": obj.id,
                    "dentist_id": obj.dentist_id,
                    "start_at": obj.start_at.isoformat(),
                    "status": obj.status,
                })
            except Exception as exc:
                return _dump({"success": False, "error": str(exc)})

    @tool
    def show_my_upcoming_appointments() -> str:
        """Show upcoming appointments belonging only to the selected patient."""
        with SessionLocal() as db:
            rows = appointment_service.list_appointments(db, patient_id, True)
            return _dump([
                {
                    "appointment_id": appointment.id,
                    "dentist_id": appointment.dentist_id,
                    "start_at": appointment.start_at.isoformat(),
                    "reason": appointment.reason,
                    "status": appointment.status,
                }
                for appointment in rows
            ])

    @tool
    def cancel_my_appointment(appointment_id: int) -> str:
        """Cancel one of the selected patient's appointments, after user confirmation."""
        with SessionLocal() as db:
            try:
                obj = appointment_service.cancel_appointment(db, appointment_id, patient_id)
                return _dump({"success": True, "appointment_id": obj.id, "status": obj.status})
            except Exception as exc:
                return _dump({"success": False, "error": str(exc)})

    @tool
    def reschedule_my_appointment(appointment_id: int, new_start_at: str) -> str:
        """Reschedule an appointment after confirmation. new_start_at must be ISO 8601
        with Asia/Karachi offset, for example '2026-11-30T14:00:00+05:00'."""
        with SessionLocal() as db:
            try:
                obj = appointment_service.reschedule_appointment(
                    db,
                    appointment_id,
                    _parse_clinic_datetime(new_start_at),
                    patient_id,
                )
                return _dump({
                    "success": True,
                    "appointment_id": obj.id,
                    "new_start_at": obj.start_at.isoformat(),
                    "status": obj.status,
                })
            except Exception as exc:
                return _dump({"success": False, "error": str(exc)})

    @tool
    def recommend_dentists_for_my_latest_report() -> str:
        """Analyze the patient's latest uploaded report and recommend suitable clinic dentists.
        Uses extracted report text and AI-assisted clinical-routing analysis when available.
        This is preliminary routing, not diagnosis or treatment advice.
        If no report exists, ask the patient to upload one in the AI Assistant report upload area.
        """
        from sqlalchemy import select
        from backend.models.patient_report import PatientReport
        from backend.services.report_service import recommend_dentists
        with SessionLocal() as db:
            report = db.scalar(
                select(PatientReport)
                .where(PatientReport.patient_id == patient_id)
                .order_by(PatientReport.created_at.desc(), PatientReport.id.desc())
                .limit(1)
            )
            if report is None:
                return _dump({"success": False, "error": "No uploaded report was found. Please upload your report using the report upload area in AI Assistant."})
            result = recommend_dentists(db, report)
            result["filename"] = report.original_name
            result["created_at"] = report.created_at.isoformat() if report.created_at else None
            return _dump(result)

    return [
        resolve_clinic_datetime,
        register_patient,
        get_my_patient,
        update_my_patient,
        find_dentists,
        find_available_slots,
        book_my_appointment,
        show_my_upcoming_appointments,
        cancel_my_appointment,
        reschedule_my_appointment,
        recommend_dentists_for_my_latest_report,
    ]


def build_doctor_tools(dentist_id: int):
    """Tools available only to an authenticated doctor, always scoped to that doctor."""
    @tool
    def show_my_appointments(upcoming_only: bool = True) -> str:
        """List this doctor's appointments, including patient name, reason and booked time."""
        from sqlalchemy import select
        from backend.models.appointment import Appointment
        from backend.models.patient import Patient
        with SessionLocal() as db:
            stmt = select(Appointment, Patient).join(Patient, Appointment.patient_id == Patient.id).where(Appointment.dentist_id == dentist_id)
            if upcoming_only:
                now = datetime.now(CLINIC_TZ)
                stmt = stmt.where(Appointment.start_at >= (now.replace(tzinfo=None) if db.bind.dialect.name == "sqlite" else now), Appointment.status == "booked")
            rows = db.execute(stmt.order_by(Appointment.start_at)).all()
            return _dump([{"appointment_id":a.id,"patient_id":p.id,"patient_name":p.full_name,"patient_phone":p.phone,"start_at":a.start_at.isoformat(),"end_at":a.end_at.isoformat(),"reason":a.reason,"status":a.status} for a,p in rows])

    @tool
    def show_my_schedule() -> str:
        """Show this doctor's weekly working schedule and configured appointment durations."""
        from sqlalchemy import select
        from backend.models.dentist_schedule import DentistSchedule
        with SessionLocal() as db:
            rows = db.scalars(select(DentistSchedule).where(DentistSchedule.dentist_id == dentist_id, DentistSchedule.active.is_(True)).order_by(DentistSchedule.weekday)).all()
            return _dump([{"weekday":r.weekday,"start_time":r.start_time.isoformat(),"end_time":r.end_time.isoformat(),"slot_minutes":r.slot_minutes} for r in rows])

    @tool
    def get_patient_history(patient_id: int) -> str:
        """Retrieve a patient's recorded notes and previous appointments for clinical review. Only use for a patient in this doctor's own appointment list; do not diagnose or prescribe."""
        from sqlalchemy import select
        from backend.models.appointment import Appointment
        from backend.models.patient import Patient
        with SessionLocal() as db:
            linked = db.scalar(select(Appointment.id).where(Appointment.dentist_id == dentist_id, Appointment.patient_id == patient_id).limit(1))
            if not linked: return _dump({"success":False,"error":"This patient has no appointment with your account; access denied."})
            patient = db.get(Patient, patient_id)
            history = db.scalars(select(Appointment).where(Appointment.patient_id == patient_id).order_by(Appointment.start_at.desc())).all()
            from backend.models.patient_report import PatientReport
            reports = db.scalars(select(PatientReport).where(PatientReport.patient_id == patient_id).order_by(PatientReport.created_at.desc()).limit(10)).all()
            return _dump({
                "success": True,
                "patient": {"id": patient.id, "name": patient.full_name, "notes": patient.notes},
                "appointments": [{"date": a.start_at.isoformat(), "reason": a.reason, "status": a.status} for a in history],
                "uploaded_reports": [{"report_id": r.id, "filename": r.original_name, "extracted_text": (r.extracted_text or "")[:6000], "created_at": r.created_at.isoformat() if r.created_at else None} for r in reports],
                "privacy_note": "Reports are shown only because this patient has an appointment with your doctor account. Review the original report before clinical decisions."
            })

    @tool
    def set_my_availability(weekday: int, start_time: str, end_time: str, slot_minutes: int = 30) -> str:
        """Create or update your weekly availability. weekday is Monday=0 through Sunday=6; times use HH:MM 24-hour format."""
        with SessionLocal() as db:
            try:
                row = dentist_service.create_schedule(db, dentist_id, weekday, datetime.strptime(start_time,"%H:%M").time(), datetime.strptime(end_time,"%H:%M").time(), slot_minutes)
                return _dump({"success":True,"weekday":row.weekday,"start_time":row.start_time.isoformat(),"end_time":row.end_time.isoformat(),"slot_minutes":row.slot_minutes})
            except Exception as exc: return _dump({"success":False,"error":str(exc)})
    @tool
    def find_available_doctors(specialization: str = "") -> str:
        """List active clinic doctors and their configured weekly schedule.
        This lists working schedules, not live free appointment slots.
        """
        from sqlalchemy import select
        from backend.models.dentist import Dentist
        from backend.models.dentist_schedule import DentistSchedule
        with SessionLocal() as db:
            stmt = select(Dentist).where(Dentist.active.is_(True)).order_by(Dentist.full_name)
            if specialization:
                stmt = stmt.where(Dentist.specialization.ilike(f"%{specialization}%"))
            dentists = db.scalars(stmt).all()
            days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
            output = []
            for dentist in dentists:
                schedules = db.scalars(select(DentistSchedule).where(
                    DentistSchedule.dentist_id == dentist.id,
                    DentistSchedule.active.is_(True),
                ).order_by(DentistSchedule.weekday)).all()
                output.append({
                    "dentist_id": dentist.id,
                    "name": dentist.full_name,
                    "specialization": dentist.specialization,
                    "weekly_schedule": [{
                        "day": days[s.weekday],
                        "from": s.start_time.strftime("%I:%M %p"),
                        "to": s.end_time.strftime("%I:%M %p"),
                        "slot_minutes": s.slot_minutes,
                    } for s in schedules],
                })
            return _dump(output)

    return [show_my_appointments, show_my_schedule, get_patient_history, set_my_availability, find_available_doctors]


def build_admin_tools():
    """Clinic-wide tools exposed only to the single authenticated admin graph."""
    from sqlalchemy import select, func, desc
    from backend.models.patient import Patient
    from backend.models.dentist import Dentist
    from backend.models.appointment import Appointment
    from backend.models.activity_log import ActivityLog
    from backend.models.auth_user import AuthUser

    @tool
    def get_clinic_overview() -> str:
        """Return aggregate patient, dentist, appointment and pending-approval counts."""
        with SessionLocal() as db:
            return _dump({
                "patients": db.scalar(select(func.count(Patient.id))) or 0,
                "active_dentists": db.scalar(select(func.count(Dentist.id)).where(Dentist.active.is_(True), Dentist.approval_status == "approved")) or 0,
                "pending_dentist_approvals": db.scalar(select(func.count(Dentist.id)).where(Dentist.approval_status == "pending")) or 0,
                "appointments_total": db.scalar(select(func.count(Appointment.id))) or 0,
                "appointments_booked": db.scalar(select(func.count(Appointment.id)).where(Appointment.status == "booked")) or 0,
                "appointments_cancelled": db.scalar(select(func.count(Appointment.id)).where(Appointment.status == "cancelled")) or 0,
            })

    @tool
    def list_dentists(approval_status: str = "all") -> str:
        """List dentist accounts. approval_status may be all, pending, approved, or rejected."""
        with SessionLocal() as db:
            stmt = select(Dentist).order_by(Dentist.full_name)
            if approval_status in {"pending", "approved", "rejected"}:
                stmt = stmt.where(Dentist.approval_status == approval_status)
            rows = db.scalars(stmt).all()
            return _dump([{"dentist_id": d.id, "name": d.full_name, "specialization": d.specialization, "active": d.active, "approval_status": d.approval_status} for d in rows])

    @tool
    def approve_dentist(dentist_id: int) -> str:
        """Approve a pending dentist after the administrator has reviewed their credentials."""
        with SessionLocal() as db:
            dentist = db.get(Dentist, dentist_id)
            if dentist is None: return _dump({"success": False, "error": "Dentist not found."})
            dentist.approval_status = "approved"; dentist.active = True
            db.add(ActivityLog(action="dentist.approve", status="success", details=f"Approved dentist #{dentist.id}"))
            db.commit()
            return _dump({"success": True, "dentist_id": dentist.id, "approval_status": dentist.approval_status})

    @tool
    def reject_dentist(dentist_id: int, reason: str = "") -> str:
        """Reject a pending dentist registration. State the reason for the audit trail."""
        with SessionLocal() as db:
            dentist = db.get(Dentist, dentist_id)
            if dentist is None: return _dump({"success": False, "error": "Dentist not found."})
            dentist.approval_status = "rejected"; dentist.active = False
            db.add(ActivityLog(action="dentist.reject", status="success", details=f"Rejected dentist #{dentist.id}; reason={reason[:500]}"))
            db.commit()
            return _dump({"success": True, "dentist_id": dentist.id, "approval_status": dentist.approval_status})

    @tool
    def get_recent_clinic_activity(limit: int = 20) -> str:
        """Show recent clinic-wide activity log entries (maximum 100)."""
        with SessionLocal() as db:
            rows = db.scalars(select(ActivityLog).order_by(desc(ActivityLog.created_at), desc(ActivityLog.id)).limit(max(1, min(limit, 100)))).all()
            return _dump([{"action": r.action, "status": r.status, "details": r.details, "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows])

    @tool
    def search_patients(search_text: str = "", limit: int = 20) -> str:
        """Search clinic patients by name or email and return limited administrative directory fields."""
        from sqlalchemy import or_
        with SessionLocal() as db:
            stmt = select(Patient).order_by(Patient.full_name).limit(max(1, min(limit, 50)))
            if search_text.strip():
                pattern = f"%{search_text.strip()}%"
                stmt = stmt.where(or_(Patient.full_name.ilike(pattern), Patient.email.ilike(pattern)))
            rows = db.scalars(stmt).all()
            return _dump([{"patient_id": p.id, "full_name": p.full_name, "email": p.email, "active": p.active} for p in rows])

    @tool
    def list_recent_appointments(limit: int = 20) -> str:
        """List recent clinic appointments with patient and dentist IDs, status, date and reason."""
        with SessionLocal() as db:
            rows = db.scalars(select(Appointment).order_by(desc(Appointment.start_at), desc(Appointment.id)).limit(max(1, min(limit, 100)))).all()
            return _dump([{"appointment_id": a.id, "patient_id": a.patient_id, "dentist_id": a.dentist_id, "start_at": a.start_at.isoformat(), "status": a.status, "reason": a.reason} for a in rows])

    @tool
    def get_appointment_summary() -> str:
        """Return clinic-wide appointment counts grouped by status."""
        with SessionLocal() as db:
            rows = db.execute(select(Appointment.status, func.count(Appointment.id)).group_by(Appointment.status)).all()
            return _dump({status: count for status, count in rows})

    return [get_clinic_overview, list_dentists, search_patients, list_recent_appointments, approve_dentist, reject_dentist, get_recent_clinic_activity, get_appointment_summary]

"""Patient report storage, text extraction and conservative specialty matching."""
from pathlib import Path
from uuid import uuid4
import re

from sqlalchemy import select
from backend.models.patient_report import PatientReport
from backend.models.dentist import Dentist
from backend.models.dentist_schedule import DentistSchedule

UPLOAD_DIR = Path(__file__).resolve().parents[2] / "uploads" / "patient_reports"
MAX_REPORT_BYTES = 10 * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".txt", ".png", ".jpg", ".jpeg"}


def _extract_text(path: Path, extension: str) -> str:
    if extension == ".txt":
        return path.read_text(encoding="utf-8", errors="replace")[:100000]
    if extension == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)[:100000]
    if extension in {".png", ".jpg", ".jpeg"}:
        # OCR is optional because the Tesseract executable is an OS dependency.
        try:
            from PIL import Image
            import pytesseract
            return pytesseract.image_to_string(Image.open(path))[:100000]
        except Exception:
            return ""
    return ""


def save_report(db, *, patient_id: int, filename: str, content_type: str, content: bytes):
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("Upload a PDF, TXT, PNG or JPG report.")
    if not content:
        raise ValueError("The uploaded report is empty.")
    if len(content) > MAX_REPORT_BYTES:
        raise ValueError("Report size must be 10 MB or less.")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    stored = UPLOAD_DIR / f"patient-{patient_id}-{uuid4().hex}{extension}"
    stored.write_bytes(content)
    try:
        extracted = _extract_text(stored, extension)
        report = PatientReport(
            patient_id=patient_id,
            original_name=Path(filename).name[:255],
            stored_path=str(stored),
            content_type=content_type or "application/octet-stream",
            extracted_text=extracted,
        )
        db.add(report)
        db.commit()
        db.refresh(report)
        return report
    except Exception:
        stored.unlink(missing_ok=True)
        db.rollback()
        raise


SPECIALTY_RULES = {
    "Endodontist": ["root canal", "pulp", "nerve", "endodont"],
    "Orthodontist": ["braces", "malocclusion", "alignment", "crooked teeth", "orthodont"],
    "Periodontist": ["gum disease", "periodontal", "gingivitis", "periodontitis", "gum bleeding"],
    "Prosthodontist": ["denture", "missing tooth", "implant", "crown", "bridge", "prosthodont"],
    "Pediatric Dentist": ["child", "children", "pediatric", "paediatric"],
    "Oral Surgeon": ["wisdom tooth", "impacted tooth", "oral surgery", "jaw surgery", "extraction"],
    "General Dentist": ["tooth decay", "cavity", "caries", "toothache", "dental pain"],
}


def recommend_dentists(db, report: PatientReport) -> dict:
    text = (report.extracted_text or "").lower()
    if not text.strip():
        return {
            "report_id": report.id,
            "recommendations": [],
            "message": "Text could not be extracted from this report. Please upload a text-based PDF/TXT or a clearer image with OCR enabled. A dentist must review the report.",
        }
    scores = {}
    matched_terms = {}
    for specialty, keywords in SPECIALTY_RULES.items():
        matches = [word for word in keywords if word in text]
        if matches:
            scores[specialty] = len(matches)
            matched_terms[specialty] = matches
    if not scores:
        scores["General Dentist"] = 1
        matched_terms["General Dentist"] = ["No specific specialty keywords detected"]
    ranked = sorted(scores, key=lambda item: scores[item], reverse=True)
    dentists = list(db.scalars(select(Dentist).where(Dentist.active.is_(True))).all())
    recommendations = []
    for specialty in ranked:
        matching = [d for d in dentists if specialty.lower() in d.specialization.lower()]
        for dentist in matching:
            recommendations.append({
                "dentist_id": dentist.id,
                "dentist": dentist.full_name,
                "specialization": dentist.specialization,
                "matched_terms": matched_terms[specialty],
                "reason": f"The report text contains terms associated with {specialty}.",
            })
    return {
        "report_id": report.id,
        "recommendations": recommendations[:5],
        "message": (
            "These are preliminary specialty matches based on words extracted from the report, not a diagnosis. "
            "A qualified dentist must review the report and confirm the appropriate care."
        ),
    }


def schedule_summary(db, dentist_id: int):
    rows = db.scalars(select(DentistSchedule).where(
        DentistSchedule.dentist_id == dentist_id,
        DentistSchedule.active.is_(True),
    ).order_by(DentistSchedule.weekday)).all()
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    return [{
        "weekday": row.weekday,
        "day": names[row.weekday],
        "start_time": row.start_time.strftime("%H:%M"),
        "end_time": row.end_time.strftime("%H:%M"),
        "slot_minutes": row.slot_minutes,
    } for row in rows]

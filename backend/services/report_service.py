"""Patient report storage, extraction, and LLM-assisted dentist matching."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select

from backend.config.settings import settings
from backend.models.dentist import Dentist
from backend.models.dentist_schedule import DentistSchedule
from backend.models.patient_report import PatientReport

logger = logging.getLogger(__name__)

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
    "Endodontist": ["root canal", "pulp", "nerve", "endodont", "rct"],
    "Orthodontist": ["braces", "malocclusion", "alignment", "crooked teeth", "orthodont", "overbite", "underbite"],
    "Periodontist": ["gum disease", "periodontal", "gingivitis", "periodontitis", "gum bleeding", "plaque", "calculus"],
    "Prosthodontist": ["denture", "missing tooth", "implant", "crown", "bridge", "prosthodont", "prosthesis"],
    "Pediatric Dentist": ["child", "children", "pediatric", "paediatric", "milk tooth"],
    "Oral Surgeon": ["wisdom tooth", "impacted tooth", "oral surgery", "jaw surgery", "extraction", "surgical"],
    "General Dentist": ["tooth decay", "cavity", "caries", "toothache", "dental pain", "cleaning", "checkup"],
}


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _dentist_candidates(db) -> list[dict]:
    rows = db.scalars(
        select(Dentist).where(Dentist.active.is_(True), Dentist.approval_status == "approved").order_by(Dentist.full_name)
    ).all()
    return [
        {
            "dentist_id": d.id,
            "name": d.full_name,
            "specialization": d.specialization,
        }
        for d in rows
    ]


def _keyword_recommendations(db, report: PatientReport, *, reason_prefix: str = "") -> dict:
    text = (report.extracted_text or "").lower()
    dentists = _dentist_candidates(db)
    if not text.strip():
        return {
            "report_id": report.id,
            "recommendations": [],
            "analysis": {"summary": "No readable report text was available for analysis.", "key_findings": []},
            "message": "Text could not be extracted from this report. Please upload a text-based PDF/TXT or a clearer image with OCR enabled. A dentist must review the report.",
        }

    scores: dict[str, int] = {}
    matched_terms: dict[str, list[str]] = {}
    for specialty, keywords in SPECIALTY_RULES.items():
        matches = [word for word in keywords if word in text]
        if matches:
            scores[specialty] = len(matches)
            matched_terms[specialty] = matches
    if not scores:
        scores["General Dentist"] = 1
        matched_terms["General Dentist"] = ["No specific specialty keywords detected"]

    ranked = sorted(scores, key=lambda item: scores[item], reverse=True)
    recommendations = []
    for specialty in ranked:
        for dentist in dentists:
            if specialty.lower() in (dentist["specialization"] or "").lower():
                recommendations.append({
                    "dentist_id": dentist["dentist_id"],
                    "dentist": dentist["name"],
                    "specialization": dentist["specialization"],
                    "match_score": min(100, 45 + scores[specialty] * 15),
                    "matched_terms": matched_terms[specialty][:8],
                    "reason": f"{reason_prefix}{' ' if reason_prefix else ''}The report text contains terms associated with {specialty}: {', '.join(matched_terms[specialty][:5])}.",
                })
            if len(recommendations) >= 5:
                break
        if len(recommendations) >= 5:
            break

    if not recommendations and dentists:
        recommendations = [{
            "dentist_id": d["dentist_id"],
            "dentist": d["name"],
            "specialization": d["specialization"],
            "match_score": 40,
            "matched_terms": matched_terms.get(ranked[0], []),
            "reason": "No exact specialty-name match was found; this active dentist is listed for manual review.",
        } for d in dentists[:3]]

    key_findings = []
    for specialty in ranked[:3]:
        terms = matched_terms.get(specialty, [])
        if terms:
            key_findings.append(f"Possible {specialty.lower()} concern based on: {', '.join(terms[:5])}.")

    return {
        "report_id": report.id,
        "recommendations": recommendations[:5],
        "analysis": {
            "summary": "Preliminary report routing based on extracted report text.",
            "key_findings": key_findings,
        },
        "message": (
            "These are preliminary matches based on report text, not a diagnosis. "
            "A qualified dentist must review the report and confirm appropriate care."
        ),
    }


def _extract_json_object(text: str) -> dict | None:
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        return None
    try:
        parsed = json.loads(match.group(0))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _llm_recommendations(db, report: PatientReport) -> dict | None:
    text = _normalize(report.extracted_text or "")
    dentists = _dentist_candidates(db)
    if not text or not dentists:
        return None
    if not getattr(settings, "groq_api_key", None):
        return None

    from langchain_core.messages import HumanMessage, SystemMessage
    from langchain_groq import ChatGroq

    llm = ChatGroq(api_key=settings.groq_api_key, model=settings.groq_model, temperature=0)
    dentist_lines = "\n".join(
        f"- id={d['dentist_id']}; name={d['name']}; specialization={d['specialization']}" for d in dentists
    )
    prompt = (
        "Analyze this dental report text for preliminary clinic routing only. "
        "Do NOT diagnose. Return STRICT JSON with keys: "
        "summary (string), key_findings (array of short strings), "
        "recommendations (array of objects with dentist_id int, match_score int 0-100, reason string, matched_terms array of short strings). "
        "Only recommend dentists from the provided list. Include at most 3 recommendations, best first. "
        "If evidence is weak, say so in reason and lower score.\n\n"
        f"AVAILABLE DENTISTS:\n{dentist_lines}\n\n"
        f"REPORT TEXT:\n{text[:12000]}"
    )
    response = llm.invoke([
        SystemMessage(content="You are a cautious dental clinic routing assistant. Output valid JSON only."),
        HumanMessage(content=prompt),
    ])
    raw_content = response.content
    if isinstance(raw_content, str):
        content = raw_content
    elif isinstance(raw_content, list):
        parts = []
        for block in raw_content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict) and isinstance(block.get("text"), str):
                parts.append(block["text"])
            else:
                text = getattr(block, "text", None)
                if isinstance(text, str):
                    parts.append(text)
        content = "".join(parts)
    else:
        content = str(raw_content or "")
    parsed = _extract_json_object(content)
    if not parsed:
        return None

    dentists_by_id = {d["dentist_id"]: d for d in dentists}
    recs = []
    for item in parsed.get("recommendations", []) or []:
        if not isinstance(item, dict):
            continue
        try:
            dentist_id = int(item.get("dentist_id"))
        except (TypeError, ValueError):
            continue
        dentist = dentists_by_id.get(dentist_id)
        if not dentist:
            continue
        try:
            score = int(item.get("match_score", 0))
        except (TypeError, ValueError):
            score = 0
        reason = _normalize(str(item.get("reason", "")))[:500]
        matched_terms = item.get("matched_terms", []) if isinstance(item.get("matched_terms"), list) else []
        matched_terms = [_normalize(str(t))[:80] for t in matched_terms if _normalize(str(t))][:8]
        recs.append({
            "dentist_id": dentist_id,
            "dentist": dentist["name"],
            "specialization": dentist["specialization"],
            "match_score": max(0, min(100, score)),
            "matched_terms": matched_terms,
            "reason": reason or "Recommended based on report text and dentist specialization.",
        })
        if len(recs) >= 3:
            break

    key_findings = parsed.get("key_findings", []) if isinstance(parsed.get("key_findings"), list) else []
    key_findings = [_normalize(str(x))[:200] for x in key_findings if _normalize(str(x))][:5]
    summary = _normalize(str(parsed.get("summary", "")))[:600]
    if not recs:
        return None

    return {
        "report_id": report.id,
        "recommendations": recs,
        "analysis": {
            "summary": summary or "Preliminary AI-assisted report routing.",
            "key_findings": key_findings,
        },
        "message": (
            "These are preliminary AI-assisted matches based on the report text, not a diagnosis. "
            "A qualified dentist must review the report before any clinical decision."
        ),
    }


def recommend_dentists(db, report: PatientReport) -> dict:
    try:
        llm_result = _llm_recommendations(db, report)
        if llm_result:
            return llm_result
    except Exception:
        logger.exception("LLM report matching failed; falling back to keyword matching.")

    fallback = _keyword_recommendations(db, report, reason_prefix="Fallback keyword match:")
    if fallback.get("recommendations"):
        fallback["message"] = (
            "AI analysis was unavailable, so this is a preliminary keyword-based match, not a diagnosis. "
            "A qualified dentist must review the report."
        )
    return fallback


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

"""Deterministic clinic-local date/time parsing and validation."""
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

CLINIC_TZ = ZoneInfo("Asia/Karachi")
_TIME_PATTERN = re.compile(
    r"\b(?:[01]?\d|2[0-3]):[0-5]\d\b|"
    r"\b(?:1[0-2]|0?[1-9])\s*(?:am|pm)\b",
    re.IGNORECASE,
)
_DATE_PATTERN = re.compile(
    r"\b(today|tomorrow|yesterday|day after tomorrow|next|this|"
    r"monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b|"
    r"\b\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?\b|"
    r"\b\d{4}-\d{2}-\d{2}\b|"
    r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b",
    re.IGNORECASE,
)


def parse_clinic_datetime(value: str, *, now: datetime | None = None) -> datetime:
    """Resolve ISO or natural-language date/time against a fixed clinic-local clock."""
    text = (value or "").strip()
    if not text:
        raise ValueError("Please provide a date and time.")
    current = now.astimezone(CLINIC_TZ) if now and now.tzinfo else (
        now.replace(tzinfo=CLINIC_TZ) if now else datetime.now(CLINIC_TZ)
    )
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        parsed = None
    if parsed is not None:
        if not _TIME_PATTERN.search(text):
            raise ValueError("A time is missing. Please provide both the date and time, for example 'tomorrow at 2 PM'.")
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=CLINIC_TZ)
        return parsed.astimezone(CLINIC_TZ)
    if not _DATE_PATTERN.search(text):
        raise ValueError("A date is missing. Please provide both the date and time, for example 'tomorrow at 2 PM'.")
    if not _TIME_PATTERN.search(text):
        raise ValueError("A time is missing. Please provide both the date and time, for example 'tomorrow at 2 PM'.")
    try:
        import dateparser
        parsed = dateparser.parse(
            text,
            settings={
                "TIMEZONE": "Asia/Karachi",
                "TO_TIMEZONE": "Asia/Karachi",
                "RETURN_AS_TIMEZONE_AWARE": True,
                "RELATIVE_BASE": current,
                "PREFER_DATES_FROM": "future",
                "DATE_ORDER": "DMY",
            },
        )
    except ImportError as exc:
        raise RuntimeError("Install project dependencies to enable natural-language date parsing.") from exc
    if parsed is None:
        raise ValueError("I couldn't reliably understand that date and time. Please provide a clear date and time.")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=CLINIC_TZ)
    return parsed.astimezone(CLINIC_TZ)


def require_future(dt: datetime):
    if dt.tzinfo is None:
        raise ValueError("Please provide a timezone-aware date and time (for example, Asia/Karachi).")
    if dt <= datetime.now(timezone.utc):
        raise ValueError("Appointment must be in the future.")
    return dt

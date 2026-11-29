from datetime import datetime
from zoneinfo import ZoneInfo
import pytest

from backend.utils.datetime_utils import parse_clinic_datetime


def test_iso_datetime_is_normalized_to_karachi():
    parsed = parse_clinic_datetime("2026-12-01T09:00:00+00:00")
    assert parsed.isoformat() == "2026-12-01T14:00:00+05:00"


def test_date_without_time_is_rejected():
    with pytest.raises(ValueError, match="time is missing"):
        parse_clinic_datetime("tomorrow", now=datetime(2026, 11, 27, 10, 0, tzinfo=ZoneInfo("Asia/Karachi")))


def test_time_without_date_is_rejected():
    with pytest.raises(ValueError, match="date is missing"):
        parse_clinic_datetime("2 PM", now=datetime(2026, 11, 27, 10, 0, tzinfo=ZoneInfo("Asia/Karachi")))


def test_iso_date_without_time_is_rejected():
    with pytest.raises(ValueError, match="time is missing"):
        parse_clinic_datetime("2026-12-01")


def test_natural_language_parser_uses_fixed_karachi_clock(monkeypatch):
    import sys
    from types import SimpleNamespace

    observed = {}
    def fake_parse(text, settings):
        observed["text"] = text
        observed["settings"] = settings
        return datetime(2026, 11, 28, 14, 0)

    monkeypatch.setitem(sys.modules, "dateparser", SimpleNamespace(parse=fake_parse))
    now = datetime(2026, 11, 27, 18, 0, tzinfo=ZoneInfo("Asia/Karachi"))
    parsed = parse_clinic_datetime("tomorrow at 2 PM", now=now)

    assert parsed.isoformat() == "2026-11-28T14:00:00+05:00"
    assert observed["settings"]["TIMEZONE"] == "Asia/Karachi"
    assert observed["settings"]["RELATIVE_BASE"] == now

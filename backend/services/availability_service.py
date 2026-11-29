from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo

from sqlalchemy import select

from backend.models.dentist_schedule import DentistSchedule
from backend.models.appointment import Appointment
from backend.models.dentist import Dentist

CLINIC_TZ = ZoneInfo("Asia/Karachi")


def _localize(value: datetime) -> datetime:
    """Interpret naive datetimes as clinic-local; convert aware values to clinic time."""
    if value.tzinfo is None:
        return value.replace(tzinfo=CLINIC_TZ)
    return value.astimezone(CLINIC_TZ)


def check_slot(db, dentist_id, start_at):
    start_at = _localize(start_at)
    if start_at <= datetime.now(CLINIC_TZ):
        return False, "Appointment must be in the future.", None

    dentist = db.get(Dentist, dentist_id)
    if not dentist or not dentist.active or dentist.approval_status != "approved":
        return False, "Dentist not found or inactive.", None

    schedule = db.scalar(
        select(DentistSchedule).where(
            DentistSchedule.dentist_id == dentist_id,
            DentistSchedule.weekday == start_at.weekday(),
            DentistSchedule.active.is_(True),
        )
    )
    if not schedule:
        return False, "Dentist does not work on this day.", None

    local_time = start_at.timetz().replace(tzinfo=None)
    if local_time.second or local_time.microsecond:
        return False, "Appointment time must be aligned to a whole-minute slot.", None
    if local_time < schedule.start_time or local_time >= schedule.end_time:
        return False, "Requested time is outside dentist working hours.", None

    minutes = (
        local_time.hour * 60 + local_time.minute
        - (schedule.start_time.hour * 60 + schedule.start_time.minute)
    )
    if minutes % schedule.slot_minutes != 0:
        return False, f"Choose a {schedule.slot_minutes}-minute slot aligned with the schedule.", None

    end_at = start_at + timedelta(minutes=schedule.slot_minutes)
    if end_at.timetz().replace(tzinfo=None) > schedule.end_time:
        return False, "Appointment ends after working hours.", None

    query_start, query_end = start_at, end_at
    if db.bind.dialect.name == "sqlite":
        query_start, query_end = start_at.replace(tzinfo=None), end_at.replace(tzinfo=None)

    conflict = db.scalar(
        select(Appointment).where(
            Appointment.dentist_id == dentist_id,
            Appointment.status == "booked",
            Appointment.start_at < query_end,
            Appointment.end_at > query_start,
        )
    )
    if conflict:
        return False, "This slot is already booked.", None

    return True, "Available", end_at


def find_slots(
    db,
    specialization=None,
    start_at=None,
    limit=10,
    dentist_id=None,
    exact_date=False,
):
    """Find available slots. exact_date limits results to the requested local date."""
    stmt = select(Dentist).where(Dentist.active.is_(True), Dentist.approval_status == "approved").order_by(Dentist.id)
    if specialization:
        stmt = stmt.where(Dentist.specialization.ilike(f"%{specialization}%"))
    if dentist_id is not None:
        stmt = stmt.where(Dentist.id == dentist_id)

    dentists = list(db.scalars(stmt).all())
    if not dentists or limit <= 0:
        return []

    # Starting at now (not tomorrow at the current clock time) avoids hiding
    # morning slots on the next working day when the search happens in the evening.
    base = _localize(start_at) if start_at else datetime.now(CLINIC_TZ)
    base = base.replace(second=0, microsecond=0)
    days_to_check = 1 if exact_date else 14

    results = []
    for day_offset in range(days_to_check):
        candidate_day = (base + timedelta(days=day_offset)).date()
        per_dentist = []

        for dentist in dentists:
            schedule = db.scalar(
                select(DentistSchedule).where(
                    DentistSchedule.dentist_id == dentist.id,
                    DentistSchedule.weekday == candidate_day.weekday(),
                    DentistSchedule.active.is_(True),
                )
            )
            if not schedule:
                continue

            opening = datetime.combine(candidate_day, schedule.start_time, tzinfo=CLINIC_TZ)
            closing = datetime.combine(candidate_day, schedule.end_time, tzinfo=CLINIC_TZ)
            cursor = opening

            # On the first searched day, begin at the first schedule-aligned
            # slot at or after the requested datetime/current time.
            threshold = base if day_offset == 0 else opening
            if threshold > opening:
                elapsed = (threshold - opening).total_seconds() / 60
                steps = int(elapsed // schedule.slot_minutes)
                if elapsed % schedule.slot_minutes:
                    steps += 1
                cursor = opening + timedelta(minutes=steps * schedule.slot_minutes)

            slots = []
            while cursor < closing:
                if cursor > datetime.now(CLINIC_TZ):
                    ok, _, _ = check_slot(db, dentist.id, cursor)
                    if ok:
                        slots.append({
                            "dentist_id": dentist.id,
                            "dentist": dentist.full_name,
                            "specialization": dentist.specialization,
                            "date": cursor.date().isoformat(),
                            "time_24h": cursor.strftime("%H:%M"),
                            "time_12h": cursor.strftime("%I:%M %p").lstrip("0"),
                            "timezone": "Asia/Karachi",
                            "start_at": cursor.isoformat(),
                        })
                cursor += timedelta(minutes=schedule.slot_minutes)

            per_dentist.append(slots)

        # Interleave dentists so one dentist does not consume the whole result.
        for index in range(max((len(items) for items in per_dentist), default=0)):
            for slots in per_dentist:
                if index < len(slots):
                    results.append(slots[index])
                    if len(results) >= limit:
                        return results

    return results

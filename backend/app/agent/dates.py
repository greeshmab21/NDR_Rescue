"""Re-attempt date rules (IST): today to 3 days ahead, never Sunday."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS_AHEAD = 3
SLOTS = ("morning", "afternoon", "evening")


def today_ist(now: datetime | None = None) -> date:
    return (now or datetime.now(IST)).astimezone(IST).date()


# Slot end times (IST hours). A slot today is still offered only while at least an hour of it
# is left, so the courier has time to go out: morning until 11:00, afternoon until 15:00,
# evening until 19:00.
SLOT_END_HOUR = {"morning": 12, "afternoon": 16, "evening": 20}
SLOT_LEAD_HOURS = 1


def open_slots(d: date, now: datetime | None) -> list[str]:
    """Slots still bookable on day d. Every slot is open on a later day; today only those
    that aren't over (or nearly over) in IST. now=None means no time check."""
    if now is None:
        return list(SLOTS)
    n = now.astimezone(IST)
    if d != n.date():
        return list(SLOTS) if d > n.date() else []
    hour = n.hour + n.minute / 60
    return [sl for sl in SLOTS if hour < SLOT_END_HOUR[sl] - SLOT_LEAD_HOURS]


def slot_open(d: date, slot: str, now: datetime | None) -> bool:
    return slot in open_slots(d, now)


def allowed_dates(today: date, now: datetime | None = None) -> list[date]:
    """Today to +3 days, no Sunday; today is dropped once no slot is left in it."""
    out = [today + timedelta(days=i) for i in range(MAX_DAYS_AHEAD + 1) if (today + timedelta(days=i)).weekday() != 6]
    if now is not None and out and out[0] == today and not open_slots(today, now):
        out = out[1:]
    return out


def resolve(today: date, day_offset: int | None = None, weekday: int | None = None,
            dom: int | None = None, month: int | None = None) -> date | None:
    if dom is not None:
        # The next date on or after today with that day (and month, if given).
        for k in range(0, 400):
            d = today + timedelta(days=k)
            if d.day == dom and (month is None or d.month == month):
                return d
        return None
    if day_offset is not None:
        return today + timedelta(days=day_offset)
    if weekday is not None:
        delta = (weekday - today.weekday()) % 7
        return today + timedelta(days=delta)
    return None


def check(today: date, d: date) -> tuple[bool, str | None]:
    """(ok, reason). reason in {'past', 'too_far', 'sunday'}."""
    if d < today:
        return False, "past"
    if d > today + timedelta(days=MAX_DAYS_AHEAD):
        return False, "too_far"
    if d.weekday() == 6:
        return False, "sunday"
    return True, None


def next_allowed(today: date, d: date) -> date | None:
    for cand in allowed_dates(today):
        if cand >= d:
            return cand
    return None

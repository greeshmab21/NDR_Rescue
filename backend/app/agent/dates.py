"""Re-attempt date rules (IST): today to 3 days ahead, never Sunday."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS_AHEAD = 3
SLOTS = ("morning", "afternoon", "evening")


def today_ist(now: datetime | None = None) -> date:
    return (now or datetime.now(IST)).astimezone(IST).date()


def allowed_dates(today: date) -> list[date]:
    return [today + timedelta(days=i) for i in range(MAX_DAYS_AHEAD + 1) if (today + timedelta(days=i)).weekday() != 6]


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

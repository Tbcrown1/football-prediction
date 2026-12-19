"""Shared calendar-time rules for the Nigeria-facing daily forecast board."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone


WAT = timezone(timedelta(hours=1), name="WAT")


def forecast_calendar_date(now: datetime | None = None) -> str:
    """Return the forecast date in Nigeria time (WAT, UTC+1).

    Naive datetimes are interpreted as UTC so callers cannot accidentally use
    the host machine's local timezone. Nigeria does not observe daylight saving.
    """
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current.astimezone(WAT).date().isoformat()

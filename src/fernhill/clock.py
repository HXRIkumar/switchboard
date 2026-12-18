"""A frozen clock, so that "delivered 31 days ago" means the same thing on every run.

Policies depend on elapsed time (return windows, the 48-hour wait after a delivery scan), and
an eval that passes on Monday and fails on Tuesday is useless. The mock systems read the time
from here and never from the wall clock. Set FERNHILL_NOW to move it.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone

DEFAULT_NOW = "2026-12-14T15:00:00+00:00"  # a Monday, 10:00 am Eastern


def now() -> datetime:
    return datetime.fromisoformat(os.environ.get("FERNHILL_NOW", DEFAULT_NOW)).astimezone(timezone.utc)


def is_business_day(d: date) -> bool:
    return d.weekday() < 5


def add_business_days(start: datetime, days: int) -> datetime:
    """Step forward (or back, for negative `days`) by whole business days."""
    step = 1 if days >= 0 else -1
    current = start
    remaining = abs(days)
    while remaining:
        current += timedelta(days=step)
        if is_business_day(current.date()):
            remaining -= 1
    return current


def business_days_between(earlier: datetime, later: datetime) -> int:
    """Business days elapsed after `earlier`, up to and including `later`'s date."""
    if later <= earlier:
        return 0
    count = 0
    d = earlier.date()
    while d < later.date():
        d += timedelta(days=1)
        if is_business_day(d):
            count += 1
    return count

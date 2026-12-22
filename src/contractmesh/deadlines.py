"""Deadlines given relative to a contract's commencement, in calendar days or working days."""

import datetime as dt
from typing import Iterable, Optional

from coremesh.errors import ValidationError


def due(commencement: Optional[dt.date], days: Optional[int], kind: str = "CALENDAR",
        holidays: Iterable[str] = ()) -> Optional[dt.date]:
    """The date `days` after commencement. None when the commencement is not known: no date is invented.

    Working days are Monday to Friday except `holidays` (ISO dates). Day 0 is the commencement itself; a
    deadline in working days that would fall on a day off moves to the next working day.
    """
    if days is None or commencement is None:
        return None
    if days < 0:
        raise ValidationError("A deadline is counted forward from the commencement: use 0 or more days.")
    if kind == "CALENDAR":
        return commencement + dt.timedelta(days=days)
    if kind != "WORKING":
        raise ValidationError(f"Days are CALENDAR or WORKING, not {kind!r}.")
    off = {dt.date.fromisoformat(h) for h in holidays}

    def working(day: dt.date) -> bool:
        return day.weekday() < 5 and day not in off

    day, left = commencement, days
    while left > 0 or not working(day):
        day += dt.timedelta(days=1)
        if working(day):
            left -= 1
    return day


def effective(date: Optional[dt.date], commencement: Optional[dt.date], days: Optional[int], kind: str,
              holidays: Iterable[str]) -> Optional[dt.date]:
    """A fixed date if there is one, else the relative one."""
    return date if date is not None else due(commencement, days, kind, holidays)

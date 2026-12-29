"""
A requirement's limits as figures, such as "incident notice: at most 4 hours", so that what we owe a customer can be
compared with what a subcontractor owes us. The wording is what binds: the figures are read from it by a person.

Two limits are only compared when they are about the same thing (`what`, without regard to case), in the same direction,
and in units where the answer is certain. A month is 28 to 31 days, and working days depend on the calendar: when that
could change the answer, there is none.
"""

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from coremesh.errors import ValidationError

COMPARISONS = ("AT_MOST", "AT_LEAST")
# unit -> the fewest and most hours one of it can be. None: it is not time, or not a fixed amount of it
UNITS: Dict[str, Optional[Tuple[float, float]]] = {
    "MINUTES": (1 / 60, 1 / 60), "HOURS": (1, 1), "DAYS": (24, 24), "WORKING_DAYS": None, "WEEKS": (168, 168),
    "MONTHS": (28 * 24, 31 * 24), "YEARS": (365 * 24, 366 * 24), "PERCENT": None}
MAX_TERMS, MAX_WHAT = 20, 120
MEETS, NO_MARGIN, LOOSER = "MEETS", "NO_MARGIN", "LOOSER"


def check(terms: Any) -> List[Dict[str, Any]]:
    """The limits as they are stored, or why they cannot be."""
    if terms is None:
        return []
    if not isinstance(terms, list) or len(terms) > MAX_TERMS:
        raise ValidationError(f"The limits are a list of at most {MAX_TERMS}.")
    out, seen = [], set()
    for t in terms:
        if not isinstance(t, dict) or set(t) != {"what", "comparison", "value", "unit"}:
            raise ValidationError("A limit has what it is about, a comparison, a value and a unit.")
        what = " ".join(str(t["what"] or "").split())
        if not what or len(what) > MAX_WHAT:
            raise ValidationError(f"Say what the limit is about, in at most {MAX_WHAT} characters.")
        if t["comparison"] not in COMPARISONS:
            raise ValidationError(f"The comparison must be one of {', '.join(COMPARISONS)}.")
        if t["unit"] not in UNITS:
            raise ValidationError(f"The unit must be one of {', '.join(UNITS)}.")
        value = t["value"]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ValidationError("The value of a limit is a number, 0 or more.")
        if t["unit"] == "PERCENT" and value > 100:
            raise ValidationError("A limit in per cent is at most 100.")
        if what.casefold() in seen:
            raise ValidationError(f"There are two limits for {what!r}: give each its own name.")
        seen.add(what.casefold())
        out.append({"what": what, "comparison": t["comparison"], "value": value, "unit": t["unit"]})
    return out


def say(term: Dict[str, Any]) -> str:
    """'at most 4 hours'"""
    words = f"{'at most' if term['comparison'] == 'AT_MOST' else 'at least'} {term['value']:g}"
    return words + ("%" if term["unit"] == "PERCENT" else f" {term['unit'].lower().replace('_', ' ')}")


def _range(term: Dict[str, Any], other: Dict[str, Any]) -> Optional[Tuple[float, float]]:
    unit, value = term["unit"], term["value"]
    if unit == other["unit"]:
        return value, value
    if {unit, other["unit"]} == {"MONTHS", "YEARS"}:
        return (value * 12, value * 12) if unit == "YEARS" else (value, value)
    hours = UNITS[unit]
    return (value * hours[0], value * hours[1]) if hours else None


def compare(ours: Dict[str, Any], theirs: Dict[str, Any]) -> Optional[str]:
    """Whether what they owe us is enough for what we owe: MEETS, NO_MARGIN (exactly the same) or LOOSER. None when
    it cannot be said."""
    if ours["comparison"] != theirs["comparison"]:
        return None
    a, b = _range(ours, theirs), _range(theirs, ours)
    if a is None or b is None:
        return None
    if ours["comparison"] == "AT_LEAST":                   # more is stricter: turn both around
        a, b = (-a[1], -a[0]), (-b[1], -b[0])
    if all(math.isclose(x, a[0], rel_tol=1e-9) for x in (*a, *b)):
        return NO_MARGIN
    return MEETS if b[1] <= a[0] else LOOSER if b[0] > a[1] else None


def against(ours: Sequence[Dict[str, Any]], theirs: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each of our limits with the subcontractor's for the same thing: the strictest, when several say something."""
    order = {MEETS: 0, NO_MARGIN: 1, LOOSER: 2, None: 3}
    out = []
    for t in ours:
        found = [(compare(t, x), x) for x in theirs if x["what"].casefold() == t["what"].casefold()]
        result, term = min(found, key=lambda f: order[f[0]]) if found else (None, None)
        out.append({"what": t["what"], "ours": t, "theirs": term,
                    "result": result or ("NOT_COMPARABLE" if term else "NOT_STATED")})
    return out

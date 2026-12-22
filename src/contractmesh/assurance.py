"""
What ContractMesh makes of a control's status in AssuranceMesh: which part of it matters to a requirement
that rests on the control, what changed since it was last read, and what a person should look at. Only reads
and compares; it concludes nothing about the requirement.
"""

from typing import Any, Dict, List, Optional, Set

DIMENSIONS = {"DESIGN": "design", "IMPLEMENTATION": "implementation",
              "OPERATING_EFFECTIVENESS": "operating effectiveness"}
KEPT = ("conclusion", "assessment_id", "assessed_on", "on_current_version", "overdue_review", "failed_tests_since")


def _dimensions(given: Any) -> Dict[str, Dict[str, Any]]:
    given = given or {}
    return {d: {k: (given.get(d) or {}).get(k) for k in KEPT} |
            {"conclusion": (given.get(d) or {}).get("conclusion") or "NOT_ASSESSED"} for d in DIMENSIONS}


def targets(status: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """What a requirement can be mapped to: the control, and each implementation of it, by id."""
    control = status["control"]
    common = {"state": status.get("state"), "version": status.get("version")}
    parts = status.get("implementations") or []
    out = {control["id"]: {
        "type": "control", "label": control.get("label"), **common,
        "dimensions": _dimensions(status.get("dimensions")),
        "open_findings": sum((status.get("open_findings") or {}).values()),
        "implementations": {i["id"]: i.get("state") for i in parts}}}
    for i in parts:
        out[i["id"]] = {
            "type": "control_implementation", "label": f"{control.get('label')}: {i.get('scope')}", **common,
            "in_place": i.get("state"), "dimensions": _dimensions(i.get("dimensions")),
            "open_findings": i.get("open_findings") or 0}
    return out


def assessment_ids(target: Optional[Dict[str, Any]]) -> Set[str]:
    return {d["assessment_id"] for d in (target or {}).get("dimensions", {}).values() if d.get("assessment_id")}


def changes(old: Dict[str, Any], new: Dict[str, Any]) -> List[str]:
    """What changed that a conclusion may rest on. A new assessment with the same conclusion does not count."""
    out = []
    for key, what in (("state", "the control is now"), ("version", "the control's description is now version"),
                      ("in_place", "the implementation is now")):
        if old.get(key) != new.get(key):
            out.append(f"{what} {new.get(key)} (was {old.get(key)})")
    if old.get("implementations") != new.get("implementations"):
        out.append("its implementations changed")
    for d, name in DIMENSIONS.items():
        a, b = old["dimensions"][d], new["dimensions"][d]
        if a["conclusion"] != b["conclusion"]:
            out.append(f"{name} is now {b['conclusion']} (was {a['conclusion']})")
        if (b["failed_tests_since"] or 0) > (a["failed_tests_since"] or 0):
            out.append(f"a test of {name} failed after it was assessed")
        if b["overdue_review"] and not a["overdue_review"]:
            out.append(f"the review of {name} is overdue")
    if old.get("open_findings") != new.get("open_findings"):
        out.append(f"open findings: {new.get('open_findings')} (was {old.get('open_findings')})")
    return out


def attention(target: Dict[str, Any]) -> List[str]:
    """Why a person should look at the control. Not assessed is said, never taken as fine."""
    out = [] if target.get("state") in (None, "ACTIVE") else [f"the control is {target['state']}"]
    for d, name in DIMENSIONS.items():
        x = target["dimensions"][d]
        if x["conclusion"] not in ("EFFECTIVE", "NOT_APPLICABLE"):
            out.append(f"{name}: {x['conclusion']}")
        if x["failed_tests_since"]:
            out.append(f"{name}: a test failed after it was assessed")
        if x["overdue_review"]:
            out.append(f"{name}: the review is overdue")
        if x["on_current_version"] is False:
            out.append(f"{name}: assessed on an earlier description")
    return out

"""
What ContractMesh makes of the status of a control or a control objective in AssuranceMesh: which part of it matters
to a requirement that rests on it, what changed since it was last read, and what a person should look at. Only reads
and compares; it concludes nothing about the requirement.
"""

from typing import Any, Dict, List, Optional, Set

DIMENSIONS = {"DESIGN": "design", "IMPLEMENTATION": "implementation",
              "OPERATING_EFFECTIVENESS": "operating effectiveness"}
OBJECTIVE = "control_objective"
SEVERE = ("HIGH", "CRITICAL")
KEPT = ("conclusion", "assessment_id", "assessed_on", "on_current_version", "overdue_review", "failed_tests_since",
        "weak_basis", "not_assessed_in")
WEAK = {"FAILED_TEST": "rests on a test that failed",
        "EVIDENCE_INSUFFICIENT": "rests on evidence that a review found insufficient",
        "EVIDENCE_NOT_REVIEWED": "rests on evidence that nobody has reviewed",
        "EVIDENCE_EXPIRED": "rests on evidence that had expired",
        "EVIDENCE_NOT_LINKED": "rests on evidence that is not linked to the control",
        "NO_PERIOD": "rests on nothing that says which period it is about",
        "PERIOD_NOT_COVERED": "rests on proof that does not cover the whole period"}


def _dimensions(given: Any) -> Dict[str, Dict[str, Any]]:
    given = given or {}
    return {d: {k: (given.get(d) or {}).get(k) for k in KEPT} |
            {"conclusion": (given.get(d) or {}).get("conclusion") or "NOT_ASSESSED"} for d in DIMENSIONS}


def targets(status: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """What a requirement can be mapped to: the control, and each implementation of it, by id. Or the control objective
    the status is of."""
    if status.get("objective"):
        return {status["objective"]["id"]: _objective(status)}
    control = status["control"]
    common = {"state": status.get("state"), "version": status.get("version")}
    parts = status.get("implementations") or []
    out = {control["id"]: {
        "type": "control", "label": control.get("label"), **common,
        "dimensions": _dimensions(status.get("dimensions")),
        "missing_periods": _missing(status),
        "open_findings": sum((status.get("open_findings") or {}).values()),
        "severe_findings": _severe(status), "severe_count": sum(
            n for severity, n in (status.get("open_findings") or {}).items() if severity in SEVERE),
        "implementations": {i["id"]: i.get("state") for i in parts}}}
    for i in parts:
        out[i["id"]] = {
            "type": "control_implementation", "label": f"{control.get('label')}: {i.get('scope')}", **common,
            "in_place": i.get("state"), "dimensions": _dimensions(i.get("dimensions")),
            "missing_periods": _missing(status, i["id"]),
            "open_findings": i.get("open_findings") or 0, "severe_findings": _severe(i)}
    return out


def _missing(status: Dict[str, Any], implementation_id: Optional[str] = None) -> Optional[List[str]]:
    """The finished periods without proof that the control ran, with the place. None: AssuranceMesh does not say."""
    given = status.get("missing_periods")
    if given is None:
        return None
    return [f"{x.get('scope')}, {x.get('period')}" for x in given
            if implementation_id is None or x.get("implementation_id") == implementation_id]


def _severe(status: Dict[str, Any]) -> Optional[Dict[str, Dict[str, Any]]]:
    """The open findings that are high or critical, by id. None: an AssuranceMesh from before it named them."""
    given = status.get("severe_findings")
    if given is None:
        return None
    return {f["id"]: {"key": f.get("key") or f["id"], "severity": f.get("severity")} for f in given}


def _objective(status: Dict[str, Any]) -> Dict[str, Any]:
    last = status.get("last_measurement") or None
    return {
        "type": OBJECTIVE, "label": status["objective"].get("label"),
        **{k: status.get(k) for k in ("state", "version", "owner", "statement", "measure", "comparison", "target",
                                      "unit", "assessment_id", "assessed_on", "on_current_version", "overdue_review")},
        "conclusion": status.get("conclusion") or "NOT_ASSESSED", "missed_since": status.get("missed_since") or 0,
        "last_measurement": last and {k: last.get(k) for k in ("value", "period_start", "period_end", "measured_on",
                                                               "reaches_target")},
        "controls": {c["id"]: {"key": c.get("key") or c["id"], "label": c.get("label"), "state": c.get("state"),
                               "conclusions": {d: (c.get("dimensions") or {}).get(d) or "NOT_ASSESSED"
                                               for d in DIMENSIONS}} for c in status.get("controls") or []}}


def _objective_changes(old: Dict[str, Any], new: Dict[str, Any]) -> List[str]:
    out = []
    for key, what in (("state", "the objective is now"), ("version", "the objective's target is now version"),
                      ("conclusion", "the conclusion on the objective is now")):
        if old.get(key) != new.get(key):
            out.append(f"{what} {new.get(key)} (was {old.get(key)})")
    if new["missed_since"] > old["missed_since"]:
        out.append("a measurement after the conclusion is off the target")
    if new["overdue_review"] and not old["overdue_review"]:
        out.append("the review of the objective is overdue")
    if set(old["controls"]) != set(new["controls"]):
        out.append("the controls that serve the objective changed")
    for control_id, c in new["controls"].items():
        was = old["controls"].get(control_id)
        for d, name in DIMENSIONS.items() if was else ():
            a, b = was["conclusions"][d], c["conclusions"][d]
            if a != b:
                out.append(f"of the control {c['key']}, {name} is now {b} (was {a})")
    return out


def _objective_attention(x: Dict[str, Any]) -> List[str]:
    out = [] if x.get("state") in (None, "ACTIVE") else [f"the objective is {x['state']}"]
    if x["conclusion"] != "MET":
        out.append(f"the conclusion on the objective: {x['conclusion']}")
    if x["missed_since"]:
        out.append("a measurement after the conclusion is off the target")
    if x["overdue_review"]:
        out.append("the review of the objective is overdue")
    if x["on_current_version"] is False:
        out.append("the objective was concluded on an earlier target")
    if not any(c["state"] in (None, "ACTIVE") for c in x["controls"].values()):
        out.append("no control serves the objective")
    return out + [f"of the control {c['key']}, {name} is {c['conclusions'][d]}" for c in x["controls"].values()
                  for d, name in DIMENSIONS.items() if c["conclusions"][d] == "INEFFECTIVE"]


def assessment_ids(target: Optional[Dict[str, Any]]) -> Set[str]:
    if (target or {}).get("type") == OBJECTIVE:
        return {x for x in [(target or {}).get("assessment_id")] if x}
    return {d["assessment_id"] for d in (target or {}).get("dimensions", {}).values() if d.get("assessment_id")}


def changes(old: Dict[str, Any], new: Dict[str, Any]) -> List[str]:
    """What changed that a conclusion may rest on. A new assessment with the same conclusion does not count."""
    if new.get("type") == OBJECTIVE:
        return _objective_changes(old, new)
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
        if a.get("weak_basis") is not None:
            out += [f"{name}: {WEAK.get(w, w)}" for w in b["weak_basis"] or [] if w not in a["weak_basis"]]
        if a.get("not_assessed_in") is not None:
            out += [f"{name}: not assessed in {place}" for place in b["not_assessed_in"] or []
                    if place not in a["not_assessed_in"]]
    if old.get("missing_periods") is not None:
        out += [f"no proof that it ran: {x}" for x in new.get("missing_periods") or []
                if x not in old["missing_periods"]]
    if old.get("open_findings") != new.get("open_findings"):
        out.append(f"open findings: {new.get('open_findings')} (was {old.get('open_findings')})")
    # one that is closed and another that is opened leave the number as it was
    was, now = old.get("severe_findings"), new.get("severe_findings")
    if was is None or now is None:              # not known by name on either side: only their number can be compared
        if (new.get("severe_count") or 0) > (old.get("severe_count") or 0) and "severe_count" in old:
            out.append(f"open findings that are high or critical: {new['severe_count']} (was {old['severe_count']})")
        return out
    for i, f in now.items():
        if i not in was:
            out.append(f"a new open finding: {f['key']} ({f['severity']})")
        elif f["severity"] != was[i]["severity"]:
            out.append(f"the finding {f['key']} is now {f['severity']} (was {was[i]['severity']})")
    return out


def attention(target: Dict[str, Any]) -> List[str]:
    """Why a person should look at the control or objective. Not assessed is said, never taken as fine."""
    if target.get("type") == OBJECTIVE:
        return _objective_attention(target)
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
        out += [f"{name}: {WEAK.get(w, w)}" for w in x.get("weak_basis") or []]
        out += [f"{name}: not assessed in {place}" for place in x.get("not_assessed_in") or []]
    out += [f"no proof that it ran: {x}" for x in target.get("missing_periods") or []]
    severe = target.get("severe_findings")
    if severe is None and target.get("severe_count"):
        out.append(f"open findings that are high or critical: {target['severe_count']}")
    out += [f"open finding: {f['key']} ({f['severity']})" for f in (severe or {}).values()]
    return out

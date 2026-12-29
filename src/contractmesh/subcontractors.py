"""
What we owe the customers, and what each subcontractor owes us. Per supplier in a project: the requirements that
concern it, whether they are passed on to it, and whether its limits are enough for ours.

A requirement concerns a supplier that it names, or else one that a service it is about uses. It is passed on when it
is linked (depends on, or refines) to a requirement in a contract with that supplier that is in force. Nothing is stored
here and nothing is concluded: a person passes a requirement on, or says why it need not be.
"""

import datetime as dt
from typing import Any, Dict, List, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import terms
from .models import Contract, Requirement, RequirementLink, Service, Supplier

# the state of a requirement towards a supplier, the worst first
STATES = ("LOOSER", "NOT_PASSED_ON", "UNCLEAR", "NO_FIGURES", "NO_MARGIN", "PASSED_ON", "NOT_NEEDED")

OF_NOTE = ("LOOSER", "NOT_STATED", "NOT_COMPARABLE")       # the comparisons someone should look at


def _out_of_force(c: Contract, on: dt.date) -> Optional[str]:
    if c.status != "ACTIVE":
        return f"the contract {c.key} is not in force"
    if c.expiration_date and c.expiration_date < on:
        return f"the contract {c.key} ended {c.expiration_date}"
    if c.effective_date and c.effective_date > on:
        return f"the contract {c.key} starts {c.effective_date}"
    return None


def _state(compared: List[Dict[str, Any]], old_figures: List[str]) -> str:
    results = {x["result"] for x in compared}
    if "LOOSER" in results:
        return "LOOSER"
    if old_figures or results & {"NOT_STATED", "NOT_COMPARABLE"}:
        return "UNCLEAR"
    if not compared:
        return "NO_FIGURES"
    return "NO_MARGIN" if "NO_MARGIN" in results else "PASSED_ON"


def overview(s: Session, project_id: str, versions: Dict[str, int], applies: Dict[str, str], on: dt.date
             ) -> Dict[str, Any]:
    """`versions` and `applies`: each requirement's current version and applicability."""
    reqs = {r.id: r for r in s.scalars(select(Requirement).where(Requirement.project_id == project_id)
                                       .order_by(Requirement.key))}
    contracts = {c.id: c for c in s.scalars(select(Contract).where(Contract.project_id == project_id)
                                            .order_by(Contract.key))}
    suppliers = {x.id: x for x in s.scalars(select(Supplier).order_by(Supplier.name))}
    uses = {x.id: set(x.supplier_ids or []) for x in s.scalars(select(Service))}

    def supplier_of(r: Requirement) -> Optional[str]:
        c = contracts.get(r.contract_id or "")
        return c.supplier_id if c is not None else None
    ours = [r for r in reqs.values() if supplier_of(r) is None and applies.get(r.id) != "NOT_APPLICABLE"]
    links: Dict[str, List[Requirement]] = {}
    for link in s.scalars(select(RequirementLink).where(RequirementLink.kind.in_(("DEPENDS_ON", "REFINES")))):
        if link.from_id in reqs and link.to_id in reqs and supplier_of(reqs[link.to_id]):
            links.setdefault(link.from_id, []).append(reqs[link.to_id])

    concerns: Dict[str, List[Requirement]] = {c.supplier_id: [] for c in contracts.values() if c.supplier_id}
    unknown = []
    for r in ours:
        linked = {str(supplier_of(q)) for q in links.get(r.id, [])}
        used: Set[str] = set(r.supplier_ids or []) or {i for x in r.service_ids or [] for i in uses.get(x, ())}
        for i in linked | used:
            concerns.setdefault(i, []).append(r)
        if not linked and not r.supplier_ids and not r.service_ids:
            unknown.append({"id": r.id, "key": r.key, "title": r.title})
    promised = [c for c in contracts.values() if c.customer_id and c.status == "ACTIVE"]

    out = []
    for i in sorted((i for i in concerns if i in suppliers), key=lambda i: suppliers[i].name.casefold()):
        x = suppliers[i]
        rows = [_row(r, [q for q in links.get(r.id, []) if supplier_of(q) == i], x, contracts, versions, applies, on)
                for r in concerns[i]]
        own = [c for c in contracts.values() if c.supplier_id == i]
        valid = [c for c in own if _out_of_force(c, on) is None]
        ends = [c.expiration_date for c in valid]
        until = max((e for e in ends if e), default=None) if None not in ends else None
        out.append({
            "supplier": {"id": x.id, "name": x.name, "tier": x.tier},
            "contracts": [{"id": c.id, "key": c.key, "name": c.name, "status": c.status, "until": c.expiration_date}
                          for c in own],
            "in_force": bool(valid), "until": until,
            "ends_before": [{"id": c.id, "key": c.key, "name": c.name, "until": c.expiration_date} for c in promised
                            if until and (c.expiration_date is None or c.expiration_date > until)],
            "subcontractors": [{"id": n, "name": suppliers[n].name} for n in x.subcontractor_ids or []
                               if n in suppliers],
            "next_review": x.next_review, "exit_plan": x.exit_plan, "exit_tested": x.exit_tested,
            "counts": {state: sum(1 for r in rows if r["state"] == state) for state in STATES},
            "requirements": rows})
    return {"as_of": on, "suppliers": out, "not_known_whom_it_concerns": unknown}


def _row(r: Requirement, linked: List[Requirement], x: Supplier, contracts: Dict[str, Contract],
         versions: Dict[str, int], applies: Dict[str, str], on: dt.date) -> Dict[str, Any]:
    why, good = [], []
    for q in linked:
        reason = (f"{q.key} does not apply" if applies.get(q.id) == "NOT_APPLICABLE"
                  else _out_of_force(contracts[str(q.contract_id)], on))
        if reason is None:
            good.append(q)
        elif reason not in why:
            why.append(reason)
    out: Dict[str, Any] = {
        "id": r.id, "key": r.key, "title": r.title, "priority": r.priority, "why": why, "comparisons": [],
        "passed_on_to": [{"id": q.id, "key": q.key, "title": q.title} for q in good], "not_needed": None}
    if good:
        old = [q.key for q in (r, *good) if q.terms and q.terms_version != versions[q.id]]
        out["comparisons"] = terms.against(r.terms or [], [t for q in good for t in q.terms or []])
        out["state"] = _state(out["comparisons"], old)
        out["why"] = why + [f"the figures on {key} are from an earlier wording" for key in old]
        return out
    out["not_needed"] = next((n for n in r.not_passed_on or [] if n["supplier_id"] == x.id), None)
    out["state"] = "NOT_NEEDED" if out["not_needed"] else "NOT_PASSED_ON"
    return out


def said(comparison: Dict[str, Any]) -> str:
    """'Incident notice: ours is at most 4 hours, theirs is at most 24 hours'"""
    theirs = comparison["theirs"]
    return (f"{comparison['what']}: ours is {terms.say(comparison['ours'])}, "
            + (f"theirs is {terms.say(theirs)}" if theirs else "and they have no figure for it"))

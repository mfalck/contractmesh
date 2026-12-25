"""
Everything a project consists of, for exporting it whole and for deleting it.

Deleting is the one way out for records that are otherwise kept as history, so it goes past the rules that
protect them (db.keep_history): only for an administrator, an archived project, and with its key repeated.
The audit log is not touched: its entries are chained, and still hold what was recorded.
"""

import datetime as dt
from typing import Any, Dict, List, Set, Tuple

from coremesh.errors import ConflictError
from sqlalchemy import delete, or_, select
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from . import models as m

FORMAT = "contractmesh-project"


def owned(project_id: str) -> List[Tuple[Any, Any]]:
    """The project's records as (class, condition), what refers to others first: the order to delete in."""
    requirements = select(m.Requirement.id).where(m.Requirement.project_id == project_id)
    gaps = select(m.Gap.id).where(m.Gap.project_id == project_id)
    contracts = select(m.Contract.id).where(m.Contract.project_id == project_id)
    documents = select(m.ContractDocument.id).where(m.ContractDocument.contract_id.in_(contracts))
    evidence = select(m.Evidence.id).where(m.Evidence.project_id == project_id)
    activities = select(m.Activity.id).where(m.Activity.project_id == project_id)
    return [
        (m.RiskLink, or_(m.RiskLink.gap_id.in_(gaps), m.RiskLink.requirement_id.in_(requirements))),
        (m.ActivityDecision, m.ActivityDecision.activity_id.in_(activities)),
        (m.Activity, m.Activity.project_id == project_id),
        (m.AnalysisRequest, m.AnalysisRequest.project_id == project_id),
        (m.Milestone, m.Milestone.project_id == project_id),
        (m.ComplianceAssessment, m.ComplianceAssessment.requirement_id.in_(requirements)),
        (m.Mapping, m.Mapping.requirement_id.in_(requirements)),
        (m.Applicability, m.Applicability.requirement_id.in_(requirements)),
        (m.RequirementNote, m.RequirementNote.requirement_id.in_(requirements)),
        (m.RequirementLink, or_(m.RequirementLink.from_id.in_(requirements),
                                m.RequirementLink.to_id.in_(requirements))),
        (m.RequirementVersion, m.RequirementVersion.requirement_id.in_(requirements)),
        (m.Gap, m.Gap.project_id == project_id),
        (m.EvidenceReview, m.EvidenceReview.evidence_id.in_(evidence)),
        (m.EvidenceCorrection, m.EvidenceCorrection.evidence_id.in_(evidence)),
        (m.Evidence, m.Evidence.project_id == project_id),
        (m.Requirement, m.Requirement.project_id == project_id),
        (m.ContractDocumentVersion, m.ContractDocumentVersion.document_id.in_(documents)),
        (m.ContractDocument, m.ContractDocument.contract_id.in_(contracts)),
        (m.Contract, m.Contract.project_id == project_id),
        (m.Project, m.Project.id == project_id),
    ]


def _row(obj: Any) -> Dict[str, Any]:
    out = {}
    for c in sa_inspect(type(obj)).column_attrs:
        value = getattr(obj, c.key)
        out[c.key] = value.isoformat() if isinstance(value, (dt.date, dt.datetime)) else value
    return out


def _mentions(value: Any, ids: Set[str]) -> bool:
    if isinstance(value, str):
        return value in ids
    if isinstance(value, dict):
        return any(_mentions(v, ids) for v in value.values())
    return isinstance(value, list) and any(_mentions(v, ids) for v in value)


def export(s: Session, project: m.Project) -> Dict[str, Any]:
    """The project's records with their whole history, and the parties and shared evidence they refer to."""
    records = {cls.__tablename__: [_row(x) for x in s.scalars(select(cls).where(which).order_by(cls.created_at))]
               for cls, which in reversed(owned(project.id))}
    named: Set[str] = set()

    def collect(value: Any) -> None:
        if isinstance(value, str):
            named.add(value)
        elif isinstance(value, (dict, list)):
            for v in value.values() if isinstance(value, dict) else value:
                collect(v)
    collect(records)
    contracts = {c["id"] for c in records["contracts"]}
    also: Dict[str, List[Dict[str, Any]]] = {}
    agreements = [a for a in s.scalars(select(m.Agreement)) if a.contract_id in contracts]
    also["agreements"] = [_row(a) for a in agreements]
    collect(also["agreements"])
    # a service names its suppliers, a supplier its subcontractors: in that order, until nothing is added
    also["services"] = [_row(x) for x in s.scalars(select(m.Service)) if x.id in named]
    collect(also["services"])
    suppliers = {x.id: x for x in s.scalars(select(m.Supplier))}
    todo, taken = [i for i in suppliers if i in named], set()
    while todo:
        i = todo.pop()
        if i not in taken and i in suppliers:
            taken.add(i)
            todo.extend(suppliers[i].subcontractor_ids or [])
    also["suppliers"] = [_row(suppliers[i]) for i in sorted(taken)]
    also["customers"] = [_row(x) for x in s.scalars(select(m.Customer)) if x.id in named]
    requirement_ids = {r["id"] for r in records["requirements"]}
    also["evidence"] = [_row(e) for e in s.scalars(select(m.Evidence)) if e.project_id != project.id
                        and (e.id in named or _mentions(e.requirement_ids, requirement_ids))]
    shared = {e["id"] for e in also["evidence"]}
    history: List[Any] = [m.EvidenceReview, m.EvidenceCorrection]
    for cls in history:
        also[cls.__tablename__] = [_row(x) for x in s.scalars(select(cls).order_by(cls.created_at))
                                   if x.evidence_id in shared]
    return {"format": FORMAT, "format_version": 1, "exported_at": m.now().isoformat(timespec="seconds"),
            "project": project.key, "records": records, "referred_to": also}


def remove(s: Session, project: m.Project) -> Dict[str, int]:
    """Deletes the project's records. Refuses while another project's records rest on them."""
    parts = owned(project.id)
    mine = {cls: set(s.scalars(select(cls.id).where(which))) for cls, which in parts}
    ids = set().union(*mine.values())
    users = []
    for cls, own in mine.items():
        if cls in (m.EvidenceReview, m.EvidenceCorrection):     # they say what shared evidence was, not what it is
            continue
        for x in s.scalars(select(cls)):
            if x.id in own:
                continue
            if cls is m.Evidence:          # evidence is shared: it stays, without the deleted requirements
                kept = [i for i in x.requirement_ids or [] if i not in ids]
                if kept != (x.requirement_ids or []):
                    x.requirement_ids = kept
            elif any(_mentions(getattr(x, c.key), ids) for c in sa_inspect(cls).column_attrs):
                users.append(f"{cls.__name__} {getattr(x, 'key', None) or x.id}")
    if users:
        raise ConflictError(f"Another project's records rest on this one's: {', '.join(users[:5])}.")
    for a in s.scalars(select(m.Agreement)):       # the customer's agreement stays; the contract is gone
        if a.contract_id in ids:
            a.contract_id = None
    s.flush()
    for cls, which in parts:
        s.execute(delete(cls).where(which).execution_options(synchronize_session=False))
    return {cls.__tablename__: len(own) for cls, own in mine.items() if own}

"""
What can be done with ContractMesh, and the rules for it. The API and the command line both call this;
neither touches the database themselves.

Nothing is concluded for the user: a mapping does not make a requirement compliant, a closed activity
does not close a gap, a changed control does not change an assessment. They are flagged for review, and
a person records the new conclusion.
"""

import contextlib
import datetime as dt
from typing import Any, ClassVar, Dict, Iterator, List, Optional, Sequence, Set, Tuple, Type, TypeVar

from coremesh import caller as callers
from coremesh import sql as audit_sql
from coremesh.authorization import Roles, new_token, token_hash
from coremesh.caller import Caller
from coremesh.errors import AuthenticationError, ConflictError, NotFoundError, PermissionDenied, ValidationError
from coremesh.sso import SessionStore
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from . import assurance, audit_rows, db, deadlines, models, project_data, subcontractors, terms
from . import backup as backups
from .models import (
    Activity,
    ActivityDecision,
    AnalysisRequest,
    Applicability,
    ComplianceAssessment,
    Contract,
    ContractDocument,
    ContractDocumentVersion,
    ControlSnapshot,
    Customer,
    Evidence,
    EvidenceCorrection,
    EvidenceReview,
    Gap,
    Mapping,
    Milestone,
    Project,
    Requirement,
    RequirementLink,
    RequirementNote,
    RequirementVersion,
    RiskLink,
    Service,
    Supplier,
)
from .sso import SESSION_TOKEN as SESSION_PREFIX

T = TypeVar("T", bound=models.Base)
ROLES = Roles("viewer", "editor", "admin")
API = "/api/v1"
DONE_STATES = ("IMPLEMENTED", "VERIFIED", "CLOSED")          # of an activity
APPS = ("riskmesh", "assurancemesh", "contractmesh")


def today() -> dt.date:
    return dt.date.today()


def one_of(value: Any, allowed: Sequence[str], what: str) -> str:
    if value not in allowed:
        raise ValidationError(f"{what} must be one of {', '.join(allowed)} (got {value!r}).")
    return str(value)


def ref(value: Any, what: str = "The reference", app: Optional[str] = None) -> Dict[str, Any]:
    """A reference to something another application owns: {app, type, id, label}."""
    if not isinstance(value, dict):
        raise ValidationError(f"{what} must be an object with app, type, id and label.")
    out = {k: value.get(k) for k in ("app", "type", "id", "label")}
    if not (isinstance(out["id"], str) and out["id"].strip() and isinstance(out["type"], str) and out["type"]):
        raise ValidationError(f"{what} needs a type and an id.")
    one_of(out["app"], APPS, f"{what}'s app")
    if app and out["app"] != app:
        raise ValidationError(f"{what} must be in {app}.")
    out["label"] = str(out["label"]) if out["label"] is not None else None
    return out


def _name(name: Optional[str]) -> str:
    return " ".join((name or "").split()).casefold()


def _is_lei(lei: str) -> bool:
    """ISO 17442: 18 letters and digits, and two check digits (ISO 7064, mod 97-10)."""
    return (len(lei) == 20 and lei.isascii() and lei.isalnum() and lei[18:].isdigit()
            and int("".join(str(int(ch, 36)) for ch in lei)) % 97 == 1)


def _date(value: Any, what: str) -> Optional[dt.date]:
    if value is None or value == "":
        return None
    if isinstance(value, dt.date):
        return value
    try:
        return dt.date.fromisoformat(str(value))
    except ValueError:
        raise ValidationError(f"{what} must be a date (YYYY-MM-DD), not {value!r}.") from None


DATE_FIELDS = {"commencement_date", "contract_start", "contract_end", "next_review", "exit_tested", "effective_date",
               "expiration_date", "issued", "deadline", "last_reviewed", "decided_on", "reviewed_on", "assessed_on",
               "review_by", "period_start", "period_end", "expires", "target_date", "closed_on", "date",
               "reached_on", "start_date", "completed_on", "verified_on", "answered_on"}
VOCABULARY = {"kind": None, "tier": models.TIERS, "criticality": models.CRITICALITY, "priority": models.PRIORITY,
              "severity": models.SEVERITY, "day_kind": models.DAY_KINDS, "deadline_day_kind": models.DAY_KINDS,
              "target_day_kind": models.DAY_KINDS, "statement": models.STATEMENT_KINDS}


class ContractMesh:

    def __init__(self, sessions: "sessionmaker[Any]", actor: str = "", actor_id: Optional[str] = None):
        self.sessions = sessions
        self.sso_sessions = SessionStore(sessions, models.SsoSession, ROLES, SESSION_PREFIX)
        self.local_actor = actor or "local"
        self._own = Caller(actor=self.local_actor, actor_id=actor_id)

    @property
    def caller(self) -> Caller:
        return callers.current(self._own)

    begin_request = staticmethod(callers.begin_request)

    def act_as(self, actor: str, actor_id: Optional[str] = None, role: Optional[str] = None) -> None:
        """Outside a request (the command line): who makes the changes from now on."""
        self._own = Caller(actor=actor, actor_id=actor_id, role=role)

    # -- sessions ------------------------------------------------------------------------------------------

    @contextlib.contextmanager
    def read(self) -> Iterator[Session]:
        with self.sessions() as s:
            yield s

    @contextlib.contextmanager
    def write(self, reason: Optional[str] = None) -> Iterator[Session]:
        self.need("editor")
        c = self.caller
        with self.sessions() as s, s.begin():
            s.info.update(c.audit_info(), actor=c.actor or self.local_actor, reason=reason or c.reason)
            yield s

    def need(self, role: str) -> None:
        have = self.caller.role
        if have is None:          # no login: one person on their own computer
            return
        decision = ROLES.decide(have, role)
        if not decision:
            raise PermissionDenied(f"This needs the role {role}; you have {have}.")

    @staticmethod
    def get(s: Session, cls: Type[T], entity_id: str) -> T:
        obj = s.get(cls, entity_id)
        if obj is None:
            raise NotFoundError(f"{cls.__name__} {entity_id!r} not found.")
        return obj

    def _project(self, s: Session, project: str) -> Project:
        """A project by id or key."""
        found = s.get(Project, project) or s.scalar(select(Project).where(Project.key == project))
        if found is None:
            raise NotFoundError(f"Project {project!r} not found.")
        return found

    def _by_key(self, s: Session, cls: Type[T], project_id: str, key_or_id: str) -> T:
        column: Any = cls
        found = s.get(cls, key_or_id) or s.scalar(
            select(column).where(column.project_id == project_id, column.key == key_or_id))
        if found is None:
            raise NotFoundError(f"{cls.__name__} {key_or_id!r} not found in the project.")
        return found

    @staticmethod
    def _apply(obj: Any, fields: Dict[str, Any], allowed: Sequence[str]) -> None:
        unknown = set(fields) - set(allowed)
        if unknown:
            raise ValidationError(f"Unknown fields: {', '.join(sorted(unknown))}.")
        for name, value in fields.items():
            if name in DATE_FIELDS:
                value = _date(value, name)
            vocabulary = VOCABULARY.get(name)
            if vocabulary and value is not None:
                one_of(value, vocabulary, name)
            setattr(obj, name, value)

    def _new(self, s: Session, obj: T) -> T:
        s.add(obj)
        try:
            s.flush()
        except Exception as e:  # unique keys: say which, not the driver's text
            if "UNIQUE" in str(e).upper() or "unique" in str(e):
                raise ConflictError(f"A {type(obj).__name__} with that key or name already exists.") from None
            raise
        return obj

    # -- projects ------------------------------------------------------------------------------------------

    PROJECT_FIELDS = ("name", "description", "commencement_date", "holidays", "settings", "archived")

    def create_project(self, key: str, name: str, **fields: Any) -> Project:
        with self.write() as s:
            p = Project(key=key.strip(), name=name.strip())
            self._apply(p, fields, self.PROJECT_FIELDS)
            if not p.key:
                raise ValidationError("A project needs a key.")
            for h in p.holidays or []:
                _date(h, "A holiday")
            return self._new(s, p)

    def update_project(self, project: str, reason: Optional[str] = None, **fields: Any) -> Project:
        with self.write(reason) as s:
            p = self._project(s, project)
            self._apply(p, fields, self.PROJECT_FIELDS)
            for h in p.holidays or []:
                _date(h, "A holiday")
            return p

    def projects(self, include_archived: bool = False) -> List[Project]:
        with self.read() as s:
            q = select(Project).order_by(Project.key)
            if not include_archived:
                q = q.where(Project.archived.is_(False))
            return list(s.scalars(q))

    def project(self, project: str) -> Project:
        with self.read() as s:
            return self._project(s, project)

    # -- parties ---------------------------------------------------------------------------------------------

    SUPPLIER_FIELDS = ("name", "company_number", "lei", "notes", "tier", "country", "parent_company", "owner",
                       "processes_personal_data", "data_locations", "certifications", "subcontractor_ids",
                       "contract_start", "contract_end", "next_review", "exit_plan", "exit_weeks", "exit_cost",
                       "exit_alternative", "exit_tested")
    CUSTOMER_FIELDS = ("name", "company_number", "lei", "notes", "sector", "regulations", "critical_function",
                       "account_owner")
    SERVICE_FIELDS = ("name", "description", "delivered_by", "criticality", "owner", "supplier_ids", "rto_hours",
                      "rpo_hours", "ict_service_type", "data_locations")
    AGREEMENT_FIELDS = ("customer_id", "contract_id", "service_ids", "contract_value", "notification_hours",
                        "audit_rights", "exit_support", "penalty_per_hour", "penalty_grace_hours", "penalty_cap",
                        "penalty_annual_cap")
    PARTY_FIELDS: ClassVar[Dict[Any, Sequence[str]]] = {
        Supplier: SUPPLIER_FIELDS, Customer: CUSTOMER_FIELDS, Service: SERVICE_FIELDS,
        models.Agreement: AGREEMENT_FIELDS}

    def _check_party(self, s: Session, obj: Any) -> None:
        for name in ("supplier_ids", "subcontractor_ids"):
            for i in getattr(obj, name, None) or []:
                self.get(s, Supplier, i)
        for i in getattr(obj, "service_ids", None) or []:
            self.get(s, Service, i)
        if isinstance(obj, Supplier) and obj.id in (obj.subcontractor_ids or []):
            raise ValidationError("A supplier cannot be its own subcontractor.")
        if getattr(obj, "lei", None):               # RiskMesh refuses one that is wrong, and then reads nothing at all
            obj.lei = "".join(obj.lei.split()).upper()
            if not _is_lei(obj.lei):
                raise ValidationError(f"'{obj.lei}' is not a valid LEI (20 characters with check digits).")
        if isinstance(obj, Supplier):
            if obj.contract_start and obj.contract_end and obj.contract_end < obj.contract_start:
                raise ValidationError("The contract ends before it starts.")
            if obj.exit_tested and obj.exit_tested > dt.date.today():
                raise ValidationError("The exit plan cannot have been tested in the future.")
            if obj.exit_tested or obj.exit_alternative or obj.exit_weeks is not None:
                obj.exit_plan = True                # what is said about it says that there is one
        if isinstance(obj, models.Agreement):
            self.get(s, Customer, obj.customer_id)
            if obj.contract_id:
                self.get(s, Contract, obj.contract_id)
        for name in ("exit_weeks", "exit_cost", "rto_hours", "rpo_hours", "contract_value", "notification_hours",
                     "penalty_per_hour", "penalty_grace_hours", "penalty_cap", "penalty_annual_cap"):
            value = getattr(obj, name, None)
            if value is not None and (not isinstance(value, (int, float)) or value < 0):
                raise ValidationError(f"{name} must be a number, 0 or more.")

    def create_party(self, cls: Type[T], **fields: Any) -> T:
        with self.write() as s:
            obj = cls()
            self._apply(obj, fields, self.PARTY_FIELDS[cls])
            if hasattr(obj, "name") and not (getattr(obj, "name", "") or "").strip():
                raise ValidationError(f"A {cls.__name__.lower()} needs a name.")
            if isinstance(obj, models.Agreement) and not obj.customer_id:
                raise ValidationError("An agreement needs a customer.")
            self._check_party(s, obj)               # first: it also tidies, which is no change of the record
            return self._new(s, obj)

    def update_party(self, cls: Type[T], entity_id: str, reason: Optional[str] = None, **fields: Any) -> T:
        with self.write(reason) as s:
            obj = self.get(s, cls, entity_id)
            self._apply(obj, fields, self.PARTY_FIELDS[cls])
            self._check_party(s, obj)
            return obj

    def delete_party(self, cls: Type[T], entity_id: str, reason: Optional[str] = None) -> None:
        with self.write(reason) as s:
            obj = self.get(s, cls, entity_id)
            users = []
            if cls is Supplier:
                users = [x.name for x in s.scalars(select(Service)) if entity_id in (x.supplier_ids or [])]
                users += [x.name for x in s.scalars(select(Supplier)) if entity_id in (x.subcontractor_ids or [])]
                users += [x.name for x in s.scalars(select(Contract).where(Contract.supplier_id == entity_id))]
            elif cls is Service:
                users = [f"an agreement ({x.id})" for x in s.scalars(select(models.Agreement))
                         if entity_id in (x.service_ids or [])]
            elif cls is Customer:
                users = [x.name for x in s.scalars(select(Contract).where(Contract.customer_id == entity_id))]
                users += [f"an agreement ({x.id})" for x in s.scalars(
                    select(models.Agreement).where(models.Agreement.customer_id == entity_id))]
            if users:
                raise ConflictError(f"Still used by: {', '.join(users[:5])}.")
            s.delete(obj)

    def parties(self, cls: Type[T], changed_since: Optional[dt.datetime] = None) -> List[T]:
        with self.read() as s:
            q = select(cls)
            if changed_since is not None:
                q = q.where(cls.updated_at >= changed_since)  # type: ignore[attr-defined]
            return list(s.scalars(q))

    def contract_dates(self) -> Dict[str, Dict[str, Any]]:
        """The dates in the contracts themselves: the first and last day of each, and of the active ones with each
        supplier together."""
        with self.read() as s:
            contracts = list(s.scalars(select(Contract)))
        out: Dict[str, Dict[str, Any]] = {"contracts": {}, "suppliers": {}}
        for c in contracts:
            out["contracts"][c.id] = {"start": c.effective_date, "end": c.expiration_date}
        for i in {c.supplier_id for c in contracts if c.supplier_id and c.status == "ACTIVE"}:
            ends = [c.expiration_date for c in contracts if c.supplier_id == i and c.status == "ACTIVE"]
            known = [x for x in ends if x]
            if known and len(known) == len(ends):        # one without an end has none to compare with
                out["suppliers"][i] = max(known)
        return out

    # -- contracts and documents --------------------------------------------------------------------------

    CONTRACT_FIELDS = ("name", "identifier", "customer_id", "supplier_id", "effective_date", "expiration_date",
                       "status", "description")

    def create_contract(self, project: str, key: str, name: str, **fields: Any) -> Contract:
        with self.write() as s:
            p = self._project(s, project)
            c = Contract(project_id=p.id, key=key.strip(), name=name.strip())
            self._apply(c, fields, self.CONTRACT_FIELDS)
            self._check_contract(s, c)
            return self._new(s, c)

    def update_contract(self, contract_id: str, reason: Optional[str] = None, **fields: Any) -> Contract:
        with self.write(reason) as s:
            c = self.get(s, Contract, contract_id)
            self._apply(c, fields, self.CONTRACT_FIELDS)
            self._check_contract(s, c)
            return c

    def _check_contract(self, s: Session, c: Contract) -> None:
        one_of(c.status, ("DRAFT", "ACTIVE", "EXPIRED", "TERMINATED"), "The status")
        if c.customer_id:
            self.get(s, Customer, c.customer_id)
        if c.supplier_id:
            self.get(s, Supplier, c.supplier_id)
        if c.effective_date and c.expiration_date and c.expiration_date < c.effective_date:
            raise ValidationError("A contract cannot expire before it takes effect.")

    def contracts(self, project: str) -> List[Contract]:
        with self.read() as s:
            p = self._project(s, project)
            return list(s.scalars(select(Contract).where(Contract.project_id == p.id).order_by(Contract.key)))

    def add_document(self, contract_id: str, title: str, kind: str = "APPENDIX", number: Optional[str] = None
                     ) -> ContractDocument:
        with self.write() as s:
            self.get(s, Contract, contract_id)
            one_of(kind, ("MAIN", "APPENDIX", "AMENDMENT", "OTHER"), "The kind")
            return self._new(s, ContractDocument(contract_id=contract_id, title=title, kind=kind, number=number))

    def add_document_version(self, document_id: str, label: str, **fields: Any) -> ContractDocumentVersion:
        with self.write() as s:
            self.get(s, ContractDocument, document_id)
            v = ContractDocumentVersion(document_id=document_id, label=label)
            self._apply(v, fields, ("issued", "location", "sha256", "notes"))
            if v.sha256 and not (len(v.sha256) == 64 and all(c in "0123456789abcdef" for c in v.sha256.lower())):
                raise ValidationError("sha256 must be 64 hexadecimal digits.")
            before = [x.id for x in s.scalars(select(ContractDocumentVersion).where(
                ContractDocumentVersion.document_id == document_id))]
            self._new(s, v)
            title = self.get(s, ContractDocument, document_id).title
            for r in s.scalars(select(Requirement)) if before else ():
                if self._current_version(s, r.id).source_version_id in before:
                    self._flag_requirement(s, r.id, f"The document it comes from has a new version: {title} {label}")
            return v

    def _flag_requirement(self, s: Session, requirement_id: str, why: str) -> None:
        """What was assessed or mapped on the requirement is to be looked at again; what it was flagged for stays."""
        maps = s.scalars(select(Mapping).where(Mapping.requirement_id == requirement_id, Mapping.ended.is_(False)))
        for x in (*maps, self._current_assessment(s, requirement_id)):
            if x is not None and why not in (x.needs_review or ""):
                x.needs_review = f"{x.needs_review}; {why}" if x.needs_review else why

    def _newer_sources(self, s: Session) -> Dict[str, str]:
        """For each version of a document that is not its newest: what the newest is called."""
        out: Dict[str, str] = {}
        last: Dict[str, ContractDocumentVersion] = {}
        rows = list(s.scalars(select(ContractDocumentVersion).order_by(ContractDocumentVersion.created_at)))
        for v in rows:
            last[v.document_id] = v
        for v in rows:
            if last[v.document_id].id != v.id:
                out[v.id] = last[v.document_id].label
        return out

    def documents(self, contract_id: str) -> List[Dict[str, Any]]:
        with self.read() as s:
            docs = s.scalars(select(ContractDocument).where(ContractDocument.contract_id == contract_id))
            return [{"document": d, "versions": list(s.scalars(select(ContractDocumentVersion).where(
                ContractDocumentVersion.document_id == d.id).order_by(ContractDocumentVersion.created_at)))}
                for d in docs]

    # -- requirements --------------------------------------------------------------------------------------

    REQUIREMENT_FIELDS = ("title", "contract_id", "parent_id", "kind", "category", "priority", "responsible_function",
                          "owner", "deadline", "deadline_days", "deadline_day_kind", "service_ids", "supplier_ids",
                          "last_reviewed", "notes", "terms")

    def create_requirement(self, project: str, key: str, title: str, text: str, *,
                           source_version_id: Optional[str] = None,
                           source_section: Optional[str] = None, source_reference: Optional[str] = None,
                           **fields: Any) -> Requirement:
        with self.write() as s:
            return self._add_requirement(s, self._project(s, project), key, title, text, source_version_id,
                                         source_section, source_reference, fields)

    def _add_requirement(self, s: Session, p: Project, key: str, title: str, text: str,
                         source_version_id: Optional[str], source_section: Optional[str],
                         source_reference: Optional[str], fields: Dict[str, Any]) -> Requirement:
        r = Requirement(project_id=p.id, key=key.strip(), title=title.strip())
        self._apply(r, fields, self.REQUIREMENT_FIELDS)
        if not r.key or not r.title:
            raise ValidationError("A requirement needs a key and a title.")
        self._check_requirement(s, r)
        self._new(s, r)
        self._version(s, r, 1, text, source_version_id, source_section, source_reference, None)
        if r.terms:
            r.terms_version = 1
        return r

    def _version(self, s: Session, r: Requirement, number: int, text: str, source_version_id: Optional[str],
                 section: Optional[str], reference: Optional[str], reason: Optional[str]) -> RequirementVersion:
        if not (text or "").strip():
            raise ValidationError("A requirement needs its wording or a summary of it.")
        if source_version_id:
            self.get(s, ContractDocumentVersion, source_version_id)
        if not (source_version_id or (reference or "").strip()):
            raise ValidationError("Say where the requirement comes from: a document version, or a reference.")
        return self._new(s, RequirementVersion(requirement_id=r.id, number=number, text=text.strip(),
                                               source_version_id=source_version_id, source_section=section,
                                               source_reference=reference, change_reason=reason))

    def _check_requirement(self, s: Session, r: Requirement) -> None:
        one_of(r.kind, models.REQUIREMENT_KINDS, "The kind")
        r.terms = terms.check(r.terms)
        if r.contract_id and self.get(s, Contract, r.contract_id).project_id != r.project_id:
            raise ValidationError("The contract belongs to another project.")
        if r.deadline_days is not None and r.deadline_days < 0:
            raise ValidationError("A relative deadline is 0 days or more.")
        for i in r.service_ids or []:
            self.get(s, Service, i)
        for i in r.supplier_ids or []:
            self.get(s, Supplier, i)
        seen, parent = {r.id}, r.parent_id
        while parent:
            if parent in seen:
                raise ValidationError("A requirement cannot be below itself.")
            seen.add(parent)
            p = self.get(s, Requirement, parent)
            if p.project_id != r.project_id:
                raise ValidationError("The parent requirement belongs to another project.")
            parent = p.parent_id

    def update_requirement(self, requirement_id: str, reason: Optional[str] = None, **fields: Any) -> Requirement:
        with self.write(reason) as s:
            r = self.get(s, Requirement, requirement_id)
            self._apply(r, fields, self.REQUIREMENT_FIELDS)
            self._check_requirement(s, r)
            if "terms" in fields:                      # whoever writes the figures has read the current wording
                r.terms_version = self._current_version(s, r.id).number if r.terms else None
            return r

    def revise_requirement(self, requirement_id: str, text: str, reason: str, *,
                           source_version_id: Optional[str] = None, source_section: Optional[str] = None,
                           source_reference: Optional[str] = None) -> RequirementVersion:
        """A new wording. The earlier ones are kept, and everything assessed on them is flagged for review."""
        if not (reason or "").strip():
            raise ValidationError("Say why the requirement changed.")
        with self.write(reason) as s:
            return self._revise(s, self.get(s, Requirement, requirement_id), text, reason, source_version_id,
                                source_section, source_reference)

    def _revise(self, s: Session, r: Requirement, text: str, reason: str, source_version_id: Optional[str],
                source_section: Optional[str], source_reference: Optional[str]) -> RequirementVersion:
        last = self._current_version(s, r.id)
        if source_version_id is None and source_reference is None:
            source_version_id, source_reference = last.source_version_id, last.source_reference
            source_section = source_section or last.source_section
        v = self._version(s, r, last.number + 1, text, source_version_id, source_section, source_reference, reason)
        why = f"The requirement changed to version {v.number}: {reason}"
        for m in s.scalars(select(Mapping).where(Mapping.requirement_id == r.id, Mapping.ended.is_(False))):
            m.needs_review = why
        current = self._current_assessment(s, r.id)
        if current is not None:
            current.needs_review = why
        for link in s.scalars(select(RequirementLink).where(RequirementLink.to_id == r.id,
                                                            RequirementLink.kind.in_(("DEPENDS_ON", "REFINES")))):
            self._flag_requirement(s, link.from_id,
                                   f"A requirement it builds on changed: {r.key} to version {v.number}")
        return v

    @staticmethod
    def _current_version(s: Session, requirement_id: str) -> RequirementVersion:
        v = s.scalar(select(RequirementVersion).where(RequirementVersion.requirement_id == requirement_id)
                     .order_by(RequirementVersion.number.desc()).limit(1))
        assert v is not None
        return v

    @staticmethod
    def _current_assessment(s: Session, requirement_id: str) -> Optional[ComplianceAssessment]:
        return s.scalar(select(ComplianceAssessment).where(ComplianceAssessment.requirement_id == requirement_id)
                        .order_by(ComplianceAssessment.created_at.desc(), ComplianceAssessment.id.desc()).limit(1))

    @staticmethod
    def _current_applicability(s: Session, requirement_id: str) -> Optional[Applicability]:
        return s.scalar(select(Applicability).where(Applicability.requirement_id == requirement_id)
                        .order_by(Applicability.created_at.desc(), Applicability.id.desc()).limit(1))

    def requirement(self, requirement_id: str) -> Dict[str, Any]:
        """A requirement with its whole history."""
        with self.read() as s:
            r = self.get(s, Requirement, requirement_id)

            def rows(cls: Any) -> List[Any]:
                return list(s.scalars(select(cls).where(cls.requirement_id == r.id).order_by(cls.created_at)))
            versions = list(s.scalars(select(RequirementVersion).where(RequirementVersion.requirement_id == r.id)
                                      .order_by(RequirementVersion.number)))
            return {"requirement": r, "versions": versions, "notes": rows(RequirementNote),
                    "applicability": rows(Applicability), "mappings": rows(Mapping),
                    "assessments": rows(ComplianceAssessment),
                    "children": list(s.scalars(select(Requirement).where(Requirement.parent_id == r.id))),
                    "links": list(s.scalars(select(RequirementLink).where(
                        (RequirementLink.from_id == r.id) | (RequirementLink.to_id == r.id)))),
                    "gaps": list(s.scalars(select(Gap).where(Gap.requirement_id == r.id))),
                    "risks": list(s.scalars(select(RiskLink).where(RiskLink.requirement_id == r.id)))}

    def requirements(self, project: str, kind: Optional[str] = None, owner: Optional[str] = None,
                     search: Optional[str] = None, contract: Optional[str] = None,
                     compliance: Optional[str] = None, applicability: Optional[str] = None) -> List[Dict[str, Any]]:
        """The requirements with their current state: version, applicability, mappings, conclusion, deadline."""
        with self.read() as s:
            p = self._project(s, project)
            q = select(Requirement).where(Requirement.project_id == p.id).order_by(Requirement.key)
            if kind:
                q = q.where(Requirement.kind == kind)
            if owner:
                q = q.where(Requirement.owner == owner)
            if contract:
                q = q.where(Requirement.contract_id == self._by_key(s, Contract, p.id, contract).id)
            if compliance:
                one_of(compliance, models.COMPLIANCE, "The compliance")
            if applicability:
                one_of(applicability, models.APPLICABILITY, "The applicability")
            out = []
            newer = self._newer_sources(s)
            for r in s.scalars(q):
                v = self._current_version(s, r.id)
                if search and search.casefold() not in f"{r.key} {r.title} {v.text}".casefold():
                    continue
                a = self._current_applicability(s, r.id)
                c = self._current_assessment(s, r.id)
                if (compliance and compliance != (c.conclusion if c else "NOT_ASSESSED")) or (
                        applicability and applicability != (a.state if a else "NOT_ASSESSED")):
                    continue
                maps = list(s.scalars(select(Mapping).where(Mapping.requirement_id == r.id, Mapping.ended.is_(False))))
                out.append({
                    "requirement": r, "version": v, "newer_source": newer.get(v.source_version_id or ""),
                    "applicability": a.state if a else "NOT_ASSESSED",
                    "compliance": c.conclusion if c else "NOT_ASSESSED",
                    "compliance_on_version": c.version_id == v.id if c else None, "assessment": c,
                    "needs_review": (c.needs_review if c else None) or next((m.needs_review for m in maps
                                                                            if m.needs_review), None),
                    "mappings": len(maps), "coverage": sorted({m.coverage for m in maps}),
                    "deadline": deadlines.effective(r.deadline, p.commencement_date, r.deadline_days,
                                                    r.deadline_day_kind, p.holidays or [])})
            return out

    def link_requirements(self, from_id: str, to_id: str, kind: str = "DEPENDS_ON") -> RequirementLink:
        with self.write() as s:
            a, b = self.get(s, Requirement, from_id), self.get(s, Requirement, to_id)
            if a.id == b.id:
                raise ValidationError("A requirement cannot be linked to itself.")
            one_of(kind, ("DEPENDS_ON", "REFINES", "CONFLICTS_WITH", "DUPLICATES"), "The kind")
            if s.scalar(select(RequirementLink).where(RequirementLink.from_id == a.id, RequirementLink.to_id == b.id,
                                                      RequirementLink.kind == kind)):
                raise ValidationError("The two requirements are already linked like that.")
            return self._new(s, RequirementLink(from_id=a.id, to_id=b.id, kind=kind))

    def unlink_requirements(self, link_id: str) -> None:
        with self.write() as s:
            s.delete(self.get(s, RequirementLink, link_id))

    def need_not_pass_on(self, requirement_id: str, supplier_id: str, reason: str, decided_by: str) -> Requirement:
        """A person's decision that a requirement concerns us only, and not this subcontractor."""
        if not (reason or "").strip():
            raise ValidationError("Say why the requirement need not be passed on.")
        if not (decided_by or "").strip():
            raise ValidationError("Say who decided it.")
        with self.write(reason) as s:
            r = self.get(s, Requirement, requirement_id)
            self.get(s, Supplier, supplier_id)
            r.not_passed_on = [x for x in r.not_passed_on or [] if x["supplier_id"] != supplier_id] + [
                {"supplier_id": supplier_id, "reason": reason.strip(), "decided_by": decided_by.strip(),
                 "decided_on": today().isoformat()}]
            return r

    def must_pass_on(self, requirement_id: str, supplier_id: str, reason: Optional[str] = None) -> Requirement:
        """Takes the decision above back. The audit log keeps it."""
        with self.write(reason) as s:
            r = self.get(s, Requirement, requirement_id)
            left = [x for x in r.not_passed_on or [] if x["supplier_id"] != supplier_id]
            if len(left) == len(r.not_passed_on or []):
                raise ValidationError("There is no such decision for that supplier.")
            r.not_passed_on = left
            return r

    def subcontractors(self, project: str) -> Dict[str, Any]:
        """Per supplier in the project: what is passed on to it, and whether its limits are enough for ours."""
        rows = self.requirements(project)
        with self.read() as s:
            return subcontractors.overview(s, self._project(s, project).id,
                                           {r["requirement"].id: r["version"].number for r in rows},
                                           {r["requirement"].id: r["applicability"] for r in rows}, today())

    def add_note(self, requirement_id: str, text: str, kind: str = "INTERPRETATION",
                 statement: str = "JUDGEMENT") -> RequirementNote:
        """An interpretation, or a question for clarification, about the current version."""
        with self.write() as s:
            r = self.get(s, Requirement, requirement_id)
            one_of(kind, ("INTERPRETATION", "QUESTION"), "The kind")
            one_of(statement, models.STATEMENT_KINDS, "The statement")
            if not (text or "").strip():
                raise ValidationError("A note needs a text.")
            v = self._current_version(s, r.id)
            if kind == "INTERPRETATION":
                for old in s.scalars(select(RequirementNote).where(
                        RequirementNote.requirement_id == r.id, RequirementNote.kind == "INTERPRETATION",
                        RequirementNote.superseded.is_(False))):
                    old.superseded = True
            return self._new(s, RequirementNote(requirement_id=r.id, version_id=v.id, kind=kind, text=text.strip(),
                                                statement=statement))

    def answer_question(self, note_id: str, answer: str, answered_by: str, answered_on: Any = None) -> RequirementNote:
        with self.write() as s:
            n = self.get(s, RequirementNote, note_id)
            if n.kind != "QUESTION":
                raise ValidationError("Only a question is answered.")
            if n.answer:
                raise ConflictError("The question has been answered; ask a new one.")
            if not (answer or "").strip() or not (answered_by or "").strip():
                raise ValidationError("An answer needs its text and who gave it.")
            n.answer, n.answered_by = answer.strip(), answered_by.strip()
            n.answered_on = _date(answered_on, "answered_on") or today()
            return n

    def decide_applicability(self, requirement_id: str, state: str, decided_by: str,
                             justification: Optional[str] = None, scope: Optional[str] = None,
                             decided_on: Any = None) -> Applicability:
        with self.write() as s:
            r = self.get(s, Requirement, requirement_id)
            one_of(state, models.APPLICABILITY, "Applicability")
            if state in ("NOT_APPLICABLE", "PARTIALLY_APPLICABLE") and not (justification or "").strip():
                raise ValidationError("Say why the requirement does not (fully) apply.")
            if not (decided_by or "").strip():
                raise ValidationError("Say who decided.")
            v = self._current_version(s, r.id)
            return self._new(s, Applicability(requirement_id=r.id, version_id=v.id, state=state,
                                              justification=justification, scope=scope, decided_by=decided_by,
                                              decided_on=_date(decided_on, "decided_on") or today()))

    # -- mappings to controls ---------------------------------------------------------------------------------

    def map_control(self, requirement_id: str, control: Dict[str, Any], *, kind: str = "IMPLEMENTS",
                    coverage: str = "NOT_ASSESSED", rationale: Optional[str] = None,
                    evidence_ids: Sequence[str] = (), review: str = "DRAFT", reviewed_by: Optional[str] = None,
                    reviewed_on: Any = None) -> Mapping:
        """Records how far a control, or a control objective, covers the requirement. A mapping to the same one that
        is in force is replaced (and kept)."""
        with self.write() as s:
            r = self.get(s, Requirement, requirement_id)
            target = ref(control, "The control", "assurancemesh")
            one_of(target["type"], ("control", "control_implementation", assurance.OBJECTIVE), "The control's type")
            one_of(kind, models.MAPPING_KINDS, "The kind")
            one_of(coverage, models.COVERAGE, "The coverage")
            one_of(review, models.REVIEW, "The review")
            if coverage in ("FULL", "PARTIAL", "NONE") and not (rationale or "").strip():
                raise ValidationError("Say why the control covers the requirement that far (rationale).")
            if review == "REVIEWED" and not (reviewed_by or "").strip():
                raise ValidationError("Say who reviewed the mapping.")
            for e in evidence_ids:
                self.get(s, Evidence, e)
            old = [m for m in s.scalars(select(Mapping).where(Mapping.requirement_id == r.id, Mapping.ended.is_(False)))
                   if (m.control or {}).get("id") == target["id"]]
            for m in old:
                m.ended = True
            v = self._current_version(s, r.id)
            return self._new(s, Mapping(
                requirement_id=r.id, version_id=v.id, control=target, kind=kind, coverage=coverage,
                rationale=rationale, evidence_ids=list(evidence_ids), review=review, reviewed_by=reviewed_by,
                reviewed_on=_date(reviewed_on, "reviewed_on") or (today() if review == "REVIEWED" else None),
                replaces=old[0].id if old else None))

    def end_mapping(self, mapping_id: str, reason: str) -> Mapping:
        if not (reason or "").strip():
            raise ValidationError("Say why the mapping no longer holds.")
        with self.write(reason) as s:
            m = self.get(s, Mapping, mapping_id)
            m.ended = True
            return m

    # -- compliance -------------------------------------------------------------------------------------------

    def assess_compliance(self, requirement_id: str, conclusion: str, rationale: str, assessed_by: str, *,
                          scope: Optional[str] = None, limitations: Optional[str] = None,
                          statement: str = "JUDGEMENT", control_assessments: Sequence[Dict[str, Any]] = (),
                          evidence_ids: Sequence[str] = (), assessed_on: Any = None,
                          review_by: Any = None, mappings_hold: Sequence[str] = ()) -> ComplianceAssessment:
        """A person's conclusion about the current version of a requirement. Compliance is never inferred:
        COMPLIANT must rest on evidence or control assessments the person names. `mappings_hold`: the requirement's
        mappings that were marked for review, and that the person has looked at and found to hold still."""
        with self.write() as s:
            r = self.get(s, Requirement, requirement_id)
            one_of(conclusion, models.COMPLIANCE, "The conclusion")
            one_of(statement, models.STATEMENT_KINDS, "The statement")
            if not (rationale or "").strip() or not (assessed_by or "").strip():
                raise ValidationError("An assessment needs its rationale and who made it.")
            refs = [ref(c, "A control assessment", "assurancemesh") for c in control_assessments]
            for c, given in zip(refs, control_assessments, strict=True):
                c["status"] = given.get("status")          # what the assessor saw
            for e in evidence_ids:
                self.get(s, Evidence, e)
            if conclusion in ("COMPLIANT", "PARTIALLY_COMPLIANT") and not (refs or evidence_ids):
                raise ValidationError("Compliance must rest on something: name the evidence or the control "
                                      "assessments it is based on.")
            if conclusion == "NOT_APPLICABLE":
                a = self._current_applicability(s, r.id)
                if a is None or a.state != "NOT_APPLICABLE":
                    raise ValidationError("Decide first that the requirement does not apply, with a justification.")
            for mapping_id in mappings_hold:
                m = self.get(s, Mapping, mapping_id)
                if m.requirement_id != r.id or m.ended:
                    raise ValidationError("Only the requirement's own mappings that are in force can be confirmed.")
                m.needs_review = None
            v = self._current_version(s, r.id)
            return self._new(s, ComplianceAssessment(
                requirement_id=r.id, version_id=v.id, conclusion=conclusion, scope=scope, rationale=rationale,
                limitations=limitations, statement=statement, control_assessments=refs,
                evidence_ids=list(evidence_ids), assessed_by=assessed_by,
                assessed_on=_date(assessed_on, "assessed_on") or today(), review_by=_date(review_by, "review_by")))

    def control_changed(self, control_id: str, what: str) -> Dict[str, Any]:
        """A control (or implementation) in AssuranceMesh changed, as told by hand; see sync_controls. Flags what
        rests on it for review, and says which risks in RiskMesh may need reassessing. Changes no conclusion."""
        if not (what or "").strip():
            raise ValidationError("Say what changed.")
        with self.write(what) as s:
            snap = s.scalar(select(ControlSnapshot).where(ControlSnapshot.target_id == control_id))
            if snap is None:
                snap = ControlSnapshot(target_id=control_id)
                s.add(snap)
            snap.changed_on, snap.change = models.now(), what
            return self._flag_control(s, control_id, f"The control changed: {what}", set())

    def _flag_control(self, s: Session, control_id: str, why: str, assessments: Set[str],
                      before: Optional[dt.datetime] = None) -> Dict[str, Any]:
        """Flags the mappings to the control, and the current conclusions on requirements that are mapped to it or
        name it or one of its `assessments`. With `before`, only what was recorded before then."""

        def flag(x: Any) -> bool:
            if before is not None and (audit_sql.aware(x.created_at) or before) >= before:
                return False
            if why not in (x.needs_review or ""):
                x.needs_review = f"{x.needs_review}; {why}" if x.needs_review else why
            return True
        maps = [m for m in s.scalars(select(Mapping).where(Mapping.ended.is_(False)))
                if (m.control or {}).get("id") == control_id]
        mapped = {m.requirement_id for m in maps}
        named = {c.requirement_id for c in s.scalars(select(ComplianceAssessment))
                 if any(x.get("id") in assessments | {control_id} for x in c.control_assessments or [])}
        flagged_maps = [m.id for m in maps if flag(m)]
        flagged = []
        for rid in sorted(mapped | named):
            c = self._current_assessment(s, rid)
            if c is None or (rid not in mapped and not any(
                    x.get("id") in assessments | {control_id} for x in c.control_assessments or [])):
                continue
            if flag(c):
                flagged.append(c.id)
        gaps = {g.id for g in s.scalars(select(Gap)) if (g.control or {}).get("id") == control_id}
        risks = {link.risk["id"]: link.risk for link in s.scalars(select(RiskLink))
                 if link.gap_id in gaps or link.requirement_id in mapped | named}
        return {"mappings": flagged_maps, "assessments": flagged, "gaps": sorted(gaps),
                "risks_to_reassess": list(risks.values())}

    def _controls_referred_to(self, s: Session, owners: Dict[str, Set[str]]) -> Set[str]:
        """The controls and implementations something here rests on. `owners`: which of them an assessment is of."""
        out = {m.control["id"] for m in s.scalars(select(Mapping).where(Mapping.ended.is_(False)))}
        out |= {g.control["id"] for g in s.scalars(select(Gap).where(Gap.state != "CLOSED")) if g.control}
        for rid in set(s.scalars(select(ComplianceAssessment.requirement_id))):
            c = self._current_assessment(s, rid)
            for x in (c.control_assessments or []) if c else []:
                of_one = x.get("type") in ("control_assessment", "objective_assessment")
                out |= owners.get(x["id"], set()) if of_one else {x["id"]}
        return out

    def sync_controls(self, adapter: Any) -> Dict[str, Any]:
        """Reads the controls' status from AssuranceMesh and flags for review what rests on a control that changed.
        Changes no conclusion. If AssuranceMesh cannot be reached, nothing is changed and what was last read stays,
        with its age."""
        self.need("editor")
        statuses = adapter.statuses()
        now = models.now()
        found: Dict[str, Dict[str, Any]] = {}
        changed_at: Dict[str, dt.datetime] = {}
        for status in statuses:
            for target_id, target in assurance.targets(status).items():
                found[target_id] = target
                with contextlib.suppress(KeyError, TypeError, ValueError):
                    when = dt.datetime.fromisoformat(str(status["changed_at"]).replace("Z", "+00:00"))
                    changed_at[target_id] = audit_sql.aware(when) or now
        with self.write("Read from AssuranceMesh") as s:
            snaps = {x.target_id: x for x in s.scalars(select(ControlSnapshot))}
            if not found and any(x.status and x.found for x in snaps.values()):
                raise ConflictError("AssuranceMesh has no controls at all, but had before. Is it the right one? "
                                    "Nothing was changed.")
            owners: Dict[str, Set[str]] = {}
            for target_id, known in [*found.items(), *((i, x.status) for i, x in snaps.items())]:
                for a in assurance.assessment_ids(known):
                    owners.setdefault(a, set()).add(target_id)
            wanted = self._controls_referred_to(s, owners)
            out: Dict[str, Any] = {"read": len(statuses), "referred_to": len(wanted), "changed": [], "not_found": [],
                                   "mappings": [], "assessments": [], "gaps": []}
            risks: Dict[str, Any] = {}
            for target_id in sorted(wanted):
                snap, new = snaps.get(target_id), found.get(target_id)
                if snap is None:
                    snap = ControlSnapshot(target_id=target_id)
                    s.add(snap)
                old, was_found = snap.status, snap.found
                what: List[str] = []
                before = None
                if new is None:
                    out["not_found"].append(target_id)
                    if old and was_found:
                        what = ["it is no longer in AssuranceMesh"]
                elif old is None:           # read for the first time: what was recorded before its last change?
                    before = changed_at.get(target_id)
                    if before is not None:
                        what = [f"it was changed on {before.date()}, after this was recorded"]
                else:
                    what = assurance.changes(old, new)
                    if not was_found:
                        what.append("it is in AssuranceMesh again")
                if what:
                    text = "; ".join(what)
                    ids = assurance.assessment_ids(old) | assurance.assessment_ids(new)
                    kind = "objective" if (new or old or {}).get("type") == assurance.OBJECTIVE else "control"
                    flagged = self._flag_control(s, target_id, f"The {kind} changed: {text}", ids, before)
                    if before is None or flagged["mappings"] or flagged["assessments"]:
                        snap.changed_on, snap.change = now, text
                        out["changed"].append({"id": target_id, "label": (new or old or {}).get("label"),
                                               "what": text})
                        for key in ("mappings", "assessments", "gaps"):
                            out[key] = sorted(set(out[key]) | set(flagged[key]))
                        risks.update({r["id"]: r for r in flagged["risks_to_reassess"]})
                snap.found, snap.fetched_at = new is not None, now
                if new is not None:
                    snap.status = new       # when it is gone, what was last known stays
            out["risks_to_reassess"] = list(risks.values())
            return out

    def control_snapshots(self) -> List[ControlSnapshot]:
        """What AssuranceMesh last said about the controls referred to here, each with when it was read."""
        with self.read() as s:
            return list(s.scalars(select(ControlSnapshot).order_by(ControlSnapshot.target_id)))

    # -- evidence ---------------------------------------------------------------------------------------------

    EVIDENCE_FIELDS = ("project_id", "kind", "source", "period_start", "period_end", "scope", "limitations",
                       "expires", "requirement_ids", "service_ids", "controls")

    def register_evidence(self, title: str, reference: str, **fields: Any) -> Evidence:
        """A reference to evidence in an approved system. ContractMesh keeps no copy of it."""
        with self.write() as s:
            e = Evidence(title=title.strip(), reference=reference.strip())
            self._apply(e, fields, self.EVIDENCE_FIELDS)
            self._check_evidence(s, e)
            return self._new(s, e)

    def _check_evidence(self, s: Session, e: Evidence) -> None:
        one_of(e.kind, models.EVIDENCE_KINDS, "The kind")
        if not e.title or not e.reference:
            raise ValidationError("Evidence needs a title and where it is kept.")
        if e.period_start and e.period_end and e.period_end < e.period_start:
            raise ValidationError("The period ends before it starts.")
        e.controls = [ref(c, "A control", "assurancemesh") for c in e.controls or []]
        for r in e.requirement_ids or []:
            self.get(s, Requirement, r)
        for i in e.service_ids or []:
            self.get(s, Service, i)

    def review_evidence(self, evidence_id: str, state: str, reviewed_by: str, limitations: Optional[str] = None,
                        reviewed_on: Any = None) -> Evidence:
        """The newest review is the evidence's state; the earlier ones stay as history."""
        with self.write() as s:
            e = self.get(s, Evidence, evidence_id)
            before = self._reviews(s, e, keep=True)
            one_of(state, ("REVIEWED", "SUFFICIENT", "INSUFFICIENT"), "The review")
            if not (reviewed_by or "").strip():
                raise ValidationError("Say who reviewed it.")
            if state == "INSUFFICIENT" and not ((limitations or e.limitations or "").strip()):
                raise ValidationError("Say why it is not enough (limitations).")
            e.state, e.reviewed_by = state, reviewed_by.strip()
            e.reviewed_on = _date(reviewed_on, "reviewed_on") or today()
            if limitations is not None:
                e.limitations = limitations
            e.corrected_since_review = False
            self._new(s, self._review_of(e, len(before) + 1))
            return e

    LOOKED_AT = ("reference", "kind", "source", "period_start", "period_end", "scope", "requirement_ids", "service_ids",
                 "controls")                                    # a review rests on these
    CORRECTABLE = ("title", *LOOKED_AT, "expires")

    def _facts(self, e: Evidence) -> Dict[str, Any]:
        """What the reference says, as it is stored in the history."""
        out: Dict[str, Any] = {}
        for name in self.CORRECTABLE:
            value = getattr(e, name)
            if name in ("requirement_ids", "service_ids"):
                value = sorted(value or [])
            elif name == "controls":
                value = value or []
            out[name] = value.isoformat() if isinstance(value, dt.date) else value
        return out

    def _review_of(self, e: Evidence, number: int) -> EvidenceReview:
        return EvidenceReview(evidence_id=e.id, number=number, state=e.state, limitations=e.limitations,
                              reviewed_by=e.reviewed_by, reviewed_on=e.reviewed_on, looked_at=self._facts(e))

    def _reviews(self, s: Session, e: Evidence, keep: bool = False) -> List[EvidenceReview]:
        """The reviews, oldest first. One from before there was a history is known from the evidence itself, and is
        stored as the first (`keep`) before anything is changed."""
        found = list(s.scalars(select(EvidenceReview).where(EvidenceReview.evidence_id == e.id)
                               .order_by(EvidenceReview.number)))
        if not found and e.reviewed_by:
            found = [self._review_of(e, 1)]
            if keep:
                self._new(s, found[0])
        return found

    def correct_evidence(self, evidence_id: str, reason: str, **fields: Any) -> Evidence:
        """Corrects what was registered wrongly. What it was, who corrected it and why is kept. The review stays, but
        is marked when what it looked at is no longer what is registered. Limitations are changed by a review."""
        if not (reason or "").strip():
            raise ValidationError("Say why it is corrected.")
        with self.write(reason) as s:
            e = self.get(s, Evidence, evidence_id)
            reviews = self._reviews(s, e, keep=True)
            before = self._facts(e)
            for name in ("title", "reference"):
                if name in fields:
                    fields[name] = str(fields[name] or "").strip()
            self._apply(e, fields, self.CORRECTABLE)
            self._check_evidence(s, e)
            after = self._facts(e)
            changes = {k: [before[k], after[k]] for k in after if after[k] != before[k]}
            if not changes:
                raise ValidationError("Nothing is changed.")
            if reviews and set(changes) & set(self.LOOKED_AT):
                e.corrected_since_review = True
            self._new(s, EvidenceCorrection(
                evidence_id=e.id, changes=changes, reason=reason.strip(), after_review=len(reviews),
                corrected_by=self.caller.actor or self.local_actor))
            return e

    def evidence_history(self, evidence_id: str) -> Dict[str, Any]:
        """The evidence, with every review and correction of it, oldest first."""
        with self.read() as s:
            e = self.get(s, Evidence, evidence_id)
            corrections = select(EvidenceCorrection).where(EvidenceCorrection.evidence_id == e.id)
            return {"evidence": e, "reviews": self._reviews(s, e),
                    "corrections": list(s.scalars(corrections.order_by(EvidenceCorrection.created_at)))}

    @staticmethod
    def evidence_state(e: Evidence, on: Optional[dt.date] = None) -> str:
        """The state now: an expired document is EXPIRED whatever its review said."""
        return "EXPIRED" if e.expires and e.expires < (on or today()) else e.state

    def evidence(self, project: Optional[str] = None) -> List[Evidence]:
        with self.read() as s:
            q = select(Evidence)
            if project:
                q = q.where(Evidence.project_id == self._project(s, project).id)
            return list(s.scalars(q.order_by(Evidence.title)))

    # -- gaps -------------------------------------------------------------------------------------------------

    GAP_FIELDS = ("description", "kind", "requirement_id", "control", "finding", "current_state", "expected_state",
                  "severity", "owner", "remediation", "target_date", "closure_criteria", "depends_on")

    def create_gap(self, project: str, key: str, description: str, kind: str, **fields: Any) -> Gap:
        with self.write() as s:
            p = self._project(s, project)
            g = Gap(project_id=p.id, key=key.strip(), description=description.strip(), kind=kind)
            self._apply(g, fields, self.GAP_FIELDS)
            self._check_gap(s, g)
            return self._new(s, g)

    def update_gap(self, gap_id: str, reason: Optional[str] = None, **fields: Any) -> Gap:
        with self.write(reason) as s:
            g = self.get(s, Gap, gap_id)
            if g.state == "CLOSED":
                raise ConflictError("The gap is closed; reopen it to change it.")
            self._apply(g, fields, self.GAP_FIELDS)
            self._check_gap(s, g)
            return g

    def _check_gap(self, s: Session, g: Gap) -> None:
        one_of(g.kind, models.GAP_KINDS, "The kind")
        one_of(g.severity, models.SEVERITY, "The severity")
        if not g.key or not g.description:
            raise ValidationError("A gap needs a key and a description.")
        if g.requirement_id and self.get(s, Requirement, g.requirement_id).project_id != g.project_id:
            raise ValidationError("The requirement belongs to another project.")
        g.control = ref(g.control, "The control", "assurancemesh") if g.control else None
        g.finding = ref(g.finding, "The finding", "assurancemesh") if g.finding else None
        for other in g.depends_on or []:
            if other == g.id:
                raise ValidationError("A gap cannot depend on itself.")
            self.get(s, Gap, other)

    def set_gap_state(self, gap_id: str, state: str, reason: Optional[str] = None,
                      evidence_ids: Sequence[str] = ()) -> Gap:
        """Moves a gap on. CLOSED needs its closure criteria and the evidence that they are met; a closed gap
        reopens with a reason."""
        with self.write(reason) as s:
            g = self.get(s, Gap, gap_id)
            one_of(state, models.GAP_STATES, "The state")
            for e in evidence_ids:
                self.get(s, Evidence, e)
            if g.state == "CLOSED" and state != "CLOSED":
                if not (reason or "").strip():
                    raise ValidationError("Say why the gap is reopened.")
                g.closed_on = None
            if state == "CLOSED":
                if not (g.closure_criteria or "").strip():
                    raise ValidationError("A gap can only be closed against its closure criteria; record them first.")
                if not (list(evidence_ids) or g.closure_evidence_ids):
                    raise ValidationError("Name the evidence that the closure criteria are met.")
                g.closed_on = today()
            if state == "VERIFIED" and not (list(evidence_ids) or g.closure_evidence_ids):
                raise ValidationError("Verification needs evidence.")
            if evidence_ids:
                g.closure_evidence_ids = sorted(set(g.closure_evidence_ids or []) | set(evidence_ids))
            g.state = state
            return g

    def gaps(self, project: str, state: Optional[str] = None) -> List[Gap]:
        with self.read() as s:
            p = self._project(s, project)
            q = select(Gap).where(Gap.project_id == p.id).order_by(Gap.key)
            if state:
                q = q.where(Gap.state == state)
            return list(s.scalars(q))

    def link_risk(self, risk: Dict[str, Any], gap_id: Optional[str] = None, requirement_id: Optional[str] = None,
                  rationale: Optional[str] = None) -> RiskLink:
        """Says that a gap or requirement may give rise to a risk in RiskMesh. A gap is never a risk by itself."""
        with self.write() as s:
            if not (gap_id or requirement_id):
                raise ValidationError("Link the risk to a gap or a requirement.")
            if gap_id:
                self.get(s, Gap, gap_id)
            if requirement_id:
                self.get(s, Requirement, requirement_id)
            return self._new(s, RiskLink(risk=ref(risk, "The risk", "riskmesh"), gap_id=gap_id,
                                         requirement_id=requirement_id, rationale=rationale))

    def risk_links(self, project: str) -> List[RiskLink]:
        """The links from the project's gaps and requirements to risks in RiskMesh."""
        with self.read() as s:
            p = self._project(s, project)
            gaps = set(s.scalars(select(Gap.id).where(Gap.project_id == p.id)))
            ours = set(s.scalars(select(Requirement.id).where(Requirement.project_id == p.id)))
            return [x for x in s.scalars(select(RiskLink).order_by(RiskLink.created_at))
                    if x.gap_id in gaps or x.requirement_id in ours]

    # -- milestones and activities ---------------------------------------------------------------------------

    def create_milestone(self, project: str, key: str, name: str, **fields: Any) -> Milestone:
        with self.write() as s:
            p = self._project(s, project)
            m = Milestone(project_id=p.id, key=key.strip(), name=name.strip())
            self._apply(m, fields, ("date", "days", "day_kind", "reached_on"))
            if m.date is None and m.days is None:
                raise ValidationError("A milestone needs a date, or days from the commencement.")
            return self._new(s, m)

    def update_milestone(self, milestone_id: str, **fields: Any) -> Milestone:
        with self.write() as s:
            m = self.get(s, Milestone, milestone_id)
            self._apply(m, fields, ("name", "date", "days", "day_kind", "reached_on"))
            return m

    def milestones(self, project: str) -> List[Dict[str, Any]]:
        """The milestones, each with its date (None while the commencement is unknown)."""
        with self.read() as s:
            p = self._project(s, project)
            out = []
            for m in s.scalars(select(Milestone).where(Milestone.project_id == p.id).order_by(Milestone.key)):
                due = deadlines.effective(m.date, p.commencement_date, m.days, m.day_kind, p.holidays or [])
                out.append({"milestone": m, "due": due,
                            "overdue": bool(due and due < today() and m.reached_on is None)})
            return out

    ACTIVITY_FIELDS = ("description", "gap_ids", "requirement_ids", "milestone_id", "priority", "owner", "start_date",
                       "target_date", "target_days", "target_day_kind", "evidence_ids", "depends_on", "escalate")

    def create_activity(self, project: str, key: str, description: str, **fields: Any) -> Activity:
        with self.write() as s:
            p = self._project(s, project)
            a = Activity(project_id=p.id, key=key.strip(), description=description.strip())
            self._apply(a, fields, self.ACTIVITY_FIELDS)
            self._new(s, a)
            self._check_activity(s, a)
            return a

    def update_activity(self, activity_id: str, reason: Optional[str] = None, **fields: Any) -> Activity:
        """What is to be done, and for what, is what someone verified: when that changes, an activity that was done goes
        back to being worked on. Other evidence needs a new verification."""
        with self.write(reason) as s:
            a = self.get(s, Activity, activity_id)

            def said() -> Tuple[Any, ...]:
                return a.description, sorted(a.gap_ids or []), sorted(a.requirement_ids or [])
            before, evidence = said(), sorted(a.evidence_ids or [])
            self._apply(a, fields, self.ACTIVITY_FIELDS)
            self._check_activity(s, a)
            if said() != before and a.state in DONE_STATES:
                self._not_done(a, "IN_PROGRESS")
            elif sorted(a.evidence_ids or []) != evidence and a.state in ("VERIFIED", "CLOSED"):
                a.state = "IMPLEMENTED"
                a.verification, a.verified_by, a.verified_on = "NOT_VERIFIED", None, None
            if (said(), sorted(a.evidence_ids or [])) != (before, evidence):
                a.version = (a.version or 1) + 1
            return a

    @staticmethod
    def _not_done(a: Activity, state: str) -> None:
        a.state, a.completed_on, a.done_by, a.done_account = state, None, None, None
        a.verification, a.verified_by, a.verified_on = "NOT_VERIFIED", None, None

    def _account(self) -> Optional[str]:
        """Who is signed in, whatever name is typed. None without a login: then there is only the name."""
        c = self.caller
        return (c.actor_id or c.actor) if c.role is not None else None

    def _check_activity(self, s: Session, a: Activity) -> None:
        for g in a.gap_ids or []:
            if self.get(s, Gap, g).project_id != a.project_id:
                raise ValidationError("A gap belongs to another project.")
        for r in a.requirement_ids or []:
            self.get(s, Requirement, r)
        for e in a.evidence_ids or []:
            self.get(s, Evidence, e)
        if a.milestone_id:
            self.get(s, Milestone, a.milestone_id)
        if a.target_days is not None and a.target_days < 0:
            raise ValidationError("A relative deadline is 0 days or more.")
        seen, todo = {a.id}, list(a.depends_on or [])
        while todo:
            other = todo.pop()
            if other in seen:
                raise ValidationError("The activities would depend on each other in a circle.")
            seen.add(other)
            todo.extend(self.get(s, Activity, other).depends_on or [])

    def set_activity_state(self, activity_id: str, state: str, reason: Optional[str] = None,
                           completed_on: Any = None, done_by: Optional[str] = None) -> Activity:
        """Implementation states. IMPLEMENTED says who did it: the owner, unless another is named.
        VERIFIED and CLOSED need a verification: see verify_activity."""
        with self.write(reason) as s:
            a = self.get(s, Activity, activity_id)
            one_of(state, models.ACTIVITY_STATES, "The state")
            if state == "BLOCKED" and not (reason or "").strip():
                raise ValidationError("Say what blocks it.")
            if state in ("VERIFIED", "CLOSED") and a.verification != "VERIFIED":
                raise ValidationError("An activity is verified by someone, apart from being done: verify it first.")
            if state == "IMPLEMENTED":
                kept = a.completed_on
                self._not_done(a, state)
                a.completed_on = _date(completed_on, "completed_on") or kept or today()
                a.done_by = (done_by or "").strip() or a.owner or self.caller.actor or self.local_actor
                a.done_account = self._account()
            elif state in DONE_STATES:
                a.completed_on = _date(completed_on, "completed_on") or a.completed_on or today()
            else:
                self._not_done(a, state)
            a.blocked_reason = reason if state == "BLOCKED" else None
            a.state = state
            return a

    def verify_activity(self, activity_id: str, result: str, verified_by: str, evidence_ids: Sequence[str] = (),
                        verified_on: Any = None, version: Optional[int] = None,
                        comment: Optional[str] = None) -> Activity:
        """Someone other than the one who did it checks that it is done: another name, and with a login another account
        than the one that said it was done. `version` is the one that was read: a later one is refused."""
        with self.write() as s:
            a = self.get(s, Activity, activity_id)
            one_of(result, ("VERIFIED", "VERIFICATION_FAILED"), "The result")
            if a.state not in ("IMPLEMENTED", "VERIFIED"):
                raise ValidationError("Only an implemented activity can be verified.")
            if not (verified_by or "").strip():
                raise ValidationError("Say who verified it.")
            if version is not None and version != (a.version or 1):
                raise ConflictError(f"The activity was changed: it is now version {a.version or 1}. "
                                    "Read it again first.")
            if result == "VERIFIED" and (_name(verified_by) == _name(a.done_by or a.owner) or
                                         (a.done_account is not None and a.done_account == self._account())):
                raise ValidationError("Nobody verifies their own work: someone else than the one who did it must.")
            if result == "VERIFIED" and not (list(evidence_ids) or a.evidence_ids):
                raise ValidationError("Verification needs evidence.")
            for e in evidence_ids:
                self.get(s, Evidence, e)
            evidence = sorted(set(a.evidence_ids or []) | set(evidence_ids))
            if evidence != sorted(a.evidence_ids or []):
                a.evidence_ids, a.version = evidence, (a.version or 1) + 1
            on = _date(verified_on, "verified_on") or today()
            self._new(s, ActivityDecision(
                activity_id=a.id, version=a.version or 1, result=result, comment=(comment or "").strip() or None,
                decided_by=verified_by.strip(), decided_on=on, description=a.description,
                gap_ids=list(a.gap_ids or []), requirement_ids=list(a.requirement_ids or []),
                evidence_ids=list(a.evidence_ids or []), done_by=a.done_by))
            if result == "VERIFIED":
                a.state = "VERIFIED"
            else:
                self._not_done(a, "IN_PROGRESS")
            a.verification, a.verified_by, a.verified_on = result, verified_by.strip(), on
            return a

    def activity_decisions(self, activity_id: str) -> List[ActivityDecision]:
        """Each time someone verified it or found that it is not done, oldest first, with what it said then."""
        with self.read() as s:
            self.get(s, Activity, activity_id)
            return list(s.scalars(select(ActivityDecision).where(ActivityDecision.activity_id == activity_id)
                                  .order_by(ActivityDecision.created_at)))

    def activities(self, project: str) -> List[Dict[str, Any]]:
        """The activities, each with its deadline as a date (None while the commencement is unknown)."""
        with self.read() as s:
            p = self._project(s, project)
            out = []
            for a in s.scalars(select(Activity).where(Activity.project_id == p.id).order_by(Activity.key)):
                due = deadlines.effective(a.target_date, p.commencement_date, a.target_days, a.target_day_kind,
                                          p.holidays or [])
                out.append({"activity": a, "due": due,
                            "overdue": bool(due and due < today() and a.state not in DONE_STATES),
                            "undated": due is None and (a.target_days is not None)})
            return out

    # -- risk analysis ----------------------------------------------------------------------------------------

    def prepare_analysis(self, project: str, question: str, risks: Sequence[Dict[str, Any]] = (),
                         gap_ids: Sequence[str] = (), control_status: Sequence[Dict[str, Any]] = ()) -> AnalysisRequest:
        """A request for RiskMesh, kept here until it is sent. The status of the controls concerned is kept with
        it, as last read from AssuranceMesh, unless given. RiskMesh is sent it too, and records it with the run
        as ContractMesh's statement; it never calculates with it, and reads the controls from AssuranceMesh."""
        with self.write() as s:
            p = self._project(s, project)
            if not (question or "").strip():
                raise ValidationError("Say what you want to know.")
            for g in gap_ids:
                self.get(s, Gap, g)
            control_status = control_status or self._controls_behind(s, p.id, {r["id"] for r in risks}, set(gap_ids))
            return self._new(s, AnalysisRequest(
                project_id=p.id, question=question.strip(), risks=[ref(r, "A risk", "riskmesh") for r in risks],
                gap_ids=list(gap_ids), control_status=[dict(c) for c in control_status]))

    @staticmethod
    def _controls_behind(s: Session, project_id: str, risk_ids: Set[str], gap_ids: Set[str]) -> List[Dict[str, Any]]:
        """The last known status of the controls behind these gaps, and behind what is linked to these risks."""
        gaps = {g.id: g for g in s.scalars(select(Gap).where(Gap.project_id == project_id))}
        ours = set(s.scalars(select(Requirement.id).where(Requirement.project_id == project_id)))
        links = [x for x in s.scalars(select(RiskLink)) if x.risk["id"] in risk_ids]
        gap_ids = gap_ids | {x.gap_id for x in links if x.gap_id and x.gap_id in gaps}
        chosen = [gaps[g] for g in gap_ids if g in gaps]
        requirements = {x.requirement_id for x in links if x.requirement_id in ours}
        requirements |= {g.requirement_id for g in chosen if g.requirement_id}
        wanted = {g.control["id"] for g in chosen if g.control}
        wanted |= {m.control["id"] for m in s.scalars(select(Mapping).where(Mapping.ended.is_(False)))
                   if m.requirement_id in requirements}
        return [{"id": x.target_id, "found": x.found, **(x.status or {}),
                 "as_of": x.fetched_at.isoformat() if x.fetched_at else None}
                for x in s.scalars(select(ControlSnapshot).order_by(ControlSnapshot.target_id))
                if x.target_id in wanted]

    def send_analysis(self, request_id: str, adapter: Any) -> AnalysisRequest:
        """Sends a prepared request. If RiskMesh cannot be reached it stays prepared, with the error."""
        with self.write() as s:
            r = self.get(s, AnalysisRequest, request_id)
            if r.state not in ("PREPARED", "FAILED"):
                raise ConflictError("The request has been sent.")
            try:
                r.remote_id = adapter.submit(r)
            except Exception as e:  # the other application is down or refused it: keep the request
                r.state, r.error = "FAILED", f"{type(e).__name__}: {e}"[:500]
                return r
            r.state, r.sent_at, r.error = "SENT", models.now(), None
            return r

    def fetch_analysis(self, request_id: str, adapter: Any) -> AnalysisRequest:
        """Gets the answer, if there is one, and keeps it as it was (the result is not fetched again later)."""
        with self.write() as s:
            r = self.get(s, AnalysisRequest, request_id)
            if r.state != "SENT":
                raise ConflictError("Only a sent request has an answer to fetch.")
            try:
                result = adapter.result(r.remote_id, [x["id"] for x in r.risks or []])
            except Exception as e:
                r.error = f"{type(e).__name__}: {e}"[:500]
                return r
            if result is None:
                return r
            for key in ("method", "version", "run_id"):
                result.setdefault(key, None)
            r.result, r.state, r.answered_at, r.error = result, "ANSWERED", models.now(), None
            return r

    def analysis_requests(self, project: str) -> List[AnalysisRequest]:
        with self.read() as s:
            p = self._project(s, project)
            return list(s.scalars(select(AnalysisRequest).where(AnalysisRequest.project_id == p.id)
                                  .order_by(AnalysisRequest.created_at)))

    # -- dashboard and export ---------------------------------------------------------------------------------

    def dashboard(self, project: str, within_days: int = 30, *, contract: Optional[str] = None,
                  compliance: Optional[str] = None, owner: Optional[str] = None) -> Dict[str, Any]:
        """What needs attention. Counts and lists only: no score is made from them. Each item has the address of
        its record (`href`). With a filter, only the requirements it leaves, and what belongs to them."""
        reqs = self.requirements(project, owner=owner, contract=contract, compliance=compliance)
        filtered = bool(contract or compliance or owner)
        ids = {r["requirement"].id for r in reqs}
        gaps = [g for g in self.gaps(project) if not filtered or g.requirement_id in ids]
        gap_ids = {g.id for g in gaps}
        acts = [a for a in self.activities(project) if not filtered or gap_ids & set(a["activity"].gap_ids or [])
                or ids & set(a["activity"].requirement_ids or [])]
        concluded = {i for r in reqs if r["assessment"] for i in r["assessment"].evidence_ids or []}
        with self.read() as s:
            p = self._project(s, project)
            shared = list(s.scalars(select(Evidence)))
            evidence = [e for e in shared if e.id in concluded or ids & set(e.requirement_ids or [])
                        or (not filtered and e.project_id == p.id)]
            maps = [m for m in s.scalars(select(Mapping).where(Mapping.ended.is_(False))) if m.requirement_id in ids]
            snaps = {x.target_id: x for x in s.scalars(select(ControlSnapshot))}
            risks = self._risks_to_reassess(s, p.id, ids, gaps, snaps)
        state = {e.id: self.evidence_state(e) for e in shared}
        on, soon = today(), today() + dt.timedelta(days=within_days)
        by: Dict[str, Dict[str, int]] = {"compliance": {}, "applicability": {}}
        for r in reqs:
            for key in by:
                by[key][r[key]] = by[key].get(r[key], 0) + 1
        open_gaps = [g for g in gaps if g.state != "CLOSED"]
        relevant = [r for r in reqs if r["applicability"] != "NOT_APPLICABLE"]
        with_evidence = {i for e in evidence for i in e.requirement_ids or []} | {
            r["requirement"].id for r in reqs if r["assessment"]
            and (r["assessment"].evidence_ids or r["assessment"].control_assessments)}

        def brief(r: Dict[str, Any], **more: Any) -> Dict[str, Any]:
            q = r["requirement"]
            return {"id": q.id, "key": q.key, "title": q.title, "href": f"{API}/requirements/{q.id}", **more}

        def gap(g: Gap, **more: Any) -> Dict[str, Any]:
            return {"id": g.id, "key": g.key, "href": f"{API}/gaps/{g.id}", **more}

        def activity(a: Dict[str, Any], **more: Any) -> Dict[str, Any]:
            x = a["activity"]
            return {"id": x.id, "key": x.key, "href": f"{API}/activities/{x.id}", **more}

        def document(e: Evidence, **more: Any) -> Dict[str, Any]:
            return {"id": e.id, "title": e.title, "href": f"{API}/evidence/{e.id}", **more}

        def milestone(m: Dict[str, Any]) -> Dict[str, Any]:
            x = m["milestone"]
            return {"id": x.id, "key": x.key, "name": x.name, "due": m["due"], "href": f"{API}/milestones/{x.id}"}

        weak = []
        for r in reqs:
            if r["compliance"] in ("COMPLIANT", "PARTIALLY_COMPLIANT"):
                bad = {i: state[i] for i in r["assessment"].evidence_ids or []
                       if state.get(i) in ("REGISTERED", "INSUFFICIENT", "EXPIRED")}
                if bad:
                    weak.append(brief(r, compliance=r["compliance"], evidence=bad))
        controls = []
        for target_id in sorted({m.control["id"] for m in maps}):
            snap = snaps.get(target_id)
            if snap is None or snap.status is None:
                why = ["not found in AssuranceMesh" if snap is not None and not snap.found
                       else "never read from AssuranceMesh"]
            else:
                why = assurance.attention(snap.status) if snap.found else ["no longer in AssuranceMesh"]
            if why:
                label = (snap.status or {}).get("label") if snap else None
                controls.append({"id": target_id, "why": why, "label": label or next(
                    (m.control.get("label") for m in maps if m.control["id"] == target_id), None),
                    "requirements": [{"id": r["requirement"].id, "key": r["requirement"].key} for r in reqs
                                     if r["requirement"].id in {m.requirement_id for m in maps
                                                                if m.control["id"] == target_id}]})
        read = [x.fetched_at for i, x in snaps.items() if x.fetched_at and i in {m.control["id"] for m in maps}]
        ends = self.contract_dates()["suppliers"]
        with self.read() as s:
            used = set(s.scalars(select(Contract.supplier_id).where(Contract.project_id == p.id)))
            differ = [{"id": x.id, "name": x.name, "href": f"{API}/suppliers/{x.id}",
                       "why": f"until {x.contract_end} on the supplier, until {ends[x.id]} in the contract"}
                      for x in s.scalars(select(Supplier).order_by(Supplier.name))
                      if x.id in used and x.id in ends and x.contract_end and x.contract_end != ends[x.id]]
        marks = [] if filtered else self.milestones(project)       # a milestone is the project's
        chain = self.subcontractors(project)["suppliers"]

        def towards(state: str) -> List[Dict[str, Any]]:
            return [{"id": r["id"], "key": r["key"], "title": r["title"], "href": f"{API}/requirements/{r['id']}",
                     "supplier": x["supplier"]["name"], "comparisons": r["comparisons"],
                     "why": [*(subcontractors.said(c) for c in r["comparisons"]
                               if c["result"] in subcontractors.OF_NOTE), *r["why"]]}
                    for x in chain for r in x["requirements"] if r["state"] == state and r["id"] in ids]
        return {
            "requirements": len(reqs), **by,
            "without_owner": [brief(r) for r in reqs if not r["requirement"].owner],
            "without_control": [brief(r) for r in relevant if r["mappings"] == 0],
            "not_assessed": [brief(r) for r in reqs if r["compliance"] == "NOT_ASSESSED"],
            "assessed_on_an_older_version": [brief(r) for r in reqs if r["compliance_on_version"] is False],
            "source_superseded": [brief(r, why=f"the newest version is {r['newer_source']}") for r in relevant
                                  if r["newer_source"]],
            "supplier_dates_differ": differ,
            "subcontractor_looser": towards("LOOSER"),
            "subcontractor_unclear": towards("UNCLEAR"),
            "not_passed_on": towards("NOT_PASSED_ON"),
            "subcontractor_ends_first": [] if filtered else [
                {"id": x["supplier"]["id"], "name": x["supplier"]["name"], "until": x["until"],
                 "href": f"{API}/suppliers/{x['supplier']['id']}",
                 "why": [f"{c['key']} is until {c['until']}" if c["until"] else f"{c['key']} has no end date"
                         for c in x["ends_before"]]} for x in chain if x["ends_before"]],
            "to_review": [brief(r, why=r["needs_review"]) for r in reqs if r["needs_review"]],
            "reviews_overdue": [brief(r, review_by=r["assessment"].review_by) for r in reqs if r["assessment"]
                                and r["assessment"].review_by and r["assessment"].review_by < on],
            "deadlines_soon": [brief(r, deadline=r["deadline"]) for r in reqs
                               if r["deadline"] and on <= r["deadline"] <= soon],
            "deadlines_passed": [brief(r, deadline=r["deadline"]) for r in reqs
                                 if r["deadline"] and r["deadline"] < on
                                 and r["compliance"] not in ("COMPLIANT", "NOT_APPLICABLE")],
            "undated_deadlines": [brief(r) for r in reqs if r["requirement"].deadline_days is not None
                                  and r["deadline"] is None],
            "milestones_soon": [milestone(m) for m in marks if m["due"] and on <= m["due"] <= soon
                                and m["milestone"].reached_on is None],
            "milestones_passed": [milestone(m) for m in marks if m["overdue"]],
            "undated_milestones": [milestone(m) for m in marks if m["due"] is None],
            "open_gaps": {sev: sum(1 for g in open_gaps if g.severity == sev) for sev in models.SEVERITY},
            "gaps_past_target": [gap(g, target_date=g.target_date) for g in open_gaps
                                 if g.target_date and g.target_date < on],
            "gaps_soon": [gap(g, target_date=g.target_date) for g in open_gaps
                          if g.target_date and on <= g.target_date <= soon],
            "activities_soon": [activity(a, due=a["due"]) for a in acts if a["due"] and on <= a["due"] <= soon
                                and a["activity"].state not in DONE_STATES],
            "activities_overdue": [activity(a, due=a["due"]) for a in acts if a["overdue"]],
            "activities_blocked": [activity(a, why=a["activity"].blocked_reason) for a in acts
                                   if a["activity"].state == "BLOCKED"],
            "activities_not_verified": [activity(a) for a in acts if a["activity"].state == "IMPLEMENTED"],
            "escalate": [activity(a) for a in acts
                         if a["activity"].escalate and a["activity"].state not in ("VERIFIED", "CLOSED")],
            "without_evidence": [brief(r) for r in relevant if r["requirement"].id not in with_evidence],
            "concluded_on_weak_evidence": weak,
            "evidence_not_reviewed": [document(e) for e in evidence if state[e.id] == "REGISTERED"],
            "evidence_insufficient": [document(e, why=e.limitations) for e in evidence
                                      if state[e.id] == "INSUFFICIENT"],
            "evidence_corrected": [document(e) for e in evidence if e.corrected_since_review],
            "evidence_expired": [document(e, expires=e.expires) for e in evidence if state[e.id] == "EXPIRED"],
            "evidence_expiring": [document(e, expires=e.expires) for e in evidence
                                  if e.expires and on <= e.expires <= soon],
            "controls_to_review": controls,
            "controls_as_of": min(read) if read else None,          # None: AssuranceMesh was never read
            "risks_to_reassess": risks,
        }

    def _risks_to_reassess(self, s: Session, project_id: str, requirement_ids: Set[str], gaps: Sequence[Gap],
                           snaps: Dict[str, ControlSnapshot]) -> List[Dict[str, Any]]:
        """The linked risks for which something changed after RiskMesh last answered about them, or that it never
        was asked about. A pointer for a person: it says nothing about the size of the risk."""
        answered: Dict[str, dt.datetime] = {}
        for a in s.scalars(select(AnalysisRequest).where(AnalysisRequest.project_id == project_id,
                                                         AnalysisRequest.state == "ANSWERED")):
            when = audit_sql.aware(a.answered_at)
            missing = (a.result or {}).get("not_in_riskmesh") or []
            for r in a.risks or []:
                if when and r["id"] not in missing:
                    answered[r["id"]] = max(when, answered.get(r["id"], when))
        by_id = {g.id: g for g in gaps}
        out: Dict[str, Dict[str, Any]] = {}
        for link in s.scalars(select(RiskLink)):
            g = by_id.get(link.gap_id or "")
            if g is None and link.requirement_id not in requirement_ids:
                continue
            seen: List[Any] = []
            controls = {g.control["id"]} if g and g.control else set()
            for rid in {link.requirement_id, g.requirement_id if g else None} & requirement_ids:
                rows: List[Any] = list(s.scalars(select(Mapping).where(Mapping.requirement_id == rid,
                                                                       Mapping.ended.is_(False))))
                controls |= {m.control["id"] for m in rows}
                rows.append(self._current_assessment(s, str(rid)))
                seen += [(x.updated_at, x.needs_review) for x in rows if x is not None and x.needs_review]
            seen += [(snaps[i].changed_on, f"The control changed: {snaps[i].change}") for i in controls
                     if i in snaps and snaps[i].changed_on]
            if g and g.state == "CLOSED":
                seen.append((g.updated_at, f"Gap {g.key} was closed"))
            last = answered.get(link.risk["id"])
            why = {text for when, text in seen if last is None or (audit_sql.aware(when) or last) > last}
            if last is None:
                why.add("RiskMesh has not answered about it")
            if why:
                item = out.setdefault(link.risk["id"], {"risk": link.risk, "why": set(), "analysed": last})
                item["why"] |= why
        return [{**x, "why": sorted(x["why"])} for x in out.values()]

    EXPORT_COLUMNS = ("key", "title", "kind", "category", "contract", "parent", "owner", "priority", "version",
                      "source", "applicability", "compliance", "compliance_on_current_version", "mappings",
                      "coverage", "deadline", "open_gaps", "needs_review", "as_of", "assessed_on",
                      "newer_source", "controls_to_look_at")

    def export_rows(self, project: str) -> List[Dict[str, Any]]:
        """The project's requirements with their state, one row each, for a CSV status overview."""
        with self.read() as s:
            p = self._project(s, project)
            keys = {r.id: r.key for r in s.scalars(select(Requirement).where(Requirement.project_id == p.id))}
            contracts = {c.id: c.key for c in s.scalars(select(Contract).where(Contract.project_id == p.id))}
            docs = {v.id: f"{d.title} {v.label}" for v, d in s.execute(
                select(ContractDocumentVersion, ContractDocument).join(
                    ContractDocument, ContractDocument.id == ContractDocumentVersion.document_id))}
            open_gaps: Dict[str, int] = {}
            for g in s.scalars(select(Gap).where(Gap.project_id == p.id, Gap.state != "CLOSED")):
                if g.requirement_id:
                    open_gaps[g.requirement_id] = open_gaps.get(g.requirement_id, 0) + 1
            maps: Dict[str, List[str]] = {}
            for m in s.scalars(select(Mapping).where(Mapping.ended.is_(False))):
                maps.setdefault(m.requirement_id, []).append(m.control["id"])
            snaps = {x.target_id: x for x in s.scalars(select(ControlSnapshot))}
        rows = []
        for r in self.requirements(project):
            looks = [f"{x.status.get('label')}: {why}" for i in maps.get(r["requirement"].id, [])
                     if (x := snaps.get(i)) is not None and x.status for why in assurance.attention(x.status)]
            req, v = r["requirement"], r["version"]
            source = ", ".join(x for x in (docs.get(v.source_version_id or ""), v.source_section,
                                           v.source_reference) if x)
            rows.append({"key": req.key, "title": req.title, "kind": req.kind, "category": req.category,
                         "contract": contracts.get(req.contract_id or ""), "parent": keys.get(req.parent_id or ""),
                         "owner": req.owner, "priority": req.priority, "version": v.number, "source": source,
                         "applicability": r["applicability"], "compliance": r["compliance"],
                         "compliance_on_current_version": r["compliance_on_version"], "mappings": r["mappings"],
                         "coverage": "/".join(r["coverage"]), "deadline": r["deadline"],
                         "open_gaps": open_gaps.get(req.id, 0), "needs_review": r["needs_review"],
                         "as_of": today(), "assessed_on": r["assessment"].assessed_on if r["assessment"] else None,
                         "newer_source": r["newer_source"], "controls_to_look_at": "; ".join(looks)})
        return rows

    # -- a project's data, whole; backup and restore ------------------------------------------------------------

    def export_project(self, project: str) -> Dict[str, Any]:
        """Everything recorded about a project, with its history, as plain data."""
        with self.read() as s:
            out = project_data.export(s, self._project(s, project))
        self.record_event("EXPORT", "project", out["records"]["projects"][0]["id"], {
            "format": "json", "records": sum(len(x) for x in out["records"].values())})
        return out

    def delete_project(self, project: str, confirm: str, reason: str) -> Dict[str, int]:
        """Deletes an archived project and its whole history. Cannot be undone, except from a backup. The audit
        log keeps its entries about the project, with what they say."""
        self.need("admin")
        if not (reason or "").strip():
            raise ValidationError("Say why the project is deleted.")
        with self.write(reason) as s:
            p = self._project(s, project)
            if not p.archived:
                raise ConflictError("Archive the project first; only an archived project can be deleted.")
            if confirm != p.key:
                raise ValidationError(f"Repeat the project's key ({p.key}) to confirm.")
            project_id, key = p.id, p.key
            counts = project_data.remove(s, p)
            audit_sql.append(s, models.AUDIT_LOG, "DELETE", "Project", project_id, {"key": key, "records": counts})
            return counts

    def backup(self, target: str) -> Dict[str, Any]:
        self.need("admin")
        out = backups.backup(self.sessions, target)
        self.record_event("BACKUP", "database", None, {"audit_entries": out["audit_entries"]})
        return out

    def restore(self, source: str, replace: bool = False) -> Dict[str, Any]:
        """Every API token and session is ended: one revoked after the backup was made would otherwise be
        valid again."""
        self.need("admin")
        out = backups.restore(self.sessions, source, db.prepare, replace)
        self.record_event("RESTORE", "database", None, {"audit_entries": out["audit_entries"]})
        with self.write("Restored from a backup") as s:
            valid = list(s.scalars(select(models.ApiToken).where(models.ApiToken.revoked.is_(False))))
            for t in valid:
                t.revoked = True
            ended = self.sso_sessions.end_all(s)
        return {**out, "tokens_revoked": len(valid), "sessions_ended": ended}

    # -- tokens -----------------------------------------------------------------------------------------------

    def create_token(self, name: str, role: str, days: Optional[int] = 365) -> str:
        """A new API token; it is shown once, only its hash is kept."""
        self.need("admin")
        one_of(role, ROLES.names, "The role")
        if days is not None and not 1 <= days <= 3650:
            raise ValidationError("A token lasts from 1 to 3650 days.")
        token = new_token("cm_")
        with self.write() as s:
            self._new(s, models.ApiToken(name=name.strip(), role=role, token_hash=self.token_hash(token),
                                         expires=models.now() + dt.timedelta(days=days) if days else None))
        return token

    token_hash = staticmethod(token_hash)

    def revoke_token(self, name: str) -> None:
        self.need("admin")
        with self.write() as s:
            t = s.scalar(select(models.ApiToken).where(models.ApiToken.name == name))
            if t is None:
                raise NotFoundError(f"No token named {name!r}.")
            t.revoked = True

    def resolve_token(self, token: str) -> models.ApiToken:
        with self.read() as s:
            t = s.scalar(select(models.ApiToken).where(models.ApiToken.token_hash == self.token_hash(token or "-")))
            if t is None or t.revoked:
                raise AuthenticationError("The token is not valid.")
            expires = audit_sql.aware(t.expires)
            if expires is not None and expires < models.now():
                raise AuthenticationError("The token is not valid.")
            return t

    # -- single sign-on sessions -------------------------------------------------------------------------------

    def start_session(self, external_id: str, username: str, role: str, hours: float) -> Dict[str, Any]:
        """A session for someone the identity provider signed in; the token is shown once. Needs no role:
        the sign-in itself decided it."""
        one_of(role, ROLES.names, "The role")
        return self.sso_sessions.start(self.caller, external_id, username, role, hours)

    def end_session(self, token: str) -> None:
        self.sso_sessions.end(self.caller, token)

    def resolve_bearer(self, token: str) -> Caller:
        """Who a bearer token is: an API token (token:<name>) or a person's session (their name and issuer|subject)."""
        if self.sso_sessions.is_session(token):
            return self.sso_sessions.resolve(token)
        record = self.resolve_token(token)
        return Caller(actor=f"token:{record.name}", actor_id=record.id, role=record.role)

    # -- the audit log ----------------------------------------------------------------------------------------

    def audit_log(self, **filters: Any) -> List[Dict[str, Any]]:
        self.need("admin")
        with self.read() as s:
            return audit_sql.entries(s, models.AUDIT_LOG, **filters)

    def verify_audit(self) -> Dict[str, Any]:
        with self.read() as s:
            return audit_rows.verify(s)

    def record_event(self, action: str, entity_type: str, entity_id: Optional[str], details: Dict[str, Any]) -> None:
        """An event that changes no record: a sign-in, a refused action, an export."""
        with self.sessions() as s, s.begin():
            s.info.update(self.caller.audit_info())
            audit_sql.append(s, models.AUDIT_LOG, action, entity_type, entity_id, details)

    def count(self, cls: Type[Any]) -> int:
        with self.read() as s:
            return int(s.scalar(select(func.count()).select_from(cls)) or 0)

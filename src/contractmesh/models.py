"""
ContractMesh's data: projects and contracts, requirements and what was concluded about them, gaps and
what is done about them, and the parties (suppliers, customers, services, agreements).

Rules the model keeps:
- Every entity has a stable id (a UUID string). Another application refers to it by that id.
- What was assessed is never changed afterwards: a requirement's wording, an applicability decision, a
  mapping and a compliance assessment are rows that are added, never updated. The newest is the current one,
  and each assessment names the requirement version it was based on.
- Controls, their assessments and evidence of them belong to AssuranceMesh; risks to RiskMesh. They are
  referenced, never copied as if they were ours (`Ref`: app, type, id and the label when referenced).
- Every insert, update and delete is in the audit log, in the same transaction (coremesh.sql).
"""

import datetime as dt
from typing import Any, ClassVar, Dict, List, Optional

from coremesh import sql as audit_sql
from coremesh.sso import SessionColumns
from sqlalchemy import JSON, Boolean, Date, Float, ForeignKey, Integer, MetaData, String, Text, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

new_id, now = audit_sql.new_id, audit_sql.now


class Base(audit_sql.DefaultsFirst, DeclarativeBase):
    metadata = MetaData(naming_convention={
        "ix": "ix_%(column_0_label)s", "uq": "uq_%(table_name)s_%(column_0_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s", "pk": "pk_%(table_name)s"})
    type_annotation_map: ClassVar[Dict[Any, Any]] = {
        Dict[str, Any]: JSON, List[Any]: JSON, List[str]: JSON, List[Dict[str, Any]]: JSON}


AUDIT_LOG = audit_sql.audit_table(Base.metadata)


class Audited:
    __audited__ = True
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    created_at: Mapped[dt.datetime] = mapped_column(default=now)
    updated_at: Mapped[dt.datetime] = mapped_column(default=now, onupdate=now)


# -- vocabularies ---------------------------------------------------------------------------------------------

REQUIREMENT_KINDS = ("CONTRACTUAL", "REGULATORY", "INTERNAL_POLICY", "SECURITY_STANDARD", "RECOMMENDED_PRACTICE",
                     "CUSTOMER_EXPECTATION")
APPLICABILITY = ("NOT_ASSESSED", "APPLICABLE", "PARTIALLY_APPLICABLE", "NOT_APPLICABLE", "PENDING_CLARIFICATION")
COMPLIANCE = ("NOT_ASSESSED", "COMPLIANT", "PARTIALLY_COMPLIANT", "NON_COMPLIANT", "NOT_VERIFIED", "NOT_APPLICABLE")
COVERAGE = ("FULL", "PARTIAL", "NONE", "NOT_ASSESSED", "NOT_APPLICABLE")
MAPPING_KINDS = ("IMPLEMENTS", "CONTRIBUTES", "MONITORS", "COMPENSATES")
REVIEW = ("DRAFT", "REVIEWED", "NEEDS_REVIEW")
GAP_KINDS = ("DOCUMENTATION", "CONTROL_DESIGN", "IMPLEMENTATION", "OPERATING_EFFECTIVENESS", "UNVERIFIED_REQUIREMENT")
GAP_STATES = ("OPEN", "IN_REMEDIATION", "IMPLEMENTED", "VERIFIED", "CLOSED")
SEVERITY = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
PRIORITY = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
ACTIVITY_STATES = ("NOT_STARTED", "PLANNED", "IN_PROGRESS", "BLOCKED", "IMPLEMENTED", "VERIFIED", "CLOSED")
VERIFICATION = ("NOT_VERIFIED", "VERIFIED", "VERIFICATION_FAILED")
EVIDENCE_KINDS = ("CERTIFICATE", "ISAE_3402", "ISAE_3000", "SOC_1", "SOC_2", "PENETRATION_TEST",
                  "VULNERABILITY_REPORT", "DR_TEST", "INTERNAL_AUDIT", "SUPPLIER_ASSURANCE", "CONTROL_TEST", "POLICY",
                  "PROCEDURE", "OTHER")
EVIDENCE_STATES = ("REGISTERED", "REVIEWED", "SUFFICIENT", "INSUFFICIENT", "EXPIRED")
STATEMENT_KINDS = ("FACT", "ASSUMPTION", "JUDGEMENT", "UNVERIFIED")
DAY_KINDS = ("CALENDAR", "WORKING")
TIERS = ("CRITICAL", "IMPORTANT", "STANDARD")
CRITICALITY = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
REQUEST_STATES = ("PREPARED", "SENT", "ANSWERED", "FAILED")


# -- projects and contracts ----------------------------------------------------------------------------------

class Project(Audited, Base):
    __tablename__ = "projects"
    key: Mapped[str] = mapped_column(String(40), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[Optional[str]] = mapped_column(Text)
    archived: Mapped[bool] = mapped_column(Boolean, default=False)
    # Relative deadlines count from here. Unknown: they have no date (never one invented).
    commencement_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    holidays: Mapped[List[str]] = mapped_column(default=list)          # ISO dates that are not working days
    settings: Mapped[Dict[str, Any]] = mapped_column(default=dict)      # project-specific configuration


class Party(Audited):
    name: Mapped[str] = mapped_column(String(200))
    company_number: Mapped[Optional[str]] = mapped_column(String(40))
    lei: Mapped[Optional[str]] = mapped_column(String(20))
    notes: Mapped[Optional[str]] = mapped_column(Text)


class Supplier(Party, Base):
    __tablename__ = "suppliers"
    tier: Mapped[str] = mapped_column(String(20), default="STANDARD")
    country: Mapped[Optional[str]] = mapped_column(String(80))
    parent_company: Mapped[Optional[str]] = mapped_column(String(200))
    owner: Mapped[Optional[str]] = mapped_column(String(200))
    processes_personal_data: Mapped[bool] = mapped_column(Boolean, default=False)
    data_locations: Mapped[List[str]] = mapped_column(default=list)
    certifications: Mapped[List[str]] = mapped_column(default=list)
    subcontractor_ids: Mapped[List[str]] = mapped_column(default=list)
    contract_start: Mapped[Optional[dt.date]] = mapped_column(Date)
    contract_end: Mapped[Optional[dt.date]] = mapped_column(Date)
    next_review: Mapped[Optional[dt.date]] = mapped_column(Date)
    exit_plan: Mapped[bool] = mapped_column(Boolean, default=False)
    exit_weeks: Mapped[Optional[float]] = mapped_column(Float)
    exit_cost: Mapped[Optional[float]] = mapped_column(Float)
    exit_alternative: Mapped[Optional[str]] = mapped_column(String(200))
    exit_tested: Mapped[Optional[dt.date]] = mapped_column(Date)


class Customer(Party, Base):
    __tablename__ = "customers"
    sector: Mapped[Optional[str]] = mapped_column(String(80))
    regulations: Mapped[List[str]] = mapped_column(default=list)
    critical_function: Mapped[bool] = mapped_column(Boolean, default=False)
    account_owner: Mapped[Optional[str]] = mapped_column(String(200))


class Service(Audited, Base):
    __tablename__ = "services"
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[Optional[str]] = mapped_column(Text)
    delivered_by: Mapped[Optional[str]] = mapped_column(String(200))   # the unit, as text: units are RiskMesh's
    criticality: Mapped[str] = mapped_column(String(20), default="MEDIUM")
    owner: Mapped[Optional[str]] = mapped_column(String(200))
    supplier_ids: Mapped[List[str]] = mapped_column(default=list)
    rto_hours: Mapped[Optional[float]] = mapped_column(Float)
    rpo_hours: Mapped[Optional[float]] = mapped_column(Float)
    ict_service_type: Mapped[Optional[str]] = mapped_column(String(200))
    data_locations: Mapped[List[str]] = mapped_column(default=list)


class Agreement(Audited, Base):
    """What we have agreed with a customer about services: the contractual consequences of an outage."""
    __tablename__ = "agreements"
    customer_id: Mapped[str] = mapped_column(ForeignKey("customers.id"))
    contract_id: Mapped[Optional[str]] = mapped_column(ForeignKey("contracts.id"))
    service_ids: Mapped[List[str]] = mapped_column(default=list)
    contract_value: Mapped[Optional[float]] = mapped_column(Float)          # a year
    notification_hours: Mapped[Optional[float]] = mapped_column(Float)      # to tell them about an incident
    audit_rights: Mapped[bool] = mapped_column(Boolean, default=False)
    exit_support: Mapped[bool] = mapped_column(Boolean, default=False)
    penalty_per_hour: Mapped[Optional[float]] = mapped_column(Float)
    penalty_grace_hours: Mapped[Optional[float]] = mapped_column(Float)
    penalty_cap: Mapped[Optional[float]] = mapped_column(Float)             # an event
    penalty_annual_cap: Mapped[Optional[float]] = mapped_column(Float)


class Contract(Audited, Base):
    __tablename__ = "contracts"
    __table_args__ = (UniqueConstraint("project_id", "key"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    key: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    identifier: Mapped[Optional[str]] = mapped_column(String(100))        # the parties' own number
    customer_id: Mapped[Optional[str]] = mapped_column(ForeignKey("customers.id"))
    supplier_id: Mapped[Optional[str]] = mapped_column(ForeignKey("suppliers.id"))
    effective_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    expiration_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT")      # DRAFT | ACTIVE | EXPIRED | TERMINATED
    description: Mapped[Optional[str]] = mapped_column(Text)


class ContractDocument(Audited, Base):
    """A document of a contract (the main text, an appendix). Its content stays in the approved system."""
    __tablename__ = "contract_documents"
    contract_id: Mapped[str] = mapped_column(ForeignKey("contracts.id"))
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(20), default="APPENDIX")     # MAIN | APPENDIX | AMENDMENT | OTHER
    number: Mapped[Optional[str]] = mapped_column(String(40))             # e.g. "Appendix 7"


class ContractDocumentVersion(Audited, Base):
    __tablename__ = "contract_document_versions"
    __table_args__ = (UniqueConstraint("document_id", "label"),)
    document_id: Mapped[str] = mapped_column(ForeignKey("contract_documents.id"))
    label: Mapped[str] = mapped_column(String(40))                         # e.g. "1.2"
    issued: Mapped[Optional[dt.date]] = mapped_column(Date)
    location: Mapped[Optional[str]] = mapped_column(Text)                  # where the approved copy is
    sha256: Mapped[Optional[str]] = mapped_column(String(64))             # of that copy, if known
    notes: Mapped[Optional[str]] = mapped_column(Text)


# -- requirements -------------------------------------------------------------------------------------------

class Requirement(Audited, Base):
    """A requirement: who answers for it and when. What it says is in its versions; what was concluded
    about it in its applicability decisions, mappings and compliance assessments."""
    __tablename__ = "requirements"
    __table_args__ = (UniqueConstraint("project_id", "key"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    contract_id: Mapped[Optional[str]] = mapped_column(ForeignKey("contracts.id"))
    parent_id: Mapped[Optional[str]] = mapped_column(ForeignKey("requirements.id"))
    key: Mapped[str] = mapped_column(String(60))
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(30), default="CONTRACTUAL")
    category: Mapped[Optional[str]] = mapped_column(String(100))          # free, e.g. "Access control"
    priority: Mapped[str] = mapped_column(String(10), default="MEDIUM")
    responsible_function: Mapped[Optional[str]] = mapped_column(String(200))
    owner: Mapped[Optional[str]] = mapped_column(String(200))
    deadline: Mapped[Optional[dt.date]] = mapped_column(Date)
    deadline_days: Mapped[Optional[int]] = mapped_column(Integer)          # relative to commencement
    deadline_day_kind: Mapped[str] = mapped_column(String(10), default="CALENDAR")
    service_ids: Mapped[List[str]] = mapped_column(default=list)
    supplier_ids: Mapped[List[str]] = mapped_column(default=list)
    last_reviewed: Mapped[Optional[dt.date]] = mapped_column(Date)
    notes: Mapped[Optional[str]] = mapped_column(Text)
    terms: Mapped[List[Dict[str, Any]]] = mapped_column(default=list)     # its limits as figures: see terms.py
    terms_version: Mapped[Optional[int]] = mapped_column(Integer)         # the version they were read from
    # suppliers it need not be passed on to: {supplier_id, reason, decided_by, decided_on}
    not_passed_on: Mapped[List[Dict[str, Any]]] = mapped_column(default=list)


class RequirementVersion(Audited, Base):
    """What a requirement says, as of one version. Never changed: a new wording is a new version."""
    __tablename__ = "requirement_versions"
    __table_args__ = (UniqueConstraint("requirement_id", "number"),)
    requirement_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    number: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)                                # a summary or the wording
    source_version_id: Mapped[Optional[str]] = mapped_column(ForeignKey("contract_document_versions.id"))
    source_section: Mapped[Optional[str]] = mapped_column(String(100))    # e.g. "7.3.2"
    source_reference: Mapped[Optional[str]] = mapped_column(String(500))  # when not a registered document
    change_reason: Mapped[Optional[str]] = mapped_column(Text)


class RequirementNote(Audited, Base):
    """An interpretation of a version, or a question for clarification and its answer. Kept apart from the
    source text, and tied to the version it was about."""
    __tablename__ = "requirement_notes"
    requirement_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    version_id: Mapped[str] = mapped_column(ForeignKey("requirement_versions.id"))
    kind: Mapped[str] = mapped_column(String(20), default="INTERPRETATION")  # INTERPRETATION | QUESTION
    text: Mapped[str] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(String(12), default="JUDGEMENT")  # FACT | ASSUMPTION | ...
    answer: Mapped[Optional[str]] = mapped_column(Text)                    # a question's answer: the decision
    answered_by: Mapped[Optional[str]] = mapped_column(String(200))
    answered_on: Mapped[Optional[dt.date]] = mapped_column(Date)
    superseded: Mapped[bool] = mapped_column(Boolean, default=False)


class RequirementLink(Audited, Base):
    __tablename__ = "requirement_links"
    from_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    to_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    kind: Mapped[str] = mapped_column(String(20), default="DEPENDS_ON")   # DEPENDS_ON | REFINES | CONFLICTS_WITH


class Applicability(Audited, Base):
    """A decision on whether a requirement applies. Never changed: a new decision is a new row."""
    __tablename__ = "applicability"
    requirement_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    version_id: Mapped[str] = mapped_column(ForeignKey("requirement_versions.id"))
    state: Mapped[str] = mapped_column(String(30))
    justification: Mapped[Optional[str]] = mapped_column(Text)
    scope: Mapped[Optional[str]] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(String(200))
    decided_on: Mapped[dt.date] = mapped_column(Date)


class Mapping(Audited, Base):
    """How far a control or a control objective (in AssuranceMesh) covers a requirement, as assessed by someone.
    Never changed: a reassessment is a new row, and `replaces` points to the one it replaces. It never makes a
    requirement compliant on its own."""
    __tablename__ = "mappings"
    requirement_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    version_id: Mapped[str] = mapped_column(ForeignKey("requirement_versions.id"))
    control: Mapped[Dict[str, Any]] = mapped_column()                     # Ref: control, implementation or objective
    kind: Mapped[str] = mapped_column(String(20), default="IMPLEMENTS")
    coverage: Mapped[str] = mapped_column(String(20), default="NOT_ASSESSED")
    rationale: Mapped[Optional[str]] = mapped_column(Text)
    evidence_ids: Mapped[List[str]] = mapped_column(default=list)
    review: Mapped[str] = mapped_column(String(20), default="DRAFT")
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(200))
    reviewed_on: Mapped[Optional[dt.date]] = mapped_column(Date)
    replaces: Mapped[Optional[str]] = mapped_column(ForeignKey("mappings.id"))
    ended: Mapped[bool] = mapped_column(Boolean, default=False)           # replaced or withdrawn
    needs_review: Mapped[Optional[str]] = mapped_column(Text)            # why it must be looked at again


class ComplianceAssessment(Audited, Base):
    """A conclusion on a requirement, based on one version of it. Never changed: a reassessment is a new row."""
    __tablename__ = "compliance_assessments"
    requirement_id: Mapped[str] = mapped_column(ForeignKey("requirements.id"))
    version_id: Mapped[str] = mapped_column(ForeignKey("requirement_versions.id"))
    conclusion: Mapped[str] = mapped_column(String(30))
    scope: Mapped[Optional[str]] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text)
    limitations: Mapped[Optional[str]] = mapped_column(Text)
    statement: Mapped[str] = mapped_column(String(12), default="JUDGEMENT")
    control_assessments: Mapped[List[Dict[str, Any]]] = mapped_column(default=list)  # Refs, with the status seen
    evidence_ids: Mapped[List[str]] = mapped_column(default=list)
    assessed_by: Mapped[str] = mapped_column(String(200))
    assessed_on: Mapped[dt.date] = mapped_column(Date)
    review_by: Mapped[Optional[dt.date]] = mapped_column(Date)
    needs_review: Mapped[Optional[str]] = mapped_column(Text)            # set when what it rested on changed


class Evidence(Audited, Base):
    """A reference to evidence kept in an approved system. Registering it says it exists, not that it is
    enough: that is its review state."""
    __tablename__ = "evidence"
    project_id: Mapped[Optional[str]] = mapped_column(ForeignKey("projects.id"))
    title: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(30), default="OTHER")
    source: Mapped[Optional[str]] = mapped_column(String(200))           # who issued it
    reference: Mapped[str] = mapped_column(Text)                           # where it is
    period_start: Mapped[Optional[dt.date]] = mapped_column(Date)
    period_end: Mapped[Optional[dt.date]] = mapped_column(Date)
    scope: Mapped[Optional[str]] = mapped_column(Text)
    limitations: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(20), default="REGISTERED")
    reviewed_by: Mapped[Optional[str]] = mapped_column(String(200))
    reviewed_on: Mapped[Optional[dt.date]] = mapped_column(Date)
    expires: Mapped[Optional[dt.date]] = mapped_column(Date)
    requirement_ids: Mapped[List[str]] = mapped_column(default=list)
    service_ids: Mapped[List[str]] = mapped_column(default=list)
    controls: Mapped[List[Dict[str, Any]]] = mapped_column(default=list)  # Refs to AssuranceMesh
    # what the last review looked at was corrected afterwards, so the review may no longer hold
    corrected_since_review: Mapped[Optional[bool]] = mapped_column(Boolean)


class EvidenceReview(Audited, Base):
    """What someone found when they reviewed the evidence, and what the reference was then. Never changed."""
    __tablename__ = "evidence_reviews"
    __table_args__ = (UniqueConstraint("evidence_id", "number"),)
    evidence_id: Mapped[str] = mapped_column(ForeignKey("evidence.id"))
    number: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20))
    limitations: Mapped[Optional[str]] = mapped_column(Text)
    reviewed_by: Mapped[str] = mapped_column(String(200))
    reviewed_on: Mapped[dt.date] = mapped_column(Date)
    looked_at: Mapped[Dict[str, Any]] = mapped_column(default=dict)         # title, reference, period ...


class EvidenceCorrection(Audited, Base):
    """What was wrong in the reference, what it became, and why. Never changed."""
    __tablename__ = "evidence_corrections"
    evidence_id: Mapped[str] = mapped_column(ForeignKey("evidence.id"))
    changes: Mapped[Dict[str, Any]] = mapped_column(default=dict)           # {"reference": ["case 17", "case 71"]}
    reason: Mapped[str] = mapped_column(Text)
    corrected_by: Mapped[str] = mapped_column(String(200))
    after_review: Mapped[int] = mapped_column(Integer, default=0)           # the number of the last review before it


# -- gaps and what is done about them ---------------------------------------------------------------------

class Gap(Audited, Base):
    __tablename__ = "gaps"
    __table_args__ = (UniqueConstraint("project_id", "key"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    key: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(30))
    requirement_id: Mapped[Optional[str]] = mapped_column(ForeignKey("requirements.id"))
    control: Mapped[Optional[Dict[str, Any]]] = mapped_column()           # Ref to AssuranceMesh
    finding: Mapped[Optional[Dict[str, Any]]] = mapped_column()           # Ref to the finding it came from
    current_state: Mapped[Optional[str]] = mapped_column(Text)
    expected_state: Mapped[Optional[str]] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(10), default="MEDIUM")
    owner: Mapped[Optional[str]] = mapped_column(String(200))
    remediation: Mapped[Optional[str]] = mapped_column(Text)
    target_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    closure_criteria: Mapped[Optional[str]] = mapped_column(Text)
    state: Mapped[str] = mapped_column(String(20), default="OPEN")
    closed_on: Mapped[Optional[dt.date]] = mapped_column(Date)
    closure_evidence_ids: Mapped[List[str]] = mapped_column(default=list)
    depends_on: Mapped[List[str]] = mapped_column(default=list)            # other gaps


class Milestone(Audited, Base):
    __tablename__ = "milestones"
    __table_args__ = (UniqueConstraint("project_id", "key"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    key: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    date: Mapped[Optional[dt.date]] = mapped_column(Date)
    days: Mapped[Optional[int]] = mapped_column(Integer)                   # relative to commencement
    day_kind: Mapped[str] = mapped_column(String(10), default="CALENDAR")
    reached_on: Mapped[Optional[dt.date]] = mapped_column(Date)


class Activity(Audited, Base):
    """Something to do about one or more gaps. Done and verified are separate."""
    __tablename__ = "activities"
    __table_args__ = (UniqueConstraint("project_id", "key"),)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    key: Mapped[str] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text)
    gap_ids: Mapped[List[str]] = mapped_column(default=list)
    requirement_ids: Mapped[List[str]] = mapped_column(default=list)
    milestone_id: Mapped[Optional[str]] = mapped_column(ForeignKey("milestones.id"))
    priority: Mapped[str] = mapped_column(String(10), default="MEDIUM")
    owner: Mapped[Optional[str]] = mapped_column(String(200))
    start_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    target_date: Mapped[Optional[dt.date]] = mapped_column(Date)
    target_days: Mapped[Optional[int]] = mapped_column(Integer)            # relative to commencement
    target_day_kind: Mapped[str] = mapped_column(String(10), default="CALENDAR")
    completed_on: Mapped[Optional[dt.date]] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(20), default="NOT_STARTED")
    verification: Mapped[str] = mapped_column(String(20), default="NOT_VERIFIED")
    verified_by: Mapped[Optional[str]] = mapped_column(String(200))
    verified_on: Mapped[Optional[dt.date]] = mapped_column(Date)
    evidence_ids: Mapped[List[str]] = mapped_column(default=list)
    depends_on: Mapped[List[str]] = mapped_column(default=list)            # other activities
    escalate: Mapped[bool] = mapped_column(Boolean, default=False)
    blocked_reason: Mapped[Optional[str]] = mapped_column(Text)
    version: Mapped[Optional[int]] = mapped_column(Integer, default=1)    # of what it says, is for, and its evidence
    done_by: Mapped[Optional[str]] = mapped_column(String(200))           # None: from before this was asked
    done_account: Mapped[Optional[str]] = mapped_column(String(300))      # who said so, where there is a login


class ActivityDecision(Audited, Base):
    """That someone verified a version of an activity, or found it not done, with what it said. Never changed."""
    __tablename__ = "activity_decisions"
    activity_id: Mapped[str] = mapped_column(ForeignKey("activities.id"))
    version: Mapped[int] = mapped_column(Integer)
    result: Mapped[str] = mapped_column(String(20))
    comment: Mapped[Optional[str]] = mapped_column(Text)
    decided_by: Mapped[str] = mapped_column(String(200))
    decided_on: Mapped[dt.date] = mapped_column(Date)
    description: Mapped[str] = mapped_column(Text)
    gap_ids: Mapped[List[str]] = mapped_column(default=list)
    requirement_ids: Mapped[List[str]] = mapped_column(default=list)
    evidence_ids: Mapped[List[str]] = mapped_column(default=list)
    done_by: Mapped[Optional[str]] = mapped_column(String(200))


# -- controls, in AssuranceMesh ------------------------------------------------------------------------------

class ControlSnapshot(Audited, Base):
    """What AssuranceMesh last said about a control or implementation that something here refers to. A copy to
    compare with and to show with its age, never a record of our own: so it is not in the audit log. What
    follows from a change (a record flagged for review) is."""
    __tablename__ = "control_snapshots"
    __audited__ = False
    target_id: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[Optional[Dict[str, Any]]] = mapped_column()            # see assurance.targets
    found: Mapped[bool] = mapped_column(Boolean, default=True)
    fetched_at: Mapped[Optional[dt.datetime]] = mapped_column()
    changed_on: Mapped[Optional[dt.datetime]] = mapped_column()           # when a change was last seen
    change: Mapped[Optional[str]] = mapped_column(Text)


# -- risks, in RiskMesh -------------------------------------------------------------------------------------

class RiskLink(Audited, Base):
    """A risk in RiskMesh that a gap or requirement may give rise to. Says only that someone linked them."""
    __tablename__ = "risk_links"
    risk: Mapped[Dict[str, Any]] = mapped_column()                        # Ref to RiskMesh
    gap_id: Mapped[Optional[str]] = mapped_column(ForeignKey("gaps.id"))
    requirement_id: Mapped[Optional[str]] = mapped_column(ForeignKey("requirements.id"))
    rationale: Mapped[Optional[str]] = mapped_column(Text)


class AnalysisRequest(Audited, Base):
    """A request to RiskMesh for a risk analysis, and the answer as it was when it came."""
    __tablename__ = "analysis_requests"
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    question: Mapped[str] = mapped_column(Text)
    risks: Mapped[List[Dict[str, Any]]] = mapped_column(default=list)     # Refs to RiskMesh
    gap_ids: Mapped[List[str]] = mapped_column(default=list)
    control_status: Mapped[List[Dict[str, Any]]] = mapped_column(default=list)  # what it was based on
    state: Mapped[str] = mapped_column(String(20), default="PREPARED")
    engine: Mapped[str] = mapped_column(String(40), default="riskmesh")
    remote_id: Mapped[Optional[str]] = mapped_column(String(80))
    sent_at: Mapped[Optional[dt.datetime]] = mapped_column()
    answered_at: Mapped[Optional[dt.datetime]] = mapped_column()
    result: Mapped[Optional[Dict[str, Any]]] = mapped_column()           # figures, method, version, run id
    error: Mapped[Optional[str]] = mapped_column(Text)


# -- who may use it --------------------------------------------------------------------------------------------

class ApiToken(Audited, Base):
    """A token for the API: a person's or another application's. Only its hash is kept."""
    __tablename__ = "api_tokens"
    name: Mapped[str] = mapped_column(String(100), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    role: Mapped[str] = mapped_column(String(10))                         # viewer | editor | admin
    expires: Mapped[Optional[dt.datetime]] = mapped_column()
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)


class SsoSession(Audited, SessionColumns, Base):
    """A sign-in with the identity provider: the person, the role their claims gave, and until when (coremesh.sso)."""
    __tablename__ = "sso_sessions"


SECRET_FIELDS = ("token_hash",)
OWN_TABLES = {"projects", "requirements", "api_tokens", "audit_log"}    # what tells a backup as ours

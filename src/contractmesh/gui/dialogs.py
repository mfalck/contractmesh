"""The forms: a project, a requirement, its new wording, what a person decides or concludes about it, and how far a
control covers it. The forms of contracts, gaps and the plan are in records.py."""

from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from coremesh.errors import DomainError
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QWidget,
)

from .. import import_requirements as imp
from ..adapters import Unavailable
from ..assurance import OBJECTIVE, attention
from ..assurance import targets as assurance_targets
from ..import_requirements import date_from_text
from ..service import ContractMesh
from .i18n import tr, tr_message
from .widgets import (
    APPLICABILITY,
    COMPARISON,
    COMPLIANCE,
    CONTROL_CONCLUSION,
    CONTROL_DIMENSION,
    COVERAGE,
    DAYS,
    EVIDENCE,
    EVIDENCE_KIND,
    KIND,
    LIMIT,
    LINK,
    MAPPING_KIND,
    OBJECTIVE_CONCLUSION,
    PRIORITY,
    REVIEW,
    UNIT,
    Form,
    button,
    choice,
    day_of,
    label,
    natural,
    words_of,
)


def me(cm: ContractMesh) -> str:
    return cm.caller.actor or cm.local_actor


class ProjectForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project: Any = None):
        super().__init__(parent, tr("Project") if project else tr("New project"),
                         tr("Deadlines such as \"30 days after commencement\" are counted from the commencement date."))
        self.cm, self.project = cm, project
        self.key = self.line(tr("Short name"), project.key if project else None, tr("e.g. OUT-1"))
        self.key.setReadOnly(project is not None)
        self.name = self.line(tr("Name"), project.name if project else None)
        self.commencement = self.line(tr("Commencement date"), project.commencement_date if project else None,
                                      tr("e.g. 2026-03-31; may be empty"))
        self.holidays = self.line(tr("Holidays"), ", ".join(str(h) for h in (project.holidays or [])) if project
                                  else None, tr("not working days, e.g. 2026-04-02, 2026-04-03"))

    def days_off(self) -> List[str]:
        out = []
        for part in (words_of(self.holidays) or "").replace(";", ",").split(","):
            if part.strip():
                day, _ = date_from_text(part.strip())
                if day is None:
                    raise ValueError(tr("{what}: write the date as 2026-03-31 or 31.3.2026.", what=tr("Holidays")))
                out.append(str(day))
        return sorted(set(out))

    def save(self) -> Any:
        name, day = words_of(self.name), day_of(self.commencement, tr("Commencement date"))
        if not name:
            raise ValueError(tr("A project needs a name."))
        if self.project:
            return self.cm.update_project(self.project.id, name=name, commencement_date=day, holidays=self.days_off())
        return self.cm.create_project(words_of(self.key) or "", name, commencement_date=day, holidays=self.days_off())


class RequirementForm(Form):
    """A new requirement, or what is recorded about one. Its wording is changed with WordingForm."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project: str, requirement: Any = None):
        r = self.requirement = requirement
        super().__init__(parent, tr("Edit {key}", key=r.key) if r else tr("New requirement"))
        self.setMinimumWidth(680)
        self.cm, self.project = cm, project
        self.version = cm.requirement(r.id)["versions"][-1].number if r else 1
        if r is None:
            self.key = self.line(tr("Number"), None, tr("as in the contract, e.g. 7.1.2"))
        self.title = self.line(tr("Title"), r.title if r else None)
        if r is None:
            self.text = self.words(tr("Wording"), None, tr("as it is written in the contract"), 130)
            self.source = self.line(tr("Source"), None, tr("e.g. Appendix 7, version 1.2"))
            self.section = self.line(tr("Section"))
        self.kind = self.pick(tr("Kind"), KIND, r.kind if r else "CONTRACTUAL")
        self.priority = self.pick(tr("Priority"), PRIORITY, r.priority if r else "MEDIUM")
        self.category = self.line(tr("Category"), r.category if r else None)
        self.owner = self.line(tr("Owner"), r.owner if r else None)
        self.function = self.line(tr("Responsible function"), r.responsible_function if r else None)
        self.deadline = self.line(tr("Deadline"), r.deadline if r else None, tr("a date, e.g. 2026-03-31"))
        self.days = self.line(tr("or days after commencement"), r.deadline_days if r else None)
        self.day_kind = self.pick(tr("counted in"), DAYS, r.deadline_day_kind if r else "CALENDAR")
        self.limits: List[Tuple[QLineEdit, QComboBox, QLineEdit, QComboBox]] = []
        here = list(r.terms or []) if r else []
        for n in range(max(3, len(here) + 1)):
            self._limit(tr("Limits as figures") if n == 0 else "", here[n] if n < len(here) else None)
        self.notes = self.words(tr("Notes"), r.notes if r else None, height=60)

    def _limit(self, name: str, term: Optional[Dict[str, Any]]) -> None:
        """A line such as: Incident notice | at most | 4 | hours"""
        what, value = QLineEdit(term["what"] if term else ""), QLineEdit(f"{term['value']:g}" if term else "")
        what.setPlaceholderText(tr("what, e.g. notice of an incident"))
        what.setAccessibleName(tr("What the limit is about"))
        value.setAccessibleName(tr("The limit's figure"))
        value.setMaximumWidth(60)
        what.setMinimumWidth(230)
        how, unit = choice(LIMIT, term["comparison"] if term else None), choice(UNIT, term["unit"] if term else None)
        line = QHBoxLayout()
        line.addWidget(what, 1)
        for w in (how, value, unit):
            line.addWidget(w)
        self.form.addRow(name, line)
        self.limits.append((what, how, value, unit))

    def terms(self) -> List[Dict[str, Any]]:
        out = []
        for what, how, value, unit in self.limits:
            about, figure = words_of(what), words_of(value)
            if about is None and figure is None:
                continue
            if about is None or figure is None:
                raise ValueError(tr("A limit needs both what it is about and a figure."))
            try:
                number = float(figure.replace(",", "."))
            except ValueError:
                raise ValueError(tr("{what}: write a number, e.g. 4 or 99.5.", what=about)) from None
            out.append({"what": " ".join(about.split()), "comparison": how.currentData(),
                        "value": int(number) if number.is_integer() else number, "unit": unit.currentData()})
        return out

    def fields(self) -> Dict[str, Any]:
        days = words_of(self.days)
        if days is not None and not days.isdecimal():
            raise ValueError(tr("Days after commencement must be a whole number."))
        deadline = day_of(self.deadline, tr("Deadline"))
        if deadline and days:
            raise ValueError(tr("Give the deadline as a date or as days after commencement, not both."))
        return {"title": words_of(self.title) or "", "kind": self.kind.currentData(),
                "priority": self.priority.currentData(), "category": words_of(self.category),
                "owner": words_of(self.owner), "responsible_function": words_of(self.function),
                "deadline": deadline, "deadline_days": int(days) if days else None,
                "deadline_day_kind": self.day_kind.currentData(), "notes": words_of(self.notes),
                "terms": self.terms()}

    def save(self) -> Any:
        fields, r = self.fields(), self.requirement
        if r is None:
            return self.cm.create_requirement(self.project, words_of(self.key) or "", fields.pop("title"),
                                              words_of(self.text) or "", source_reference=words_of(self.source),
                                              source_section=words_of(self.section), **fields)
        if not fields["title"]:
            raise ValueError(tr("A requirement needs a title."))
        changed = {k: v for k, v in fields.items() if v != getattr(r, k)}
        if r.terms and r.terms_version != self.version:          # saved again: they are right for the wording now
            changed["terms"] = fields["terms"]
        return self.cm.update_requirement(r.id, **changed) if changed else r


class WordingForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Any, version: Any):
        super().__init__(parent, tr("New wording of {key}", key=requirement.key), tr(
            "The earlier wording is kept. What was concluded on it stays, and is marked for review."))
        self.cm, self.requirement, self.version = cm, requirement, version
        self.text = self.words(tr("Wording"), version.text, height=180)
        self.source = self.line(tr("Source"), version.source_reference)
        self.section = self.line(tr("Section"), version.source_section)
        self.reason = self.line(tr("Why it changed"), None, tr("e.g. Version 1.3 of Appendix 7"))

    def save(self) -> Any:
        text = words_of(self.text) or ""
        if text == self.version.text:
            raise ValueError(tr("The wording is the same as before."))
        source, section = words_of(self.source), words_of(self.section)
        same_source = source == self.version.source_reference
        return self.cm.revise_requirement(
            self.requirement.id, text, words_of(self.reason) or "", source_section=section,
            source_version_id=self.version.source_version_id if same_source else None, source_reference=source)


class ApplicabilityForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Any, current: Any = None):
        super().__init__(parent, tr("Does {key} apply?", key=requirement.key))
        self.cm, self.requirement = cm, requirement
        self.state = self.pick(tr("Decision"), APPLICABILITY, current.state if current else "APPLICABLE")
        self.why = self.words(tr("Why"), None, tr("needed when it does not apply, or only in part"))
        self.scope = self.line(tr("What it covers"))
        self.by = self.line(tr("Decided by"), me(cm))

    def save(self) -> Any:
        return self.cm.decide_applicability(self.requirement.id, self.state.currentData(), words_of(self.by) or "",
                                            justification=words_of(self.why), scope=words_of(self.scope))


class EvidenceForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str,
                 requirement_id: Optional[str] = None):
        super().__init__(parent, tr("Register evidence"), tr(
            "Only where the document is kept is recorded, not the document. That it exists does not say it is enough."))
        self.cm, self.project_id, self.requirement_id = cm, project_id, requirement_id
        self.title = self.line(tr("Title"))
        self.reference = self.line(tr("Where it is kept"), None, tr("e.g. a case number or an address"))
        self.kind = self.pick(tr("Kind"), EVIDENCE_KIND, "OTHER")
        self.source = self.line(tr("Issued by"))
        self.start = self.line(tr("Covers from"), None, tr("a date, e.g. 2026-03-31"))
        self.end = self.line(tr("Covers to"), None, tr("a date, e.g. 2026-03-31"))
        self.expires = self.line(tr("Expires"), None, tr("a date, e.g. 2026-03-31"))

    def save(self) -> Any:
        return self.cm.register_evidence(
            words_of(self.title) or "", words_of(self.reference) or "", project_id=self.project_id,
            kind=self.kind.currentData(), source=words_of(self.source),
            period_start=day_of(self.start, tr("Covers from")), period_end=day_of(self.end, tr("Covers to")),
            expires=day_of(self.expires, tr("Expires")),
            requirement_ids=[self.requirement_id] if self.requirement_id else [])


class EvidenceReviewForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, evidence: Any):
        super().__init__(parent, tr("Review evidence"), f"{evidence.title}\n{evidence.reference}")
        self.cm, self.evidence = cm, evidence
        self.state = self.pick(tr("Review"), {k: EVIDENCE[k] for k in ("REVIEWED", "SUFFICIENT", "INSUFFICIENT")},
                               evidence.state)
        self.limits = self.words(tr("Limitations"), evidence.limitations, tr("needed when it is not sufficient"))
        self.by = self.line(tr("Reviewed by"), me(cm))

    def save(self) -> Any:
        return self.cm.review_evidence(self.evidence.id, self.state.currentData(), words_of(self.by) or "",
                                       limitations=words_of(self.limits) or "")


class AssessmentForm(Form):
    """A person's conclusion. What it rests on is ticked by hand, also when there was a conclusion before: evidence,
    and what AssuranceMesh has concluded about the controls the requirement is mapped to."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Any, last: Any = None,
                 mappings: Sequence[Any] = (), assurance: Optional[Callable[[], Any]] = None):
        super().__init__(parent, tr("Assess {key}", key=requirement.key), tr(
            "Your conclusion about the current wording. Compliant and partly compliant must rest on evidence."))
        self.cm, self.requirement = cm, requirement
        self.conclusion = self.pick(tr("Conclusion"), COMPLIANCE, last.conclusion if last else "NOT_ASSESSED")
        self.why = self.words(tr("Why"))
        self.basis = QListWidget()
        self.basis.setMinimumHeight(130)
        self.basis.setWordWrap(True)
        self.form.addRow(tr("Rests on"), self.basis)
        mappings = [m for m in mappings if not m.ended]
        self._offer_controls(mappings, assurance)
        self.form.addRow("", button(tr("Register evidence…"), self.register))
        self.limits = self.words(tr("Limitations"), height=50)
        self.by = self.line(tr("Assessed by"), me(cm))
        self.review_by = self.line(tr("Assess again by"), None, tr("a date, e.g. 2026-03-31"))
        for e in cm.evidence():
            if e.project_id in (None, requirement.project_id):
                self._offer(e)
        for c in (last.control_assessments or []) if last else []:
            if c["id"] not in self.offered:
                self._item(tr("Used before: {name}", name=c.get("label") or c["id"]), ("control", c))
        self.marked = [m.id for m in mappings if m.needs_review]
        self.hold = QCheckBox(tr("The mappings marked for review still hold"))
        if self.marked:
            self.form.addRow("", self.hold)

    def _offer_controls(self, mappings: List[Any], assurance: Optional[Callable[[], Any]]) -> None:
        """What is concluded about the mapped controls now, and what has happened since."""
        self.offered: Set[str] = set()
        if not mappings:
            return
        statuses, problem = control_statuses(self.cm, assurance)
        without = []
        for m in sorted(mappings, key=lambda m: natural(control_name(m.control))):
            target, name = statuses.get(m.control["id"]) or {}, control_name(m.control)
            if target.get("type") == OBJECTIVE:
                if not target.get("assessment_id"):
                    without.append(name)
                elif target["assessment_id"] not in self.offered:
                    self._offer_objective(target, name)
                continue
            found = False
            for d in reversed(CONTROL_DIMENSION):
                x = (target.get("dimensions") or {}).get(d) or {}
                if not x.get("assessment_id") or x["conclusion"] == "NOT_ASSESSED":
                    continue
                found = True
                if x["assessment_id"] in self.offered:          # two mappings can be to the same control
                    continue
                self.offered.add(x["assessment_id"])
                text = f"{name}: {tr(CONTROL_DIMENSION[d])}: {tr(CONTROL_CONCLUSION[x['conclusion']])}"
                since = [tr_message(w) for w in attention({"dimensions": {**NOTHING_TO_SAY, d: x}})
                         if not w.endswith(x["conclusion"])]
                self._item(" · ".join([f"{text} ({x['assessed_on']})", *since]), ("control", {
                    "app": "assurancemesh", "type": "control_assessment", "id": x["assessment_id"], "label": text,
                    "status": x["conclusion"]}))
            if not found:
                without.append(name)
        for text in ([tr("Nothing is concluded in AssuranceMesh yet about: {names}", names=", ".join(without))]
                     if without else []) + ([problem] if problem else []):
            self.form.addRow("", label(text, "warning"))

    def _offer_objective(self, x: Dict[str, Any], name: str) -> None:
        self.offered.add(x["assessment_id"])
        text = f"{name}: {tr(OBJECTIVE_CONCLUSION[x['conclusion']])}"
        since = [tr_message(w) for w in attention(x) if not w.endswith(f": {x['conclusion']}")]
        self._item(" · ".join([f"{text} ({x['assessed_on']})", *since]), ("control", {
            "app": "assurancemesh", "type": "objective_assessment", "id": x["assessment_id"], "label": text,
            "status": x["conclusion"]}))

    def _item(self, text: str, basis: Tuple[str, Any]) -> QListWidgetItem:
        item = QListWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
        item.setCheckState(Qt.CheckState.Unchecked)
        item.setData(Qt.ItemDataRole.UserRole, basis)
        self.basis.addItem(item)
        return item

    def _offer(self, e: Any) -> QListWidgetItem:
        return self._item(f"{e.title} ({tr(EVIDENCE[self.cm.evidence_state(e)])})", ("evidence", e.id))

    def register(self) -> None:
        form = EvidenceForm(self, self.cm, self.requirement.project_id, self.requirement.id)
        if form.exec():
            self._offer(form.result_value).setCheckState(Qt.CheckState.Checked)

    def ticked(self, kind: str) -> List[Any]:
        items = [self.basis.item(i) for i in range(self.basis.count())]
        return [i.data(Qt.ItemDataRole.UserRole)[1] for i in items
                if i.checkState() == Qt.CheckState.Checked and i.data(Qt.ItemDataRole.UserRole)[0] == kind]

    def save(self) -> Any:
        return self.cm.assess_compliance(
            self.requirement.id, self.conclusion.currentData(), words_of(self.why) or "", words_of(self.by) or "",
            limitations=words_of(self.limits), evidence_ids=self.ticked("evidence"),
            control_assessments=self.ticked("control"), review_by=day_of(self.review_by, tr("Assess again by")),
            mappings_hold=self.marked if self.hold.isChecked() else [])


class NoteForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Any):
        super().__init__(parent, tr("Note on {key}", key=requirement.key), tr(
            "How the wording is understood, or a question to clarify. It is kept apart from the wording. "
            "A new interpretation takes the place of the earlier one."))
        self.cm, self.requirement = cm, requirement
        self.kind = self.pick(tr("Kind"), {"INTERPRETATION": "Interpretation", "QUESTION": "Question"})
        self.text = self.words(tr("Text"))

    def save(self) -> Any:
        return self.cm.add_note(self.requirement.id, words_of(self.text) or "", self.kind.currentData())


class AnswerForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, question: Any):
        super().__init__(parent, tr("Answer a question"), question.text)
        self.cm, self.question = cm, question
        self.answer = self.words(tr("Answer"))
        self.by = self.line(tr("Answered by"))

    def save(self) -> Any:
        return self.cm.answer_question(self.question.id, words_of(self.answer) or "", words_of(self.by) or "")


# -- how far a control covers a requirement ------------------------------------------------------------------

def known_controls(cm: ContractMesh) -> List[Dict[str, Any]]:
    """The controls, implementations and control objectives in AssuranceMesh that something here already refers to, as
    references."""
    out = []
    for snap in cm.control_snapshots():
        status = snap.status or {}
        if snap.found and status.get("type") in ("control", "control_implementation", OBJECTIVE):
            out.append({"app": "assurancemesh", "type": status["type"], "id": snap.target_id,
                        "label": status.get("label")})
    return out


def control_choices(cm: ContractMesh, assurance: Optional[Callable[[], Any]]
                    ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """The controls a person can choose, by number and title: AssuranceMesh's own list, and those already used here.
    With them, what to do when AssuranceMesh could not be asked, or None."""
    found = {c["id"]: c for c in known_controls(cm)}
    problem = None
    if assurance is None:
        problem = tr("AssuranceMesh is not set up here, so only the controls already used here can be chosen. Set "
                     "CONTRACTMESH_ASSURANCEMESH_URL to AssuranceMesh's address (and CONTRACTMESH_ASSURANCEMESH_TOKEN "
                     "if it asks for one), and open the program again.")
    else:
        try:
            for status in assurance().statuses():
                for target_id, target in assurance_targets(status).items():
                    found[target_id] = {"app": "assurancemesh", "type": target["type"], "id": target_id,
                                        "label": target.get("label")}
        except (Unavailable, DomainError, ValueError, OSError) as e:
            problem = tr("AssuranceMesh did not answer, so only the controls already used here can be chosen. Start "
                         "AssuranceMesh, or check its address, and try again. ({why})", why=tr_message(str(e)))
    return sorted(found.values(), key=lambda c: natural(c["label"] or c["id"])), problem


NOTHING_TO_SAY: Dict[str, Dict[str, Any]] = {d: {
    "conclusion": "NOT_APPLICABLE", "failed_tests_since": None, "overdue_review": None, "on_current_version": None}
    for d in CONTROL_DIMENSION}


def control_statuses(cm: ContractMesh, assurance: Optional[Callable[[], Any]]
                     ) -> Tuple[Dict[str, Dict[str, Any]], Optional[str]]:
    """The status of each control and implementation, by id: as AssuranceMesh says now, or as it was last read. With
    them, why it could not be asked, or None."""
    known = {x.target_id: x.status for x in cm.control_snapshots() if x.found and x.status}
    if assurance is not None:
        try:
            for status in assurance().statuses():
                known.update(assurance_targets(status))
        except (Unavailable, DomainError, ValueError, OSError) as e:
            return known, tr("AssuranceMesh did not answer, so the controls are shown as they were last read. ({why})",
                             why=tr_message(str(e)))
    return known, None


def control_name(control: Optional[Dict[str, Any]]) -> str:
    return str((control or {}).get("label") or (control or {}).get("id") or "")


def amount(value: Any, unit: Optional[str] = None) -> str:
    return f"{value:.10g}" + (f" {unit}" if unit else "")


def objective_lines(x: Dict[str, Any]) -> List[Tuple[str, str]]:
    """What AssuranceMesh last said about a control objective, as names and values."""
    last = x["last_measurement"]
    measured = tr("Not measured")
    if last:
        measured = (f"{amount(last['value'], x['unit'])} ({last['period_end'] or last['measured_on']}), "
                    + (tr("reaches the target") if last["reaches_target"] else tr("off the target")))
    return [(tr("What is measured"), x["measure"]),
            (tr("Target"), f"{tr(COMPARISON[x['comparison']])} {amount(x['target'], x['unit'])}"),
            (tr("Last measured"), measured), (tr("Conclusion"), tr(OBJECTIVE_CONCLUSION[x["conclusion"]])),
            (tr("Responsible"), x["owner"] or ""),
            (tr("Controls"), ", ".join(c["label"] or c["key"] for c in x["controls"].values()) or tr("None"))]


def mapping_text(m: Any) -> str:
    out = f"{control_name(m.control)}: {tr(MAPPING_KIND[m.kind])}, {tr('covers it')} {tr(COVERAGE[m.coverage]).lower()}"
    if m.review != "REVIEWED":
        out += f" ({tr(REVIEW[m.review]).lower()})"
    return out + (f" · {tr('to review')}" if m.needs_review else "")


class ControlChoice:
    """A control chosen by its number and title, from AssuranceMesh's list. Nobody types an id."""

    def __init__(self, form: Form, cm: ContractMesh, assurance: Optional[Callable[[], Any]],
                 current: Optional[Dict[str, Any]] = None, optional: bool = False, objectives: bool = False):
        self.known, self.problem = control_choices(cm, assurance)
        self.known = [c for c in self.known if objectives or c["type"] != OBJECTIVE]
        self.known.sort(key=lambda c: c["type"] == OBJECTIVE)              # after the controls, each still by number
        if current and current["id"] not in {c["id"] for c in self.known}:
            self.known.insert(0, current)
        self.optional = optional
        self.box = QComboBox()
        if optional:
            self.box.addItem(tr("None"), None)
        for c in self.known:
            objective = c["type"] == OBJECTIVE
            self.box.addItem(tr("Objective: {name}", name=control_name(c)) if objective else control_name(c), c["id"])
        form.form.addRow(tr("Control or objective") if objectives else tr("Control"), self.box)
        if self.problem:
            self.note = label(self.problem, "warning")
            form.form.addRow("", self.note)
        self.box.setCurrentIndex(max(0, self.box.findData((current or {}).get("id"))))

    def value(self) -> Optional[Dict[str, Any]]:
        chosen = self.box.currentData()
        if chosen is None:
            if self.optional:
                return None
            raise ValueError(tr("Choose a control.") if self.known else (self.problem or tr("Choose a control.")))
        return dict(next(c for c in self.known if c["id"] == chosen))


class MappingForm(Form):
    """How far a control, or a control objective, covers the requirement. A mapping to the same one is replaced, and
    kept."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Any,
                 assurance: Optional[Callable[[], Any]] = None):
        super().__init__(parent, tr("Map {key} to a control", key=requirement.key), tr(
            "Your judgement of how far the control, or the control objective, covers the requirement. It does not make "
            "the requirement compliant: that is concluded on its own."))
        self.cm, self.requirement = cm, requirement
        self.control = ControlChoice(self, cm, assurance, objectives=True)
        self.kind = self.pick(tr("How"), MAPPING_KIND, "IMPLEMENTS")
        self.coverage = self.pick(tr("Covers it"), COVERAGE, "NOT_ASSESSED")
        self.why = self.words(tr("Why"), None, tr("needed when it covers it fully, in part or not at all"))
        self.review = self.pick(tr("Review"), REVIEW, "DRAFT")
        self.by = self.line(tr("Reviewed by"), me(cm))

    def save(self) -> Any:
        review = self.review.currentData()
        return self.cm.map_control(self.requirement.id, self.control.value() or {}, kind=self.kind.currentData(),
                                   coverage=self.coverage.currentData(), rationale=words_of(self.why),
                                   review=review, reviewed_by=words_of(self.by) if review == "REVIEWED" else None)


class EndMappingForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, mappings: List[Any]):
        super().__init__(parent, tr("End a mapping"), tr("The mapping is kept, marked as no longer holding."))
        self.cm = cm
        self.mapping = QComboBox()
        for m in mappings:
            self.mapping.addItem(mapping_text(m), m.id)
        self.form.addRow(tr("Mapping"), self.mapping)
        self.reason = self.line(tr("Why it no longer holds"))

    def save(self) -> Any:
        return self.cm.end_mapping(self.mapping.currentData(), words_of(self.reason) or "")


class LinkForm(Form):
    """A link to another requirement, such as what a subcontractor has promised so that we can keep our own."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Any, others: List[Any]):
        super().__init__(parent, tr("Link {key} to a requirement", key=requirement.key), tr(
            "For example to what a subcontractor has promised. The wording of both is then shown on each of them."))
        self.cm, self.requirement = cm, requirement
        self.kind = self.pick(tr("How"), LINK, "DEPENDS_ON")
        self.other = QComboBox()
        for r in others:
            self.other.addItem(f"{r.key} {r.title}", r.id)
        self.form.addRow(tr("Requirement"), self.other)

    def save(self) -> Any:
        if self.other.currentData() is None:
            raise ValueError(tr("There is no other requirement to link to."))
        return self.cm.link_requirements(self.requirement.id, self.other.currentData(), self.kind.currentData())


class UnlinkForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, links: List[Tuple[str, str]]):
        super().__init__(parent, tr("Remove a link"))
        self.cm = cm
        self.link = QComboBox()
        for link_id, name in links:
            self.link.addItem(name, link_id)
        self.form.addRow(tr("Link"), self.link)

    def save(self) -> Any:
        self.cm.unlink_requirements(self.link.currentData())
        return True


FIELD_NAMES = {"key": "Number", "title": "Title", "text": "Wording", "source": "Source", "section": "Section",
               "parent": "Under number", "kind": "Kind", "category": "Category", "priority": "Priority",
               "responsible_function": "Responsible function", "owner": "Owner", "deadline": "Deadline",
               "terms": "Limits", "fulfils": "Fulfils", "notes": "Notes",
               "deadline_days": "Days after commencement", "deadline_day_kind": "counted in"}


class ColumnsForm(Form):
    """Which sheet and columns are read, when they are not recognised or not the right ones."""

    def __init__(self, parent: Optional[QWidget], sheets: Dict[str, List[str]], sheet: Optional[str],
                 columns: Dict[str, str]):
        super().__init__(parent, tr("Choose columns"), tr("The number and the wording are needed."))
        self.save_button.setText(tr("Use"))
        self.sheets = sheets
        self.sheet = QComboBox()
        self.sheet.addItems(list(sheets))
        self.sheet.setCurrentText(sheet or "")
        self.form.addRow(tr("Sheet"), self.sheet)
        self.columns = {f: self.pick(tr(FIELD_NAMES[f]), {}) for f in imp.FIELDS}
        self._headers(columns)
        self.sheet.currentTextChanged.connect(lambda _: self._headers({}))

    def _headers(self, chosen: Dict[str, str]) -> None:
        for f, box in self.columns.items():
            box.clear()
            box.addItem(tr("Not read"), "")
            for h in self.sheets[self.sheet.currentText()]:
                box.addItem(h, h)
            box.setCurrentIndex(max(0, box.findData(chosen.get(f, ""))))

    def save(self) -> Any:
        columns = {f: box.currentData() for f, box in self.columns.items()}
        if not columns["key"] or not columns["text"]:
            raise ValueError(tr("Choose the columns with the number and the wording."))
        chosen = [h for h in columns.values() if h]
        if len(set(chosen)) < len(chosen):
            raise ValueError(tr("A column is chosen twice."))
        return self.sheet.currentText(), columns

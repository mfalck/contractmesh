"""The forms: a project, a requirement, its new wording, and what a person decides or concludes about it."""

from typing import Any, Dict, List, Optional, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QListWidget, QListWidgetItem, QWidget

from .. import import_requirements as imp
from ..service import ContractMesh
from .i18n import tr
from .widgets import (
    APPLICABILITY,
    COMPLIANCE,
    DAYS,
    EVIDENCE,
    EVIDENCE_KIND,
    KIND,
    PRIORITY,
    Form,
    button,
    day_of,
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

    def save(self) -> Any:
        name, day = words_of(self.name), day_of(self.commencement, tr("Commencement date"))
        if not name:
            raise ValueError(tr("A project needs a name."))
        if self.project:
            return self.cm.update_project(self.project.id, name=name, commencement_date=day)
        return self.cm.create_project(words_of(self.key) or "", name, commencement_date=day)


class RequirementForm(Form):
    """A new requirement, or what is recorded about one. Its wording is changed with WordingForm."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project: str, requirement: Any = None):
        r = self.requirement = requirement
        super().__init__(parent, tr("Edit {key}", key=r.key) if r else tr("New requirement"))
        self.cm, self.project = cm, project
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
        self.notes = self.words(tr("Notes"), r.notes if r else None, height=60)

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
                "deadline_day_kind": self.day_kind.currentData(), "notes": words_of(self.notes)}

    def save(self) -> Any:
        fields, r = self.fields(), self.requirement
        if r is None:
            return self.cm.create_requirement(self.project, words_of(self.key) or "", fields.pop("title"),
                                              words_of(self.text) or "", source_reference=words_of(self.source),
                                              source_section=words_of(self.section), **fields)
        if not fields["title"]:
            raise ValueError(tr("A requirement needs a title."))
        changed = {k: v for k, v in fields.items() if v != getattr(r, k)}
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
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str, requirement_id: str):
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
            expires=day_of(self.expires, tr("Expires")), requirement_ids=[self.requirement_id])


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
                                       limitations=words_of(self.limits))


class AssessmentForm(Form):
    """A person's conclusion. The evidence it rests on is ticked by hand, also when there was a conclusion before."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Any, last: Any = None):
        super().__init__(parent, tr("Assess {key}", key=requirement.key), tr(
            "Your conclusion about the current wording. Compliant and partly compliant must rest on evidence."))
        self.cm, self.requirement = cm, requirement
        self.conclusion = self.pick(tr("Conclusion"), COMPLIANCE, last.conclusion if last else "NOT_ASSESSED")
        self.why = self.words(tr("Why"))
        self.basis = QListWidget()
        self.basis.setMinimumHeight(100)
        self.form.addRow(tr("Rests on"), self.basis)
        self.form.addRow("", button(tr("Register evidence…"), self.register))
        self.limits = self.words(tr("Limitations"), height=50)
        self.by = self.line(tr("Assessed by"), me(cm))
        self.review_by = self.line(tr("Assess again by"), None, tr("a date, e.g. 2026-03-31"))
        for e in cm.evidence():
            if e.project_id in (None, requirement.project_id):
                self._offer(e)
        for c in (last.control_assessments or []) if last else []:
            self._item(tr("Control assessment: {name}", name=c.get("label") or c["id"]), ("control", c))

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
            control_assessments=self.ticked("control"), review_by=day_of(self.review_by, tr("Assess again by")))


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


FIELD_NAMES = {"key": "Number", "title": "Title", "text": "Wording", "source": "Source", "section": "Section",
               "parent": "Under number", "kind": "Kind", "category": "Category", "priority": "Priority",
               "responsible_function": "Responsible function", "owner": "Owner", "deadline": "Deadline",
               "notes": "Notes", "deadline_days": "Days after commencement", "deadline_day_kind": "counted in"}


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

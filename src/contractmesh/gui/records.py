"""The contracts, the gaps, and the plan (milestones and activities), with their forms."""

import datetime as dt
import html
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QSplitter, QVBoxLayout, QWidget

from ..models import Customer, Supplier
from ..service import ContractMesh
from . import dialogs, risks
from .base import Page, browser, heading, noted, wording
from .i18n import tr
from .widgets import (
    ACTIVITY_STATE,
    CONTRACT_STATUS,
    DAYS,
    EVIDENCE,
    GAP_KIND,
    GAP_STATE,
    PRIORITY,
    VERIFICATION,
    Form,
    Table,
    button,
    checklist,
    choice,
    day_of,
    guarded,
    label,
    listing,
    natural,
    tick,
    ticked,
    words_of,
)

GAP_COLOUR = {"OPEN": "bad", "IN_REMEDIATION": "warn", "IMPLEMENTED": "warn", "VERIFIED": "good", "CLOSED": "quiet"}
ACTIVITY_COLOUR = {"NOT_STARTED": "quiet", "PLANNED": "quiet", "IN_PROGRESS": "warn", "BLOCKED": "bad",
                   "IMPLEMENTED": "warn", "VERIFIED": "good", "CLOSED": "quiet"}


def side_with(text: Any, rows: List[List[Any]]) -> QWidget:
    """A column: the text, and below it lines of buttons."""
    side = QWidget()
    column = QVBoxLayout(side)
    column.setContentsMargins(0, 0, 0, 0)
    column.addWidget(text, 1)
    for part in rows:
        line = QHBoxLayout()
        for b in part:
            line.addWidget(b)
        line.addStretch(1)
        column.addLayout(line)
    return side


def split(*widgets: QWidget, sizes: Tuple[int, ...] = (700, 460),
          orientation: Qt.Orientation = Qt.Orientation.Horizontal) -> QSplitter:
    out = QSplitter(orientation)
    out.setChildrenCollapsible(False)
    for w in widgets:
        out.addWidget(w)
    out.setSizes(list(sizes))
    return out


def number_of(field: Any, what: str) -> Optional[int]:
    text = words_of(field)
    if text is None:
        return None
    if not text.isdecimal():
        raise ValueError(tr("{what} must be a whole number.", what=what))
    return int(text)


def changed(record: Any, fields: Dict[str, Any]) -> Dict[str, Any]:
    """Only what is different, so the audit log says what was changed."""
    return {k: v for k, v in fields.items() if v != getattr(record, k)}


def evidence_list(cm: ContractMesh, project_id: str, chosen: Sequence[str] = ()) -> Any:
    items = [(f"{e.title} ({tr(EVIDENCE[cm.evidence_state(e)])})", e.id) for e in cm.evidence()
             if e.project_id in (None, project_id)]
    return checklist(items, chosen)


class EvidenceChoice:
    """Evidence to tick, and a button to register more."""

    def __init__(self, form: Form, cm: ContractMesh, project_id: str, name: str, chosen: Sequence[str] = (),
                 requirement_id: Optional[str] = None):
        self.form, self.cm, self.project_id, self.requirement_id = form, cm, project_id, requirement_id
        self.list = evidence_list(cm, project_id, list(chosen))
        form.form.addRow(name, self.list)
        form.form.addRow("", button(tr("Register evidence…"), self.register))

    def register(self) -> None:
        new = dialogs.EvidenceForm(self.form, self.cm, self.project_id, self.requirement_id)
        if new.exec():
            e = new.result_value
            self.list.addItem(f"{e.title} ({tr(EVIDENCE[self.cm.evidence_state(e)])})")
            item = self.list.item(self.list.count() - 1)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
            item.setData(Qt.ItemDataRole.UserRole, e.id)
            tick(self.list, e.id)

    def value(self) -> List[str]:
        return ticked(self.list)


# -- contracts ------------------------------------------------------------------------------------------------

def parties(cm: ContractMesh) -> Dict[str, str]:
    """Customers and suppliers by a key of our own ("customer:<id>"), with what they are called."""
    out = {f"customer:{c.id}": tr("Customer: {name}", name=c.name) for c in cm.parties(Customer)}
    out.update({f"supplier:{s.id}": tr("Supplier: {name}", name=s.name) for s in cm.parties(Supplier)})
    return out


def party_of(contract: Any) -> Optional[str]:
    if contract is None:
        return None
    if contract.customer_id:
        return f"customer:{contract.customer_id}"
    return f"supplier:{contract.supplier_id}" if contract.supplier_id else None


class ContractForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str, contract: Any = None):
        c = self.contract = contract
        super().__init__(parent, tr("Edit {key}", key=c.key) if c else tr("New contract"), tr(
            "The contract itself stays in the approved system. Here is what requirements and deadlines refer to."))
        self.cm, self.project_id = cm, project_id
        self.key = self.line(tr("Short name"), c.key if c else None, tr("e.g. K-1"))
        self.key.setReadOnly(c is not None)
        self.name = self.line(tr("Name"), c.name if c else None)
        self.identifier = self.line(tr("The parties' number"), c.identifier if c else None)
        self.party = QComboBox()
        self.party.addItem(tr("No customer or supplier"), None)
        for key, name in parties(cm).items():
            self.party.addItem(name, key)
        self.party.setCurrentIndex(max(0, self.party.findData(party_of(c))))
        self.form.addRow(tr("With"), self.party)
        self.status = self.pick(tr("Status"), CONTRACT_STATUS, c.status if c else "DRAFT")
        self.effective = self.line(tr("In force from"), c.effective_date if c else None, tr("a date, e.g. 2026-03-31"))
        self.expires = self.line(tr("Expires"), c.expiration_date if c else None, tr("a date, e.g. 2026-03-31"))
        self.description = self.words(tr("Description"), c.description if c else None, height=60)

    def save(self) -> Any:
        party = self.party.currentData() or ":"
        kind, party_id = party.split(":", 1)
        fields = {"name": words_of(self.name) or "", "identifier": words_of(self.identifier),
                  "customer_id": party_id if kind == "customer" else None,
                  "supplier_id": party_id if kind == "supplier" else None, "status": self.status.currentData(),
                  "effective_date": day_of(self.effective, tr("In force from")),
                  "expiration_date": day_of(self.expires, tr("Expires")),
                  "description": words_of(self.description)}
        if not fields["name"]:
            raise ValueError(tr("A contract needs a name."))
        if self.contract is None:
            return self.cm.create_contract(self.project_id, words_of(self.key) or "", fields.pop("name"), **fields)
        new = changed(self.contract, fields)
        return self.cm.update_contract(self.contract.id, **new) if new else self.contract


DOCUMENT_KIND = {"MAIN": "Main contract", "APPENDIX": "Appendix", "AMENDMENT": "Amendment", "OTHER": "Other"}


class DocumentForm(Form):
    """A document of the contract: the main contract, an appendix or an amendment. Its text stays where it is kept."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, contract: Any):
        super().__init__(parent, tr("New document in {key}", key=contract.key), tr(
            "The document itself stays in the approved system. Record each version of it with New document version."))
        self.cm, self.contract = cm, contract
        self.title_ = self.line(tr("Title"))
        self.number = self.line(tr("Number"), None, tr("e.g. Appendix 7"))
        self.kind = self.pick(tr("Kind"), DOCUMENT_KIND, "APPENDIX")

    def save(self) -> Any:
        title = words_of(self.title_)
        if not title:
            raise ValueError(tr("A document needs a title."))
        return self.cm.add_document(self.contract.id, title, self.kind.currentData(), words_of(self.number))


class DocumentVersionForm(Form):
    """A version of one of the contract's documents: what it is called, when it was issued and where it is kept."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, contract: Any, documents: List[Dict[str, Any]]):
        super().__init__(parent, tr("New version of a document in {key}", key=contract.key), tr(
            "A requirement can refer to the version it was read from. The checksum shows later that the file is the "
            "same."))
        self.cm = cm
        self.document = QComboBox()
        for d in documents:
            doc = d["document"]
            self.document.addItem(" ".join(x for x in (doc.number, doc.title) if x), doc.id)
        self.form.addRow(tr("Document"), self.document)
        self.label_ = self.line(tr("Version"), None, tr("e.g. 1.0, or signed 2026-03-01"))
        self.issued = self.line(tr("Issued"), None, tr("a date, e.g. 2026-03-31"))
        self.location = self.line(tr("Where it is kept"), None, tr("e.g. the address in the document system"))
        self.sha256 = self.line(tr("SHA-256 checksum"), None, tr("64 hexadecimal digits, if you have it"))
        self.notes = self.words(tr("Notes"), None, height=50)

    def save(self) -> Any:
        if self.document.currentData() is None:
            raise ValueError(tr("Add a document first."))
        version = words_of(self.label_)
        if not version:
            raise ValueError(tr("A version needs a name."))
        return self.cm.add_document_version(
            self.document.currentData(), version, issued=day_of(self.issued, tr("Issued")),
            location=words_of(self.location), sha256=words_of(self.sha256), notes=words_of(self.notes))


class ContractsPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Contracts"), tr(
            "The contracts of the project, with whom they are made and when they are in force."))
        self.rows: List[Any] = []
        self.names: Dict[str, str] = {}
        self.new = button(tr("New contract"), self.add, primary=True)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(self.new)
        self.body.addLayout(bar)
        self.table = Table([tr("Short name"), tr("Name"), tr("Status"), tr("With"), tr("In force from"),
                            tr("Expires")])
        self.text = browser()
        self.edit_button = button(tr("Edit…"), self.edit)
        self.document_button = button(tr("Add document…"), self.add_document)
        self.version_button = button(tr("New document version…"), self.add_version)
        self.documents: List[Dict[str, Any]] = []
        self.body.addWidget(split(self.table, side_with(self.text, [
            [self.edit_button], [self.document_button, self.version_button]])), 1)
        self.count = label("", "muted")
        self.body.addWidget(self.count)
        self.table.itemSelectionChanged.connect(self.show_chosen)

    def refresh(self) -> None:
        self.rows = []
        if self.project is not None:
            ok, found = guarded(self, lambda: (self.cm.contracts(self.project.id), parties(self.cm)))
            if ok:
                self.rows, self.names = found
        today = dt.date.today()
        tints = {(i, 5): "bad" for i, c in enumerate(self.rows)
                 if c.expiration_date and c.expiration_date < today and c.status == "ACTIVE"}
        self.table.fill([[c.key, c.name, tr(CONTRACT_STATUS[c.status]), self.names.get(party_of(c) or ""),
                          c.effective_date, c.expiration_date] for c in self.rows], [c.id for c in self.rows], tints)
        self.count.setText(tr("No contracts yet.") if not self.rows else tr("{n} contracts", n=len(self.rows)))
        self.show_chosen()

    def chosen(self) -> Any:
        return next((c for c in self.rows if c.id == self.table.key()), None)

    def choose(self, record_id: str) -> None:
        self.table.choose(record_id)

    def show_chosen(self) -> None:
        c = self.chosen()
        self.documents = []
        for b in (self.edit_button, self.document_button, self.version_button):
            b.setEnabled(c is not None)
        if c is None:
            self.text.setHtml(noted(tr("Choose a contract to read it.")))
            return
        ok, found = guarded(self, lambda: (self.cm.documents(c.id), [
            r for r in self.cm.requirements(self.project.id) if r["requirement"].contract_id == c.id]))
        documents, requirements = found if ok else ([], [])
        self.documents = documents
        self.version_button.setEnabled(bool(documents))
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(f"{c.key} {c.name}")}</p>',
               listing([(tr("Status"), tr(CONTRACT_STATUS[c.status])), (tr("With"), self.names.get(party_of(c) or "")),
                        (tr("The parties' number"), c.identifier), (tr("In force from"), c.effective_date),
                        (tr("Expires"), c.expiration_date)])]
        if c.description:
            out.append(wording(c.description))
        for d in documents:
            out.append(heading(" ".join(x for x in (d["document"].number, d["document"].title) if x)))
            out.append(noted(tr(DOCUMENT_KIND[d["document"].kind])))
            for v in d["versions"]:
                out.append(wording(" · ".join(str(x) for x in (v.label, v.issued, v.location) if x)))
                if v.sha256:
                    out.append(noted(tr("SHA-256 {sum}", sum=v.sha256)))
            if not d["versions"]:
                out.append(noted(tr("No version recorded yet")))
        out.append(heading(tr("Requirements")))
        out.append(noted(tr("{n} requirements", n=len(requirements)) if requirements else tr("None yet")))
        self.text.setHtml("".join(out))

    def add(self) -> None:
        c = self.ask(ContractForm(self, self.cm, self.project.id))
        if c is not None:
            self.table.choose(c.id)

    def edit(self) -> None:
        c = self.chosen()
        if c is not None:
            self.ask(ContractForm(self, self.cm, self.project.id, c))

    def add_document(self) -> None:
        c = self.chosen()
        if c is not None and self.ask(DocumentForm(self, self.cm, c)) is not None:
            self.table.choose(c.id)

    def add_version(self) -> None:
        c = self.chosen()
        if c is not None and self.documents and \
                self.ask(DocumentVersionForm(self, self.cm, c, self.documents)) is not None:
            self.table.choose(c.id)


# -- gaps -----------------------------------------------------------------------------------------------------

class GapForm(Form):
    """A gap: what is missing, against which requirement or control, and when it is closed."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str, gap: Any = None,
                 requirement: Any = None, assurance: Optional[Callable[[], Any]] = None):
        g = self.gap = gap
        super().__init__(parent, tr("Edit {key}", key=g.key) if g else tr("New gap"), tr(
            "A gap is not a finding, and it does not move a risk's figures. Closing it needs its closure criteria "
            "and evidence that they are met."))
        self.cm, self.project_id = cm, project_id
        if g is None:
            self.key = self.line(tr("Number"), None, tr("e.g. GAP-1"))
        self.description = self.words(tr("Description"), g.description if g else None, height=60)
        self.kind = self.pick(tr("Kind"), GAP_KIND, g.kind if g else "IMPLEMENTATION")
        self.severity = self.pick(tr("Severity"), PRIORITY, g.severity if g else "MEDIUM")
        self.requirement = QComboBox()
        self.requirement.addItem(tr("None"), None)
        for r in sorted(cm.requirements(project_id), key=lambda r: natural(r["requirement"].key)):
            self.requirement.addItem(f"{r['requirement'].key} {r['requirement'].title}", r["requirement"].id)
        chosen = g.requirement_id if g else (requirement.id if requirement else None)
        self.requirement.setCurrentIndex(max(0, self.requirement.findData(chosen)))
        self.form.addRow(tr("Requirement"), self.requirement)
        self.control = dialogs.ControlChoice(self, cm, assurance, g.control if g else None, optional=True)
        self.current = self.words(tr("As it is"), g.current_state if g else None, height=50)
        self.expected = self.words(tr("As it should be"), g.expected_state if g else None, height=50)
        self.owner = self.line(tr("Owner"), g.owner if g else None)
        self.remediation = self.words(tr("Remediation"), g.remediation if g else None, height=50)
        self.target = self.line(tr("Target date"), g.target_date if g else None, tr("a date, e.g. 2026-03-31"))
        self.criteria = self.words(tr("Closure criteria"), g.closure_criteria if g else None,
                                   tr("what must be true before it is closed"), 50)

    def save(self) -> Any:
        fields = {"description": words_of(self.description) or "", "kind": self.kind.currentData(),
                  "severity": self.severity.currentData(), "requirement_id": self.requirement.currentData(),
                  "control": self.control.value(), "current_state": words_of(self.current),
                  "expected_state": words_of(self.expected), "owner": words_of(self.owner),
                  "remediation": words_of(self.remediation), "target_date": day_of(self.target, tr("Target date")),
                  "closure_criteria": words_of(self.criteria)}
        if self.gap is None:
            return self.cm.create_gap(self.project_id, words_of(self.key) or "", fields.pop("description"),
                                      fields.pop("kind"), **fields)
        new = changed(self.gap, fields)
        return self.cm.update_gap(self.gap.id, **new) if new else self.gap


class GapStateForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, gap: Any):
        super().__init__(parent, tr("Move {key} on", key=gap.key), tr(
            "Closed needs the closure criteria and evidence that they are met; verified needs evidence. A closed "
            "gap is reopened with a reason."))
        self.cm, self.gap = cm, gap
        self.state = self.pick(tr("State"), GAP_STATE, gap.state)
        self.reason = self.line(tr("Why"), None, tr("needed to reopen a closed gap"))
        self.evidence = EvidenceChoice(self, cm, gap.project_id, tr("Evidence"), gap.closure_evidence_ids or [],
                                       gap.requirement_id)

    def save(self) -> Any:
        known = set(self.gap.closure_evidence_ids or [])
        return self.cm.set_gap_state(self.gap.id, self.state.currentData(), words_of(self.reason),
                                     [e for e in self.evidence.value() if e not in known])


class GapsPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Gaps"), tr(
            "What is missing before a requirement is met, and what it takes to close it."))
        self.rows: List[Any] = []
        self.requirements: Dict[str, Any] = {}
        self.activities: List[Dict[str, Any]] = []
        self.risk_links: List[Any] = []
        self.state = choice(GAP_STATE, everything=tr("Not closed"))
        self.state.insertItem(1, tr("Any state"), "*")
        self.new = button(tr("New gap"), self.add, primary=True)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(self.state)
        bar.addWidget(self.new)
        self.body.addLayout(bar)
        self.table = Table([tr("Number"), tr("Description"), tr("Kind"), tr("Severity"), tr("State"),
                            tr("Target date"), tr("Owner")])
        self.text = browser()
        self.buttons = [button(tr("Edit…"), self.edit), button(tr("Move on…"), self.move_on),
                        button(tr("Link to a risk…"), self.link_risk)]
        self.body.addWidget(split(self.table, side_with(self.text, [self.buttons])), 1)
        self.count = label("", "muted")
        self.body.addWidget(self.count)
        self.state.currentIndexChanged.connect(self.show_rows)
        self.table.itemSelectionChanged.connect(self.show_chosen)

    def refresh(self) -> None:
        self.rows = []
        if self.project is not None:
            p = self.project.id
            ok, found = guarded(self, lambda: (self.cm.gaps(p), self.cm.requirements(p), self.cm.activities(p),
                                               self.cm.risk_links(p)))
            if ok:
                self.rows = found[0]
                self.requirements = {r["requirement"].id: r["requirement"] for r in found[1]}
                self.activities = found[2]
                self.risk_links = found[3]
        self.show_rows()

    def show_rows(self, *_: Any) -> None:
        wanted = self.state.currentData()
        shown = [g for g in self.rows if (wanted == "*" or (wanted is None and g.state != "CLOSED")
                                          or g.state == wanted)]
        shown.sort(key=lambda g: natural(g.key))
        today = dt.date.today()
        tints: Dict[Tuple[int, int], str] = {}
        for i, g in enumerate(shown):
            tints[i, 4] = GAP_COLOUR[g.state]
            if g.target_date and g.target_date < today and g.state not in ("VERIFIED", "CLOSED"):
                tints[i, 5] = "bad"
        self.table.fill([[g.key, g.description, tr(GAP_KIND[g.kind]), tr(PRIORITY[g.severity]), tr(GAP_STATE[g.state]),
                          g.target_date, g.owner] for g in shown], [g.id for g in shown], tints)
        self.count.setText(tr("No gaps yet.") if not self.rows
                           else tr("{n} of {total} gaps", n=len(shown), total=len(self.rows)))
        self.show_chosen()

    def chosen(self) -> Any:
        return next((g for g in self.rows if g.id == self.table.key()), None)

    def choose(self, record_id: str) -> None:
        self.state.setCurrentIndex(1)
        self.table.choose(record_id)

    def show_chosen(self) -> None:
        g = self.chosen()
        for b in self.buttons:
            b.setEnabled(g is not None)
        if g is None:
            self.text.setHtml(noted(tr("Choose a gap to read it.")))
            return
        evidence = {e.id: e.title for e in self.cm.evidence()}
        r = self.requirements.get(g.requirement_id or "")
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(g.key)}</p>',
               wording(g.description),
               listing([(tr("State"), tr(GAP_STATE[g.state])), (tr("Kind"), tr(GAP_KIND[g.kind])),
                        (tr("Severity"), tr(PRIORITY[g.severity])),
                        (tr("Requirement"), f"{r.key} {r.title}" if r else None),
                        (tr("Control"), dialogs.control_name(g.control)),
                        (tr("Finding"), dialogs.control_name(g.finding)), (tr("Owner"), g.owner),
                        (tr("Target date"), g.target_date), (tr("Closed on"), g.closed_on)])]
        for title, text in ((tr("As it is"), g.current_state), (tr("As it should be"), g.expected_state),
                            (tr("Remediation"), g.remediation), (tr("Closure criteria"), g.closure_criteria)):
            if text:
                out += [heading(title), wording(text)]
        if g.closure_evidence_ids:
            out += [heading(tr("Evidence")), *(wording(evidence.get(e, e)) for e in g.closure_evidence_ids)]
        linked = [x for x in self.risk_links if x.gap_id == g.id]
        if linked:
            out += [heading(tr("Risks in RiskMesh")),
                    *(wording(" · ".join(x for x in (risks.risk_name(link.risk), link.rationale) if x))
                      for link in linked)]
        doing = [a["activity"] for a in self.activities if g.id in (a["activity"].gap_ids or [])]
        if doing:
            out += [heading(tr("Activities")),
                    *(wording(f"{a.key} {a.description} ({tr(ACTIVITY_STATE[a.state])})") for a in doing)]
        self.text.setHtml("".join(out))

    def add(self) -> None:
        g = self.ask(GapForm(self, self.cm, self.project.id, assurance=self.assurance))
        if g is not None:
            self.choose(g.id)

    def edit(self) -> None:
        g = self.chosen()
        if g is not None:
            self.ask(GapForm(self, self.cm, self.project.id, g, assurance=self.assurance))

    def move_on(self) -> None:
        g = self.chosen()
        if g is not None:
            self.ask(GapStateForm(self, self.cm, g))

    def link_risk(self) -> None:
        g = self.chosen()
        if g is not None and self.ask(risks.RiskLinkForm(self, self.cm, self.project.id, self.riskmesh, gap=g)):
            self.choose(g.id)


# -- the plan: milestones and activities ----------------------------------------------------------------------

class MilestoneForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str, milestone: Any = None):
        m = self.milestone = milestone
        super().__init__(parent, tr("Edit {key}", key=m.key) if m else tr("New milestone"), tr(
            "A date, or days after the project's commencement date."))
        self.cm, self.project_id = cm, project_id
        if m is None:
            self.key = self.line(tr("Number"), None, tr("e.g. M1"))
        self.name = self.line(tr("Name"), m.name if m else None)
        self.date = self.line(tr("Date"), m.date if m else None, tr("a date, e.g. 2026-03-31"))
        self.days = self.line(tr("or days after commencement"), m.days if m else None)
        self.day_kind = self.pick(tr("counted in"), DAYS, m.day_kind if m else "CALENDAR")
        self.reached = self.line(tr("Reached on"), m.reached_on if m else None, tr("empty until it is reached"))

    def save(self) -> Any:
        date, days = day_of(self.date, tr("Date")), number_of(self.days, tr("Days after commencement"))
        if date and days is not None:
            raise ValueError(tr("Give the deadline as a date or as days after commencement, not both."))
        fields = {"name": words_of(self.name) or "", "date": date, "days": days,
                  "day_kind": self.day_kind.currentData(), "reached_on": day_of(self.reached, tr("Reached on"))}
        if not fields["name"]:
            raise ValueError(tr("A milestone needs a name."))
        if self.milestone is None:
            return self.cm.create_milestone(self.project_id, words_of(self.key) or "", fields.pop("name"), **fields)
        new = changed(self.milestone, fields)
        return self.cm.update_milestone(self.milestone.id, **new) if new else self.milestone


class ActivityForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str, activity: Any = None):
        a = self.activity = activity
        super().__init__(parent, tr("Edit {key}", key=a.key) if a else tr("New activity"), tr(
            "Something to do about one or more gaps. Done and verified are recorded apart. If one that was done gets "
            "another wording or other gaps, it must be done and verified again."))
        self.cm, self.project_id = cm, project_id
        if a is None:
            self.key = self.line(tr("Number"), None, tr("e.g. A-1"))
        self.description = self.words(tr("Description"), a.description if a else None, height=60)
        gaps = sorted(cm.gaps(project_id), key=lambda g: natural(g.key))
        self.gaps = checklist([(f"{g.key} {g.description}", g.id) for g in gaps], (a.gap_ids or []) if a else [], 70)
        self.form.addRow(tr("Gaps"), self.gaps)
        self.milestone = QComboBox()
        self.milestone.addItem(tr("None"), None)
        for m in cm.milestones(project_id):
            self.milestone.addItem(f"{m['milestone'].key} {m['milestone'].name}", m["milestone"].id)
        self.milestone.setCurrentIndex(max(0, self.milestone.findData(a.milestone_id if a else None)))
        self.form.addRow(tr("Milestone"), self.milestone)
        others = [x["activity"] for x in cm.activities(project_id) if not a or x["activity"].id != a.id]
        self.after = checklist([(f"{x.key} {x.description}", x.id) for x in others], (a.depends_on or []) if a else [],
                               60)
        self.form.addRow(tr("After"), self.after)
        self.priority = self.pick(tr("Priority"), PRIORITY, a.priority if a else "MEDIUM")
        self.owner = self.line(tr("Owner"), a.owner if a else None)
        self.start = self.line(tr("Start"), a.start_date if a else None, tr("a date, e.g. 2026-03-31"))
        self.target = self.line(tr("Deadline"), a.target_date if a else None, tr("a date, e.g. 2026-03-31"))
        self.days = self.line(tr("or days after commencement"), a.target_days if a else None)
        self.day_kind = self.pick(tr("counted in"), DAYS, a.target_day_kind if a else "CALENDAR")
        self.escalate = QCheckBox(tr("Escalate"))
        self.escalate.setChecked(bool(a and a.escalate))
        self.form.addRow("", self.escalate)

    def save(self) -> Any:
        target, days = day_of(self.target, tr("Deadline")), number_of(self.days, tr("Days after commencement"))
        if target and days is not None:
            raise ValueError(tr("Give the deadline as a date or as days after commencement, not both."))
        fields = {"description": words_of(self.description) or "", "gap_ids": ticked(self.gaps),
                  "milestone_id": self.milestone.currentData(), "depends_on": ticked(self.after),
                  "priority": self.priority.currentData(), "owner": words_of(self.owner),
                  "start_date": day_of(self.start, tr("Start")), "target_date": target, "target_days": days,
                  "target_day_kind": self.day_kind.currentData(), "escalate": self.escalate.isChecked()}
        if not fields["description"]:
            raise ValueError(tr("An activity needs a description."))
        if self.activity is None:
            return self.cm.create_activity(self.project_id, words_of(self.key) or "", fields.pop("description"),
                                           **fields)
        new = changed(self.activity, fields)
        return self.cm.update_activity(self.activity.id, **new) if new else self.activity


class ActivityStateForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, activity: Any):
        super().__init__(parent, tr("Move {key} on", key=activity.key), tr(
            "Verified and closed come after someone has verified it: use Verify."))
        self.cm, self.activity = cm, activity
        self.state = self.pick(tr("State"), {k: v for k, v in ACTIVITY_STATE.items()
                                             if k not in ("VERIFIED", "CLOSED") or activity.verification == "VERIFIED"},
                               activity.state)
        self.reason = self.line(tr("Why"), None, tr("needed when it is blocked: what blocks it"))
        self.done_by = self.line(tr("Done by"), activity.done_by or activity.owner or dialogs.me(cm),
                                 tr("someone else verifies it"))
        self.done_on = self.line(tr("Done on"), None, tr("today, if empty"))

    def save(self) -> Any:
        return self.cm.set_activity_state(self.activity.id, self.state.currentData(), words_of(self.reason),
                                          completed_on=day_of(self.done_on, tr("Done on")),
                                          done_by=words_of(self.done_by))


class VerifyForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, activity: Any):
        super().__init__(parent, tr("Verify {key}", key=activity.key), tr(
            "Someone other than the one who did it checks that it is done. Verified needs evidence."))
        self.cm, self.activity = cm, activity
        self.outcome = self.pick(tr("Result"), {k: VERIFICATION[k] for k in ("VERIFIED", "VERIFICATION_FAILED")})
        self.evidence = EvidenceChoice(self, cm, activity.project_id, tr("Evidence"), activity.evidence_ids or [])
        self.by = self.line(tr("Verified by"), dialogs.me(cm))
        self.comment = self.words(tr("Comment"), None, height=50)

    def save(self) -> Any:
        return self.cm.verify_activity(self.activity.id, self.outcome.currentData(), words_of(self.by) or "",
                                       self.evidence.value(), version=self.activity.version or 1,
                                       comment=words_of(self.comment))


class PlanPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Plan"), tr(
            "The milestones, and the activities that close the gaps. Dates counted from the commencement date "
            "follow it."))
        self.milestones: List[Dict[str, Any]] = []
        self.activities: List[Dict[str, Any]] = []
        self.gaps: Dict[str, Any] = {}
        top = QWidget()
        column = QVBoxLayout(top)
        column.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        line.addWidget(label(tr("Milestones"), name="Section"), 1)
        self.milestone_buttons = [button(tr("Edit…"), self.edit_milestone)]
        for b in (button(tr("New milestone"), self.add_milestone), *self.milestone_buttons):
            line.addWidget(b)
        column.addLayout(line)
        self.milestone_table = Table([tr("Number"), tr("Name"), tr("Date"), tr("Reached on")])
        column.addWidget(self.milestone_table, 1)
        bottom = QWidget()
        column = QVBoxLayout(bottom)
        column.setContentsMargins(0, 0, 0, 0)
        line = QHBoxLayout()
        line.addWidget(label(tr("Activities"), name="Section"), 1)
        line.addWidget(button(tr("New activity"), self.add_activity, primary=True))
        column.addLayout(line)
        self.table = Table([tr("Number"), tr("Description"), tr("State"), tr("Deadline"), tr("Owner"),
                            tr("Verification")])
        self.text = browser()
        self.buttons = [button(tr("Edit…"), self.edit_activity), button(tr("Move on…"), self.move_on),
                        button(tr("Verify…"), self.verify)]
        column.addWidget(split(self.table, side_with(self.text, [self.buttons])), 1)
        self.body.addWidget(split(top, bottom, sizes=(220, 480), orientation=Qt.Orientation.Vertical), 1)
        self.milestone_table.itemSelectionChanged.connect(self.show_buttons)
        self.table.itemSelectionChanged.connect(self.show_chosen)
        self.milestone_table.doubleClicked.connect(self.edit_milestone)

    def refresh(self) -> None:
        self.milestones, self.activities = [], []
        if self.project is not None:
            ok, found = guarded(self, lambda: (self.cm.milestones(self.project.id),
                                               self.cm.activities(self.project.id), self.cm.gaps(self.project.id)))
            if ok:
                self.milestones, self.activities = found[0], found[1]
                self.gaps = {g.id: g for g in found[2]}
        undated = tr("no commencement date")
        self.milestone_table.fill(
            [[m["milestone"].key, m["milestone"].name,
              m["due"] or (undated if m["milestone"].days is not None else None), m["milestone"].reached_on]
             for m in self.milestones], [m["milestone"].id for m in self.milestones],
            {(i, 2): "bad" for i, m in enumerate(self.milestones) if m["overdue"]})
        rows = sorted(self.activities, key=lambda a: natural(a["activity"].key))
        tints: Dict[Tuple[int, int], str] = {}
        for i, x in enumerate(rows):
            tints[i, 2] = ACTIVITY_COLOUR[x["activity"].state]
            if x["overdue"]:
                tints[i, 3] = "bad"
        self.table.fill([[x["activity"].key, x["activity"].description, tr(ACTIVITY_STATE[x["activity"].state]),
                          x["due"] or (undated if x["undated"] else None), x["activity"].owner,
                          tr(VERIFICATION[x["activity"].verification])] for x in rows],
                        [x["activity"].id for x in rows], tints)
        self.show_buttons()
        self.show_chosen()

    def show_buttons(self) -> None:
        for b in self.milestone_buttons:
            b.setEnabled(self.milestone() is not None)

    def milestone(self) -> Any:
        return next((m["milestone"] for m in self.milestones if m["milestone"].id == self.milestone_table.key()), None)

    def chosen(self) -> Optional[Dict[str, Any]]:
        return next((a for a in self.activities if a["activity"].id == self.table.key()), None)

    def choose(self, record_id: str) -> None:
        if not self.table.choose(record_id):
            self.milestone_table.choose(record_id)

    def show_chosen(self) -> None:
        x = self.chosen()
        for b in self.buttons:
            b.setEnabled(x is not None)
        if x is None:
            self.text.setHtml(noted(tr("Choose an activity to read it.")))
            return
        a = x["activity"]
        self.buttons[2].setEnabled(a.state in ("IMPLEMENTED", "VERIFIED"))
        milestone = next((m["milestone"] for m in self.milestones if m["milestone"].id == a.milestone_id), None)
        after = {y["activity"].id: y["activity"] for y in self.activities}
        days = (tr("{n} {kind} after commencement", n=a.target_days, kind=tr(DAYS[a.target_day_kind]))
                if a.target_days is not None else None)
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(a.key)}</p>', wording(a.description),
               listing([(tr("State"), tr(ACTIVITY_STATE[a.state])), (tr("Priority"), tr(PRIORITY[a.priority])),
                        (tr("Owner"), a.owner), (tr("Start"), a.start_date),
                        (tr("Deadline"), " · ".join(str(v) for v in (x["due"], days) if v)),
                        (tr("Milestone"), f"{milestone.key} {milestone.name}" if milestone else None),
                        (tr("Version"), a.version or 1), (tr("Done by"), a.done_by),
                        (tr("Done on"), a.completed_on), (tr("Verification"), tr(VERIFICATION[a.verification])),
                        (tr("Verified by"), " · ".join(str(v) for v in (a.verified_by, a.verified_on) if v)),
                        (tr("Blocked by"), a.blocked_reason)])]
        if a.escalate:
            out.append(noted(tr("To escalate"), "#b45309"))
        gaps = [self.gaps[g] for g in a.gap_ids or [] if g in self.gaps]
        if gaps:
            out += [heading(tr("Gaps")), *(wording(f"{g.key} {g.description}") for g in gaps)]
        if a.depends_on:
            out += [heading(tr("After")), *(wording(f"{after[d].key} {after[d].description}") for d in a.depends_on
                                            if d in after)]
        for d in reversed(self.cm.activity_decisions(a.id)):
            out += [heading(tr("{result}: version {n}", result=tr(VERIFICATION[d.result]), n=d.version)),
                    noted(f"{d.decided_by}, {d.decided_on}"), wording(d.comment or "")]
            if d.version != a.version:
                out += [noted(tr("It said then:")), wording(d.description)]
        self.text.setHtml("".join(out))

    def add_milestone(self) -> None:
        m = self.ask(MilestoneForm(self, self.cm, self.project.id))
        if m is not None:
            self.milestone_table.choose(m.id)

    def edit_milestone(self, *_: Any) -> None:
        m = self.milestone()
        if m is not None:
            self.ask(MilestoneForm(self, self.cm, self.project.id, m))

    def add_activity(self) -> None:
        a = self.ask(ActivityForm(self, self.cm, self.project.id))
        if a is not None:
            self.table.choose(a.id)

    def edit_activity(self) -> None:
        x = self.chosen()
        if x is not None:
            self.ask(ActivityForm(self, self.cm, self.project.id, x["activity"]))

    def move_on(self) -> None:
        x = self.chosen()
        if x is not None:
            self.ask(ActivityStateForm(self, self.cm, x["activity"]))

    def verify(self) -> None:
        x = self.chosen()
        if x is not None:
            self.ask(VerifyForm(self, self.cm, x["activity"]))

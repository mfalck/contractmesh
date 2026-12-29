"""The pages: the requirements, what needs attention, and requirements from a workbook. Contracts, gaps and the
plan are in records.py."""

import datetime as dt
import html
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from coremesh.files import read_at_most
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from .. import import_requirements as imp
from ..assurance import OBJECTIVE, attention
from ..service import ContractMesh
from ..subcontractors import OF_NOTE
from . import dialogs, records, risks
from .base import Page, browser, heading, noted, wording
from .evidence import EvidencePage
from .i18n import tr, tr_message
from .parties import PartiesPage
from .subcontractors import SubcontractorsPage, comparison_text, limit_text
from .widgets import (
    APPLICABILITY,
    COLOUR,
    COMPLIANCE,
    DAYS,
    EVIDENCE,
    KIND,
    LINK,
    LINK_BACK,
    PRIORITY,
    Table,
    button,
    choice,
    guarded,
    label,
    listing,
    natural,
    words_of,
)

# -- requirements ---------------------------------------------------------------------------------------------

class RequirementsPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Requirements"), tr(
            "What the contract asks for, and what has been concluded about it."))
        self.rows: List[Dict[str, Any]] = []
        self.shown: Optional[Dict[str, Any]] = None
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search number, title, wording and owner"))
        self.search.setClearButtonEnabled(True)
        self.compliance = choice(COMPLIANCE, everything=tr("Any conclusion"))
        self.applies = choice(APPLICABILITY, everything=tr("Any applicability"))
        self.new = button(tr("New requirement"), self.add, primary=True)
        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        for w in (self.compliance, self.applies, self.new):
            bar.addWidget(w)
        self.body.addLayout(bar)
        self.count = label("", "muted")
        self.table = Table([tr("Number"), tr("Title"), tr("Conclusion"), tr("Deadline"), tr("Applies?"), tr("Owner"),
                            tr("Priority")])
        self.text = browser()
        self.buttons = [button(name, slot) for name, slot in (
            (tr("Assess…"), self.assess), (tr("Does it apply?…"), self.decide), (tr("Note…"), self.note),
            (tr("New wording…"), self.revise), (tr("Edit…"), self.edit))]
        self.buttons += [button(name, slot) for name, slot in (
            (tr("Map to a control…"), self.map), (tr("End a mapping…"), self.unmap), (tr("New gap…"), self.new_gap),
            (tr("Link to a requirement…"), self.link), (tr("Remove a link…"), self.unlink),
            (tr("Link to a risk…"), self.link_risk))]
        self.answer = button(tr("Answer question…"), self.answer_question)
        side = QWidget()
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 0, 0, 0)
        column.addWidget(self.text, 1)
        for part in (self.buttons[:3], [*self.buttons[3:5], self.answer], self.buttons[5:8], self.buttons[8:]):
            line = QHBoxLayout()
            for b in part:
                line.addWidget(b)
            line.addStretch(1)
            column.addLayout(line)
        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.addWidget(self.table)
        split.addWidget(side)
        split.setSizes([700, 460])
        self.body.addWidget(split, 1)
        self.body.addWidget(self.count)
        self.search.textChanged.connect(self.show_rows)
        self.compliance.currentIndexChanged.connect(self.show_rows)
        self.applies.currentIndexChanged.connect(self.show_rows)
        self.table.itemSelectionChanged.connect(self.show_chosen)
        QShortcut(QKeySequence.StandardKey.Find, self, self.search.setFocus)

    def refresh(self) -> None:
        self.rows = []
        if self.project is not None:
            ok, rows = guarded(self, lambda: self.cm.requirements(self.project.id))
            self.rows = sorted(rows, key=lambda r: natural(r["requirement"].key)) if ok else []
        self.show_rows()

    def show_rows(self, *_: Any) -> None:
        words = self.search.text().casefold().split()
        out: List[Dict[str, Any]] = []
        tints: Dict[Tuple[int, int], str] = {}
        today = dt.date.today()
        for r in self.rows:
            q = r["requirement"]
            text = f"{q.key} {q.title} {r['version'].text} {q.owner or ''}".casefold()
            if (all(w in text for w in words)
                    and self.compliance.currentData() in (None, r["compliance"])
                    and self.applies.currentData() in (None, r["applicability"])):
                tints[len(out), 2] = COLOUR[r["compliance"]]
                if r["deadline"] and r["deadline"] < today and r["compliance"] not in ("COMPLIANT", "NOT_APPLICABLE"):
                    tints[len(out), 3] = "bad"
                out.append(r)
        self.table.fill([[r["requirement"].key, r["requirement"].title,
                          tr(COMPLIANCE[r["compliance"]]) + (" · " + tr("to review") if r["needs_review"] else ""),
                          r["deadline"] or (tr("no commencement date") if r["requirement"].deadline_days is not None
                                            else None),
                          tr(APPLICABILITY[r["applicability"]]),
                          r["requirement"].owner, tr(PRIORITY[r["requirement"].priority])] for r in out],
                        [r["requirement"].id for r in out], tints)
        self.count.setText(tr("No requirements yet. Read them from Excel, or add one.") if not self.rows
                           else tr("{n} of {total} requirements", n=len(out), total=len(self.rows)))
        self.show_chosen()

    def choose(self, requirement_id: str) -> None:
        """Shows one requirement, whatever was filtered before."""
        self.search.clear()
        self.compliance.setCurrentIndex(0)
        self.applies.setCurrentIndex(0)
        self.table.choose(requirement_id)

    def show_chosen(self) -> None:
        key = self.table.key()
        self.shown = None
        if key is not None:
            ok, found = guarded(self, lambda: (self.cm.requirement(key), {e.id: e for e in self.cm.evidence()}))
            if ok:
                self.shown = found[0]
                row = next(r for r in self.rows if r["requirement"].id == key)
                self.text.setHtml(self.describe(found[0], row, found[1]))
        if self.shown is None:
            self.text.setHtml(noted(tr("Choose a requirement to read it.")))
        for b in self.buttons:
            b.setEnabled(self.shown is not None)
        self.buttons[6].setEnabled(bool(self.shown and any(not m.ended for m in self.shown["mappings"])))
        self.buttons[9].setEnabled(bool(self.links()))
        self.answer.setVisible(self.question() is not None)

    def links(self) -> List[Tuple[str, str, Dict[str, Any]]]:
        """Each link of the requirement that is shown: its id, how it is linked, and the row of the other one."""
        rows, out = {x["requirement"].id: x for x in self.rows}, []
        for x in self.shown["links"] if self.shown else []:
            first = x.from_id == self.shown["requirement"].id if self.shown else False
            other = rows.get(x.to_id if first else x.from_id)
            if other is not None:
                out.append((x.id, tr((LINK if first else LINK_BACK)[x.kind]), other))
        return sorted(out, key=lambda x: (x[1], natural(x[2]["requirement"].key)))

    def question(self) -> Any:
        notes = self.shown["notes"] if self.shown else []
        return next((n for n in notes if n.kind == "QUESTION" and not n.answer), None)

    def describe(self, d: Dict[str, Any], row: Dict[str, Any], evidence: Dict[str, Any]) -> str:
        r, v = d["requirement"], d["versions"][-1]
        numbers = {x.id: x.number for x in d["versions"]}

        def on(x: Any) -> str:
            n = numbers[x.version_id]
            return "" if n == v.number else " · " + tr("on version {n}, not the current", n=n)
        days = None
        if r.deadline is None and r.deadline_days is not None:
            days = tr("{n} {kind} after commencement", n=r.deadline_days, kind=tr(DAYS[r.deadline_day_kind]))
        parent = next((x["requirement"].key for x in self.rows if x["requirement"].id == r.parent_id), None)
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(f"{r.key} {r.title}")}</p>']
        if row["newer_source"]:
            out.append(noted(tr("The document it comes from has a newer version: {label}", label=row["newer_source"]),
                             "#b45309"))
        if row["needs_review"]:
            out.append(noted(tr("To review: {why}", why=tr_message(row["needs_review"])), "#b45309"))
        out += [heading(tr("Wording, version {n}", n=v.number)), wording(v.text), listing([
            (tr("Source"), " · ".join(x for x in (v.source_reference, v.source_section) if x)),
            (tr("Kind"), tr(KIND[r.kind])), (tr("Under number"), parent), (tr("Category"), r.category),
            (tr("Responsible function"), r.responsible_function),
            (tr("Deadline"), " · ".join(str(x) for x in (row["deadline"], days) if x)),
            *((t["what"], limit_text(t)) for t in r.terms or []), (tr("Notes"), r.notes)])]
        if r.terms and r.terms_version != v.number:
            out.append(noted(tr("The figures are from an earlier wording. Read them again under Edit."), "#b45309"))
        a = d["applicability"][-1] if d["applicability"] else None
        out += [heading(tr("Does it apply?")), noted(tr(APPLICABILITY[row["applicability"]]), "#111827")]
        if a:
            out += [wording(a.justification or ""), noted(f"{a.decided_by}, {a.decided_on}{on(a)}")]
        c = row["assessment"]
        out += [heading(tr("Conclusion")), noted(tr(COMPLIANCE[row["compliance"]]), "#111827")]
        if c:
            basis = [evidence[i].title for i in c.evidence_ids or [] if i in evidence]
            basis += [str(x.get("label") or x["id"]) for x in c.control_assessments or []]
            out += [wording(c.rationale), listing([
                (tr("Rests on"), ", ".join(basis)), (tr("Limitations"), c.limitations),
                (tr("Assess again by"), c.review_by)]),
                    noted(f"{c.assessed_by}, {c.assessed_on}{on(c)}")]
        for n in d["notes"]:
            if not n.superseded:
                out += [heading(tr("Question") if n.kind == "QUESTION" else tr("Interpretation")), wording(n.text)]
                if n.answer:
                    out += [wording(tr("Answer: {text}", text=n.answer)), noted(f"{n.answered_by}, {n.answered_on}")]
                elif n.kind == "QUESTION":
                    out.append(noted(tr("Not answered"), "#b45309"))
                if on(n):
                    out.append(noted(on(n).strip(" ·")))
        for _, how, other in self.links():
            out += [heading(f"{how} {other['requirement'].key} {other['requirement'].title}"),
                    wording(other["version"].text), noted(" · ".join(str(x) for x in (
                        tr(COMPLIANCE[other["compliance"]]), other["deadline"]) if x))]
        maps = [m for m in d["mappings"] if not m.ended]
        snapshots = {x.target_id: x for x in self.cm.control_snapshots()} if maps else {}
        for m in maps:
            snap = snapshots.get(m.control["id"])
            if snap is not None and snap.status and snap.status.get("type") == OBJECTIVE:
                out += [heading(tr("Control objective {name}", name=dialogs.control_name(m.control))),
                        wording(snap.status["statement"]), listing(dialogs.objective_lines(snap.status)),
                        *(noted(tr_message(w), "#b45309") for w in attention(snap.status)
                          if not w.startswith("the conclusion on the objective:")),
                        noted(tr("As read from AssuranceMesh {when}", when=f"{snap.fetched_at:%Y-%m-%d}")
                              if snap.found else tr_message("it is no longer in AssuranceMesh"))]
        for title, names in ((tr("Controls and objectives"), [dialogs.mapping_text(m) for m in maps]),
                             (tr("Gaps"), [f"{g.key} {g.description}" for g in d["gaps"] if g.state != "CLOSED"]),
                             (tr("Risks"), [x.risk.get("label") or x.risk["id"] for x in d["risks"]])):
            if names:
                out += [heading(title), *(wording(str(n)) for n in names)]
        if len(d["versions"]) > 1 or len(d["assessments"]) > 1:
            out.append(heading(tr("Earlier")))
        for x in reversed(d["assessments"][:-1]):
            out.append(noted(f"{x.assessed_on} {tr(COMPLIANCE[x.conclusion])} ({x.assessed_by}): {x.rationale}"))
        for x in reversed(d["versions"][:-1]):
            out += [noted(tr("Version {n}", n=x.number)), wording(x.text)]
        return "".join(out)

    def add(self) -> None:
        r = self.ask(dialogs.RequirementForm(self, self.cm, self.project.id))
        if r is not None:
            self.choose(r.id)

    def edit(self) -> None:
        if self.shown:
            self.ask(dialogs.RequirementForm(self, self.cm, self.project.id, self.shown["requirement"]))

    def revise(self) -> None:
        if self.shown:
            self.ask(dialogs.WordingForm(self, self.cm, self.shown["requirement"], self.shown["versions"][-1]))

    def decide(self) -> None:
        if self.shown:
            last = self.shown["applicability"][-1] if self.shown["applicability"] else None
            self.ask(dialogs.ApplicabilityForm(self, self.cm, self.shown["requirement"], last))

    def assess(self) -> None:
        if self.shown:
            last = self.shown["assessments"][-1] if self.shown["assessments"] else None
            form = dialogs.AssessmentForm(self, self.cm, self.shown["requirement"], last, self.shown["mappings"],
                                          self.assurance)
            self.ask(form)

    def note(self) -> None:
        if self.shown:
            self.ask(dialogs.NoteForm(self, self.cm, self.shown["requirement"]))

    def link_risk(self) -> None:
        if self.shown:
            r = self.shown["requirement"]
            if self.ask(risks.RiskLinkForm(self, self.cm, self.project.id, self.riskmesh, requirement=r)):
                self.choose(r.id)

    def map(self) -> None:
        if self.shown:
            self.ask(dialogs.MappingForm(self, self.cm, self.shown["requirement"], self.assurance))

    def unmap(self) -> None:
        if self.shown:
            self.ask(dialogs.EndMappingForm(self, self.cm, [m for m in self.shown["mappings"] if not m.ended]))

    def link(self) -> None:
        if self.shown:
            r = self.shown["requirement"]
            self.ask(dialogs.LinkForm(self, self.cm, r, [
                x["requirement"] for x in self.rows if x["requirement"].id != r.id]))

    def unlink(self) -> None:
        self.ask(dialogs.UnlinkForm(self, self.cm, [
            (i, f"{how} {x['requirement'].key} {x['requirement'].title}") for i, how, x in self.links()]))

    def new_gap(self) -> None:
        if self.shown:
            gap = self.ask(records.GapForm(self, self.cm, self.project.id, requirement=self.shown["requirement"],
                                           assurance=self.assurance))
            if gap is not None:
                self.open_record.emit("gap", gap.id)

    def answer_question(self) -> None:
        question = self.question()
        if question is not None:
            self.ask(dialogs.AnswerForm(self, self.cm, question))


# -- what needs attention ----------------------------------------------------------------------------------

# (in the dashboard, what it is called, the field with its date, whether it is late or wrong and not only to be done)
ATTENTION: Tuple[Tuple[str, str, str, bool], ...] = (
    ("deadlines_passed", "Deadline passed", "deadline", True),
    ("milestones_passed", "Milestone passed", "due", True),
    ("gaps_past_target", "Gap past its target date", "target_date", True),
    ("activities_overdue", "Activity overdue", "due", True),
    ("reviews_overdue", "To be assessed again", "review_by", True),
    ("evidence_expired", "Evidence expired", "expires", True),
    ("escalate", "Activity to escalate", "", True),
    ("activities_blocked", "Activity blocked", "", True),
    ("deadlines_soon", "Deadline soon", "deadline", False),
    ("milestones_soon", "Milestone soon", "due", False),
    ("evidence_expiring", "Evidence expires soon", "expires", False),
    ("to_review", "Something it rests on changed", "", False),
    ("source_superseded", "From an earlier version of the document", "", False),
    ("subcontractor_looser", "Subcontractor's limit looser than ours", "", True),
    ("not_passed_on", "Not passed on to the subcontractor", "", False),
    ("subcontractor_unclear", "Subcontractor's limit cannot be compared", "", False),
    ("subcontractor_ends_first", "Subcontractor's contract ends first", "until", False),
    ("supplier_dates_differ", "Two end dates for the same supplier", "", False),
    ("assessed_on_an_older_version", "Concluded on an earlier wording", "", False),
    ("concluded_on_weak_evidence", "Concluded on weak evidence", "", False),
    ("evidence_corrected", "Evidence corrected after its review", "", False),
    ("evidence_insufficient", "Evidence not sufficient", "", False),
    ("evidence_not_reviewed", "Evidence not reviewed", "", False),
    ("controls_to_review", "Control or objective to look at", "", False),
    ("risks_to_reassess", "Risk to reassess in RiskMesh", "", False),
    ("activities_soon", "Activity due soon", "due", False),
    ("gaps_soon", "Gap due soon", "target_date", False),
    ("activities_not_verified", "Activity done, not verified", "", False),
    ("undated_deadlines", "Deadline without a commencement date", "", False),
    ("undated_milestones", "Milestone without a date", "", False),
    ("not_assessed", "Not assessed", "", False),
    ("without_owner", "Without an owner", "", False),
    ("without_evidence", "Without evidence", "", False),
    ("without_control", "Without a control or objective", "", False),
)


class AttentionPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Needs attention"), tr(
            "Deadlines, and what must be looked at again. Double-click a row to open it, or evidence to review it."))
        self.board: Dict[str, Any] = {}
        self.within = QComboBox()
        for n in (30, 90, 180):
            self.within.addItem(tr("Soon is within {n} days", n=n), n)
        self.summary = label()
        bar = QHBoxLayout()
        bar.addWidget(self.summary, 1)
        bar.addWidget(self.within)
        self.body.addLayout(bar)
        self.kinds = Table([tr("What"), tr("Count")], stretch=0)
        self.items = Table([tr("Number"), tr("Title"), tr("Date"), tr("Why")])
        split = QSplitter()
        split.setChildrenCollapsible(False)
        split.addWidget(self.kinds)
        split.addWidget(self.items)
        split.setSizes([360, 800])
        self.body.addWidget(split, 1)
        self.within.currentIndexChanged.connect(self.refresh)
        self.kinds.itemSelectionChanged.connect(self.show_items)
        self.items.doubleClicked.connect(self.open_item)
        QShortcut(QKeySequence(Qt.Key.Key_Return), self.items, self.open_item,
                  context=Qt.ShortcutContext.WidgetShortcut)

    def refresh(self, *_: Any) -> None:
        self.board = {}
        if self.project is not None:
            ok, found = guarded(self, self._read)
            self.board = found if ok else {}
        b = self.board
        rows = [(key, name, late) for key, name, _, late in ATTENTION if b.get(key)]
        self.kinds.fill([[tr(name), len(b[key])] for key, name, _ in rows], [key for key, _, _ in rows],
                        {(i, 1): "bad" for i, (_, _, late) in enumerate(rows) if late})
        if not b:
            self.summary.setText("")
        elif not b["requirements"]:
            self.summary.setText(tr("The project has no requirements yet."))
        else:
            self.summary.setText(tr("{n} requirements: ", n=b["requirements"]) + " · ".join(
                f"{tr(name)} {b['compliance'][key]}" for key, name in COMPLIANCE.items() if key in b["compliance"]))
        if self.kinds.key() is None and rows:
            self.kinds.setCurrentCell(0, 0)
        self.show_items()

    def _read(self) -> Dict[str, Any]:
        board = self.cm.dashboard(self.project.id, self.within.currentData())
        names = {g.id: g.description for g in self.cm.gaps(self.project.id)}
        names.update({a["activity"].id: a["activity"].description for a in self.cm.activities(self.project.id)})
        self.names = names
        return board

    def show_items(self) -> None:
        chosen = self.kinds.key()
        entry = next((x for x in ATTENTION if x[0] == chosen), None)
        rows = self.board.get(entry[0], []) if entry else []
        date = entry[2] if entry else ""
        rows = sorted(rows, key=lambda x: (str(x[date]) if date else "", natural(x.get("key") or "")))
        self.items.fill([[x.get("key"), self._name(x), x.get(date) if date else None, self._why(x)] for x in rows],
                        rows)

    def _name(self, x: Dict[str, Any]) -> str:
        risk = x.get("risk") or {}
        return str(x.get("title") or x.get("name") or x.get("label") or risk.get("label")
                   or self.names.get(x.get("id", "")) or risk.get("id") or x.get("id") or "")

    @staticmethod
    def _why(x: Dict[str, Any]) -> str:
        if "evidence" in x:
            return ", ".join(sorted({tr(EVIDENCE[state]) for state in x["evidence"].values()}))
        why = x.get("why") or ""
        if "comparisons" in x:                          # a requirement and a subcontractor
            said = [comparison_text(c) for c in x["comparisons"] if c["result"] in OF_NOTE]
            return "; ".join([x["supplier"], *said, *(tr_message(w) for w in why[len(said):])])
        if "/activities/" in x.get("href", ""):         # someone's own words
            return str(why)
        if x.get("requirements"):
            why = [tr("requirement {keys}", keys=", ".join(r["key"] for r in x["requirements"])), *why]
        return "; ".join(tr_message(w) for w in why) if isinstance(why, list) else tr_message(str(why))

    def open_item(self, *_: Any) -> None:
        item = self.items.key()
        where = (item or {}).get("href", "")
        places = (("/requirements/", "requirement"), ("/gaps/", "gap"), ("/activities/", "activity"),
                  ("/milestones/", "milestone"))
        kind = next((k for part, k in places if part in where), None)
        if kind:
            self.open_record.emit(kind, item["id"])
        elif item and item.get("requirements"):         # a control: the first requirement that is mapped to it
            self.open_record.emit("requirement", item["requirements"][0]["id"])
        elif "/evidence/" in where:
            ok, found = guarded(self, lambda: next((e for e in self.cm.evidence() if e.id == item["id"]), None))
            if ok and found is not None:
                self.ask(dialogs.EvidenceReviewForm(self, self.cm, found))


# -- from a workbook ----------------------------------------------------------------------------------------

ACTIONS = {"create": "New", "change": "Changed", "same": "As before", "skip": "Left out", "error": "Cannot be used"}


class ImportPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("From Excel"), tr(
            "Reads requirements from a workbook. You see what every row becomes before anything is stored."))
        self.content: Optional[bytes] = None
        self.filename = ""
        self.sheet: Optional[imp.Sheet] = None
        self.items: List[imp.Item] = []
        self.file = label(tr("No file chosen"), "muted")
        self.pick = button(tr("Choose file…"), self.choose_file, primary=True)
        self.columns = button(tr("Choose columns…"), self.choose_columns)
        bar = QHBoxLayout()
        for w in (self.pick, self.columns):
            bar.addWidget(w)
        bar.addWidget(self.file, 1)
        self.body.addLayout(bar)
        form = QFormLayout()
        self.source = QLineEdit()
        self.source.setPlaceholderText(tr("e.g. Appendix 7, version 1.2"))
        self.contract = QComboBox()
        self.kind = choice(KIND, "CONTRACTUAL")
        form.addRow(tr("Source"), self.source)
        form.addRow(tr("Contract"), self.contract)
        form.addRow(tr("Kind"), self.kind)
        self.body.addLayout(form)
        self.read_from = label("", "muted")
        self.body.addWidget(self.read_from)
        self.table = Table([tr("Row"), tr("What happens"), tr("Number"), tr("Title"), tr("Look at")], stretch=3)
        self.detail = browser()
        split = QSplitter(Qt.Orientation.Vertical)
        split.setChildrenCollapsible(False)
        split.addWidget(self.table)
        split.addWidget(self.detail)
        split.setSizes([420, 150])
        self.body.addWidget(split, 1)
        self.update_changed = QCheckBox()
        self.skip_errors = QCheckBox()
        self.reason = QLineEdit()
        self.reason.setPlaceholderText(tr("Why they change, e.g. Version 1.3 of Appendix 7"))
        self.summary = label()
        self.store_button = button(tr("Store"), self.store, primary=True)
        line = QHBoxLayout()
        line.addWidget(self.update_changed)
        line.addWidget(self.reason, 1)
        self.body.addLayout(line)
        self.body.addWidget(self.skip_errors)
        end = QHBoxLayout()
        end.addWidget(self.summary, 1)
        end.addWidget(self.store_button)
        self.body.addLayout(end)
        self.source.editingFinished.connect(self.preview)
        self.contract.activated.connect(self.preview)
        self.kind.activated.connect(self.preview)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.update_changed.toggled.connect(self.show_choices)
        self.skip_errors.toggled.connect(self.show_choices)
        self.reason.textChanged.connect(self.show_choices)

    def show_project(self, project: Any) -> None:
        if self.project is not None and (project is None or project.id != self.project.id):
            self.forget()                    # a preview belongs to one project
        super().show_project(project)

    def forget(self) -> None:
        self.content, self.sheet, self.items = None, None, []
        self.file.setText(tr("No file chosen"))
        self.reason.clear()

    def refresh(self) -> None:
        chosen = self.contract.currentData()
        self.contract.clear()
        self.contract.addItem(tr("Not chosen"), None)
        if self.project is not None:
            ok, contracts = guarded(self, lambda: self.cm.contracts(self.project.id))
            for c in contracts if ok else []:
                self.contract.addItem(f"{c.key} {c.name}", c.key)
        self.contract.setCurrentIndex(max(0, self.contract.findData(chosen)))
        self.preview()

    def choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Choose file…"), "", tr("Excel workbooks") + " (*.xlsx *.xlsm)")
        if path:
            self.open_file(path)

    def open_file(self, path: str) -> None:
        ok, content = guarded(self, lambda: read_at_most(path, imp.MAX_BYTES, "The workbook"))
        if not ok:
            return
        self.forget()
        self.content, self.filename = content, path
        self.file.setText(Path(path).name)
        self.read_sheet()

    def read_sheet(self, sheet: Optional[str] = None, columns: Optional[Dict[str, str]] = None) -> None:
        content = self.content
        if content is None:
            return
        ok, found = guarded(self, lambda: imp.read(content, self.filename, sheet, columns))
        self.sheet = found if ok else None
        self.update_changed.setChecked(False)
        self.skip_errors.setChecked(False)
        self.preview()

    def choose_columns(self) -> None:
        content = self.content
        if content is None:
            return
        ok, sheets = guarded(self, lambda: imp.headers(content))
        if ok:
            form = dialogs.ColumnsForm(self, sheets, self.sheet.name if self.sheet else None,
                                       self.sheet.columns if self.sheet else {})
            if form.exec():
                self.read_sheet(*form.result_value)

    def options(self) -> Dict[str, Any]:
        return {"source": words_of(self.source), "contract": self.contract.currentData(),
                "kind": self.kind.currentData()}

    def preview(self, *_: Any) -> None:
        sheet, self.items = self.sheet, []
        if sheet is not None and self.project is not None:
            ok, items = guarded(self, lambda: imp.plan(self.cm, self.project.id, sheet, **self.options()))
            self.items = items if ok else []
        self.columns.setEnabled(self.content is not None)
        self.read_from.setText("")
        if sheet is not None:
            text = tr("Sheet {sheet}, headers in row {row}. Read: {columns}.", sheet=sheet.name, row=sheet.header_row,
                      columns=", ".join(f"{tr(dialogs.FIELD_NAMES[f])} ({h})" for f, h in sheet.columns.items()))
            if sheet.unused:
                text += " " + tr("Not read: {columns}.", columns=", ".join(sheet.unused))
            self.read_from.setText(text)
        colour = {"error": "bad", "change": "warn", "create": "good", "skip": "quiet", "same": "quiet"}
        self.table.fill([[i.row, tr(ACTIONS[i.action]), i.key, i.title, "; ".join(self.remarks(i))]
                         for i in self.items], [i.row for i in self.items],
                        {(n, 1): colour[i.action] for n, i in enumerate(self.items)})
        self.show_detail()
        self.show_choices()

    @staticmethod
    def remarks(i: imp.Item) -> List[str]:
        changes = [tr("changes: {fields}", fields=", ".join(tr(dialogs.FIELD_NAMES[f]) for f in i.changes))
                   ] if i.changes else []
        return [*(tr_message(x) for x in (*i.problems, *i.warnings)), *changes]

    def show_detail(self) -> None:
        item = next((i for i in self.items if i.row == self.table.key()), None)
        if item is None:
            self.detail.setHtml(noted(tr("Choose a row to see all of it.")) if self.items else "")
            return
        out = [noted(tr_message(x), "#b45309") for x in (*item.problems, *item.warnings)]
        for f, (old, new) in item.changes.items():
            out += [heading(tr(dialogs.FIELD_NAMES[f])), noted(tr("Before: {value}", value=self.shown(f, old))),
                    wording(tr("Now: {value}", value=self.shown(f, new)))]
        if not item.changes and item.fields.get("text"):
            out += [heading(tr("Wording")), wording(item.fields["text"])]
            if item.fields.get("terms"):
                out += [heading(tr(dialogs.FIELD_NAMES["terms"])), wording(self.shown("terms", item.fields["terms"]))]
            if item.links:
                out += [heading(tr(dialogs.FIELD_NAMES["fulfils"])), wording(self.shown("fulfils", item.links))]
        self.detail.setHtml("".join(out))

    @staticmethod
    def shown(f: str, value: Any) -> str:
        names = {"kind": KIND, "priority": PRIORITY, "deadline_day_kind": DAYS}.get(f)
        if value is None or value == []:
            return tr("nothing")
        if f == "fulfils":
            return ", ".join(value)
        if f == "terms":
            return "\n".join(f"{t['what']}: {limit_text(t)}" for t in value)
        return tr(names[value]) if names else str(value)

    def counts(self) -> Dict[str, int]:
        return {a: sum(1 for i in self.items if i.action == a) for a in ACTIONS}

    def show_choices(self, *_: Any) -> None:
        n = self.counts()
        self.update_changed.setVisible(n["change"] > 0)
        self.update_changed.setText(tr("Also store the {n} changed", n=n["change"]))
        self.reason.setVisible(n["change"] > 0 and self.update_changed.isChecked())
        self.skip_errors.setVisible(n["error"] > 0)
        self.skip_errors.setText(tr("Leave out the {n} rows that cannot be used", n=n["error"]))
        update = n["change"] > 0 and self.update_changed.isChecked()
        self.summary.setText(tr("{create} new, {change} changed, {same} as before, {skip} without wording, {error} "
                                "that cannot be used", **n) if self.items else "")
        self.store_button.setEnabled(bool((n["create"] or update) and (not n["error"] or self.skip_errors.isChecked())
                                          and (not update or words_of(self.reason))))

    def store(self) -> None:
        sheet = self.sheet
        if sheet is None:
            return
        update = self.update_changed.isVisibleTo(self) and self.update_changed.isChecked()
        skip = self.skip_errors.isVisibleTo(self) and self.skip_errors.isChecked()
        ok, result = guarded(self, lambda: imp.apply(self.cm, self.project.id, sheet, update=update,
                                                     reason=words_of(self.reason) if update else None,
                                                     skip_errors=skip, **self.options()))
        if ok:
            self.update_changed.setChecked(False)
            self.skip_errors.setChecked(False)
            self.changed.emit()
            self.preview()
            self.summary.setText(tr("Stored: {created} new, {changed} changed, {new_versions} with a new wording, "
                                    "{linked} links. {left_out} rows were left out.", **result))


PAGES: Tuple[Tuple[str, Callable[[ContractMesh], Page]], ...] = (
    ("Needs attention", AttentionPage), ("Requirements", RequirementsPage), ("Contracts", records.ContractsPage),
    ("Gaps", records.GapsPage), ("Plan", records.PlanPage), ("From Excel", ImportPage),
    ("Risk analysis", risks.AnalysisPage), ("Evidence", EvidencePage), ("Suppliers and customers", PartiesPage),
    ("Subcontractors", SubcontractorsPage))

# where a record is opened: the page's place in PAGES
OPENS = {"requirement": 1, "contract": 2, "gap": 3, "milestone": 4, "activity": 4}

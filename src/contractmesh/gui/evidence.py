"""Evidence: where the documents are kept, every review of them, and what was corrected."""

import html
from typing import Any, Dict, List, Optional

from PySide6.QtWidgets import QHBoxLayout, QWidget

from ..models import Service
from ..service import ContractMesh
from . import dialogs
from .base import Page, browser, heading, noted, wording
from .i18n import tr
from .records import changed, side_with, split
from .widgets import (
    EVIDENCE,
    EVIDENCE_KIND,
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
    ticked,
    words_of,
)

COLOUR = {"REGISTERED": "warn", "REVIEWED": "", "SUFFICIENT": "good", "INSUFFICIENT": "bad", "EXPIRED": "bad"}
CORRECTED = {"title": "Title", "reference": "Where it is kept", "kind": "Kind", "source": "Issued by",
             "period_start": "Covers from", "period_end": "Covers to", "scope": "What it covers", "expires": "Expires",
             "requirement_ids": "Requirements", "service_ids": "Services", "controls": "Controls"}


def period(start: Any, end: Any) -> str:
    return f"{start or ''} – {end or ''}" if start or end else ""


class EvidenceCorrectionForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, evidence: Any, requirements: Dict[str, Any]):
        """`requirements`: those of the project shown, by id. Others the evidence is for stay as they are."""
        e = self.evidence = evidence
        super().__init__(parent, tr("Correct evidence"), tr(
            "For what was registered wrongly. What it was is kept, with who corrected it and why. New evidence, e.g. "
            "for the next period, is registered on its own."))
        self.cm = cm
        self.title = self.line(tr("Title"), e.title)
        self.reference = self.line(tr("Where it is kept"), e.reference)
        self.kind = self.pick(tr("Kind"), EVIDENCE_KIND, e.kind)
        self.source = self.line(tr("Issued by"), e.source)
        self.start = self.line(tr("Covers from"), e.period_start)
        self.end = self.line(tr("Covers to"), e.period_end)
        self.scope = self.words(tr("What it covers"), e.scope, height=50)
        self.expires = self.line(tr("Expires"), e.expires)
        rows = sorted(requirements.values(), key=lambda r: natural(r.key))
        self.requirements = checklist([(f"{r.key} {r.title}", r.id) for r in rows], e.requirement_ids or [])
        self.form.addRow(tr("Requirements"), self.requirements)
        self.others = [i for i in e.requirement_ids or [] if i not in requirements]
        self.reason = self.line(tr("Why it is corrected"))

    def save(self) -> Any:
        fields = {"title": words_of(self.title), "reference": words_of(self.reference),
                  "kind": self.kind.currentData(), "source": words_of(self.source),
                  "period_start": day_of(self.start, tr("Covers from")),
                  "period_end": day_of(self.end, tr("Covers to")), "scope": words_of(self.scope),
                  "expires": day_of(self.expires, tr("Expires"))}
        new = changed(self.evidence, fields)
        chosen = [*self.others, *ticked(self.requirements)]
        if set(chosen) != set(self.evidence.requirement_ids or []):
            new["requirement_ids"] = chosen
        return self.cm.correct_evidence(self.evidence.id, words_of(self.reason) or "", **new)


class EvidencePage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Evidence"), tr(
            "Where the documents are kept, and whether someone has found them good enough."))
        self.rows: List[Any] = []
        self.requirements: Dict[str, Any] = {}
        self.names: Dict[str, str] = {}
        self.state = choice(EVIDENCE, everything=tr("Any state"))
        self.new = button(tr("Register evidence"), self.add, primary=True)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(self.state)
        bar.addWidget(self.new)
        self.body.addLayout(bar)
        self.table = Table([tr("State"), tr("Title"), tr("Kind"), tr("Period"), tr("Expires"), tr("Requirements")])
        self.text = browser()
        self.buttons = [button(tr("Review…"), self.review), button(tr("Correct…"), self.correct)]
        self.body.addWidget(split(self.table, side_with(self.text, [self.buttons])), 1)
        self.count = label("", "muted")
        self.body.addWidget(self.count)
        self.state.currentIndexChanged.connect(self.show_rows)
        self.table.itemSelectionChanged.connect(self.show_chosen)

    def refresh(self) -> None:
        self.rows = []
        if self.project is not None:
            ok, found = guarded(self, self._read)
            if ok:
                self.rows = found
        self.show_rows()

    def _read(self) -> List[Any]:
        """The project's evidence, and what is shared between projects."""
        self.requirements = {r["requirement"].id: r["requirement"] for r in self.cm.requirements(self.project.id)}
        self.names = {x.id: x.name for x in self.cm.parties(Service)}
        return [e for e in self.cm.evidence() if e.project_id in (None, self.project.id)]

    def keys(self, ids: Any) -> str:
        known = [self.requirements[i].key for i in ids or [] if i in self.requirements]
        others = len(ids or []) - len(known)
        return ", ".join([*sorted(known, key=natural), *([tr("{n} in other projects", n=others)] if others else [])])

    def show_rows(self, *_: Any) -> None:
        wanted = self.state.currentData()
        shown = [e for e in self.rows if wanted in (None, self.cm.evidence_state(e))]
        cells, tints = [], {}
        for i, e in enumerate(shown):
            state = self.cm.evidence_state(e)
            again = e.corrected_since_review
            cells.append([tr(EVIDENCE[state]) + (" · " + tr("look again") if again else ""), e.title,
                          tr(EVIDENCE_KIND[e.kind]), period(e.period_start, e.period_end), e.expires,
                          self.keys(e.requirement_ids)])
            colour = "warn" if again and state != "EXPIRED" else COLOUR[state]
            if colour:
                tints[i, 0] = colour
        self.table.fill(cells, [e.id for e in shown], tints)
        self.count.setText(tr("No evidence yet. The proof that controls ran is in AssuranceMesh.") if not self.rows
                           else tr("{n} of {total} registered", n=len(shown), total=len(self.rows)))
        self.show_chosen()

    def chosen(self) -> Any:
        return next((e for e in self.rows if e.id == self.table.key()), None)

    def choose(self, record_id: str) -> None:
        self.state.setCurrentIndex(0)
        self.table.choose(record_id)

    def show_chosen(self) -> None:
        e = self.chosen()
        for b in self.buttons:
            b.setEnabled(e is not None)
        if e is None:
            self.text.setHtml(noted(tr("Choose evidence to read it.")))
            return
        ok, found = guarded(self, lambda: self.cm.evidence_history(e.id))
        self.text.setHtml(self.describe(found) if ok else "")

    def describe(self, found: Dict[str, Any]) -> str:
        e = found["evidence"]
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(e.title)}</p>',
               noted(tr(EVIDENCE[self.cm.evidence_state(e)]), "#111827")]
        if e.corrected_since_review:
            out.append(noted(tr("Corrected after its review: review it again."), "#b45309"))
        out.append(listing([
            (tr("Where it is kept"), e.reference), (tr("Kind"), tr(EVIDENCE_KIND[e.kind])), (tr("Issued by"), e.source),
            (tr("Period"), period(e.period_start, e.period_end)), (tr("What it covers"), e.scope),
            (tr("Expires"), e.expires), (tr("Limitations"), e.limitations),
            (tr("Requirements"), self.keys(e.requirement_ids))]))
        if found["reviews"]:
            out.append(heading(tr("Reviews")))
        for r in reversed(found["reviews"]):
            then = r.looked_at                      # what it was, where it has been corrected since
            dates = period(then["period_start"], then["period_end"])
            out += [noted(tr(EVIDENCE[r.state]), "#111827"), listing([
                (tr("Limitations"), r.limitations),
                (tr("Looked at"), then["reference"] if then["reference"] != e.reference else None),
                (tr("Period then"), dates if dates != period(e.period_start, e.period_end) else None)]),
                noted(f"{r.reviewed_by}, {r.reviewed_on}")]
        if found["corrections"]:
            out.append(heading(tr("Corrections")))
        for c in reversed(found["corrections"]):
            out += [listing([(tr(CORRECTED[name]), f"{self.value(name, old)} → {self.value(name, new)}")
                             for name, (old, new) in c.changes.items()]),
                    wording(c.reason), noted(f"{c.corrected_by}, {c.created_at.date()}")]
        return "".join(out)

    def value(self, name: str, value: Any) -> str:
        if name == "kind":
            value = tr(EVIDENCE_KIND[value])
        elif name == "requirement_ids":
            value = self.keys(value)
        elif name == "service_ids":
            value = ", ".join(self.names.get(i, i) for i in value)
        elif name == "controls":
            value = ", ".join(dialogs.control_name(x) or "" for x in value)
        return str(value or tr("nothing"))

    def add(self) -> None:
        e = self.ask(dialogs.EvidenceForm(self, self.cm, self.project.id))
        if e is not None:
            self.choose(e.id)

    def review(self) -> None:
        e = self.chosen()
        if e is not None:
            self.ask(dialogs.EvidenceReviewForm(self, self.cm, e))

    def correct(self) -> None:
        e = self.chosen()
        if e is not None:
            self.ask(EvidenceCorrectionForm(self, self.cm, e, self.requirements))

"""Per subcontractor: which of our customers' requirements are passed on to it, and whether its limits are enough."""

import datetime as dt
import html
from typing import Any, Dict, List, Optional

from PySide6.QtWidgets import QWidget

from ..service import ContractMesh
from .base import Page, browser, heading, noted, wording
from .dialogs import me
from .i18n import tr, tr_message
from .parties import TIER, shown
from .records import side_with, split
from .widgets import LIMIT, UNIT, Form, Table, button, guarded, label, listing, natural, words_of

STATE = {"LOOSER": "Looser than ours", "NOT_PASSED_ON": "Not passed on", "UNCLEAR": "Cannot be compared",
         "NO_FIGURES": "Passed on, no figures", "NO_MARGIN": "Same as ours, no margin",
         "PASSED_ON": "Passed on, with margin", "NOT_NEEDED": "Need not be passed on"}
TINT = {"LOOSER": "bad", "NOT_PASSED_ON": "bad", "UNCLEAR": "warn", "NO_MARGIN": "warn", "PASSED_ON": "good",
        "NO_FIGURES": "quiet", "NOT_NEEDED": "quiet"}


def limit_text(t: Optional[Dict[str, Any]]) -> str:
    if t is None:
        return tr("no figure")
    unit = tr(UNIT[t["unit"]])
    return f"{tr(LIMIT[t['comparison']])} {shown(t['value'])}{'' if unit == '%' else ' '}{unit}"


def comparison_text(c: Dict[str, Any]) -> str:
    return tr("{what}: ours is {ours}, theirs is {theirs}", what=c["what"], ours=limit_text(c["ours"]),
              theirs=limit_text(c["theirs"]))


class NotNeededForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, requirement: Dict[str, Any],
                 supplier: Dict[str, Any]):
        super().__init__(parent, tr("{key} need not be passed on", key=requirement["key"]), tr(
            "For a requirement that only concerns us, and not {name}.", name=supplier["name"]))
        self.cm, self.requirement, self.supplier = cm, requirement, supplier
        self.reason = self.words(tr("Reason"))
        self.by = self.line(tr("Decided by"), me(cm))

    def save(self) -> Any:
        return self.cm.need_not_pass_on(self.requirement["id"], self.supplier["id"], words_of(self.reason) or "",
                                        words_of(self.by) or "")


class SubcontractorsPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Subcontractors"), tr(
            "What the customers require, and what each subcontractor has promised us. A requirement is passed on when "
            "it is linked to one in a contract with the subcontractor that is in force."))
        self.found: Dict[str, Any] = {"suppliers": [], "not_known_whom_it_concerns": []}
        self.suppliers = Table([tr("Subcontractor"), tr("Looser"), tr("Not passed on"), tr("Cannot be compared"),
                                tr("Contract until")], stretch=0)
        self.rows = Table([tr("Number"), tr("Title"), tr("State"), tr("Theirs")])
        self.about = label()
        self.text = browser()
        self.open_button = button(tr("Open the requirement"), self.open_chosen)
        self.not_needed = button(tr("Need not be passed on…"), self.decide)
        self.needed = button(tr("Must be passed on after all"), self.take_back)
        self.suppliers.setMaximumHeight(150)
        self.body.addWidget(self.suppliers)
        self.body.addWidget(self.about)
        self.body.addWidget(split(self.rows, side_with(self.text, [[self.open_button, self.not_needed,
                                                                   self.needed]]), sizes=(800, 400)), 1)
        self.unknown = label("", "muted")
        self.body.addWidget(self.unknown)
        self.suppliers.itemSelectionChanged.connect(self.show_supplier)
        self.rows.itemSelectionChanged.connect(self.show_chosen)
        self.rows.doubleClicked.connect(self.open_chosen)

    def refresh(self) -> None:
        self.found = {"suppliers": [], "not_known_whom_it_concerns": []}
        if self.project is not None:
            ok, found = guarded(self, lambda: self.cm.subcontractors(self.project.id))
            self.found = found if ok else self.found
        rows, tints = [], {}
        for n, x in enumerate(self.found["suppliers"]):
            c = x["counts"]
            until = x["until"] or (tr("no end date") if x["in_force"] else tr("none in force"))
            rows.append([x["supplier"]["name"], c["LOOSER"], c["NOT_PASSED_ON"], c["UNCLEAR"], until])
            for column, bad in ((1, c["LOOSER"]), (2, c["NOT_PASSED_ON"]), (4, not x["in_force"])):
                if bad:
                    tints[n, column] = "bad"
            for column, look in ((3, c["UNCLEAR"]), (4, x["in_force"] and x["ends_before"])):
                if look:
                    tints[n, column] = "warn"
        self.suppliers.fill(rows, [x["supplier"]["id"] for x in self.found["suppliers"]], tints)
        if self.suppliers.key() is None and rows:
            self.suppliers.setCurrentCell(0, 0)
        unknown = [x["key"] for x in self.found["not_known_whom_it_concerns"]]
        self.unknown.setText(tr("{n} requirements name neither a service nor a supplier, so it is not known whom they "
                                "concern: {keys}", n=len(unknown), keys=", ".join(sorted(unknown, key=natural)[:12])
                                + (" …" if len(unknown) > 12 else "")) if unknown else "")
        self.show_supplier()

    def supplier(self) -> Optional[Dict[str, Any]]:
        key = self.suppliers.key()
        return next((x for x in self.found["suppliers"] if x["supplier"]["id"] == key), None)

    def show_supplier(self) -> None:
        x = self.supplier()
        rows: List[Dict[str, Any]] = []
        if x is not None:
            order = list(STATE)
            rows = sorted(x["requirements"], key=lambda r: (order.index(r["state"]), natural(r["key"])))
        self.rows.fill([[r["key"], r["title"], tr(STATE[r["state"]]), ", ".join(q["key"] for q in r["passed_on_to"])]
                        for r in rows], [r["id"] for r in rows],
                       {(n, 2): TINT[r["state"]] for n, r in enumerate(rows)})
        self.about.setText(self._about(x) if x else tr(
            "No subcontractors in the project yet. Record a contract with one, or the services that use it."))
        if self.rows.key() is None and rows:
            self.rows.setCurrentCell(0, 0)
        self.show_chosen()

    @staticmethod
    def _about(x: Dict[str, Any]) -> str:
        parts = [tr("Importance: {tier}", tier=tr(TIER[x["supplier"]["tier"]])),
                 tr("There is an exit plan") if x["exit_plan"] else tr("No exit plan")]
        if x["next_review"]:
            late = x["next_review"] < dt.date.today()
            parts.append(tr("Review overdue since {date}" if late else "Next review {date}", date=x["next_review"]))
        if x["subcontractors"]:
            parts.append(tr("Its own subcontractors: {names}", names=", ".join(n["name"] for n in x["subcontractors"])))
        if x["ends_before"]:
            parts.append(tr("The contract ends before {keys}", keys=", ".join(c["key"] for c in x["ends_before"])))
        return " · ".join(parts)

    def chosen(self) -> Optional[Dict[str, Any]]:
        x, key = self.supplier(), self.rows.key()
        return next((r for r in x["requirements"] if r["id"] == key), None) if x else None

    def show_chosen(self) -> None:
        r = self.chosen()
        self.open_button.setEnabled(r is not None)
        self.not_needed.setVisible(r is None or r["state"] != "NOT_NEEDED")
        self.not_needed.setEnabled(r is not None and r["state"] == "NOT_PASSED_ON")
        self.needed.setVisible(r is not None and r["state"] == "NOT_NEEDED")
        if r is None:
            self.text.setHtml(noted(tr("Choose a requirement to read it.")))
            return
        ok, texts = guarded(self, lambda: [self.cm.requirement(i)["versions"][-1].text
                                           for i in [r["id"], *(q["id"] for q in r["passed_on_to"])]])
        if not ok:
            return
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(r["key"] + " " + r["title"])}</p>',
               noted(tr(STATE[r["state"]]), "#111827"), *(noted(tr_message(w), "#b45309") for w in r["why"])]
        if r["comparisons"]:
            out += [heading(tr("Limits")), listing([(c["what"], tr(
                "ours is {ours}, theirs is {theirs}", ours=limit_text(c["ours"]), theirs=limit_text(c["theirs"])))
                for c in r["comparisons"]])]
        if r["not_needed"]:
            n = r["not_needed"]
            out += [wording(n["reason"]), noted(f"{n['decided_by']}, {n['decided_on']}")]
        out += [heading(tr("What we have promised")), wording(texts[0])]
        for q, text in zip(r["passed_on_to"], texts[1:], strict=True):
            out += [heading(f"{tr('What they have promised us')}: {q['key']} {q['title']}"), wording(text)]
        self.text.setHtml("".join(out))

    def open_chosen(self, *_: Any) -> None:
        r = self.chosen()
        if r is not None:
            self.open_record.emit("requirement", r["id"])

    def decide(self) -> None:
        r, x = self.chosen(), self.supplier()
        if r is not None and x is not None:
            self.ask(NotNeededForm(self, self.cm, r, x["supplier"]))

    def take_back(self) -> None:
        r, x = self.chosen(), self.supplier()
        if r is not None and x is not None:
            ok, _ = guarded(self, lambda: self.cm.must_pass_on(r["id"], x["supplier"]["id"]))
            if ok:
                self.changed.emit()

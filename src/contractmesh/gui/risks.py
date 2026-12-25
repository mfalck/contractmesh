"""Risks in RiskMesh: linking a gap or requirement to one, and asking RiskMesh for an analysis. A risk is chosen by
its name from RiskMesh's own list; nobody types an id."""

import html
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from coremesh.errors import DomainError
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QWidget

from ..adapters import Unavailable
from ..service import ContractMesh
from .base import Page, browser, heading, noted, wording
from .i18n import tr, tr_message
from .widgets import Form, Table, button, checklist, guarded, label, listing, natural, show_error, ticked, words_of

ANALYSIS_STATE = {"PREPARED": "Prepared", "SENT": "Sent", "ANSWERED": "Answered", "FAILED": "Not sent"}
ANALYSIS_COLOUR = {"PREPARED": "quiet", "SENT": "warn", "ANSWERED": "good", "FAILED": "bad"}
NOT_SET_UP = ("RiskMesh is not set up here, so only the risks already linked here can be chosen. Set "
              "CONTRACTMESH_RISKMESH_URL to RiskMesh's address (and CONTRACTMESH_RISKMESH_TOKEN if it asks for one), "
              "and open the program again.")


def risk_name(risk: Optional[Dict[str, Any]]) -> Optional[str]:
    return None if risk is None else str(risk.get("label") or risk["id"])


def known_risks(cm: ContractMesh, project_id: str) -> List[Dict[str, Any]]:
    """The risks in RiskMesh that the project already refers to, as references."""
    found = {x.risk["id"]: x.risk for x in cm.risk_links(project_id)}
    for r in cm.analysis_requests(project_id):
        for x in r.risks or []:
            found.setdefault(x["id"], x)
    return list(found.values())


def risk_choices(cm: ContractMesh, project_id: str, riskmesh: Optional[Callable[[], Any]]
                 ) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """The risks a person can choose, by name: RiskMesh's own list, and those already used here. With them, what to
    do when RiskMesh could not be asked, or None."""
    found = {r["id"]: r for r in known_risks(cm, project_id)}
    problem = None
    if riskmesh is None:
        problem = tr(NOT_SET_UP)
    else:
        try:
            adapter = riskmesh()
            if adapter is None:
                raise Unavailable("RiskMesh is not set up.")
            for r in adapter.list_risks():
                found[r["id"]] = {"app": "riskmesh", "type": "risk", "id": r["id"], "label": r.get("name")}
        except (Unavailable, DomainError, ValueError, OSError) as e:
            problem = tr("RiskMesh did not answer, so only the risks already linked here can be chosen. Start "
                         "RiskMesh, or check its address, and try again. ({why})", why=tr_message(str(e)))
    return sorted(found.values(), key=lambda r: natural(risk_name(r) or "")), problem


class RiskChoice:
    """One risk, chosen by its name."""

    def __init__(self, form: Form, cm: ContractMesh, project_id: str, riskmesh: Optional[Callable[[], Any]]):
        self.known, self.problem = risk_choices(cm, project_id, riskmesh)
        self.box = QComboBox()
        for r in self.known:
            self.box.addItem(risk_name(r) or "", r["id"])
        form.form.addRow(tr("Risk"), self.box)
        if self.problem:
            self.note = label(self.problem, "warning")
            form.form.addRow("", self.note)

    def value(self) -> Dict[str, Any]:
        chosen = self.box.currentData()
        if chosen is None:
            raise ValueError(self.problem or tr("Choose a risk."))
        return dict(next(r for r in self.known if r["id"] == chosen))


class RiskLinkForm(Form):
    """Says that a gap or requirement may give rise to a risk in RiskMesh."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str,
                 riskmesh: Optional[Callable[[], Any]], gap: Any = None, requirement: Any = None):
        what = gap or requirement
        super().__init__(parent, tr("Link {key} to a risk", key=what.key), tr(
            "Says that this may give rise to a risk in RiskMesh. A gap is not a risk by itself, and the link moves "
            "no figure."))
        self.cm, self.gap, self.requirement = cm, gap, requirement
        self.risk = RiskChoice(self, cm, project_id, riskmesh)
        self.why = self.words(tr("Why"), None, tr("how it may give rise to the risk"), 60)

    def save(self) -> Any:
        return self.cm.link_risk(self.risk.value(), gap_id=self.gap.id if self.gap else None,
                                 requirement_id=self.requirement.id if self.requirement else None,
                                 rationale=words_of(self.why))


class AnalysisForm(Form):
    """A question for RiskMesh, about risks chosen by name and the gaps behind them. It is kept until it is sent."""

    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, project_id: str,
                 riskmesh: Optional[Callable[[], Any]], gap_ids: Sequence[str] = ()):
        super().__init__(parent, tr("New analysis request"), tr(
            "What you want RiskMesh to work out. The last known status of the controls behind the gaps and risks is "
            "kept with the request. It is kept here until you send it."))
        self.cm, self.project_id = cm, project_id
        self.question = self.words(tr("Question"), None, tr("e.g. what does a year's loss of customer data cost?"), 60)
        self.known, self.problem = risk_choices(cm, project_id, riskmesh)
        self.risks = checklist([(risk_name(r) or "", r["id"]) for r in self.known], (), 110)
        self.form.addRow(tr("Risks"), self.risks)
        if self.problem:
            self.note = label(self.problem, "warning")
            self.form.addRow("", self.note)
        gaps = sorted(cm.gaps(project_id), key=lambda g: natural(g.key))
        self.gaps = checklist([(f"{g.key} {g.description}", g.id) for g in gaps], list(gap_ids), 80)
        self.form.addRow(tr("Gaps"), self.gaps)

    def save(self) -> Any:
        chosen = set(ticked(self.risks))
        if not chosen:
            raise ValueError(self.problem or tr("Choose the risks to ask about."))
        risks = [dict(r) for r in self.known if r["id"] in chosen]
        return self.cm.prepare_analysis(self.project_id, words_of(self.question) or "", risks=risks,
                                        gap_ids=ticked(self.gaps))


FIGURE_NAMES = (("mean", "Expected loss"), ("p95", "95th percentile"), ("p99", "99th percentile"),
                ("prob_any_loss", "Chance of any loss"))


def figure(value: Any, currency: Optional[str]) -> str:
    if value is None:
        return ""
    return f"{float(value):,.0f} {currency or ''}".strip()


def minute(when: Any) -> Optional[str]:
    return when.strftime("%Y-%m-%d %H:%M") if when else None


class AnalysisPage(Page):
    """The requests for a risk analysis in RiskMesh, and the answers as they came."""

    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Risk analysis"), tr(
            "Questions for RiskMesh about the risks the gaps may give rise to. RiskMesh calculates; the answer is kept "
            "here as it came."))
        self.rows: List[Any] = []
        self.gap_names: Dict[str, str] = {}
        self.new = button(tr("New analysis request…"), self.add, primary=True)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(self.new)
        self.body.addLayout(bar)
        self.table = Table([tr("Asked on"), tr("Question"), tr("Risks"), tr("State"), tr("Answered on")])
        self.text = browser()
        self.send_button = button(tr("Send to RiskMesh"), self.send)
        self.fetch_button = button(tr("Fetch the answer"), self.fetch)
        from .records import side_with, split
        self.body.addWidget(split(self.table, side_with(self.text, [[self.send_button, self.fetch_button]])), 1)
        self.count = label("", "muted")
        self.body.addWidget(self.count)
        self.table.itemSelectionChanged.connect(self.show_chosen)

    def refresh(self) -> None:
        self.rows = []
        if self.project is not None:
            p = self.project.id
            ok, found = guarded(self, lambda: (self.cm.analysis_requests(p), self.cm.gaps(p)))
            if ok:
                self.rows = list(reversed(found[0]))
                self.gap_names = {g.id: f"{g.key} {g.description}" for g in found[1]}
        tints = {(i, 3): ANALYSIS_COLOUR[r.state] for i, r in enumerate(self.rows)}
        self.table.fill([[r.created_at.date() if r.created_at else None, r.question,
                          ", ".join(risk_name(x) or "" for x in r.risks or []), tr(ANALYSIS_STATE[r.state]),
                          r.answered_at.date() if r.answered_at else None] for r in self.rows],
                        [r.id for r in self.rows], tints)
        self.count.setText(tr("No analysis requests yet.") if not self.rows
                           else tr("{n} analysis requests", n=len(self.rows)))
        self.show_chosen()

    def chosen(self) -> Any:
        return next((r for r in self.rows if r.id == self.table.key()), None)

    def choose(self, record_id: str) -> None:
        self.table.choose(record_id)

    def show_chosen(self) -> None:
        r = self.chosen()
        self.send_button.setEnabled(r is not None and r.state in ("PREPARED", "FAILED"))
        self.fetch_button.setEnabled(r is not None and r.state == "SENT")
        if r is None:
            self.text.setHtml(noted(tr("Choose a request to read it.")))
            return
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(r.question)}</p>',
               listing([(tr("State"), tr(ANALYSIS_STATE[r.state])), (tr("Sent"), minute(r.sent_at)),
                        (tr("Answered on"), minute(r.answered_at)), (tr("RiskMesh's run"), r.remote_id)])]
        if r.error:
            out.append(noted(tr_message(r.error), "#b91c1c"))
        out += [heading(tr("Risks")), *(wording(risk_name(x) or "") for x in r.risks or [])]
        if r.gap_ids:
            out += [heading(tr("Gaps")), *(wording(self.gap_names.get(g, g)) for g in r.gap_ids)]
        if r.control_status:
            out += [heading(tr("Controls, as last read")),
                    *(noted(str(c.get("label") or c["id"])) for c in r.control_status)]
        result = r.result or {}
        if result:
            out.append(heading(tr("Answer")))
            if result.get("invented"):
                out.append(noted(tr("Invented: from a stand-in for RiskMesh, not a calculation."), "#b45309"))
            out.append(listing([(tr("Method"), result.get("method")), (tr("Version"), result.get("version")),
                                (tr("Run"), result.get("run_number")),
                                (tr("Calculated"), result.get("calculated_at"))]))
            for x in result.get("risks") or []:
                out += [heading(str(x.get("name") or x.get("id"))), listing(
                    [(tr(name), figure(x.get(key), result.get("currency")) if key != "prob_any_loss"
                      else (f"{float(x[key]):.0%}" if x.get(key) is not None else None))
                     for key, name in FIGURE_NAMES])]
            missing = result.get("not_in_riskmesh") or []
            if missing:
                out.append(noted(tr("Not in RiskMesh: {ids}", ids=", ".join(missing)), "#b45309"))
        self.text.setHtml("".join(out))

    def adapter(self) -> Any:
        """RiskMesh's adapter, or None after saying how to set it up."""
        made = None
        if self.riskmesh is not None:
            ok, made = guarded(self, self.riskmesh)
            if not ok:
                return None
        if made is None:
            show_error(self, ValueError(tr("RiskMesh is not set up here, so the request is kept and not sent. Set "
                                           "CONTRACTMESH_RISKMESH_URL to RiskMesh's address (and "
                                           "CONTRACTMESH_RISKMESH_TOKEN if it asks for one), and open the program "
                                           "again.")))
        return made

    def add(self) -> None:
        r = self.ask(AnalysisForm(self, self.cm, self.project.id, self.riskmesh))
        if r is not None:
            self.choose(r.id)

    def send(self) -> None:
        r, adapter = self.chosen(), None
        if r is not None:
            adapter = self.adapter()
        if adapter is None:
            return
        ok, sent = guarded(self, lambda: self.cm.send_analysis(r.id, adapter))
        self.changed.emit()
        self.choose(r.id)
        if ok and sent.state == "FAILED":
            show_error(self, ValueError(tr("RiskMesh did not take the request, so it is kept to send again. ({why})",
                                           why=tr_message(sent.error or ""))))

    def fetch(self) -> None:
        r, adapter = self.chosen(), None
        if r is not None:
            adapter = self.adapter()
        if adapter is None:
            return
        ok, got = guarded(self, lambda: self.cm.fetch_analysis(r.id, adapter))
        self.changed.emit()
        self.choose(r.id)
        if ok and got.state == "SENT":
            why = tr_message(got.error) if got.error else tr("RiskMesh has not answered yet.")
            show_error(self, ValueError(tr("There is no answer yet. ({why})", why=why)))

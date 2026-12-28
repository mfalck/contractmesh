"""Suppliers with their exit plans, services, customers, and what is agreed with a customer about services. They belong
to no project. RiskMesh reads them with `riskmesh sync`."""

import datetime as dt
import html
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QScrollArea, QWidget

from ..models import Agreement, Contract, Customer, Service, Supplier
from ..service import ContractMesh
from . import i18n
from .base import Page, browser, heading, noted, wording
from .i18n import tr
from .records import changed, side_with, split
from .widgets import Form, Table, button, checklist, choice, day_of, guarded, label, listing, ticked, words_of

TIER = {"CRITICAL": "Critical", "IMPORTANT": "Important", "STANDARD": "Standard"}
CRITICALITY = {"CRITICAL": "Critical", "HIGH": "High", "MEDIUM": "Medium", "LOW": "Low"}
REGULATION = {"DORA": "DORA", "NIS2_ESSENTIAL": "NIS2, essential", "NIS2_IMPORTANT": "NIS2, important", "CER": "CER",
              "GDPR": "GDPR", "OTHER": "Another regulation"}
KINDS: Dict[str, Any] = {"Suppliers": Supplier, "Services": Service, "Customers": Customer,
                         "Agreements with customers": Agreement}
NEW = {Supplier: "New supplier", Service: "New service", Customer: "New customer", Agreement: "New agreement"}
DATE, LIST = "a date, e.g. 2026-03-31", "separated by commas"

# Each field: its name, what it is called, what kind of value it has, and a hint
FIELDS: Dict[Any, Tuple[Tuple[str, str, str, str], ...]] = {
    Supplier: (
        ("name", "Name", "line", ""), ("tier", "Importance", "tier", ""), ("owner", "Owner", "line", ""),
        ("country", "Country", "line", "e.g. DK"), ("company_number", "Company number", "line", ""),
        ("lei", "LEI", "line", "20 characters; DORA's register of contracts asks for it"),
        ("parent_company", "Ultimate parent", "line", ""),
        ("processes_personal_data", "Processes personal data", "yes", ""),
        ("data_locations", "Where the data is", "list", LIST),
        ("certifications", "Certificates and reports", "list", LIST),
        ("subcontractor_ids", "Its subcontractors", "suppliers", ""),
        ("contract_start", "Contract from", "date", DATE), ("contract_end", "Contract until", "date", DATE),
        ("next_review", "Next review", "date", DATE), ("exit_plan", "There is an exit plan", "yes", ""),
        ("exit_alternative", "Exit to", "line", "e.g. another supplier, or in-house"),
        ("exit_weeks", "Weeks the exit takes", "number", ""), ("exit_cost", "What the exit costs", "number", ""),
        ("exit_tested", "Exit plan last tested", "date", DATE), ("notes", "Notes", "words", "")),
    Service: (
        ("name", "Name", "line", ""), ("description", "Description", "words", ""),
        ("criticality", "Criticality", "criticality", ""), ("owner", "Owner", "line", ""),
        ("delivered_by", "Delivered by", "line", "the unit"), ("supplier_ids", "Its suppliers", "suppliers", ""),
        ("rto_hours", "Hours until it is restored (RTO)", "number", ""),
        ("rpo_hours", "Hours of data that may be lost (RPO)", "number", ""),
        ("ict_service_type", "Type of ICT service", "line", "as in DORA's register, e.g. Cloud hosting (IaaS)"),
        ("data_locations", "Where the data is", "list", LIST)),
    Customer: (
        ("name", "Name", "line", ""), ("sector", "Sector", "line", ""),
        ("regulations", "Subject to", "regulations", ""),
        ("critical_function", "We support a critical or important function", "yes", ""),
        ("account_owner", "Owner", "line", ""), ("company_number", "Company number", "line", ""),
        ("lei", "LEI", "line", ""), ("notes", "Notes", "words", "")),
    Agreement: (
        ("customer_id", "Customer", "customer", ""), ("contract_id", "Contract", "contract", ""),
        ("service_ids", "Services", "services", ""), ("contract_value", "Contract value a year", "number", ""),
        ("notification_hours", "Hours to tell them about an incident", "number", ""),
        ("audit_rights", "They may audit us", "yes", ""), ("exit_support", "We help them when they leave", "yes", ""),
        ("penalty_per_hour", "Penalty per hour of an outage", "number", ""),
        ("penalty_grace_hours", "Hours before the penalty starts", "number", ""),
        ("penalty_cap", "Most penalty for one event", "number", ""),
        ("penalty_annual_cap", "Most penalty a year", "number", "")),
}
VOCABULARY = {"tier": TIER, "criticality": CRITICALITY}


def number(field: Any, what: str) -> Optional[float]:
    """1250000 or 2,5. A text such as 1.250 is a thousand to one reader and one to another, so it is refused."""
    text = (words_of(field) or "").replace(" ", "").replace("\u00a0", "")
    if not text:
        return None
    if not re.fullmatch(r"\d+([.,]\d+)?", text) or re.fullmatch(r"[1-9]\d{0,2}[.,]\d{3}", text):
        raise ValueError(tr("{what}: write the number without separators between thousands, e.g. 1250000 or 2.5.",
                            what=what))
    return float(text.replace(",", "."))


def plain(value: Any) -> str:
    """A number as it is written in a field."""
    return "" if value is None else str(int(value)) if float(value).is_integer() else repr(float(value))


def shown(value: Any) -> str:
    """A number to read, with the separators of the language."""
    if value is None:
        return ""
    text = f"{value:,.10g}" if abs(value) < 1e10 else f"{value:,.0f}"
    return text.translate(str.maketrans(",.", ".,")) if i18n.language() == "da" else text


class Known:
    """The records by id, to show names instead of ids and to choose from."""

    def __init__(self, cm: ContractMesh):
        self.suppliers = {x.id: x.name for x in cm.parties(Supplier)}
        self.services = {x.id: x.name for x in cm.parties(Service)}
        self.customers = {x.id: x.name for x in cm.parties(Customer)}
        self.contracts: Dict[str, Contract] = {x.id: x for p in cm.projects() for x in cm.contracts(p.id)}

    def contract(self, contract_id: Optional[str]) -> str:
        c = self.contracts.get(contract_id or "")
        return f"{c.key} {c.name}" if c else ""

    def title(self, record: Any) -> str:
        return self.customers.get(record.customer_id, "") if isinstance(record, Agreement) else record.name

    def text(self, record: Any, name: str, kind: str) -> str:
        value = getattr(record, name)
        if kind in ("suppliers", "services"):
            return ", ".join(getattr(self, kind).get(i, i) for i in value or [])
        if kind == "customer":
            return self.customers.get(value, "")
        if kind == "contract":
            return self.contract(value)
        if kind == "regulations":
            return ", ".join(tr(REGULATION.get(r, r)) for r in value or [])
        if kind == "list":
            return ", ".join(value or [])
        if kind == "yes":
            return tr("Yes") if value else tr("No")
        if kind in VOCABULARY:
            return tr(VOCABULARY[kind].get(value, value))
        return shown(value) if kind == "number" else str(value or "")


class PartyForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, cls: Any, record: Any = None):
        self.known = known = Known(cm)
        super().__init__(parent, tr("Edit {key}", key=known.title(record)) if record else tr(NEW[cls]), tr(
            "RiskMesh reads it from here (riskmesh sync)."))
        self.cm, self.cls, self.record = cm, cls, record
        self.inputs: Dict[str, Any] = {}
        for name, title, kind, hint in FIELDS[cls]:
            value = getattr(record, name) if record else None
            self.inputs[name] = self._input(tr(title), kind, tr(hint) if hint else "", value)
        # it has many fields: they scroll, and Save stays in sight
        inner, area = QWidget(), QScrollArea()
        layout: Any = self.layout()
        layout.removeItem(self.form)
        inner.setLayout(self.form)
        area.setWidgetResizable(True)
        area.setWidget(inner)
        layout.insertWidget(1, area, 1)
        self.resize(640, 660 if len(self.inputs) > 9 else 520)

    def _input(self, title: str, kind: str, hint: str, value: Any) -> Any:
        if kind == "words":
            return self.words(title, value, hint, 60)
        if kind == "yes":
            box = QCheckBox(title)
            box.setChecked(bool(value))
            self.form.addRow("", box)
            return box
        if kind in VOCABULARY:
            return self.pick(title, VOCABULARY[kind], value or ("STANDARD" if kind == "tier" else "MEDIUM"))
        if kind in ("customer", "contract"):
            field: Any = QComboBox()
            field.addItem(tr("Choose…") if kind == "customer" else tr("None"), None)
            names = self.known.customers if kind == "customer" else {i: self.known.contract(i)
                                                                    for i in self.known.contracts}
            for i, name in sorted(names.items(), key=lambda x: x[1].casefold()):
                field.addItem(name, i)
            field.setCurrentIndex(max(0, field.findData(value)))
            self.form.addRow(title, field)
            return field
        if kind in ("suppliers", "services", "regulations"):
            if kind == "regulations":           # one that was read from elsewhere and is not known here is kept
                offered = [(tr(REGULATION.get(r, r)), r) for r in dict.fromkeys([*REGULATION, *(value or [])])]
            else:
                offered = sorted(((name, i) for i, name in getattr(self.known, kind).items()
                                  if self.record is None or i != self.record.id), key=lambda x: x[0].casefold())
            field = checklist(offered, value or [])
            self.form.addRow(title, field)
            return field
        text = plain(value) if kind == "number" else ", ".join(value or []) if kind == "list" else value
        return self.line(title, text, hint)

    def fields(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for name, title, kind, _ in FIELDS[self.cls]:
            field = self.inputs[name]
            if kind == "yes":
                out[name] = field.isChecked()
            elif kind in ("suppliers", "services", "regulations"):
                chosen, before = ticked(field), (getattr(self.record, name) or []) if self.record else []
                out[name] = before if set(chosen) == set(before) else chosen       # another order is no change
            elif kind in ("customer", "contract", *VOCABULARY):
                out[name] = field.currentData()
            elif kind == "number":
                out[name] = number(field, tr(title))
            elif kind == "date":
                out[name] = day_of(field, tr(title))
            elif kind == "list":
                out[name] = [x.strip() for x in (words_of(field) or "").split(",") if x.strip()]
            else:
                out[name] = words_of(field)
        return out

    def save(self) -> Any:
        fields = self.fields()
        if "name" in fields and not fields["name"]:
            raise ValueError(tr("Give it a name."))
        if self.cls is Agreement and not fields["customer_id"]:
            raise ValueError(tr("Choose the customer."))
        if self.record is None:
            return self.cm.create_party(self.cls, **fields)
        new = changed(self.record, fields)
        return self.cm.update_party(self.cls, self.record.id, **new) if new else self.record


class DeleteForm(Form):
    def __init__(self, parent: Optional[QWidget], cm: ContractMesh, record: Any, name: str):
        super().__init__(parent, tr("Delete {name}", name=name), tr(
            "It is removed here, and the audit log keeps what it was. It is refused while something still uses it."))
        self.cm, self.record = cm, record
        self.reason = self.line(tr("Why"))
        self.save_button.setText(tr("Delete"))

    def save(self) -> Any:
        reason = words_of(self.reason)
        if not reason:
            raise ValueError(tr("Say why it is deleted."))
        self.cm.delete_party(type(self.record), self.record.id, reason)
        return True


COLUMNS: Dict[Any, Tuple[str, ...]] = {
    Supplier: ("name", "tier", "country", "contract_end", "next_review", "exit_plan", "exit_tested"),
    Service: ("name", "criticality", "supplier_ids", "rto_hours", "rpo_hours"),
    Customer: ("name", "sector", "regulations", "critical_function"),
    Agreement: ("customer_id", "contract_id", "service_ids", "contract_value", "notification_hours")}


class PartiesPage(Page):
    def __init__(self, cm: ContractMesh):
        super().__init__(cm, tr("Suppliers and customers"), tr(
            "Suppliers with their exit plans, services, customers, and what is agreed with a customer. They are the "
            "same in every project, and RiskMesh reads them from here."))
        self.rows: List[Any] = []
        self.known: Optional[Known] = None
        self.kind = choice({name: name for name in KINDS})
        self.kind.setAccessibleName(tr("Show"))
        bar = QHBoxLayout()
        bar.addWidget(self.kind)
        bar.addStretch(1)
        self.new = button(tr("New…"), self.add, primary=True)
        bar.addWidget(self.new)
        self.body.addLayout(bar)
        self.table = Table([""])
        self.text = browser()
        self.edit_button = button(tr("Edit…"), self.edit)
        self.delete_button = button(tr("Delete…"), self.delete)
        self.body.addWidget(split(self.table, side_with(self.text, [[self.edit_button, self.delete_button]])), 1)
        self.count = label("", "muted")
        self.body.addWidget(self.count)
        self.table.itemSelectionChanged.connect(self.show_chosen)
        self.table.doubleClicked.connect(self.edit)
        self.kind.currentIndexChanged.connect(self.refresh)

    @property
    def cls(self) -> Any:
        return KINDS[self.kind.currentData()]

    def show_project(self, project: Any) -> None:
        self.project = project                  # they belong to no project, and are there without one
        self.refresh()

    def refresh(self, *_: Any) -> None:
        cls = self.cls

        def read() -> Tuple[Known, List[Any]]:
            known = Known(self.cm)
            return known, sorted(self.cm.parties(cls), key=lambda x: known.title(x).casefold())
        ok, found = guarded(self, read)
        self.known, self.rows = found if ok else (None, [])
        spec = {name: (title, kind) for name, title, kind, _ in FIELDS[cls]}
        columns = [(name, *spec[name]) for name in COLUMNS[cls]]
        self.table.blockSignals(True)
        self.table.setColumnCount(len(columns))
        self.table.setHorizontalHeaderLabels([tr(title) for _, title, _ in columns])
        self.table.stretch = 0
        self.table.blockSignals(False)
        today, tints = dt.date.today(), {}
        for r, x in enumerate(self.rows if cls is Supplier else []):
            late = {"next_review": x.next_review and x.next_review < today,
                    "contract_end": x.contract_end and x.contract_end < today,
                    "exit_plan": x.tier == "CRITICAL" and not x.exit_plan}
            tints.update({(r, COLUMNS[cls].index(name)): "bad" for name, bad in late.items() if bad})
        known = self.known
        self.table.fill([[known.text(x, name, kind) for name, _, kind in columns] for x in self.rows] if known else [],
                        [x.id for x in self.rows], tints)
        self.count.setText(tr("{n} in all", n=len(self.rows)) if self.rows else tr("None yet"))
        self.show_chosen()

    def chosen(self) -> Any:
        return next((x for x in self.rows if x.id == self.table.key()), None)

    def show_chosen(self) -> None:
        x, known = self.chosen(), self.known
        self.edit_button.setEnabled(x is not None)
        self.delete_button.setEnabled(x is not None)
        if x is None or known is None:
            self.text.setHtml(noted(tr("Choose one to read it.")))
            return
        lines = [(tr(title), known.text(x, name, kind)) for name, title, kind, _ in FIELDS[self.cls]
                 if kind != "words" and name != "name"]
        out = [f'<p style="font-size:12pt; font-weight:600; margin:0">{html.escape(known.title(x))}</p>',
               listing(lines)]
        out += [part for name, title, kind, _ in FIELDS[self.cls] if kind == "words" and getattr(x, name)
                for part in (heading(tr(title)), wording(getattr(x, name)))]
        self.text.setHtml("".join(out))

    def choose(self, record_id: str) -> None:
        self.table.choose(record_id)

    def _change(self, form: Callable[[], Form]) -> None:
        ok, made = guarded(self, form)
        result = self.ask(made) if ok else None
        if result is not None and result is not True:
            self.table.choose(result.id)

    def add(self) -> None:
        self._change(lambda: PartyForm(self, self.cm, self.cls))

    def edit(self, *_: Any) -> None:
        x = self.chosen()
        if x is not None:
            self._change(lambda: PartyForm(self, self.cm, self.cls, x))

    def delete(self) -> None:
        x, known = self.chosen(), self.known
        if x is not None and known is not None:
            self._change(lambda: DeleteForm(self, self.cm, x, known.title(x)))

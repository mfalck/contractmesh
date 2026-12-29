"""What the pages and dialogs share: the names of the states, tables, messages and form dialogs."""

import datetime as dt
import html
import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from coremesh.errors import DomainError
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from sqlalchemy.exc import SQLAlchemyError

from ..import_requirements import date_from_text
from .i18n import tr, tr_message
from .theme import TINTS

COMPLIANCE = {"NOT_ASSESSED": "Not assessed", "COMPLIANT": "Compliant", "PARTIALLY_COMPLIANT": "Partly compliant",
              "NON_COMPLIANT": "Not compliant", "NOT_VERIFIED": "Not verified", "NOT_APPLICABLE": "Does not apply"}
APPLICABILITY = {"NOT_ASSESSED": "Not assessed", "APPLICABLE": "Applies", "PARTIALLY_APPLICABLE": "Applies in part",
                 "NOT_APPLICABLE": "Does not apply", "PENDING_CLARIFICATION": "To be clarified"}
KIND = {"CONTRACTUAL": "Contract", "REGULATORY": "Law or authority", "INTERNAL_POLICY": "Internal policy",
        "SECURITY_STANDARD": "Security standard", "RECOMMENDED_PRACTICE": "Recommended practice",
        "CUSTOMER_EXPECTATION": "Customer expectation"}
PRIORITY = {"LOW": "Low", "MEDIUM": "Medium", "HIGH": "High", "CRITICAL": "Critical"}
DAYS = {"CALENDAR": "calendar days", "WORKING": "working days"}
EVIDENCE = {"REGISTERED": "Registered, not reviewed", "REVIEWED": "Reviewed", "SUFFICIENT": "Sufficient",
            "INSUFFICIENT": "Not sufficient", "EXPIRED": "Expired"}
EVIDENCE_KIND = {
    "CERTIFICATE": "Certificate", "ISAE_3402": "ISAE 3402", "ISAE_3000": "ISAE 3000",
    "SOC_1": "SOC 1", "SOC_2": "SOC 2",
    "PENETRATION_TEST": "Penetration test", "VULNERABILITY_REPORT": "Vulnerability report", "DR_TEST": "Recovery test",
    "INTERNAL_AUDIT": "Internal audit", "SUPPLIER_ASSURANCE": "Supplier's assurance", "CONTROL_TEST": "Control test",
    "POLICY": "Policy", "PROCEDURE": "Procedure", "OTHER": "Other"}
CONTRACT_STATUS = {"DRAFT": "Draft", "ACTIVE": "In force", "EXPIRED": "Expired", "TERMINATED": "Terminated"}
MAPPING_KIND = {"IMPLEMENTS": "Implements it", "CONTRIBUTES": "Contributes to it", "MONITORS": "Monitors it",
                "COMPENSATES": "Compensates for it"}
COVERAGE = {"FULL": "Fully", "PARTIAL": "In part", "NONE": "Not at all", "NOT_ASSESSED": "Not assessed",
            "NOT_APPLICABLE": "Does not apply"}
CONTROL_DIMENSION = {"DESIGN": "Design", "IMPLEMENTATION": "In place", "OPERATING_EFFECTIVENESS": "Works over time"}
CONTROL_CONCLUSION = {"NOT_ASSESSED": "Not assessed", "EFFECTIVE": "Effective",
                      "PARTIALLY_EFFECTIVE": "Partly effective", "INEFFECTIVE": "Not effective",
                      "INSUFFICIENT_EVIDENCE": "Not enough evidence", "NOT_APPLICABLE": "Does not apply"}
OBJECTIVE_CONCLUSION = {"NOT_ASSESSED": "Not assessed", "MET": "Met", "PARTIALLY_MET": "Partly met",
                        "NOT_MET": "Not met", "INSUFFICIENT_EVIDENCE": "Not enough evidence"}
COMPARISON = {"AT_LEAST": "At least", "AT_MOST": "At most"}
LIMIT = {"AT_MOST": "at most", "AT_LEAST": "at least"}
UNIT = {"HOURS": "hours", "MINUTES": "minutes", "DAYS": "days", "WORKING_DAYS": "working days", "WEEKS": "weeks",
        "MONTHS": "months", "YEARS": "years", "PERCENT": "%"}
# how a requirement is linked to another, as said on the first and on the other
LINK = {"DEPENDS_ON": "Depends on", "REFINES": "Refines", "CONFLICTS_WITH": "Conflicts with",
        "DUPLICATES": "Says the same as"}
LINK_BACK = {"DEPENDS_ON": "Needed by", "REFINES": "Refined by", "CONFLICTS_WITH": "Conflicts with",
             "DUPLICATES": "Says the same as"}
REVIEW = {"DRAFT": "Draft", "REVIEWED": "Reviewed", "NEEDS_REVIEW": "To review"}
GAP_KIND = {"DOCUMENTATION": "Documentation", "CONTROL_DESIGN": "Control design", "IMPLEMENTATION": "Implementation",
            "OPERATING_EFFECTIVENESS": "Operating effectiveness", "UNVERIFIED_REQUIREMENT": "Requirement not verified"}
GAP_STATE = {"OPEN": "Open", "IN_REMEDIATION": "Being remedied", "IMPLEMENTED": "Remedied", "VERIFIED": "Verified",
             "CLOSED": "Closed"}
ACTIVITY_STATE = {"NOT_STARTED": "Not started", "PLANNED": "Planned", "IN_PROGRESS": "In progress",
                  "BLOCKED": "Blocked", "IMPLEMENTED": "Done", "VERIFIED": "Verified", "CLOSED": "Closed"}
VERIFICATION = {"NOT_VERIFIED": "Not verified", "VERIFIED": "Verified", "VERIFICATION_FAILED": "Verification failed"}
COLOUR = {"COMPLIANT": "good", "PARTIALLY_COMPLIANT": "warn", "NON_COMPLIANT": "bad", "NOT_VERIFIED": "warn",
          "NOT_ASSESSED": "quiet", "NOT_APPLICABLE": "quiet"}


def label(text: str = "", role: str = "", name: str = "") -> QLabel:
    """A label that shows its text as it is: a contract's wording is never read as markup."""
    out = QLabel(text)
    out.setTextFormat(Qt.TextFormat.PlainText)
    out.setWordWrap(True)
    if role:
        out.setProperty("role", role)
    if name:
        out.setObjectName(name)
    return out


def button(text: str, slot: Callable[..., Any], primary: bool = False) -> QPushButton:
    out = QPushButton(text)
    out.setAutoDefault(False)
    out.setProperty("primary", primary)
    out.clicked.connect(slot)
    return out


def choice(names: Dict[str, str], current: Optional[str] = None, everything: str = "") -> QComboBox:
    """A list of states by their names. `everything`: a first line that chooses none of them."""
    out = QComboBox()
    if everything:
        out.addItem(everything, None)
    for value, name in names.items():
        out.addItem(tr(name), value)
    out.setCurrentIndex(max(0, out.findData(current)))
    return out


def show_error(parent: Optional[QWidget], error: Exception) -> None:
    text = html.escape(tr_message(str(error))).replace("\n", "<br>")
    QMessageBox.warning(parent, "ContractMesh", f"<p>{text}</p>")


def guarded(parent: Optional[QWidget], action: Callable[[], Any]) -> Tuple[bool, Any]:
    """(True, what it gave), or (False, None) after saying what went wrong."""
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        result = action()
    except (DomainError, SQLAlchemyError, ValueError, OSError) as e:
        QApplication.restoreOverrideCursor()
        show_error(parent, e)
        return False, None
    QApplication.restoreOverrideCursor()
    return True, result


def natural(text: Any) -> Tuple[Tuple[int, int, str], ...]:
    """Sorts 7.2 before 7.10."""
    return tuple((0, int(part), "") if part.isdecimal() else (1, 0, part)
                 for part in re.split(r"(\d+)", str(text).casefold()) if part)


class Cell(QTableWidgetItem):
    def __lt__(self, other: QTableWidgetItem) -> bool:
        return natural(self.text()) < natural(other.text())


MIN_STRETCH = 220                             # the narrowest a title is shown


class Table(QTableWidget):
    """Rows to read, each with a key. A click on a header sorts."""

    def __init__(self, headers: Sequence[str], stretch: int = 1):
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(list(headers))
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.horizontalHeader().setHighlightSections(False)
        self.stretch = stretch

    def fill(self, rows: Sequence[Sequence[Any]], keys: Sequence[Any],
             tints: Optional[Dict[Tuple[int, int], str]] = None) -> None:
        """Shows the rows, and keeps the selected one selected if it is still there."""
        chosen = self.key()
        self.blockSignals(True)
        self.setSortingEnabled(False)
        self.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)      # the order they are given in
        self.clearSelection()
        self.setCurrentCell(-1, -1)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                text = "" if value is None else " ".join(str(value).split())
                item = Cell(text)
                if len(text) > 60:
                    item.setToolTip(f"<p>{html.escape(text[:1500])}</p>")
                tint = (tints or {}).get((r, c))
                if tint:
                    item.setBackground(QColor(TINTS[tint][0]))
                    item.setForeground(QColor(TINTS[tint][1]))
                if c == 0:
                    item.setData(Qt.ItemDataRole.UserRole, keys[r])
                self.setItem(r, c, item)
        self.resizeColumnsToContents()
        for c in range(self.columnCount()):
            if c != self.stretch and self.columnWidth(c) > 260:
                self.setColumnWidth(c, 260)
        self.widen()
        self.setSortingEnabled(True)
        self.blockSignals(False)
        if chosen is not None:
            self.choose(chosen)

    def widen(self) -> None:
        """Gives the stretched column what the others leave, but never so little that it cannot be read."""
        others = sum(self.columnWidth(c) for c in range(self.columnCount()) if c != self.stretch)
        self.setColumnWidth(self.stretch, max(MIN_STRETCH, self.viewport().width() - others))

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        self.widen()

    def key(self) -> Any:
        item = self.item(self.currentRow(), 0) if self.currentRow() >= 0 else None
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def choose(self, key: Any) -> bool:
        for r in range(self.rowCount()):
            item = self.item(r, 0)
            if item is not None and item.data(Qt.ItemDataRole.UserRole) == key:
                self.setCurrentCell(r, 0)
                self.scrollToItem(item)
                return True
        return False


class Form(QDialog):
    """A dialog with fields. Save calls save(); when that fails, the reason is shown and what was written stays."""

    def __init__(self, parent: Optional[QWidget], title: str, intro: str = ""):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(560)
        self.result_value: Any = None
        layout = QVBoxLayout(self)
        if intro:
            layout.addWidget(label(intro, "muted"))
        self.form = QFormLayout()
        self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        layout.addLayout(self.form)
        bar = QHBoxLayout()
        bar.addStretch(1)
        bar.addWidget(button(tr("Cancel"), self.reject))
        self.save_button = button(tr("Save"), self.accept, primary=True)
        self.save_button.setDefault(True)
        bar.addWidget(self.save_button)
        layout.addLayout(bar)

    def line(self, name: str, value: Any = None, hint: str = "") -> QLineEdit:
        out = QLineEdit(str(value) if value is not None else "")
        out.setPlaceholderText(hint)
        self.form.addRow(name, out)
        return out

    def words(self, name: str, value: Optional[str] = None, hint: str = "", height: int = 90) -> QPlainTextEdit:
        out = QPlainTextEdit(value or "")
        out.setPlaceholderText(hint)
        out.setTabChangesFocus(True)
        out.setMinimumHeight(height)
        self.form.addRow(name, out)
        return out

    def pick(self, name: str, names: Dict[str, str], current: Optional[str] = None, everything: str = "") -> QComboBox:
        out = choice(names, current, everything)
        self.form.addRow(name, out)
        return out

    def save(self) -> Any:
        raise NotImplementedError

    def accept(self) -> None:
        ok, result = guarded(self, self.save)
        if ok:
            self.result_value = result
            super().accept()


def checklist(items: Sequence[Tuple[str, Any]], ticked: Sequence[Any] = (), height: int = 90) -> QListWidget:
    """Lines to tick, each with its key."""
    out = QListWidget()
    out.setMinimumHeight(height)
    for text, key in items:
        item = QListWidgetItem(text)
        item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsSelectable)
        item.setCheckState(Qt.CheckState.Checked if key in ticked else Qt.CheckState.Unchecked)
        item.setData(Qt.ItemDataRole.UserRole, key)
        out.addItem(item)
    return out


def ticked(field: QListWidget) -> List[Any]:
    """The keys of the lines that are ticked, in their order."""
    items = [field.item(i) for i in range(field.count())]
    return [i.data(Qt.ItemDataRole.UserRole) for i in items if i.checkState() == Qt.CheckState.Checked]


def tick(field: QListWidget, key: Any) -> None:
    for i in range(field.count()):
        if field.item(i).data(Qt.ItemDataRole.UserRole) == key:
            field.item(i).setCheckState(Qt.CheckState.Checked)


def words_of(field: Any) -> Optional[str]:
    """What is written in a field, or None."""
    text = field.toPlainText() if isinstance(field, QPlainTextEdit) else field.text()
    return str(text).strip() or None


def day_of(field: QLineEdit, what: str) -> Optional[dt.date]:
    """The date written in a field: 2026-03-31 or 31.3.2026."""
    text = words_of(field)
    if text is None:
        return None
    date, _ = date_from_text(text)
    if date is None:
        raise ValueError(tr("{what}: write the date as 2026-03-31 or 31.3.2026.", what=what))
    return date


def listing(rows: List[Tuple[str, Any]]) -> str:
    """Names and values as HTML, everything in them escaped."""
    cells = "".join(f'<tr><td style="color:#64748b; padding:2px 14px 2px 0">{html.escape(n)}</td>'

                    f'<td style="padding:2px 0">{html.escape(str(v))}</td></tr>'
                    for n, v in rows if v not in (None, ""))
    return f"<table>{cells}</table>"

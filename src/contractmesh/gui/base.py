"""What every page has: a title, the project it shows, and text that is shown as it is written."""

import html
from typing import Any, Callable, Optional

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QDialog, QTextBrowser, QVBoxLayout, QWidget

from ..service import ContractMesh
from .widgets import label


class Page(QWidget):
    changed = Signal()                       # something was stored
    open_record = Signal(str, str)           # what kind of record ("requirement", "gap", ...), and its id

    def __init__(self, cm: ContractMesh, title: str, intro: str):
        super().__init__()
        self.cm = cm
        self.project: Any = None
        self.assurance: Optional[Callable[[], Any]] = None     # gives AssuranceMesh's adapter; None: not set up
        self.riskmesh: Optional[Callable[[], Any]] = None      # gives RiskMesh's adapter; None: not set up
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(20, 16, 20, 16)
        self.body.setSpacing(10)
        self.body.addWidget(label(title, name="PageTitle"))
        self.body.addWidget(label(intro, "muted"))

    def show_project(self, project: Any) -> None:
        self.project = project
        self.setEnabled(project is not None)
        self.refresh()

    def refresh(self) -> None:
        raise NotImplementedError

    def choose(self, record_id: str) -> None:
        """Shows one record of the page, whatever was filtered before. Pages that open records have their own."""

    def ask(self, form: QDialog) -> Any:
        """Shows a form; what it stored, or None."""
        if not form.exec():
            return None
        self.changed.emit()
        return getattr(form, "result_value", None)


def browser() -> QTextBrowser:
    """Shows text; opens no links and loads nothing."""
    out = QTextBrowser()
    out.setOpenLinks(False)
    return out


def heading(text: str) -> str:
    return f'<p style="font-weight:600; margin:14px 0 4px 0">{html.escape(text)}</p>'


def wording(text: str) -> str:
    return f'<p style="white-space:pre-wrap; margin:2px 0">{html.escape(text)}</p>'


def noted(text: str, colour: str = "#64748b") -> str:
    return f'<p style="color:{colour}; margin:2px 0">{html.escape(text)}</p>'

"""The window: the project and the pages in the sidebar, the page beside it."""

from typing import Any, Callable, List, Optional

from PySide6.QtCore import QSize
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..service import ContractMesh
from . import i18n
from .base import Page
from .dialogs import ProjectForm
from .i18n import tr
from .pages import OPENS, PAGES
from .widgets import button, guarded, label


class MainWindow(QMainWindow):
    def __init__(self, cm: ContractMesh, database: str = "", assurance: Optional[Callable[[], Any]] = None,
                 riskmesh: Optional[Callable[[], Any]] = None):
        """`assurance` and `riskmesh` give the other program's adapter when a form needs its controls or risks;
        None when it is not set up."""
        super().__init__()
        self.cm, self.database, self.assurance, self.riskmesh = cm, database, assurance, riskmesh
        self.projects: List[Any] = []
        self.setWindowTitle("ContractMesh")
        self.resize(1280, 800)
        self.build()

    def build(self) -> None:
        """Everything in the window, in the chosen language."""
        side = QWidget()
        side.setObjectName("Sidebar")
        side.setFixedWidth(230)
        column = QVBoxLayout(side)
        column.setContentsMargins(12, 16, 12, 12)
        column.addWidget(label("ContractMesh", name="Brand"))
        self.project_box = QComboBox()
        self.project_box.setAccessibleName(tr("Project"))
        column.addWidget(self.project_box)
        line = QHBoxLayout()
        self.edit_project = button(tr("Edit…"), self.change_project)
        line.addWidget(button(tr("New project…"), self.add_project))
        line.addWidget(self.edit_project)
        column.addLayout(line)
        self.nav = QListWidget()
        self.nav.setObjectName("Nav")
        self.nav.setAccessibleName(tr("Pages"))
        column.addWidget(self.nav, 1)
        self.language = QComboBox()
        self.language.setAccessibleName(tr("Language"))
        for code, name in i18n.LANGUAGES.items():
            self.language.addItem(name, code)
        self.language.setCurrentIndex(self.language.findData(i18n.language()))
        column.addWidget(self.language)
        column.addWidget(label(f"ContractMesh {__version__}\n{self.database}", name="Footer"))

        self.stack = QStackedWidget()
        self.pages: List[Page] = []
        for name, make in PAGES:
            page = make(self.cm)
            page.assurance = self.assurance
            page.riskmesh = self.riskmesh
            page.changed.connect(self.refresh)
            page.open_record.connect(self.open_record)
            self.pages.append(page)
            self.stack.addWidget(page)
            item = QListWidgetItem(tr(name))
            item.setSizeHint(QSize(0, 36))
            self.nav.addItem(item)
        whole = QWidget()
        row = QHBoxLayout(whole)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        row.addWidget(side)
        row.addWidget(self.stack, 1)
        self.setCentralWidget(whole)
        self.nav.setCurrentRow(0)
        self.load_projects()
        self.nav.currentRowChanged.connect(self.show_page)
        self.project_box.currentIndexChanged.connect(self.refresh)
        self.language.activated.connect(self.change_language)

    def project(self) -> Any:
        chosen = self.project_box.currentData()
        return next((p for p in self.projects if p.id == chosen), None)

    def load_projects(self, choose: Optional[str] = None) -> None:
        choose = choose or self.project_box.currentData()
        ok, projects = guarded(self, self.cm.projects)
        self.projects = projects if ok else []
        self.project_box.blockSignals(True)
        self.project_box.clear()
        for p in self.projects:
            self.project_box.addItem(f"{p.key} {p.name}", p.id)
        self.project_box.setCurrentIndex(max(0, self.project_box.findData(choose)))
        if not self.projects:
            self.project_box.addItem(tr("No projects yet"), None)
        self.project_box.blockSignals(False)
        self.refresh()

    def refresh(self, *_: Any) -> None:
        """Reads the page that is shown again; the others are read when they are opened."""
        self.edit_project.setEnabled(self.project() is not None)
        self.pages[self.stack.currentIndex()].show_project(self.project())

    def show_page(self, index: int) -> None:
        self.stack.setCurrentIndex(index)
        self.refresh()

    def open_record(self, kind: str, record_id: str) -> None:
        """Opens the page a record is on, and shows the record there."""
        self.nav.setCurrentRow(OPENS[kind])
        self.pages[OPENS[kind]].choose(record_id)

    def add_project(self) -> None:
        form = ProjectForm(self, self.cm)
        if form.exec():
            self.load_projects(form.result_value.id)

    def change_project(self) -> None:
        project = self.project()
        if project is not None and ProjectForm(self, self.cm, project).exec():
            self.load_projects(project.id)

    def change_language(self, *_: Any) -> None:
        code, chosen, page = self.language.currentData(), self.project_box.currentData(), self.nav.currentRow()
        if code == i18n.language():
            return
        i18n.set_language(code)
        i18n.store_language(code)
        self.build()
        self.load_projects(chosen)
        self.nav.setCurrentRow(page)

"""The desktop program (PySide6, the `gui` extra). It calls the service directly, as the command line does."""

import os
import sys
from typing import Any, Optional

from ..service import ContractMesh


def run(cm: ContractMesh, database: str, language: Optional[str] = None) -> int:
    from PySide6.QtWidgets import QApplication

    from . import i18n, theme
    from .app import MainWindow
    i18n.set_language(language or i18n.stored_language())
    app: Any = QApplication.instance() or QApplication(sys.argv[:1])
    theme.apply(app)
    from ..cli import assurancemesh_adapter, riskmesh_adapter
    assurance = assurancemesh_adapter if os.environ.get("CONTRACTMESH_ASSURANCEMESH_URL") else None
    riskmesh = riskmesh_adapter if os.environ.get("CONTRACTMESH_RISKMESH_URL") else None
    window = MainWindow(cm, database, assurance, riskmesh)
    window.show()
    return int(app.exec())

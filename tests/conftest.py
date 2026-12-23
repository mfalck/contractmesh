import datetime as dt

import pytest

from contractmesh import db
from contractmesh.service import ContractMesh

CONTROL = {"app": "assurancemesh", "type": "control", "id": "ctl-backup-01", "label": "Backup of customer data"}
ASSESSMENT = {"app": "assurancemesh", "type": "control_assessment", "id": "asm-7", "label": "Backup test 2026",
              "status": "EFFECTIVE"}
RISK = {"app": "riskmesh", "type": "risk", "id": "risk-42", "label": "Loss of customer data"}


def api_routes(app):
    """(path, endpoint) of every route, also those in included routers (FastAPI 0.165 keeps them nested)."""
    for route in app.routes:
        nested = getattr(route, "effective_route_contexts", None)
        if nested is not None:
            yield from ((c.path, c.endpoint) for c in nested())
        else:
            yield getattr(route, "path", ""), getattr(route, "endpoint", None)


@pytest.fixture
def cm(tmp_path):
    return ContractMesh(db.open_database(f"sqlite:///{tmp_path / 'cm.db'}"), actor="tester")


@pytest.fixture
def project(cm):
    return cm.create_project("OUT-1", "Outsourcing (invented)", commencement_date=dt.date(2026, 1, 5),
                             holidays=["2026-04-03"])


@pytest.fixture
def requirement(cm, project):
    return cm.create_requirement("OUT-1", "SEC-4.2", "Daily backup", "The supplier backs up customer data daily.",
                                 source_reference="Appendix 7, 4.2", owner="Security lead")

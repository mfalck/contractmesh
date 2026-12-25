"""
Shared fixtures. `cm` runs every test that uses it on SQLite, and on PostgreSQL as well when this is set:

  CONTRACTMESH_TEST_POSTGRES   e.g. postgresql+psycopg://contractmesh:pw@localhost:5432/contractmesh_test

That database is emptied before each test: never point it at one with data you want.
"""

import datetime as dt
import os

import pytest
from sqlalchemy import create_engine

from contractmesh import db, migrations, models
from contractmesh.service import ContractMesh

OBJECTIVE = {"app": "assurancemesh", "type": "control_objective", "id": "obj-1", "label": "OBJ-BACKUP Restored"}


def objective_status(**changed):
    """A control objective as AssuranceMesh's /objectives/status answers it."""
    return {"objective": dict(OBJECTIVE), "key": "OBJ-BACKUP", "state": "ACTIVE", "owner": "Ops lead", "version": 1,
            "statement": "Data can be restored.", "measure": "Restore tests without errors", "comparison": "AT_LEAST",
            "target": 98.0, "unit": "%", "conclusion": "MET", "assessment_id": "oa-1", "assessed_on": "2026-03-01",
            "on_current_version": True, "overdue_review": False, "missed_since": 0,
            "last_measurement": {"value": 99.5, "period_end": "2026-02-28", "measured_on": "2026-03-01",
                                 "reaches_target": True, "id": "m-1"},
            "controls": [{"id": "c-1", "key": "CTL-1", "label": "CTL-1 Backup", "state": "ACTIVE", "open_findings": 0,
                          "dimensions": {"DESIGN": "EFFECTIVE", "IMPLEMENTATION": "EFFECTIVE",
                                         "OPERATING_EFFECTIVENESS": "EFFECTIVE"}}],
            "changed_at": "2020-01-01T00:00:00+00:00", **changed}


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


def empty_postgres() -> str:
    """The test database's URL, with no ContractMesh tables in it; skips the test when none is given."""
    url = os.environ.get("CONTRACTMESH_TEST_POSTGRES")
    if not url:
        pytest.skip("set CONTRACTMESH_TEST_POSTGRES to test PostgreSQL")
    engine = create_engine(url)
    try:
        migrations.META.drop(engine, checkfirst=True)
        models.Base.metadata.drop_all(engine)
    finally:
        engine.dispose()
    return url


@pytest.fixture
def postgres_url():
    return empty_postgres()


@pytest.fixture(params=["sqlite", "postgres"])
def database_url(request, tmp_path):
    if request.param == "postgres":
        return empty_postgres()
    return f"sqlite:///{tmp_path / 'cm.db'}"


@pytest.fixture
def cm(database_url):
    service = ContractMesh(db.open_database(database_url), actor="tester")
    yield service
    service.sessions.kw["bind"].dispose()


@pytest.fixture
def project(cm):
    return cm.create_project("OUT-1", "Outsourcing (invented)", commencement_date=dt.date(2026, 1, 5),
                             holidays=["2026-04-03"])


@pytest.fixture
def requirement(cm, project):
    return cm.create_requirement("OUT-1", "SEC-4.2", "Daily backup", "The supplier backs up customer data daily.",
                                 source_reference="Appendix 7, 4.2", owner="Security lead")

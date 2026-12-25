"""An older database is brought up to this version's schema, and keeps what is in it: on SQLite, and on
PostgreSQL when CONTRACTMESH_TEST_POSTGRES is set (conftest.py)."""

import datetime as dt
from pathlib import Path

import pytest
from coremesh.errors import ConflictError, ValidationError
from sqlalchemy import create_engine, inspect, select, text

from contractmesh import db, migrations, models
from contractmesh.service import ContractMesh

LONG_LINK = "https://example.sharepoint.com/sites/Kontrakter/Delte%20dokumenter/" + "%C3%A6" * 300 + ".pdf"


def _open(url):
    return ContractMesh(db.open_database(url), actor="tester")


def _close(cm):
    cm.sessions.kw["bind"].dispose()


def _sql(url, *statements):
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            for statement in statements:
                conn.execute(text(statement))
    finally:
        engine.dispose()


def _fill(cm):
    cm.create_project("OLD-1", "From 0.1.0 (invented)", commencement_date=dt.date(2026, 1, 5))
    r = cm.create_requirement("OLD-1", "R-1", "Backup", "Backups are taken daily.", source_reference="7.2")
    c = cm.create_contract("OLD-1", "C-1", "Outsourcing")
    d = cm.add_document(c.id, "Appendix 7")
    cm.add_document_version(d.id, "1.0", location="https://example.com/a7.pdf")
    cm.register_evidence("Backup report", "https://example.com/report.pdf", project_id=r.project_id,
                         requirement_ids=[r.id])


def _contents(url):
    """Every row of every table, and the audit log: what a migration must leave as it was."""
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return {t.name: sorted(tuple(map(str, row)) for row in conn.execute(select(t)))
                    for t in models.Base.metadata.sorted_tables}
    finally:
        engine.dispose()


def _make_it_0_1_0(url):
    """What 0.1.0 left: no schema version, and on PostgreSQL the two addresses limited to 500 characters."""
    statements = ["DROP TABLE contractmesh_meta"]
    if url.startswith("postgresql"):
        statements += ["ALTER TABLE evidence ALTER COLUMN reference TYPE VARCHAR(500)",
                       "ALTER TABLE contract_document_versions ALTER COLUMN location TYPE VARCHAR(500)"]
    _sql(url, *statements)


def _version(url):
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            return migrations.version(conn)
    finally:
        engine.dispose()


def test_a_new_database_has_the_current_schema_version(database_url):
    _close(_open(database_url))
    assert _version(database_url) == migrations.SCHEMA_VERSION


def test_a_database_from_0_1_0_is_migrated_and_keeps_everything(database_url):
    cm = _open(database_url)
    _fill(cm)
    _close(cm)
    _make_it_0_1_0(database_url)
    before = _contents(database_url)
    assert _version(database_url) is None

    cm = _open(database_url)
    assert _version(database_url) == migrations.SCHEMA_VERSION
    assert _contents(database_url) == before
    assert cm.verify_audit()["ok"]
    # what version 2 is for: a long address is kept, also on PostgreSQL
    e = cm.register_evidence("Long link", LONG_LINK)
    assert len(e.reference) > 1000 and [x.reference for x in cm.evidence() if x.id == e.id] == [LONG_LINK]
    _close(cm)
    if database_url.startswith("sqlite"):     # a copy of the file as it was, beside it
        path = Path(database_url[len("sqlite:///"):])
        assert [p.name.split("-")[1:3] for p in path.parent.glob(path.name + ".before-schema-*")] == [["schema", "2"]]


def test_activities_from_schema_version_3_get_versions(database_url):
    cm = _open(database_url)
    cm.create_project("P-3", "Old")
    a = cm.create_activity("P-3", "A-1", "Restore", owner="Ida")
    cm.set_activity_state(a.id, "IMPLEMENTED")
    _close(cm)
    _sql(database_url, "DROP TABLE activity_decisions",
         *(f"ALTER TABLE activities DROP COLUMN {c}" for c in ("version", "done_by", "done_account")),
         "UPDATE contractmesh_meta SET value = '3' WHERE key = 'schema_version'")
    cm = _open(database_url)
    old = cm.activities("P-3")[0]["activity"]
    assert (old.version, old.done_by, old.state) == (1, None, "IMPLEMENTED")
    e = cm.register_evidence("Log", "Case 7")
    with pytest.raises(ValidationError, match="own work"):              # not said who did it: then it is the owner's
        cm.verify_activity(a.id, "VERIFIED", "Ida", [e.id])
    assert cm.verify_activity(a.id, "VERIFIED", "Bo", [e.id]).state == "VERIFIED"
    _close(cm)


def test_migrating_twice_changes_nothing(database_url):
    cm = _open(database_url)
    _fill(cm)
    _close(cm)
    before = _contents(database_url)
    _close(_open(database_url))
    assert _contents(database_url) == before and _version(database_url) == migrations.SCHEMA_VERSION


def test_a_database_from_a_newer_contractmesh_is_refused(database_url):
    _close(_open(database_url))
    _sql(database_url, "UPDATE contractmesh_meta SET value = '99' WHERE key = 'schema_version'")
    with pytest.raises(ConflictError, match="schema version 99"):
        db.open_database(database_url)
    assert _version(database_url) == 99


def test_a_column_no_migration_adds_is_named_and_add_column_fills_it(database_url):
    cm = _open(database_url)
    cm.create_project("P-1", "Kept (invented)")
    _close(cm)
    _sql(database_url, "ALTER TABLE projects DROP COLUMN archived")

    with pytest.raises(ConflictError, match=r"projects\.archived"):   # as when a step is forgotten
        db.open_database(database_url)

    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:
            migrations.add_column(conn, "projects", "archived", False)
            migrations.add_column(conn, "projects", "archived", True)    # there already: nothing happens
        column = {c["name"]: c for c in inspect(engine).get_columns("projects")}["archived"]
    finally:
        engine.dispose()
    if database_url.startswith("postgresql"):
        assert column["nullable"] is False
    cm = _open(database_url)
    assert [(p.key, p.archived) for p in cm.projects(include_archived=True)] == [("P-1", False)]
    _close(cm)


def test_every_step_up_to_the_version_is_there():
    assert sorted(migrations.MIGRATIONS) == list(range(migrations.BASELINE + 1, migrations.SCHEMA_VERSION + 1))


def test_a_text_longer_than_its_column_is_refused_saying_which(cm):
    with pytest.raises(ValidationError, match="name of a Project is longer than 200"):
        cm.create_project("LONG", "x" * 201)
    p = cm.create_project("OK", "Fits")
    with pytest.raises(ValidationError, match="name of a Project"):
        cm.update_project("OK", name="y" * 201)
    assert [x.name for x in cm.projects()] == [p.name]


def test_times_are_utc_whatever_the_servers_zone_postgres(postgres_url):
    url = postgres_url
    zoned = url + ("&" if "?" in url else "?") + "options=-c%20timezone%3DAmerica/New_York"
    cm = _open(zoned)
    p = cm.create_project("TZ", "Time zones (invented)")
    _close(cm)
    cm = _open(url)
    kept = next(x for x in cm.projects() if x.key == "TZ").created_at
    _close(cm)
    assert abs((kept.replace(tzinfo=dt.timezone.utc) - p.created_at).total_seconds()) < 60

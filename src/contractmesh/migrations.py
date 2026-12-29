"""
The database's schema version, and the steps that bring an older database up to it.

`create_all` adds a table a database lacks, never a column or a changed column. Those get a numbered step in
MIGRATIONS, run in order, in one transaction, when the program opens the database. The version is kept in
`contractmesh_meta`; a database without it is from 0.1.0, version 1. A database from a newer ContractMesh is
refused instead of being changed.

Rules for a step:
- It can run on a database that already has the change (a new database is made with the current models, and
  is then taken through every step): look before changing.
- A new column gets a value for the rows already there (`add_column`). A changed column keeps every value.
- When a model changes, raise SCHEMA_VERSION and add the step. If it is forgotten, the program says which
  column the database lacks on start, and `test_migrations.py` fails.

Why not Alembic: one developer, about 25 tables, a change now and then. A step here is a few lines in the
package, tested on SQLite and PostgreSQL; Alembic adds a migration folder, an environment and SQLite's batch
mode to keep in order, for features (autogeneration, downgrades, branches) that are not needed.
"""

import contextlib
import datetime as dt
import logging
import sqlite3
from typing import Any, Callable, Dict, List, Optional

from coremesh.errors import ConflictError
from coremesh.files import make_private
from sqlalchemy import Column, MetaData, String, Table, delete, insert, inspect, select, text
from sqlalchemy.engine import Connection

from . import models

log = logging.getLogger(__name__)

SCHEMA_VERSION = 5
BASELINE = 1            # the schema of 0.1.0, which did not record a version
META = Table("contractmesh_meta", MetaData(), Column("key", String(64), primary_key=True),
             Column("value", String(255)))


def _quote(conn: Connection, name: str) -> str:
    return str(conn.dialect.identifier_preparer.quote(name))


def add_column(conn: Connection, table: str, column: str, value: Any = None) -> None:
    """Adds a column of the model to a table that lacks it, and gives the rows already there `value`."""
    if column in {c["name"] for c in inspect(conn).get_columns(table)}:
        return
    col = models.Base.metadata.tables[table].c[column]
    t, c = _quote(conn, table), _quote(conn, column)
    log.info("Adding column %s.%s", table, column)
    conn.execute(text(f"ALTER TABLE {t} ADD COLUMN {c} {col.type.compile(conn.dialect)}"))
    if value is not None:
        conn.execute(models.Base.metadata.tables[table].update().values({column: value}))
    if not col.nullable and conn.dialect.name == "postgresql":   # SQLite cannot add the rule afterwards
        conn.execute(text(f"ALTER TABLE {t} ALTER COLUMN {c} SET NOT NULL"))


def widen_to_text(conn: Connection, table: str, column: str) -> None:
    """A column that was VARCHAR(n) becomes TEXT. Only PostgreSQL enforced the length; SQLite needs nothing."""
    if conn.dialect.name != "postgresql":
        return
    found = {c["name"]: c["type"] for c in inspect(conn).get_columns(table)}.get(column)
    if isinstance(found, String) and getattr(found, "length", None):
        log.info("Widening column %s.%s to TEXT", table, column)
        conn.execute(text(f"ALTER TABLE {_quote(conn, table)} ALTER COLUMN {_quote(conn, column)} TYPE TEXT"))


def _2_long_locations(conn: Connection) -> None:
    """Version 2: where evidence and a contract document are kept can be a long address (a SharePoint link with
    its encoded path is easily more than 500 characters)."""
    widen_to_text(conn, "evidence", "reference")
    widen_to_text(conn, "contract_document_versions", "location")


def _3_evidence_history(conn: Connection) -> None:
    """Version 3: reviews and corrections of evidence are records of their own (create_all adds the tables). A review
    from before is known from the evidence itself, and becomes the first when something is changed."""
    add_column(conn, "evidence", "corrected_since_review")


def _4_activity_decisions(conn: Connection) -> None:
    """Version 4: an activity has versions, says who did it, and keeps each verification as a record of its own
    (create_all adds the table). Who did an earlier one is not known."""
    add_column(conn, "activities", "version", 1)
    add_column(conn, "activities", "done_by")
    add_column(conn, "activities", "done_account")


def _5_limits(conn: Connection) -> None:
    """Version 5: a requirement has its limits as figures, and the suppliers it need not be passed on to."""
    add_column(conn, "requirements", "terms", [])
    add_column(conn, "requirements", "terms_version")
    add_column(conn, "requirements", "not_passed_on", [])


MIGRATIONS: Dict[int, Callable[[Connection], None]] = {
    2: _2_long_locations, 3: _3_evidence_history, 4: _4_activity_decisions,
    5: _5_limits}


def version(conn: Connection) -> Optional[int]:
    if not inspect(conn).has_table(META.name):
        return None
    row = conn.execute(select(META.c.value).where(META.c.key == "schema_version")).first()
    return int(row[0]) if row else None


def missing_columns(conn: Connection) -> List[str]:
    inspector = inspect(conn)
    out = []
    for table in models.Base.metadata.sorted_tables:
        have = {c["name"] for c in inspector.get_columns(table.name)}
        out += [f"{table.name}.{c.name}" for c in table.columns if c.name not in have]
    return out


def _copy_before(engine: Any, current: int) -> Optional[str]:
    """A copy of a SQLite file before it is changed, beside it. PostgreSQL changes its schema in the
    transaction, and is backed up with its own tools."""
    url = engine.url
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return None
    target = f"{url.database}.before-schema-{current + 1}-{dt.datetime.now():%Y%m%d-%H%M%S}"
    with contextlib.closing(sqlite3.connect(url.database)) as a, contextlib.closing(sqlite3.connect(target)) as b:
        a.backup(b)
    make_private(target)
    return target


def migrate(engine: Any) -> Dict[str, Any]:
    """Brings the database at `engine` to SCHEMA_VERSION. Refuses one from a newer ContractMesh, and one that
    lacks a column no step adds."""
    with engine.connect() as conn:
        current = version(conn)
        has_data = inspect(conn).has_table(models.AUDIT_LOG.name) and conn.execute(
            select(models.AUDIT_LOG.c.seq).limit(1)).first() is not None
    if current is not None and current > SCHEMA_VERSION:
        raise ConflictError(f"The database has schema version {current}, but this ContractMesh knows only version "
                            f"{SCHEMA_VERSION}. Use a newer ContractMesh with it.")
    start = BASELINE if current is None else current
    copy = _copy_before(engine, start) if has_data and start < SCHEMA_VERSION else None
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(4711002)"))    # one process at a time
        models.Base.metadata.create_all(conn)
        META.create(conn, checkfirst=True)
        current = version(conn)                                            # another may have done it meanwhile
        start = BASELINE if current is None else current
        for step in range(start + 1, SCHEMA_VERSION + 1):
            log.info("Migrating the database to schema version %s", step)
            MIGRATIONS[step](conn)
        conn.execute(delete(META).where(META.c.key == "schema_version"))
        conn.execute(insert(META).values(key="schema_version", value=str(SCHEMA_VERSION)))
        missing = missing_columns(conn)
        if missing:
            raise ConflictError(f"The database lacks {', '.join(missing[:5])}, and no migration adds it. This is a "
                                "fault in ContractMesh: nothing was changed.")
    if copy:
        log.warning("The database was migrated from schema version %s to %s. The file as it was is kept as %s.",
                    start, SCHEMA_VERSION, copy)
    return {"from": start, "to": SCHEMA_VERSION, "copy": copy}

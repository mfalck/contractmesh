"""The database: SQLite for one person, PostgreSQL for a server. Every change is audited (coremesh.sql)."""

from typing import Any

from coremesh import sql as audit_sql
from coremesh.errors import ValidationError
from sqlalchemy import String, event
from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from . import migrations, models


class AuditedSession(Session):
    """A session whose changes are written to the audit log in the same transaction."""


audit_sql.audit_changes(AuditedSession, models.AUDIT_LOG, secret_fields=models.SECRET_FIELDS)

# What was assessed is never changed. These fields may still be set afterwards: they say that the record
# was replaced, or must be looked at again, and leave what was concluded as it was.
audit_sql.keep_history(AuditedSession, {
    models.RequirementVersion: set(),
    models.Applicability: set(),
    models.Mapping: {"ended", "needs_review"},
    models.ComplianceAssessment: {"needs_review"},
    models.RequirementNote: {"superseded", "answer", "answered_by", "answered_on"},
    models.EvidenceReview: set(),
    models.EvidenceCorrection: set(),
    models.ActivityDecision: set(),
}, never_deleted=(models.RequirementVersion, models.Applicability, models.Mapping, models.ComplianceAssessment,
                  models.EvidenceReview, models.EvidenceCorrection, models.ActivityDecision))


@event.listens_for(AuditedSession, "before_flush")
def _fits(session: Session, _context: Any, _instances: Any) -> None:
    """A text longer than its column is refused, saying which: PostgreSQL would refuse it in the driver's
    words, and SQLite would keep it."""
    for obj in list(session.new) + list(session.dirty):
        for column in sa_inspect(type(obj)).columns:
            limit = getattr(column.type, "length", None) if isinstance(column.type, String) else None
            value = getattr(obj, column.key, None)
            if limit and isinstance(value, str) and len(value) > limit:
                field = column.key.replace("_", " ")
                raise ValidationError(f"The {field} of a {type(obj).__name__} is longer than {limit:,} characters.")


def _utc(dbapi_connection: Any, _record: Any) -> None:
    # times are kept as UTC without a zone: PostgreSQL would turn an aware time into its own zone's
    with dbapi_connection.cursor() as cursor:
        cursor.execute("SET TIME ZONE 'UTC'")
    dbapi_connection.commit()


def prepare(engine: Any) -> None:
    """Adds the tables a database from an earlier version lacks, and migrates its columns."""
    models.Base.metadata.create_all(engine)
    migrations.migrate(engine)


def open_database(url: str) -> Any:
    """Opens (and creates) the database at `url`, e.g. sqlite:///contractmesh.db, and brings an older one up to
    this version's schema (migrations.py)."""
    sessions = audit_sql.open_database(url, models.Base.metadata, AuditedSession)
    engine = sessions.kw["bind"]
    if engine.dialect.name == "postgresql":
        event.listen(engine, "connect", _utc)
        engine.dispose()        # the connection create_all used was made before
    migrations.migrate(engine)
    return sessions

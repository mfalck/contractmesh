"""The database: SQLite for one person, PostgreSQL for a server. Every change is audited (coremesh.sql)."""

from typing import Any

from coremesh import sql as audit_sql
from sqlalchemy.orm import Session

from . import models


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
}, never_deleted=(models.RequirementVersion, models.Applicability, models.Mapping, models.ComplianceAssessment))


def prepare(engine: Any) -> None:
    """Adds the tables a database from an earlier version lacks."""
    models.Base.metadata.create_all(engine)


def open_database(url: str) -> Any:
    """Opens (and creates) the database at `url`, e.g. sqlite:///contractmesh.db."""
    return audit_sql.open_database(url, models.Base.metadata, AuditedSession)

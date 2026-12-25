"""Each review of evidence is kept, and a wrong reference is corrected without losing what it was."""

import pytest
from coremesh.errors import PermissionDenied, ValidationError
from fastapi.testclient import TestClient
from sqlalchemy import text

from contractmesh import db, models
from contractmesh.api import create_app
from contractmesh.service import ContractMesh


@pytest.fixture
def evidence(cm, requirement):
    return cm.register_evidence("Restore log, Q1", "case 17", project_id=requirement.project_id,
                                requirement_ids=[requirement.id], period_start="2026-01-01", period_end="2026-03-31")


def test_every_review_is_kept_with_what_it_looked_at(cm, evidence):
    cm.review_evidence(evidence.id, "INSUFFICIENT", "Ann", "March is missing", "2026-04-02")
    now = cm.review_evidence(evidence.id, "SUFFICIENT", "Bo", "", "2026-04-09")
    assert (now.state, now.reviewed_by, now.limitations) == ("SUFFICIENT", "Bo", "")
    first, second = cm.evidence_history(evidence.id)["reviews"]
    assert (first.number, first.state, first.reviewed_by, str(first.reviewed_on), first.limitations) == (
        1, "INSUFFICIENT", "Ann", "2026-04-02", "March is missing")
    assert (second.number, second.state) == (2, "SUFFICIENT")
    assert first.looked_at["reference"] == "case 17" and first.looked_at["period_end"] == "2026-03-31"


def test_a_correction_keeps_what_it_was_and_who_said_why(cm, evidence):
    cm.act_as("carl")
    e = cm.correct_evidence(evidence.id, "The case number was mistyped", reference=" case 71 ", title=evidence.title)
    assert e.reference == "case 71" and e.corrected_since_review is not True      # nobody had reviewed it
    c, = cm.evidence_history(evidence.id)["corrections"]
    assert (c.changes, c.reason, c.corrected_by, c.after_review) == (
        {"reference": ["case 17", "case 71"]}, "The case number was mistyped", "carl", 0)


def test_a_review_of_something_else_is_marked_until_it_is_reviewed_again(cm, evidence):
    cm.review_evidence(evidence.id, "SUFFICIENT", "Ann")
    e = cm.correct_evidence(evidence.id, "Clearer", title="Restore log, first quarter")
    assert not e.corrected_since_review and cm.dashboard("OUT-1")["evidence_corrected"] == []   # the same document
    e = cm.correct_evidence(evidence.id, "Wrong case", reference="case 71")
    assert e.state == "SUFFICIENT" and e.corrected_since_review                    # marked, not concluded for you
    assert [x["id"] for x in cm.dashboard("OUT-1")["evidence_corrected"]] == [e.id]
    assert cm.evidence_history(e.id)["reviews"][0].looked_at["reference"] == "case 17"
    assert not cm.review_evidence(e.id, "SUFFICIENT", "Ann").corrected_since_review
    assert cm.dashboard("OUT-1")["evidence_corrected"] == []


@pytest.mark.parametrize("reason,fields,why", [
    ("", {"reference": "case 71"}, "Say why"), ("x", {"reference": " "}, "where it is kept"),
    ("x", {"reference": "case 17"}, "Nothing is changed"), ("x", {}, "Nothing is changed"),
    ("x", {"kind": "RUMOUR"}, "The kind must be"), ("x", {"period_end": "2025-01-01"}, "ends before it starts"),
    ("x", {"state": "REVIEWED"}, "Unknown fields"), ("x", {"limitations": "none"}, "Unknown fields")])
def test_a_correction_that_does_not_hold_is_refused(cm, evidence, reason, fields, why):
    cm.review_evidence(evidence.id, "SUFFICIENT", "Ann")
    with pytest.raises(ValidationError, match=why):
        cm.correct_evidence(evidence.id, reason, **fields)
    assert cm.evidence_history(evidence.id)["corrections"] == [] and cm.evidence()[0].reference == "case 17"


def test_the_history_cannot_be_changed_or_deleted(cm, evidence):
    cm.review_evidence(evidence.id, "REVIEWED", "Ann")
    cm.correct_evidence(evidence.id, "Wrong case", reference="case 71")
    for cls, field in ((models.EvidenceReview, "reviewed_by"), (models.EvidenceCorrection, "reason")):
        with pytest.raises(Exception, match=cls.__name__), cm.write() as s:
            setattr(s.query(cls).one(), field, "someone else")
        with pytest.raises(Exception, match=cls.__name__), cm.write() as s:
            s.delete(s.query(cls).one())
    assert cm.verify_audit()["ok"]


@pytest.mark.parametrize("then", ["review", "correct"])
def test_a_review_from_an_earlier_version_becomes_the_first(database_url, then):
    url = database_url
    old = ContractMesh(db.open_database(url))
    e = old.register_evidence("Log", "case 1")
    old.review_evidence(e.id, "REVIEWED", "Ann", "Only May", "2026-06-01")
    with old.sessions.kw["bind"].begin() as c:      # as a database was before there was a history
        c.execute(text("DROP TABLE evidence_reviews"))
        c.execute(text("DROP TABLE evidence_corrections"))
        c.execute(text("ALTER TABLE evidence DROP COLUMN corrected_since_review"))
        c.execute(text("UPDATE contractmesh_meta SET value = '2'"))
    old.sessions.kw["bind"].dispose()
    new = ContractMesh(db.open_database(url))
    only, = new.evidence_history(e.id)["reviews"]
    assert (only.number, only.reviewed_by, only.limitations) == (1, "Ann", "Only May")
    if then == "review":
        new.review_evidence(e.id, "INSUFFICIENT", "Bo", "Too short")
        assert [(r.number, r.reviewed_by) for r in new.evidence_history(e.id)["reviews"]] == [(1, "Ann"), (2, "Bo")]
    else:
        assert new.correct_evidence(e.id, "Wrong case", reference="case 2").corrected_since_review
        found = new.evidence_history(e.id)
        assert found["reviews"][0].looked_at["reference"] == "case 1" and found["corrections"][0].after_review == 1
    new.sessions.kw["bind"].dispose()


def test_over_the_api(cm, evidence):
    client = TestClient(create_app(cm))
    viewer, editor = ({"Authorization": f"Bearer {cm.create_token(r, r)}"} for r in ("viewer", "editor"))
    path = f"/api/v1/evidence/{evidence.id}"
    client.post(f"{path}/review", json={"state": "REVIEWED", "reviewed_by": "Ann"}, headers=editor)
    body = {"reason": "Wrong case", "reference": "case 71"}
    assert client.post(f"{path}/correct", json=body, headers=viewer).status_code == 403
    assert client.post(f"{path}/correct", json={"reference": "case 71"}, headers=editor).status_code == 422
    assert client.post(f"{path}/correct", json=body, headers=editor).json()["corrected_since_review"] is True
    found = client.get(f"{path}/history", headers=viewer).json()
    assert found["evidence"]["reference"] == "case 71" and found["reviews"][0]["reviewed_by"] == "Ann"
    assert found["corrections"][0]["changes"] == {"reference": ["case 17", "case 71"]}
    assert client.get("/api/v1/evidence/none/history", headers=viewer).status_code == 404


def test_a_viewer_corrects_nothing(cm, evidence):
    cm.act_as("reader", role="viewer")
    with pytest.raises(PermissionDenied):
        cm.correct_evidence(evidence.id, "x", reference="case 71")


def test_the_correction_names_who_is_signed_in(cm, evidence):
    client = TestClient(create_app(cm))
    client.post(f"/api/v1/evidence/{evidence.id}/correct", json={"reason": "Wrong case", "reference": "case 71"},
                headers={"Authorization": f"Bearer {cm.create_token('lead', 'editor')}"})
    assert cm.evidence_history(evidence.id)["corrections"][0].corrected_by == "token:lead"

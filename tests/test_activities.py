"""Activities are verified by someone else than the one who did them, and a verification is of one version only."""

import datetime as dt

import pytest
from coremesh.errors import ConflictError, ValidationError
from fastapi.testclient import TestClient

from contractmesh import models
from contractmesh.api import create_app


@pytest.fixture
def gap(cm, project):
    return cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION")


@pytest.fixture
def evidence(cm, project):
    return cm.register_evidence("Restore log", "Case 7", project_id=project.id)


@pytest.fixture
def activity(cm, gap):
    a = cm.create_activity("OUT-1", "A-1", "Restore", gap_ids=[gap.id], owner="Ida")
    return cm.set_activity_state(a.id, "IMPLEMENTED")


def one(cm):
    return cm.activities("OUT-1")[0]["activity"]


def test_nobody_verifies_their_own_work(cm, activity, evidence):
    assert activity.done_by == "Ida"                                    # the owner, unless another is named
    with pytest.raises(ValidationError, match="own work"):
        cm.verify_activity(activity.id, "VERIFIED", " IDA ", [evidence.id])
    cm.set_activity_state(activity.id, "IMPLEMENTED", done_by="Eva")
    with pytest.raises(ValidationError, match="own work"):
        cm.verify_activity(activity.id, "VERIFIED", "Eva", [evidence.id])
    assert cm.verify_activity(activity.id, "VERIFIED", "Ida", [evidence.id]).verified_by == "Ida"


def test_with_a_login_the_account_counts_and_not_only_the_name(cm, activity, evidence):
    cm.act_as("ida", "u1", "editor")
    cm.set_activity_state(activity.id, "IMPLEMENTED")
    with pytest.raises(ValidationError, match="own work"):
        cm.verify_activity(activity.id, "VERIFIED", "Bo", [evidence.id])
    cm.act_as("bo", "u2", "editor")
    assert cm.verify_activity(activity.id, "VERIFIED", "Bo", [evidence.id]).state == "VERIFIED"


def test_a_verification_is_of_the_version_that_was_read(cm, activity, evidence):
    cm.update_activity(activity.id, evidence_ids=[evidence.id])
    assert (one(cm).version, one(cm).state) == (2, "IMPLEMENTED")
    with pytest.raises(ConflictError, match="now version 2"):
        cm.verify_activity(activity.id, "VERIFIED", "Bo", version=1)
    cm.verify_activity(activity.id, "VERIFIED", "Bo", version=2, comment="Read the log")
    d, = cm.activity_decisions(activity.id)
    assert (d.version, d.result, d.description, d.evidence_ids, d.done_by, d.decided_by, d.comment) == (
        2, "VERIFIED", "Restore", [evidence.id], "Ida", "Bo", "Read the log")
    assert d.decided_on == dt.date.today()


def test_a_change_afterwards_needs_a_new_verification(cm, activity, evidence):
    cm.verify_activity(activity.id, "VERIFIED", "Bo", [evidence.id])
    assert cm.update_activity(activity.id, owner="Eva", priority="HIGH").state == "VERIFIED"
    other = cm.register_evidence("Another log", "Case 8")
    a = cm.update_activity(activity.id, evidence_ids=[evidence.id, other.id])
    assert (a.state, a.verification, a.done_by) == ("IMPLEMENTED", "NOT_VERIFIED", "Ida")
    cm.verify_activity(activity.id, "VERIFIED", "Bo")
    cm.set_activity_state(activity.id, "CLOSED")
    a = cm.update_activity(activity.id, description="Restore everything")
    assert (a.state, a.verification, a.done_by, a.completed_on) == ("IN_PROGRESS", "NOT_VERIFIED", None, None)
    with pytest.raises(ValidationError, match="verify it first"):
        cm.set_activity_state(activity.id, "CLOSED")
    assert [d.description for d in cm.activity_decisions(activity.id)] == ["Restore", "Restore"]


def test_a_failed_verification_is_kept_and_never_changed(cm, activity, gap):
    a = cm.verify_activity(activity.id, "VERIFICATION_FAILED", "Bo", comment="Only half")
    assert (a.state, a.verification) == ("IN_PROGRESS", "VERIFICATION_FAILED")
    for change in (lambda s, d: setattr(d, "result", "VERIFIED"), lambda s, d: s.delete(d)):
        with pytest.raises(ConflictError), cm.write() as s:
            change(s, s.query(models.ActivityDecision).one())
    assert cm.gaps("OUT-1")[0].state == "OPEN" and cm.verify_audit()["ok"]


def test_what_is_due_soon(cm, activity, gap):
    day = dt.date.today() + dt.timedelta(days=5)
    cm.update_activity(activity.id, target_date=day)
    cm.update_gap(gap.id, target_date=day)
    late = cm.create_activity("OUT-1", "A-2", "Write it down", target_date=day)
    d = cm.dashboard("OUT-1", 14)
    assert [x["key"] for x in d["gaps_soon"]] == ["GAP-1"]
    assert [x["id"] for x in d["activities_soon"]] == [late.id]          # the other is done
    assert cm.dashboard("OUT-1", 2)["activities_soon"] == []


def test_the_verifications_over_the_api(cm, activity, evidence):
    client = TestClient(create_app(cm, open_without_token=True), "http://localhost")
    where = f"/api/v1/activities/{activity.id}"
    body = {"result": "VERIFIED", "verified_by": "Ida", "evidence_ids": [evidence.id], "version": 1}
    assert client.post(f"{where}/verification", json=body).status_code == 422
    assert client.post(f"{where}/verification", json={**body, "verified_by": "Bo"}).status_code == 200
    assert [x["decided_by"] for x in client.get(f"{where}/verifications").json()] == ["Bo"]

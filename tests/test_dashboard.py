"""The dashboard: each indicator, where it points, and that nothing unknown looks fine."""

import datetime as dt

from conftest import CONTROL, RISK
from fastapi.testclient import TestClient

from contractmesh import adapters
from contractmesh.api import create_app


def day(n):
    return (dt.date.today() + dt.timedelta(days=n)).isoformat()


def test_milestones(cm, project):
    cm.create_milestone("OUT-1", "M-1", "Passed", date=day(-1))
    soon = cm.create_milestone("OUT-1", "M-2", "Soon", date=day(5))
    cm.create_milestone("OUT-1", "M-3", "Later", date=day(90))
    cm.create_milestone("OUT-1", "M-4", "Relative", days=10)
    cm.update_project("OUT-1", commencement_date=None)
    d = cm.dashboard("OUT-1")
    assert [[m["key"] for m in d[k]] for k in ("milestones_passed", "milestones_soon", "undated_milestones")] == [
        ["M-1"], ["M-2"], ["M-4"]]
    cm.update_milestone(soon.id, reached_on=day(0))
    assert cm.dashboard("OUT-1")["milestones_soon"] == []


def test_missing_and_weak_evidence(cm, requirement):
    assert [r["key"] for r in cm.dashboard("OUT-1")["without_evidence"]] == ["SEC-4.2"]
    e = cm.register_evidence("Report", "dms://r", project_id=requirement.project_id)
    cm.assess_compliance(requirement.id, "COMPLIANT", "As the report says.", "Lead", evidence_ids=[e.id],
                         review_by=day(-1))
    d = cm.dashboard("OUT-1")
    assert d["without_evidence"] == [] and d["reviews_overdue"][0]["key"] == "SEC-4.2"
    assert d["concluded_on_weak_evidence"][0]["evidence"] == {e.id: "REGISTERED"}      # it exists: not enough
    assert [x["id"] for x in d["evidence_not_reviewed"]] == [e.id]
    cm.review_evidence(e.id, "INSUFFICIENT", "Lead", limitations="Covers half the period.")
    d = cm.dashboard("OUT-1")
    assert d["evidence_insufficient"][0]["why"] == "Covers half the period."
    assert d["concluded_on_weak_evidence"][0]["evidence"] == {e.id: "INSUFFICIENT"}
    cm.review_evidence(e.id, "SUFFICIENT", "Lead")
    assert cm.dashboard("OUT-1")["concluded_on_weak_evidence"] == []


def test_a_requirement_that_does_not_apply_is_not_missing_anything(cm, requirement):
    cm.decide_applicability(requirement.id, "NOT_APPLICABLE", "Lead", justification="No customer data here.")
    d = cm.dashboard("OUT-1")
    assert d["without_evidence"] == d["without_control"] == []


def test_a_risk_is_to_be_reassessed_until_riskmesh_has_answered_after_the_change(cm, requirement):
    gap = cm.create_gap("OUT-1", "GAP-1", "Files", "IMPLEMENTATION", requirement_id=requirement.id, control=CONTROL)
    cm.link_risk(RISK, gap_id=gap.id)
    mock = adapters.RiskMeshMock()

    def analyse():
        r = cm.prepare_analysis("OUT-1", "How much?", risks=[RISK])
        cm.send_analysis(r.id, mock)
        return cm.fetch_analysis(r.id, mock)
    analyse()              # RiskMesh does not know the risk: that is no answer about it
    assert cm.dashboard("OUT-1")["risks_to_reassess"][0]["why"] == ["RiskMesh has not answered about it"]
    mock.risks[RISK["id"]] = {"id": RISK["id"], "name": "Loss"}
    analyse()
    assert cm.dashboard("OUT-1")["risks_to_reassess"] == []
    cm.control_changed(CONTROL["id"], "The restore test failed")
    assert cm.dashboard("OUT-1")["risks_to_reassess"][0]["why"] == ["The control changed: The restore test failed"]
    analyse()
    assert cm.dashboard("OUT-1")["risks_to_reassess"] == []
    e = cm.register_evidence("Restore test", "dms://t")
    cm.update_gap(gap.id, closure_criteria="Restored.")
    cm.set_gap_state(gap.id, "CLOSED", evidence_ids=[e.id])
    assert cm.dashboard("OUT-1")["risks_to_reassess"][0]["why"] == ["Gap GAP-1 was closed"]


def test_an_analysis_keeps_the_control_status_it_was_based_on(cm, requirement):
    gap = cm.create_gap("OUT-1", "GAP-1", "Files", "IMPLEMENTATION", control=CONTROL)
    cm.link_risk(RISK, gap_id=gap.id)
    mesh = adapters.AssuranceMeshMock()
    mesh.controls[CONTROL["id"]] = {"control": CONTROL, "state": "ACTIVE", "version": 1, "dimensions": {
        "DESIGN": {"conclusion": "INEFFECTIVE", "assessment_id": "a"}}}
    cm.sync_controls(mesh)
    kept = cm.prepare_analysis("OUT-1", "How much?", risks=[RISK]).control_status
    assert [(k["id"], k["dimensions"]["DESIGN"]["conclusion"]) for k in kept] == [(CONTROL["id"], "INEFFECTIVE")]
    mesh.controls[CONTROL["id"]]["dimensions"]["DESIGN"]["conclusion"] = "EFFECTIVE"
    cm.sync_controls(mesh)
    assert cm.analysis_requests("OUT-1")[0].control_status == kept


def test_filters_leave_only_what_belongs_to_the_requirements_left(cm, project, requirement):
    contract = cm.create_contract("OUT-1", "MSA", "Master")
    other = cm.create_requirement("OUT-1", "R-2", "Logging", "Text", source_reference="x", contract_id=contract.id)
    cm.create_gap("OUT-1", "G-1", "x", "DOCUMENTATION", requirement_id=requirement.id, severity="HIGH")
    cm.create_gap("OUT-1", "G-2", "y", "DOCUMENTATION", requirement_id=other.id, severity="LOW")
    cm.assess_compliance(other.id, "NON_COMPLIANT", "No logs.", "Lead")
    assert cm.dashboard("OUT-1")["open_gaps"] == {"LOW": 1, "MEDIUM": 0, "HIGH": 1, "CRITICAL": 0}
    for only in ({"contract": "MSA"}, {"compliance": "NON_COMPLIANT"}):
        d = cm.dashboard("OUT-1", **only)
        assert d["requirements"] == 1 and d["open_gaps"]["HIGH"] == 0 and d["open_gaps"]["LOW"] == 1
    assert cm.dashboard("OUT-1", owner="Security lead")["open_gaps"]["HIGH"] == 1
    assert [r["requirement"].key for r in cm.requirements("OUT-1", compliance="NOT_ASSESSED")] == ["SEC-4.2"]


def test_every_item_points_to_a_record_that_can_be_read(cm, requirement):
    gap = cm.create_gap("OUT-1", "G-1", "x", "DOCUMENTATION", target_date=day(-3))
    cm.create_activity("OUT-1", "A-1", "Do", gap_ids=[gap.id], target_date=day(-3))
    cm.create_milestone("OUT-1", "M-1", "Live", date=day(-3))
    cm.register_evidence("Old", "dms://o", project_id=requirement.project_id, expires=day(-3))
    client = TestClient(create_app(cm))
    h = {"Authorization": f"Bearer {cm.create_token('v', 'viewer')}"}
    d = client.get("/api/v1/projects/OUT-1/dashboard", headers=h).json()
    links = {x["href"] for items in d.values() if isinstance(items, list) for x in items if "href" in x}
    assert {link.split("/")[3] for link in links} == {"requirements", "gaps", "activities", "milestones", "evidence"}
    assert all(client.get(link, headers=h).status_code == 200 for link in links)

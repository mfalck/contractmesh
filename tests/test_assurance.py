"""Reading the controls from AssuranceMesh: what is flagged, and that nothing is concluded."""

import copy

import pytest
from conftest import CONTROL, OBJECTIVE, RISK, objective_status
from coremesh.errors import ConflictError
from fastapi.testclient import TestClient

from contractmesh import adapters
from contractmesh.api import create_app

IMPLEMENTATION = {"app": "assurancemesh", "type": "control_implementation", "id": "impl-a", "label": "Platform A"}


def dimensions(conclusion="EFFECTIVE", number=1, of=""):
    return {d: {"conclusion": conclusion, "assessment_id": f"{d}-{number}{of}", "on_current_version": True,
                "overdue_review": False, "failed_tests_since": 0}
            for d in ("DESIGN", "IMPLEMENTATION", "OPERATING_EFFECTIVENESS")}


def status(changed_at="2020-01-01T00:00:00+00:00"):
    parts = [{"id": i, "scope": i, "state": "IMPLEMENTED", "dimensions": dimensions(of=i), "open_findings": 0}
             for i in ("impl-a", "impl-b")]
    return {"control": dict(CONTROL), "state": "ACTIVE", "version": 1, "dimensions": dimensions(),
            "implementations": parts, "open_findings": {"HIGH": 0}, "changed_at": changed_at}


@pytest.fixture
def mesh():
    mock = adapters.AssuranceMeshMock()
    mock.controls[CONTROL["id"]] = status()
    return mock


@pytest.fixture
def compliant(cm, requirement):
    cm.map_control(requirement.id, CONTROL, coverage="FULL", rationale="Covers it.")
    return cm.assess_compliance(requirement.id, "COMPLIANT", "Tested.", "Lead", control_assessments=[
        {"app": "assurancemesh", "type": "control_assessment", "id": "OPERATING_EFFECTIVENESS-1", "label": "Test"}])


def test_a_failed_control_flags_the_conclusion_but_does_not_change_it(cm, compliant, mesh):
    cm.link_risk(RISK, requirement_id=compliant.requirement_id)
    first = cm.sync_controls(mesh)
    assert first["referred_to"] == 1 and first["changed"] == []
    assert cm.sync_controls(mesh)["changed"] == []                       # reading again flags nothing
    mesh.controls[CONTROL["id"]]["dimensions"]["OPERATING_EFFECTIVENESS"].update(
        conclusion="INEFFECTIVE", assessment_id="OPERATING_EFFECTIVENESS-2")
    out = cm.sync_controls(mesh)
    assert out["changed"][0]["what"] == "operating effectiveness is now INEFFECTIVE (was EFFECTIVE)"
    assert out["assessments"] == [compliant.id] and out["risks_to_reassess"][0]["id"] == RISK["id"]
    row = cm.requirements("OUT-1")[0]
    assert row["compliance"] == "COMPLIANT" and "INEFFECTIVE" in row["needs_review"]
    assert cm.dashboard("OUT-1")["controls_to_review"][0]["why"] == ["operating effectiveness: INEFFECTIVE"]
    assert "Read from AssuranceMesh" in [e["reason"] for e in cm.audit_log(entity_type="ComplianceAssessment")]
    cm.assess_compliance(compliant.requirement_id, "NON_COMPLIANT", "The control does not work.", "Lead")
    assert cm.sync_controls(mesh)["changed"] == []


@pytest.mark.parametrize("change, said", [
    (lambda s: s.update(version=2), "description is now version 2"),
    (lambda s: s.update(state="RETIRED"), "now RETIRED"),
    (lambda s: s["open_findings"].update(HIGH=1), "open findings: 1"),
    (lambda s: s["dimensions"]["DESIGN"].update(failed_tests_since=1), "a test of design failed"),
    (lambda s: s["dimensions"]["DESIGN"].update(overdue_review=True), "review of design is overdue"),
    (lambda s: s["implementations"].pop(), "implementations changed")])
def test_what_counts_as_a_change(cm, compliant, mesh, change, said):
    cm.sync_controls(mesh)
    change(mesh.controls[CONTROL["id"]])
    assert said in cm.sync_controls(mesh)["changed"][0]["what"]


def finding(key, severity="HIGH"):
    return {"id": f"id-{key}", "key": key, "title": "Something", "severity": severity, "state": "OPEN"}


def test_a_severe_finding_shows_when_the_number_stays_the_same(cm, compliant, mesh):
    c = mesh.controls[CONTROL["id"]]
    c.update(open_findings={"LOW": 1}, severe_findings=[])
    cm.sync_controls(mesh)
    assert cm.dashboard("OUT-1")["controls_to_review"] == []
    c.update(open_findings={"LOW": 0, "HIGH": 1}, severe_findings=[finding("F-7")])
    out = cm.sync_controls(mesh)
    assert out["changed"][0]["what"] == "a new open finding: F-7 (HIGH)" and out["assessments"] == [compliant.id]
    assert "F-7" in cm.requirements("OUT-1")[0]["needs_review"]
    assert cm.dashboard("OUT-1")["controls_to_review"][0]["why"] == ["open finding: F-7 (HIGH)"]
    assert cm.sync_controls(mesh)["changed"] == []                       # said once; it stays on what needs attention
    c.update(open_findings={"CRITICAL": 1}, severe_findings=[finding("F-7", "CRITICAL")])
    assert cm.sync_controls(mesh)["changed"][0]["what"] == "the finding F-7 is now CRITICAL (was HIGH)"
    c.update(open_findings={}, severe_findings=[])
    assert "open findings: 0" in cm.sync_controls(mesh)["changed"][0]["what"]
    assert cm.dashboard("OUT-1")["controls_to_review"] == []


def test_an_assurancemesh_that_does_not_name_its_findings(cm, compliant, mesh):
    c = mesh.controls[CONTROL["id"]]
    c["open_findings"] = {"LOW": 1}
    cm.sync_controls(mesh)
    c["open_findings"] = {"LOW": 0, "CRITICAL": 1}
    assert cm.sync_controls(mesh)["changed"][0]["what"] == "open findings that are high or critical: 1 (was 0)"
    assert cm.dashboard("OUT-1")["controls_to_review"][0]["why"] == ["open findings that are high or critical: 1"]
    c["severe_findings"] = [finding("F-1", "CRITICAL")]                  # it is newer now: nobody knows if F-1 is new
    assert cm.sync_controls(mesh)["changed"] == []
    assert cm.dashboard("OUT-1")["controls_to_review"][0]["why"] == ["open finding: F-1 (CRITICAL)"]


def test_a_new_assessment_with_the_same_conclusion_flags_nothing(cm, compliant, mesh):
    cm.sync_controls(mesh)
    mesh.controls[CONTROL["id"]]["dimensions"] = dimensions(number=2)
    assert cm.sync_controls(mesh)["changed"] == []


def test_a_mapping_to_one_implementation_follows_that_one(cm, requirement, mesh):
    cm.map_control(requirement.id, IMPLEMENTATION, coverage="FULL", rationale="Only platform A is in scope.")
    cm.sync_controls(mesh)
    a, b = mesh.controls[CONTROL["id"]]["implementations"]
    b["dimensions"]["IMPLEMENTATION"]["conclusion"] = "INEFFECTIVE"
    assert cm.sync_controls(mesh)["changed"] == []
    a["dimensions"]["IMPLEMENTATION"]["conclusion"] = "INEFFECTIVE"
    assert cm.sync_controls(mesh)["changed"][0]["id"] == "impl-a"


def test_a_conclusion_that_names_an_assessment_is_flagged_without_a_mapping(cm, requirement, mesh):
    a = cm.assess_compliance(requirement.id, "COMPLIANT", "Tested.", "Lead", control_assessments=[
        {"app": "assurancemesh", "type": "control_assessment", "id": "DESIGN-1", "label": "Design"}])
    cm.sync_controls(mesh)
    mesh.controls[CONTROL["id"]]["dimensions"]["DESIGN"] = {"conclusion": "INEFFECTIVE", "assessment_id": "DESIGN-2"}
    assert cm.sync_controls(mesh)["assessments"] == [a.id]


def test_the_first_reading_flags_what_was_recorded_before_the_last_change(cm, compliant):
    late = adapters.AssuranceMeshMock()
    late.controls[CONTROL["id"]] = status("2999-01-01T00:00:00Z")
    out = cm.sync_controls(late)
    assert out["assessments"] == [compliant.id] and "2999-01-01" in out["changed"][0]["what"]


def test_a_control_that_is_gone_or_never_was(cm, project, compliant, mesh):
    cm.map_control(compliant.requirement_id, {**CONTROL, "id": "typo"})
    assert cm.sync_controls(mesh)["not_found"] == ["typo"]
    assert {c["id"]: c["why"] for c in cm.dashboard("OUT-1")["controls_to_review"]} == {
        "typo": ["not found in AssuranceMesh"]}
    before = copy.deepcopy(mesh.controls)
    mesh.controls = {"other": {**status(), "control": {**CONTROL, "id": "other"}, "implementations": []}}
    assert "no longer in AssuranceMesh" in cm.sync_controls(mesh)["changed"][0]["what"]
    mesh.controls = before
    assert "again" in cm.sync_controls(mesh)["changed"][0]["what"]
    mesh.controls = {}
    with pytest.raises(ConflictError, match="right one"):
        cm.sync_controls(mesh)


def test_when_assurancemesh_is_down_what_was_read_stays(cm, compliant, mesh):
    assert cm.dashboard("OUT-1")["controls_as_of"] is None
    assert cm.dashboard("OUT-1")["controls_to_review"][0]["why"] == ["never read from AssuranceMesh"]
    cm.sync_controls(mesh)
    read = cm.dashboard("OUT-1")["controls_as_of"]
    mesh.available = False
    with pytest.raises(adapters.Unavailable):
        cm.sync_controls(mesh)
    assert cm.dashboard("OUT-1")["controls_as_of"] == read is not None


def test_the_api_reads_when_asked(cm, compliant, mesh):
    client = TestClient(create_app(cm, assurancemesh=mesh))
    editor = {"Authorization": f"Bearer {cm.create_token('e', 'editor')}"}
    viewer = {"Authorization": f"Bearer {cm.create_token('v', 'viewer')}"}
    assert client.post("/api/v1/controls/sync", headers=viewer).status_code == 403
    assert client.post("/api/v1/controls/sync", headers=editor).json()["referred_to"] == 1
    assert client.get("/api/v1/controls/status", headers=viewer).json()[0]["target_id"] == CONTROL["id"]
    mesh.available = False
    assert client.post("/api/v1/controls/sync", headers=editor).status_code == 503
    assert TestClient(create_app(cm)).post("/api/v1/controls/sync", headers=editor).status_code == 409


def test_with_the_real_assurancemesh(cm, requirement, tmp_path):
    pytest.importorskip("assurancemesh", reason="AssuranceMesh is not installed here")
    from assurancemesh import db
    from assurancemesh.api import create_app as assurance_app
    from assurancemesh.service import AssuranceMesh
    am = AssuranceMesh(db.open_database(f"sqlite:///{tmp_path / 'am.db'}"), actor="tester")
    control = am.create_control("CTL-1", "Backup", "Daily.")
    place = am.add_implementation("CTL-1", "Platform A", state="IMPLEMENTED")
    a = am.assess("CTL-1", "IMPLEMENTATION", "EFFECTIVE", "In place.", "Lead", implementation_id=place.id)
    client = TestClient(assurance_app(am), headers={"Authorization": f"Bearer {am.create_token('cm', 'viewer')}"})
    adapter = adapters.AssuranceMeshHttp("http://testserver", None, client=client)
    cm.map_control(requirement.id, {**CONTROL, "id": control.id}, coverage="FULL", rationale="Covers it.")
    cm.map_control(requirement.id, {**IMPLEMENTATION, "id": place.id}, coverage="FULL", rationale="In scope.")
    done = cm.assess_compliance(requirement.id, "COMPLIANT", "In place.", "Lead", control_assessments=[
        {"app": "assurancemesh", "type": "control_assessment", "id": a.id, "label": "In place"}])
    first = cm.sync_controls(adapter)
    assert (first["referred_to"], first["not_found"], first["changed"]) == (2, [], [])
    am.assess("CTL-1", "IMPLEMENTATION", "INEFFECTIVE", "Switched off.", "Lead", implementation_id=place.id)
    second = cm.sync_controls(adapter)
    assert {c["id"] for c in second["changed"]} == {control.id, place.id} and second["assessments"] == [done.id]


# -- control objectives -------------------------------------------------------------------------------------

@pytest.fixture
def met(cm, requirement, mesh):
    mesh.objectives[OBJECTIVE["id"]] = objective_status()
    cm.map_control(requirement.id, OBJECTIVE, coverage="FULL", rationale="It is what the contract asks for.")
    return cm.assess_compliance(requirement.id, "COMPLIANT", "Measured.", "Lead", control_assessments=[
        {"app": "assurancemesh", "type": "objective_assessment", "id": "oa-1", "label": "Met", "status": "MET"}])


def test_a_mapping_to_an_objective_concludes_nothing(cm, requirement, mesh):
    mesh.objectives[OBJECTIVE["id"]] = objective_status()
    cm.map_control(requirement.id, OBJECTIVE)
    out = cm.sync_controls(mesh)
    row = cm.requirements("OUT-1")[0]
    assert out["referred_to"] == 1 and row["compliance"] == "NOT_ASSESSED"
    assert cm.dashboard("OUT-1")["controls_to_review"] == []


@pytest.mark.parametrize("changed, said", [
    ({"conclusion": "NOT_MET", "assessment_id": "oa-2"}, "the conclusion on the objective is now NOT_MET (was MET)"),
    ({"version": 2}, "the objective's target is now version 2"), ({"state": "RETIRED"}, "the objective is now RETIRED"),
    ({"missed_since": 1}, "a measurement after the conclusion is off the target"),
    ({"overdue_review": True}, "the review of the objective is overdue"),
    ({"controls": []}, "the controls that serve the objective changed")])
def test_an_objective_that_changed_flags_the_conclusion_but_does_not_change_it(cm, met, mesh, changed, said):
    assert cm.sync_controls(mesh)["changed"] == [] and cm.sync_controls(mesh)["changed"] == []
    mesh.objectives[OBJECTIVE["id"]] = objective_status(**changed)
    out = cm.sync_controls(mesh)
    assert said in out["changed"][0]["what"] and out["assessments"] == [met.id] and out["mappings"]
    row = cm.requirements("OUT-1")[0]
    assert row["compliance"] == "COMPLIANT" and row["needs_review"].startswith("The objective changed: ")
    assert cm.sync_controls(mesh)["changed"] == []


def test_a_control_behind_the_objective_that_stopped_working_is_seen(cm, met, mesh):
    cm.sync_controls(mesh)
    mesh.objectives[OBJECTIVE["id"]]["controls"][0]["dimensions"]["OPERATING_EFFECTIVENESS"] = "INEFFECTIVE"
    assert cm.sync_controls(mesh)["changed"][0]["what"] == (
        "of the control CTL-1, operating effectiveness is now INEFFECTIVE (was EFFECTIVE)")
    assert cm.dashboard("OUT-1")["controls_to_review"][0]["why"] == [
        "of the control CTL-1, operating effectiveness is INEFFECTIVE"]


def test_a_conclusion_that_names_an_objectives_assessment_is_flagged_without_a_mapping(cm, met, mesh):
    cm.end_mapping(cm.requirement(met.requirement_id)["mappings"][0].id, "Not needed")
    assert cm.sync_controls(mesh)["referred_to"] == 1
    mesh.objectives[OBJECTIVE["id"]] = objective_status(conclusion="NOT_MET", assessment_id="oa-2")
    assert cm.sync_controls(mesh)["assessments"] == [met.id]


@pytest.mark.parametrize("answer, there", [(404, 1), (200, 2)])
def test_an_assurancemesh_without_objectives_still_answers(answer, there):
    import httpx

    def respond(request):
        if request.url.path.endswith("/objectives/status"):
            return httpx.Response(answer, json=[objective_status()] if answer == 200 else {"detail": "Not Found"})
        return httpx.Response(200, json=[status()])
    client = httpx.Client(transport=httpx.MockTransport(respond), base_url="http://127.0.0.1")
    assert len(adapters.AssuranceMeshHttp("http://127.0.0.1", None, client=client).statuses()) == there

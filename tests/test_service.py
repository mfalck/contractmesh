"""The MVP's acceptance criteria, through the service (the API and command line call the same)."""

import datetime as dt

import pytest
from conftest import ASSESSMENT, CONTROL, RISK
from coremesh.errors import ConflictError, PermissionDenied, ValidationError
from sqlalchemy import select

from contractmesh import adapters, deadlines, models
from contractmesh.service import ContractMesh


def test_1_projects_and_contracts_are_kept_apart(cm, project):
    other = cm.create_project("OUT-2", "Another (invented)")
    supplier = cm.create_party(models.Supplier, name="Example Hosting A/S", tier="CRITICAL")
    c = cm.create_contract("OUT-1", "MSA", "Master agreement", supplier_id=supplier.id,
                           effective_date="2026-01-05", expiration_date="2030-01-04", status="ACTIVE")
    assert [x.key for x in cm.contracts("OUT-1")] == ["MSA"] and cm.contracts(other.key) == []
    with pytest.raises(ValidationError, match="expire before"):
        cm.update_contract(c.id, expiration_date="2025-01-01")
    with pytest.raises(ConflictError, match="already exists"):
        cm.create_project("OUT-1", "Twice")
    cm.update_project("OUT-2", archived=True)
    assert [p.key for p in cm.projects()] == ["OUT-1"]
    assert {p.key for p in cm.projects(include_archived=True)} == {"OUT-1", "OUT-2"}


def test_2_and_3_a_requirement_keeps_its_source_and_can_have_children(cm, project, requirement):
    doc = cm.add_document(cm.create_contract("OUT-1", "MSA", "Master").id, "Appendix 7 Security", number="7")
    v = cm.add_document_version(doc.id, "1.2", issued="2026-01-01", location="dms://contracts/msa/app7")
    child = cm.create_requirement("OUT-1", "SEC-4.2.1", "Offsite copy", "A copy is kept off site.",
                                  source_version_id=v.id, source_section="4.2.1", parent_id=requirement.id)
    full = cm.requirement(requirement.id)
    assert [c.key for c in full["children"]] == ["SEC-4.2.1"]
    assert cm.requirement(child.id)["versions"][0].source_version_id == v.id
    with pytest.raises(ValidationError, match="where the requirement comes from"):
        cm.create_requirement("OUT-1", "X", "No source", "Text")
    with pytest.raises(ValidationError, match="below itself"):
        cm.update_requirement(requirement.id, parent_id=child.id)
    assert cm.export_rows("OUT-1")[1]["source"] == "Appendix 7 Security 1.2, 4.2.1"


def test_the_kinds_of_requirement_are_not_the_same(cm, project):
    for kind in models.REQUIREMENT_KINDS:
        cm.create_requirement("OUT-1", kind, kind.title(), "Text", source_reference="x", kind=kind)
    assert {r["requirement"].kind for r in cm.requirements("OUT-1", kind="REGULATORY")} == {"REGULATORY"}
    with pytest.raises(ValidationError, match="kind must be one of"):
        cm.create_requirement("OUT-1", "Y", "Y", "Text", source_reference="x", kind="NICE_TO_HAVE")


def test_4_interpretation_and_applicability_are_apart_from_the_text(cm, requirement):
    first = cm.add_note(requirement.id, "Daily means every calendar day.", statement="ASSUMPTION")
    cm.add_note(requirement.id, "Daily means every working day, as agreed.", statement="FACT")
    q = cm.add_note(requirement.id, "Does daily include weekends?", kind="QUESTION")
    cm.answer_question(q.id, "No: working days.", "Customer's security officer")
    with pytest.raises(ConflictError):
        cm.answer_question(q.id, "Again", "x")
    with pytest.raises(ValidationError, match="does not \\(fully\\) apply"):
        cm.decide_applicability(requirement.id, "NOT_APPLICABLE", "Security lead")
    cm.decide_applicability(requirement.id, "PARTIALLY_APPLICABLE", "Security lead",
                            justification="Only systems in scope of Appendix 3.")
    notes = cm.requirement(requirement.id)["notes"]
    assert [n.superseded for n in notes if n.kind == "INTERPRETATION"] == [True, False]
    assert notes[0].id == first.id and cm.requirement(requirement.id)["versions"][0].text.startswith("The supplier")
    assert cm.requirements("OUT-1")[0]["applicability"] == "PARTIALLY_APPLICABLE"


def test_5_to_8_mapping_and_compliance_are_separate_and_need_grounds(cm, requirement):
    m = cm.map_control(requirement.id, CONTROL, coverage="PARTIAL", rationale="Covers the database, not files.")
    assert cm.requirements("OUT-1")[0]["compliance"] == "NOT_ASSESSED"      # a mapping concludes nothing
    with pytest.raises(ValidationError, match="must be in assurancemesh"):
        cm.map_control(requirement.id, {**CONTROL, "app": "riskmesh"})
    with pytest.raises(ValidationError, match="rationale"):
        cm.map_control(requirement.id, CONTROL, coverage="FULL")
    with pytest.raises(ValidationError, match="must rest on something"):
        cm.assess_compliance(requirement.id, "COMPLIANT", "It is fine.", "Security lead")
    e = cm.register_evidence("Backup test report 2026", "dms://evidence/backup-2026", kind="CONTROL_TEST",
                             project_id=requirement.project_id, expires="2027-01-31")
    a = cm.assess_compliance(requirement.id, "COMPLIANT", "Tested restore, January.", "Security lead",
                             control_assessments=[ASSESSMENT], evidence_ids=[e.id], statement="FACT")
    assert a.control_assessments[0]["status"] == "EFFECTIVE"
    m2 = cm.map_control(requirement.id, CONTROL, coverage="FULL", rationale="Files added.")
    full = cm.requirement(requirement.id)
    assert [x.ended for x in full["mappings"]] == [True, False] and m2.replaces == m.id


def test_assessed_records_cannot_be_changed_afterwards(cm, requirement):
    a = cm.assess_compliance(requirement.id, "NON_COMPLIANT", "No backup of files.", "Security lead")
    with pytest.raises(ConflictError), cm.write() as s:
        s.get(models.ComplianceAssessment, a.id).conclusion = "COMPLIANT"
    with pytest.raises(ConflictError), cm.write() as s:
        s.delete(s.get(models.ComplianceAssessment, a.id))


def test_9_to_12_gap_activity_and_risk(cm, project, requirement):
    gap = cm.create_gap("OUT-1", "GAP-1", "Files are not backed up", "IMPLEMENTATION", requirement_id=requirement.id,
                        control=CONTROL, finding={"app": "assurancemesh", "type": "finding", "id": "f-3",
                                                  "label": "Files missing in the backup"},
                        severity="HIGH", owner="Ops lead", target_date="2026-03-31")
    with pytest.raises(ValidationError, match="closure criteria"):
        cm.set_gap_state(gap.id, "CLOSED")
    cm.update_gap(gap.id, closure_criteria="A restore test of files passes.")
    with pytest.raises(ValidationError, match="evidence"):
        cm.set_gap_state(gap.id, "CLOSED")
    act = cm.create_activity("OUT-1", "ACT-1", "Add file shares to the backup", gap_ids=[gap.id], target_days=60,
                             target_day_kind="WORKING", owner="Ops lead")
    cm.set_activity_state(act.id, "IMPLEMENTED")
    with pytest.raises(ValidationError, match="verify it first"):
        cm.set_activity_state(act.id, "CLOSED")
    with pytest.raises(ValidationError, match="Verification needs evidence"):
        cm.verify_activity(act.id, "VERIFIED", "Security lead")
    e = cm.register_evidence("Restore test of files", "dms://evidence/restore-files")
    done = cm.verify_activity(act.id, "VERIFIED", "Security lead", evidence_ids=[e.id])
    assert (done.state, done.verification) == ("VERIFIED", "VERIFIED")
    assert cm.gaps("OUT-1")[0].state == "OPEN"            # a verified activity does not close the gap
    closed = cm.set_gap_state(gap.id, "CLOSED", evidence_ids=[e.id])
    assert closed.closed_on == dt.date.today()
    with pytest.raises(ValidationError, match="reopened"):
        cm.set_gap_state(gap.id, "OPEN")
    link = cm.link_risk(RISK, gap_id=gap.id, rationale="Lost files cannot be restored.")
    assert link.risk["id"] == "risk-42"
    with pytest.raises(ValidationError, match="must be in riskmesh"):
        cm.link_risk({**RISK, "app": "assurancemesh"}, gap_id=gap.id)


def test_13_and_14_risk_analysis_goes_through_the_adapter_and_is_kept(cm, project):
    mock = adapters.RiskMeshMock()
    mock.risks["risk-42"] = {"id": "risk-42", "name": "Loss of customer data"}
    r = cm.prepare_analysis("OUT-1", "What does the backup gap mean for the loss?", risks=[RISK])
    sent = cm.send_analysis(r.id, mock)
    answered = cm.fetch_analysis(sent.id, mock)
    assert answered.state == "ANSWERED" and answered.result["risks"][0]["id"] == "risk-42"
    assert answered.result["invented"] is True and answered.result["run_id"] == sent.remote_id


def test_18_contractmesh_works_when_riskmesh_is_down(cm, project):
    down = adapters.RiskMeshMock(available=False)
    r = cm.prepare_analysis("OUT-1", "Anything?", risks=[RISK])
    failed = cm.send_analysis(r.id, down)
    assert failed.state == "FAILED" and "switched off" in failed.error
    assert cm.analysis_requests("OUT-1")[0].question == "Anything?"   # kept, can be sent again
    assert cm.send_analysis(r.id, adapters.RiskMeshMock()).state == "SENT"


def test_15_the_dashboard_lists_what_needs_attention(cm, project, requirement):
    cm.create_requirement("OUT-1", "SEC-5", "No owner yet", "Text", source_reference="x")
    cm.create_gap("OUT-1", "GAP-1", "Something", "DOCUMENTATION", severity="CRITICAL", target_date="2020-01-01")
    d = cm.dashboard("OUT-1")
    assert d["requirements"] == 2 and [x["key"] for x in d["without_owner"]] == ["SEC-5"]
    assert len(d["without_control"]) == 2 and d["compliance"] == {"NOT_ASSESSED": 2}
    assert d["open_gaps"]["CRITICAL"] == 1 and d["gaps_past_target"][0]["key"] == "GAP-1"
    assert "score" not in str(d)


def test_17_history_shows_what_was_assessed_on_which_version(cm, requirement):
    cm.map_control(requirement.id, CONTROL, coverage="FULL", rationale="Covers it.")
    first = cm.assess_compliance(requirement.id, "NON_COMPLIANT", "Missing files.", "Security lead")
    with pytest.raises(ValidationError, match="why the requirement changed"):
        cm.revise_requirement(requirement.id, "New text", "")
    v2 = cm.revise_requirement(requirement.id, "Backed up daily and kept 90 days.", "Amendment 2")
    full = cm.requirement(requirement.id)
    assert [v.number for v in full["versions"]] == [1, 2] and v2.source_reference == "Appendix 7, 4.2"
    assert full["assessments"][0].version_id == full["versions"][0].id == first.version_id
    row = cm.requirements("OUT-1")[0]
    assert row["compliance_on_version"] is False and "Amendment 2" in row["needs_review"]
    assert full["mappings"][0].needs_review


def test_a_changed_control_flags_what_rests_on_it(cm, requirement):
    cm.map_control(requirement.id, CONTROL, coverage="FULL", rationale="Covers it.")
    cm.assess_compliance(requirement.id, "COMPLIANT", "Tested.", "Security lead", control_assessments=[ASSESSMENT])
    gap = cm.create_gap("OUT-1", "GAP-1", "x", "OPERATING_EFFECTIVENESS", control=CONTROL)
    cm.link_risk(RISK, gap_id=gap.id)
    out = cm.control_changed(CONTROL["id"], "The restore test failed")
    assert out["risks_to_reassess"][0]["id"] == "risk-42" and out["assessments"]
    assert cm.requirements("OUT-1")[0]["compliance"] == "COMPLIANT"   # flagged for review, not changed


def test_relative_deadlines_count_calendar_or_working_days(cm, project):
    start = dt.date(2026, 1, 5)    # a Monday
    assert deadlines.due(start, 10, "CALENDAR", []) == dt.date(2026, 1, 15)
    assert deadlines.due(start, 10, "WORKING", []) == dt.date(2026, 1, 19)
    assert deadlines.due(dt.date(2026, 3, 30), 5, "WORKING", ["2026-04-03"]) == dt.date(2026, 4, 7)
    assert deadlines.due(None, 10, "WORKING", []) is None
    cm.create_requirement("OUT-1", "R", "R", "Text", source_reference="x", deadline_days=10,
                          deadline_day_kind="WORKING")
    assert cm.requirements("OUT-1")[0]["deadline"] == dt.date(2026, 1, 19)
    cm.update_project("OUT-1", commencement_date=None)
    assert cm.requirements("OUT-1")[0]["deadline"] is None
    assert cm.dashboard("OUT-1")["undated_deadlines"][0]["key"] == "R"


def test_evidence_expires_whatever_its_review_said(cm, project):
    e = cm.register_evidence("ISAE 3402 type 2", "dms://isae/2025", kind="ISAE_3402", expires="2026-01-01",
                             period_start="2025-01-01", period_end="2025-12-31")
    with pytest.raises(ValidationError, match="limitations"):
        cm.review_evidence(e.id, "INSUFFICIENT", "Security lead")
    reviewed = cm.review_evidence(e.id, "SUFFICIENT", "Security lead")
    assert reviewed.state == "SUFFICIENT" and ContractMesh.evidence_state(reviewed, dt.date(2026, 6, 1)) == "EXPIRED"


def test_the_audit_log_records_every_change_and_who(cm, requirement):
    cm.update_requirement(requirement.id, "Owner changed hands", owner="New lead")
    log = cm.audit_log(entity_type="Requirement")
    assert [e["action"] for e in log][:2] == ["CREATE", "UPDATE"]
    assert log[1]["actor"] == "tester" and log[1]["reason"] == "Owner changed hands"
    assert log[1]["changes"]["owner"] == ["Security lead", "New lead"]
    assert cm.verify_audit()["ok"]


def test_roles_are_checked_in_the_service(cm, project):
    cm.act_as("reader", role="viewer")
    with pytest.raises(PermissionDenied):
        cm.create_project("X", "No")
    with pytest.raises(PermissionDenied):
        cm.audit_log()
    assert cm.projects()


def test_a_party_still_in_use_is_not_deleted(cm, project):
    s = cm.create_party(models.Supplier, name="Example Hosting A/S")
    svc = cm.create_party(models.Service, name="Hosting", supplier_ids=[s.id])
    with pytest.raises(ConflictError, match="Hosting"):
        cm.delete_party(models.Supplier, s.id)
    with pytest.raises(ValidationError, match="own subcontractor"):
        cm.update_party(models.Supplier, s.id, subcontractor_ids=[s.id])
    cm.delete_party(models.Service, svc.id)
    cm.delete_party(models.Supplier, s.id)
    with cm.read() as session:
        assert session.scalars(select(models.Supplier)).first() is None

"""Backup and restore, and a project's data exported whole and deleted."""

import json
import re
import sqlite3

import pytest
from conftest import CONTROL, RISK
from coremesh.errors import AuthenticationError, ConflictError, PermissionDenied, ValidationError
from sqlalchemy import delete, select, text

from contractmesh import cli, db, models, project_data
from contractmesh.service import ContractMesh


def service(path):
    return ContractMesh(db.open_database(f"sqlite:///{path}"), actor="tester")


def fill(cm, key):
    """A project with a record of every kind it can have."""
    cm.create_project(key, f"Project {key} (invented)", commencement_date="2026-01-05")
    supplier = cm.create_party(models.Supplier, name=f"Supplier {key}")
    customer = cm.create_party(models.Customer, name=f"Customer {key}")
    unit = cm.create_party(models.Service, name=f"Service {key}", supplier_ids=[supplier.id])
    contract = cm.create_contract(key, "MSA", "Master", customer_id=customer.id)
    cm.create_party(models.Agreement, customer_id=customer.id, contract_id=contract.id, service_ids=[unit.id])
    version = cm.add_document_version(cm.add_document(contract.id, "Appendix 7").id, "1.0")
    parent = cm.create_requirement(key, "R-1", "Backup", "Secret wording.", source_version_id=version.id,
                                   contract_id=contract.id, service_ids=[unit.id])
    child = cm.create_requirement(key, "R-1.1", "Offsite", "Text", source_reference="x", parent_id=parent.id)
    cm.link_requirements(child.id, parent.id)
    cm.add_note(parent.id, "Every day.")
    cm.decide_applicability(parent.id, "APPLICABLE", "Lead")
    cm.map_control(parent.id, CONTROL)
    cm.map_control(parent.id, CONTROL, coverage="PARTIAL", rationale="Databases.")
    e = cm.register_evidence("Test", "dms://t", project_id=cm.project(key).id, requirement_ids=[parent.id])
    cm.review_evidence(e.id, "SUFFICIENT", "Lead")
    cm.correct_evidence(e.id, "Mistyped", reference="dms://t1")
    cm.assess_compliance(parent.id, "COMPLIANT", "Tested.", "Lead", evidence_ids=[e.id])
    g = cm.create_gap(key, "G-1", "Files", "IMPLEMENTATION", requirement_id=parent.id, control=CONTROL)
    cm.link_risk(RISK, gap_id=g.id)
    m = cm.create_milestone(key, "M-1", "Live", days=30)
    a = cm.create_activity(key, "A-1", "Do it", gap_ids=[g.id], milestone_id=m.id)
    cm.set_activity_state(a.id, "IMPLEMENTED", done_by="Ops")
    cm.verify_activity(a.id, "VERIFICATION_FAILED", "Lead", comment="Only half")
    cm.prepare_analysis(key, "What does it cost?", risks=[RISK], gap_ids=[g.id])
    return parent, e


def counts(cm):
    return {cls: cm.count(cls) for cls, _ in project_data.owned("x")}


def test_an_export_holds_every_record_of_the_project_and_only_its(cm):
    fill(cm, "ONE")
    one = {cls.__tablename__: n for cls, n in counts(cm).items()}
    fill(cm, "TWO")
    out = json.loads(json.dumps(cm.export_project("ONE")))
    assert {name: len(rows) for name, rows in out["records"].items()} == one and all(one.values())
    assert {name: len(rows) for name, rows in out["referred_to"].items()} == {
        "agreements": 1, "services": 1, "suppliers": 1, "customers": 1, "evidence": 0,
        "evidence_reviews": 0, "evidence_corrections": 0}
    assert "TWO" not in json.dumps(out) and "Secret wording." in json.dumps(out)


@pytest.mark.parametrize("sql, said", [
    ("UPDATE requirement_versions SET text = 'Milder.'",
     "RequirementVersion .* not in the log: text"),
    ("UPDATE compliance_assessments SET conclusion = 'NON_COMPLIANT', updated_at = '2030-01-01'",
     "not in the log: conclusion"),
    ("UPDATE requirements SET parent_id = NULL", "not in the log: parent_id"),
    ("DELETE FROM mappings", "Mapping .* is gone from the database"),
])
def test_a_record_changed_past_the_program_shows(tmp_path, sql, said):
    cm = service(tmp_path / "cm.db")
    fill(cm, "ONE")
    cm.backup(str(tmp_path / "before.db"))
    assert cm.verify_audit()["ok"]
    with cm.sessions.kw["bind"].begin() as c:
        c.execute(text(sql))
    result = cm.verify_audit()
    assert not result["ok"] and re.search(said, result["errors"][0])
    with pytest.raises(ValidationError, match="have been changed"):
        cm.backup(str(tmp_path / "after.db"))


def test_every_table_is_the_projects_or_is_known_not_to_be():
    mine = {cls.__tablename__ for cls, _ in project_data.owned("x")}
    shared = {"suppliers", "customers", "services", "agreements", "control_snapshots", "api_tokens", "sso_sessions",
              "audit_log"}
    assert set(models.Base.metadata.tables) == mine | shared and not mine & shared


def test_deleting_a_project_takes_all_of_it_and_nothing_else(cm):
    fill(cm, "ONE")
    before = counts(cm)
    fill(cm, "TWO")
    with pytest.raises(ConflictError, match="Archive"):
        cm.delete_project("TWO", "TWO", "Contract ended")
    cm.update_project("TWO", archived=True)
    with pytest.raises(ValidationError, match="Repeat"):
        cm.delete_project("TWO", "ONE", "Contract ended")
    cm.delete_project("TWO", "TWO", "Contract ended")
    assert counts(cm) == before
    with cm.read() as s:
        assert sorted(a.contract_id is None for a in s.scalars(select(models.Agreement))) == [False, True]
    last = [e for e in cm.audit_log(entity_type="Project") if e["action"] == "DELETE"][-1]
    assert last["reason"] == "Contract ended" and last["changes"]["records"]["requirements"] == 2
    assert cm.verify_audit()["ok"]
    with cm.sessions.kw["bind"].begin() as c:                    # one more than the log says went with the project
        c.execute(delete(models.Mapping))
    assert not (found := cm.verify_audit())["ok"] and "Mapping records are gone" in found["errors"][0]


def test_a_project_others_rest_on_is_not_deleted(cm):
    parent, e = fill(cm, "ONE")
    cm.create_project("TWO", "Another")
    other = cm.create_requirement("TWO", "R", "R", "Text", source_reference="x")
    shared = cm.register_evidence("Shared", "dms://s", requirement_ids=[parent.id, other.id])
    cm.review_evidence(shared.id, "SUFFICIENT", "Lead")
    assert [len(cm.export_project("TWO")["referred_to"][x]) for x in ("evidence", "evidence_reviews")] == [1, 1]
    cm.update_project("ONE", archived=True)
    cm.assess_compliance(other.id, "COMPLIANT", "Same test.", "Lead", evidence_ids=[e.id])
    with pytest.raises(ConflictError, match="ComplianceAssessment"):
        cm.delete_project("ONE", "ONE", "Ended")
    assert cm.requirement(parent.id)["requirement"].key == "R-1"
    cm.update_project("TWO", archived=True)
    cm.delete_project("TWO", "TWO", "Ended")
    cm.delete_project("ONE", "ONE", "Ended")
    assert [(x.id, x.requirement_ids) for x in cm.evidence()] == [(shared.id, [])]


def test_only_an_administrator_deletes_backs_up_and_restores(cm, project, tmp_path):
    cm.act_as("editor", role="editor")
    for act in (lambda: cm.delete_project("OUT-1", "OUT-1", "x"), lambda: cm.backup(str(tmp_path / "x.db")),
                lambda: cm.restore(str(tmp_path / "x.db"))):
        with pytest.raises(PermissionDenied):
            act()


def test_a_backup_brings_everything_back_and_no_revoked_token(tmp_path):
    cm = service(tmp_path / "cm.db")
    fill(cm, "ONE")
    token = cm.create_token("riskmesh", "viewer")
    before = cm.export_project("ONE")["records"]
    made = cm.backup(str(tmp_path / "b" / "one.db"))["file"]
    cm.revoke_token("riskmesh")
    cm.update_project("ONE", archived=True)
    cm.delete_project("ONE", "ONE", "By mistake")
    with pytest.raises(ConflictError, match="--replace"):
        cm.restore(made)
    out = cm.restore(made, replace=True)
    assert cm.export_project("ONE")["records"] == before and cm.verify_audit()["ok"]
    with pytest.raises(AuthenticationError):
        cm.resolve_token(token)
    assert service(out["previous_kept_as"]).projects() == []


def test_a_changed_or_foreign_backup_is_refused(tmp_path):
    cm = service(tmp_path / "cm.db")
    cm.create_project("ONE", "One")
    cm.update_project("ONE", description="Changed")
    made = cm.backup(str(tmp_path / "one.db"))["file"]
    for tampering in ("DELETE FROM audit_log WHERE seq = 1", "DELETE FROM audit_log"):
        raw = sqlite3.connect(made)
        raw.execute(tampering)
        raw.commit()
        raw.close()
        with pytest.raises(ValidationError, match="audit log"):
            cm.restore(made, replace=True)
    sqlite3.connect(tmp_path / "empty.db").close()
    with pytest.raises(ValidationError, match="not a database of this program"):
        cm.restore(str(tmp_path / "empty.db"), replace=True)
    assert [p.key for p in cm.projects()] == ["ONE"]


def test_the_command_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CONTRACTMESH_DB", str(tmp_path / "a.db"))
    monkeypatch.delenv("CONTRACTMESH_ASSURANCEMESH_URL", raising=False)
    assert cli.main(["project", "add", "ONE", "One"]) == 0
    assert cli.main(["project", "export", "ONE", "--out", str(tmp_path / "one.json")]) == 0
    assert cli.main(["export", "ONE", "--danish-excel", "--out", str(tmp_path / "da.csv")]) == 0
    assert "key;title;" in (tmp_path / "da.csv").read_text("utf-8-sig")
    assert json.loads((tmp_path / "one.json").read_text("utf-8"))["project"] == "ONE"
    assert cli.main(["project", "export", "ONE", "--out", str(tmp_path / "one.json")]) == 1    # never overwritten
    assert cli.main(["backup", str(tmp_path / "copy.db")]) == 0
    assert cli.main(["project", "archive", "ONE"]) == 0
    assert cli.main(["project", "delete", "ONE", "--confirm", "ONE", "--reason", "Ended"]) == 0
    assert "audit log" in capsys.readouterr().err
    assert cli.main(["restore", str(tmp_path / "copy.db"), "--replace"]) == 0
    capsys.readouterr()
    assert cli.main(["project", "list"]) == 0 and '"ONE"' in capsys.readouterr().out
    assert cli.main(["sync"]) == 1
    monkeypatch.setenv("CONTRACTMESH_ASSURANCEMESH_URL", "http://127.0.0.1:9")
    assert cli.main(["sync"]) == 1 and "could not be reached" in capsys.readouterr().err

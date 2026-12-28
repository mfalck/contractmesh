"""What a requirement builds on: another requirement, a document, a control's basis, and one end date."""
import datetime as dt

from test_assurance import CONTROL, dimensions, status

from contractmesh import assurance
from contractmesh.models import Supplier


def flagged(cm):
    return {r["requirement"].key: r["needs_review"] for r in cm.requirements("OUT-1")}


def test_a_requirement_that_builds_on_a_changed_one_is_flagged(cm, project, requirement):
    other = cm.create_requirement("OUT-1", "R-900", "Restore", "Restore within a day.", source_reference="annex 9")
    cm.link_requirements(other.id, requirement.id, "DEPENDS_ON")
    cm.assess_compliance(other.id, "NON_COMPLIANT", "No test yet.", "Lead")
    cm.revise_requirement(requirement.id, "Backups every hour.", "Amendment 1")
    assert "builds on changed" in flagged(cm)["R-900"]


def test_a_new_version_of_the_document_flags_what_comes_from_the_old(cm, project, requirement):
    c = cm.create_contract("OUT-1", "K-9", "Main")
    d = cm.add_document(c.id, "Appendix 3")
    old = cm.add_document_version(d.id, "v1")
    r = cm.create_requirement("OUT-1", "R-901", "Logs", "Keep logs.", source_version_id=old.id)
    cm.assess_compliance(r.id, "NON_COMPLIANT", "Not yet.", "Lead")
    new = cm.add_document_version(d.id, "v2")
    assert "Appendix 3 v2" in flagged(cm)["R-901"]
    assert [x["key"] for x in cm.dashboard("OUT-1")["source_superseded"]] == ["R-901"]
    cm.revise_requirement(r.id, "Keep logs for a year.", "v2", source_version_id=new.id)
    assert cm.dashboard("OUT-1")["source_superseded"] == []


def test_a_weak_basis_and_a_missing_period_are_read():
    before, now = status(), status()
    for x in (before, now):
        x["missing_periods"] = []
        x["dimensions"]["OPERATING_EFFECTIVENESS"].update(weak_basis=[], not_assessed_in=[])
    now["missing_periods"] = [{"implementation_id": "impl-a", "scope": "Fjordby", "period": "2026-11"}]
    now["dimensions"]["OPERATING_EFFECTIVENESS"].update(weak_basis=["NO_PERIOD"], not_assessed_in=["Klippe"])
    a, b = (assurance.targets(x)[CONTROL["id"]] for x in (before, now))
    said = assurance.changes(a, b)
    assert len(said) == 3 and set(said) <= set(assurance.attention(b))
    old = assurance.targets(status())[CONTROL["id"]]        # read from an AssuranceMesh that did not say
    assert assurance.changes(old, b) == [] and dimensions()


def test_two_end_dates_for_a_supplier_are_pointed_out(cm, project):
    s = cm.create_party(Supplier, name="Fjordby", contract_end="2027-06-30")
    c = cm.create_contract("OUT-1", "K-9", "Operation", supplier_id=s.id, status="ACTIVE", expiration_date="2027-12-31")
    assert cm.contract_dates()["suppliers"] == {s.id: dt.date(2027, 12, 31)}
    assert [x["name"] for x in cm.dashboard("OUT-1")["supplier_dates_differ"]] == ["Fjordby"]
    cm.update_party(Supplier, s.id, contract_end="2027-12-31")
    assert cm.dashboard("OUT-1")["supplier_dates_differ"] == [] and c.id in cm.contract_dates()["contracts"]


def test_the_list_says_when_it_was_made_and_what_the_controls_lack(cm, project, requirement):
    row = cm.export_rows("OUT-1")[0]
    assert set(row) == set(cm.EXPORT_COLUMNS) and row["as_of"] == dt.date.today()

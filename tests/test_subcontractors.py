"""What we owe a customer against what a subcontractor owes us: the limits, the passing on, and what is not known."""

import datetime as dt

import pytest
from coremesh.errors import ValidationError

from contractmesh import cli, terms
from contractmesh.models import Customer, Service, Supplier

SOON = dt.date.today() + dt.timedelta(days=400)
LATER = dt.date.today() + dt.timedelta(days=900)


def limit(value, unit="HOURS", comparison="AT_MOST", what="Incident notice"):
    return {"what": what, "comparison": comparison, "value": value, "unit": unit}


@pytest.mark.parametrize("ours, theirs, result", [
    (limit(4), limit(24), "LOOSER"), (limit(4), limit(2), "MEETS"), (limit(4), limit(4), "NO_MARGIN"),
    (limit(1, "DAYS"), limit(24), "NO_MARGIN"), (limit(4), limit(30, "MINUTES"), "MEETS"),
    (limit(60, "DAYS", "AT_LEAST"), limit(90, "DAYS", "AT_LEAST"), "MEETS"),
    (limit(99.9, "PERCENT", "AT_LEAST"), limit(99.5, "PERCENT", "AT_LEAST"), "LOOSER"),
    (limit(30, "DAYS"), limit(1, "MONTHS"), None),                  # a month is 28 to 31 days
    (limit(31, "DAYS"), limit(1, "MONTHS"), "MEETS"), (limit(27, "DAYS"), limit(1, "MONTHS"), "LOOSER"),
    (limit(2, "MONTHS", "AT_LEAST"), limit(50, "DAYS", "AT_LEAST"), "LOOSER"),
    (limit(1, "YEARS"), limit(12, "MONTHS"), "NO_MARGIN"), (limit(5, "DAYS"), limit(5, "WORKING_DAYS"), None),
    (limit(5, "WORKING_DAYS"), limit(3, "WORKING_DAYS"), "MEETS"), (limit(4), limit(24, comparison="AT_LEAST"), None),
    (limit(4), limit(4, "PERCENT"), None)])
def test_two_limits_are_compared_only_when_the_answer_is_certain(ours, theirs, result):
    assert terms.compare(ours, theirs) == result


@pytest.mark.parametrize("wrong", [
    [limit(-1)], [limit(float("nan"))], [limit(True)], [limit("4")], [limit(4, "FORTNIGHTS")], [limit(4, what=" ")],
    [limit(101, "PERCENT")], [limit(4, comparison="LESS")], [limit(4), limit(5, what="incident NOTICE")],
    [{"what": "x"}], {"what": "x"}, ["x"]])
def test_a_limit_that_cannot_be_read_is_refused(cm, requirement, wrong):
    with pytest.raises(ValidationError):
        cm.update_requirement(requirement.id, terms=wrong)


@pytest.fixture
def chain(cm, project):
    ops = cm.create_party(Supplier, name="Fjordby")
    service = cm.create_party(Service, name="Payroll", supplier_ids=[ops.id])
    main = cm.create_contract("OUT-1", "K-1", "Main", status="ACTIVE", expiration_date=LATER,
                              customer_id=cm.create_party(Customer, name="Nordlys").id)
    under = cm.create_contract("OUT-1", "U-1", "Operation", supplier_id=ops.id, status="ACTIVE", expiration_date=SOON)
    ours = cm.create_requirement("OUT-1", "6.1", "Incidents", "Within 4 hours.", source_reference="A",
                                 contract_id=main.id, service_ids=[service.id], terms=[limit(4)])
    theirs = cm.create_requirement("OUT-1", "U-5.1", "Incidents", "Within 24 hours.", source_reference="B",
                                   contract_id=under.id, terms=[limit(24, what="incident notice")])
    return {"ops": ops, "service": service, "main": main, "under": under, "ours": ours, "theirs": theirs}


def row(cm, key="6.1"):
    x, = cm.subcontractors("OUT-1")["suppliers"]
    return next(r for r in x["requirements"] if r["key"] == key)


def test_a_requirement_is_passed_on_when_it_is_linked_and_then_compared(cm, chain):
    assert row(cm)["state"] == "NOT_PASSED_ON"
    assert [x["key"] for x in cm.dashboard("OUT-1")["not_passed_on"]] == ["6.1"]
    cm.link_requirements(chain["ours"].id, chain["theirs"].id)
    assert row(cm)["state"] == "LOOSER" and row(cm)["passed_on_to"][0]["key"] == "U-5.1"
    found, = cm.dashboard("OUT-1")["subcontractor_looser"]
    assert found["supplier"] == "Fjordby"
    assert found["why"] == ["Incident notice: ours is at most 4 hours, theirs is at most 24 hours"]
    cm.update_requirement(chain["theirs"].id, terms=[limit(2)])
    assert row(cm)["state"] == "PASSED_ON" and cm.dashboard("OUT-1")["subcontractor_looser"] == []
    cm.update_requirement(chain["theirs"].id, terms=[limit(4)])
    assert row(cm)["state"] == "NO_MARGIN"


def test_what_cannot_be_compared_is_said_and_never_taken_as_enough(cm, chain):
    cm.link_requirements(chain["ours"].id, chain["theirs"].id)
    cm.update_requirement(chain["theirs"].id, terms=[])
    assert row(cm)["state"] == "UNCLEAR" and row(cm)["comparisons"][0]["result"] == "NOT_STATED"
    assert "no figure" in cm.dashboard("OUT-1")["subcontractor_unclear"][0]["why"][0]
    cm.update_requirement(chain["ours"].id, terms=[])
    assert row(cm)["state"] == "NO_FIGURES"


def test_figures_from_an_earlier_wording_are_not_trusted(cm, chain):
    cm.link_requirements(chain["ours"].id, chain["theirs"].id)
    cm.update_requirement(chain["theirs"].id, terms=[limit(2)])
    cm.revise_requirement(chain["theirs"].id, "Within 48 hours.", "Amendment")
    assert row(cm)["state"] == "UNCLEAR"
    assert row(cm)["why"] == ["the figures on U-5.1 are from an earlier wording"]
    cm.update_requirement(chain["theirs"].id, terms=[limit(48)])
    assert row(cm)["state"] == "LOOSER" and row(cm)["why"] == []


@pytest.mark.parametrize("changed, why", [
    ({"status": "DRAFT"}, "the contract U-1 is not in force"),
    ({"effective_date": "2020-01-01", "expiration_date": "2021-01-01"}, "the contract U-1 ended 2021-01-01")])
def test_a_contract_that_is_not_in_force_passes_nothing_on(cm, chain, changed, why):
    cm.link_requirements(chain["ours"].id, chain["theirs"].id)
    cm.update_contract(chain["under"].id, **changed)
    assert row(cm)["state"] == "NOT_PASSED_ON" and row(cm)["why"] == [why]
    assert not cm.subcontractors("OUT-1")["suppliers"][0]["in_force"]


def test_a_requirement_that_does_not_apply_is_left_out_on_our_side_and_does_not_count_on_theirs(cm, chain):
    cm.link_requirements(chain["ours"].id, chain["theirs"].id)
    cm.decide_applicability(chain["theirs"].id, "NOT_APPLICABLE", "Lead", "Agreed away")
    assert row(cm)["state"] == "NOT_PASSED_ON" and row(cm)["why"] == ["U-5.1 does not apply"]
    cm.decide_applicability(chain["ours"].id, "NOT_APPLICABLE", "Lead", "Not used")
    assert cm.subcontractors("OUT-1")["suppliers"][0]["requirements"] == []


def test_someone_can_decide_that_it_need_not_be_passed_on_and_take_it_back(cm, chain):
    for reason, who in ((" ", "Lead"), ("Ours", "")):
        with pytest.raises(ValidationError):
            cm.need_not_pass_on(chain["ours"].id, chain["ops"].id, reason, who)
    cm.need_not_pass_on(chain["ours"].id, chain["ops"].id, "Only our own duty officer", "Lead")
    assert row(cm)["state"] == "NOT_NEEDED" and row(cm)["not_needed"]["decided_by"] == "Lead"
    assert cm.dashboard("OUT-1")["not_passed_on"] == []
    cm.must_pass_on(chain["ours"].id, chain["ops"].id)
    assert row(cm)["state"] == "NOT_PASSED_ON"
    with pytest.raises(ValidationError):
        cm.must_pass_on(chain["ours"].id, chain["ops"].id)


def test_whom_a_requirement_concerns(cm, chain):
    cm.create_requirement("OUT-1", "9.9", "Policy", "Have a policy.", source_reference="A",
                          contract_id=chain["main"].id)
    assert [x["key"] for x in cm.subcontractors("OUT-1")["not_known_whom_it_concerns"]] == ["9.9"]
    other = cm.create_party(Supplier, name="Klippe")       # named on the requirement: then the service is not asked
    cm.update_requirement(chain["ours"].id, supplier_ids=[other.id])
    found = {x["supplier"]["name"]: [r["key"] for r in x["requirements"]]
             for x in cm.subcontractors("OUT-1")["suppliers"]}
    assert found == {"Fjordby": [], "Klippe": ["6.1"]}


def test_the_strictest_of_several_promises_counts(cm, chain):
    cm.link_requirements(chain["ours"].id, chain["theirs"].id)
    more = cm.create_requirement("OUT-1", "U-5.2", "Serious ones", "Within 2 hours.", source_reference="B",
                                 contract_id=chain["under"].id, terms=[limit(2)])
    cm.link_requirements(chain["ours"].id, more.id, "REFINES")
    assert row(cm)["state"] == "PASSED_ON" and row(cm)["comparisons"][0]["theirs"]["value"] == 2


def test_a_contract_that_ends_before_the_customers_is_pointed_out(cm, chain):
    ends, = cm.dashboard("OUT-1")["subcontractor_ends_first"]
    assert ends["name"] == "Fjordby" and ends["until"] == SOON and ends["why"] == [f"K-1 is until {LATER}"]
    cm.update_contract(chain["under"].id, expiration_date=None)
    assert cm.dashboard("OUT-1")["subcontractor_ends_first"] == []


def test_the_command_lists_the_worst_first(cm, chain, monkeypatch, capsys):
    cm.link_requirements(chain["ours"].id, chain["theirs"].id)
    monkeypatch.setattr(cli, "open_service", lambda *_: cm)
    assert cli.main(["subcontractors", "OUT-1"]) == 0
    said = capsys.readouterr().out
    assert "Fjordby" in said and "LOOSER" in said and "theirs is at most 24 hours" in said

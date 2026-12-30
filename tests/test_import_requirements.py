"""Requirements from a workbook: what is recognised, what is refused, and what a later edition changes.
Invented data only."""

import datetime as dt
import io

import pytest
from coremesh.errors import NotFoundError, ValidationError
from openpyxl import Workbook

from contractmesh import cli, models
from contractmesh import import_requirements as imp

HEADER = ["Krav nr.", "Overskrift", "Kravtekst", "Afsnit", "Ansvarlig", "Prioritet", "Frist", "Pris"]
BACKUP = ["SEC-1", "Backup", "Leverandøren tager backup dagligt.", "4.1", "Sikkerhed", "Høj", None, 7]


def book(*rows, header=HEADER, before=(), title="Krav"):
    wb = Workbook()
    ws = wb.active
    ws.title = title
    for r in [*before, header, *rows]:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def plan(cm, *rows, source="Bilag 7", **kw):
    options = {k: kw.pop(k) for k in ("contract", "kind") if k in kw}
    return imp.plan(cm, "OUT-1", imp.read(book(*rows, **kw)), source=source, **options)


def apply(cm, *rows, source="Bilag 7", **kw):
    return imp.apply(cm, "OUT-1", imp.read(book(*rows), "krav.xlsx"), source=source, **kw)


def by_key(cm):
    return {r["requirement"].key: r for r in cm.requirements("OUT-1")}


def test_danish_headers_below_a_title_are_found_and_the_rest_is_named(project):
    sheet = imp.read(book(BACKUP, before=[["Kravliste"], []]), r"C:\krav\liste.xlsx")
    assert (sheet.header_row, sheet.filename, sheet.unused) == (3, "liste.xlsx", ["Pris"])
    assert sheet.columns["key"] == "Krav nr." and sheet.columns["owner"] == "Ansvarlig"
    assert sheet.rows[0].number == 4


def test_a_plan_writes_nothing_and_apply_stores_with_the_source(cm, project):
    items = plan(cm, BACKUP)
    assert [(i.action, i.key, i.problems, i.warnings) for i in items] == [("create", "SEC-1", [], [])]
    assert cm.count(models.Requirement) == 0
    assert apply(cm, BACKUP)["created"] == 1
    r = by_key(cm)["SEC-1"]
    q = r["requirement"]
    assert (q.owner, q.priority, q.kind) == ("Sikkerhed", "HIGH", "CONTRACTUAL")
    assert (r["version"].text, r["version"].source_reference, r["version"].source_section) == (
        "Leverandøren tager backup dagligt.", "Bilag 7", "4.1")
    assert (r["compliance"], r["applicability"]) == ("NOT_ASSESSED", "NOT_ASSESSED")
    event = next(e for e in cm.audit_log() if e["action"] == "IMPORT")
    assert event["changes"]["file"] == "krav.xlsx" and len(event["changes"]["sha256"]) == 64
    assert cm.verify_audit()["ok"]
    assert apply(cm, BACKUP) == {"created": 0, "changed": 0, "linked": 0, "new_versions": 0, "not_changed": 0,
                                 "same": 1, "left_out": 0}


@pytest.mark.parametrize("written, date, days, kind", [
    (dt.datetime(2026, 3, 1), dt.date(2026, 3, 1), None, "CALENDAR"),
    ("2026-03-01", dt.date(2026, 3, 1), None, "CALENDAR"),
    ("1.3.2026", dt.date(2026, 3, 1), None, "CALENDAR"),
    ("31/12/2026", dt.date(2026, 12, 31), None, "CALENDAR"),
    ("30 dage efter ikrafttræden", None, 30, "CALENDAR"),
    ("10 arbejdsdage efter kontraktstart", None, 10, "WORKING"),
    ("5 working days after the commencement date", None, 5, "WORKING"),
])
def test_a_clear_deadline_is_read(cm, project, written, date, days, kind):
    row = [*BACKUP[:6], written]
    assert plan(cm, row)[0].warnings == []
    apply(cm, row)
    r = by_key(cm)["SEC-1"]["requirement"]
    assert (r.deadline, r.deadline_days, r.deadline_day_kind) == (date, days, kind)


@pytest.mark.parametrize("written", ["03/04/2026", "30 dage", "30 dage efter anmodning", 30, "efter aftale",
                                     "31.02.2026"])
def test_an_unclear_deadline_is_kept_as_written_and_no_date_is_made(cm, project, written):
    row = [*BACKUP[:6], written]
    assert "no date is set" in plan(cm, row)[0].warnings[0]
    apply(cm, row)
    r = by_key(cm)["SEC-1"]["requirement"]
    assert r.deadline is None and r.deadline_days is None and r.notes == f"Deadline as written: {written}"
    assert apply(cm, row)["same"] == 1


LIMITS_HEADER = ["Krav nr.", "Kravtekst", "Frister og niveauer"]


def limits(text):
    return imp.read(book(["1", "Text", text], header=LIMITS_HEADER)).rows[0]


@pytest.mark.parametrize("written, comparison, value, unit", [
    ("højst 4 timer", "AT_MOST", 4, "HOURS"), ("At most 4 hours.", "AT_MOST", 4, "HOURS"),
    ("mindst 99,95 %", "AT_LEAST", 99.95, "PERCENT"), (">= 99.999%", "AT_LEAST", 99.999, "PERCENT"),
    ("maks. 10 arbejdsdage", "AT_MOST", 10, "WORKING_DAYS"), ("within 30 minutes", "AT_MOST", 30, "MINUTES"),
    ("inden for 1 døgn", "AT_MOST", 1, "DAYS"), ("min. 1,5 år", "AT_LEAST", 1.5, "YEARS"),
    ("max 2 weeks", "AT_MOST", 2, "WEEKS"), ("no less than 0.125 months", "AT_LEAST", 0.125, "MONTHS"),
])
def test_a_clear_limit_is_read(written, comparison, value, unit):
    row = limits(f"RTO: løn: {written}")
    assert row.warnings == []
    assert row.values["terms"] == [{"what": "RTO: løn", "comparison": comparison, "value": value, "unit": unit}]


@pytest.mark.parametrize("written", [
    "4 timer", "Varsel: 60 dage", "Varsel: senest 60 dage", "Varsel: mindst 60 dage før", "Varsel: højst 1.500 timer",
    "Varsel: højst 4", "højst 4 timer", ": højst 4 timer", "Varsel: højst fire timer", "Varsel: højst -4 timer", 4])
def test_an_unclear_limit_is_said_and_takes_the_others_with_it(written):
    row = limits(f"Backup: højst 1 dag\n{written}")
    assert "terms" not in row.values and "is not read" in row.warnings[0]


@pytest.mark.parametrize("written, said", [("A: højst 1 dag; a: højst 2 dage", "two limits"), ("A: højst 101 %", "100"),
                                           ("A" * 121 + ": højst 1 dag", "120")])
def test_limits_that_cannot_be_stored_are_said(written, said):
    row = limits(written)
    assert "terms" not in row.values and "are left out" in row.warnings[0] and said in row.warnings[0]


def test_limits_are_stored_with_the_wording_they_stand_beside(cm, project):
    def run(text, written, **kw):
        sheet = imp.read(book(["1", text, written], header=LIMITS_HEADER))
        return imp.plan(cm, "OUT-1", sheet, source="B")[0], imp.apply(cm, "OUT-1", sheet, source="B", **kw)

    def here():
        r = by_key(cm)["1"]
        q = r["requirement"]
        return [(t["what"], t["value"]) for t in q.terms], q.terms_version, r["version"].number
    run("First", "Notice: at most 4 hours; Backup: at most 1 day")
    assert here() == ([("Notice", 4), ("Backup", 1)], 1, 1)
    assert run("First", "Backup: at most 1 day\nNotice: at most 4 hours")[1]["same"] == 1      # another order
    assert run("First", None)[1]["same"] == 1 and run("First", "as agreed")[1]["same"] == 1    # nothing is removed
    update = {"update": True, "reason": "New edition"}
    item, _ = run("Second", "Notice: at most 2 hours", **update)
    assert set(item.changes) == {"text", "terms"} and item.warnings == [] and here() == ([("Notice", 2)], 2, 2)
    for written in ("Notice: at most 2 hours", None):                 # perhaps nobody looked: a person must say so
        item, _ = run(f"Third {written}", written, **update)
        assert "terms" not in item.changes and "do not" in item.warnings[0] and here()[1] == 2
    run("Third None", "Notice: at most 3 hours", **update)
    assert here() == ([("Notice", 3)], 4, 4)


LINK_HEADER = ["Krav nr.", "Kravtekst", "Frister og niveauer", "Opfylder krav"]


@pytest.fixture
def two(cm, project):
    """A customer's contract with requirements, and a subcontractor's without."""
    ops = cm.create_party(models.Supplier, name="Fjordby")
    service = cm.create_party(models.Service, name="Payroll", supplier_ids=[ops.id])
    cm.create_contract("OUT-1", "K-1", "Main", status="ACTIVE")
    cm.create_contract("OUT-1", "U-1", "Operation", status="ACTIVE", supplier_id=ops.id)
    sheet = imp.read(book(["6.1", "Within 4 hours", "Notice: at most 4 hours", None], ["6.2", "Plan", None, None],
                          ["6.10", "Exit", None, None], ["7.10", "Audit", None, None], header=LINK_HEADER))
    imp.apply(cm, "OUT-1", sheet, source="A", contract="K-1")
    for r in cm.requirements("OUT-1"):
        cm.update_requirement(r["requirement"].id, service_ids=[service.id])
    return cm


def under(cm, *rows, contract="U-1", **kw):
    sheet = imp.read(book(*rows, header=LINK_HEADER))
    items = imp.plan(cm, "OUT-1", sheet, source="B", contract=contract)
    return items, imp.apply(cm, "OUT-1", sheet, source="B", contract=contract, **kw)


def links(cm):
    key = {r["requirement"].id: k for k, r in by_key(cm).items()}
    return {(key[x.from_id], key[x.to_id]) for i in key for x in cm.requirement(i)["links"]}


def test_two_contracts_from_excel_are_compared_at_once(two):
    items, result = under(two, ["U-5.1", "Within 24 hours", "Notice: at most 24 hours", "6.1"],
                          ["U-5.2", "Plan and exit", None, "6.2, 6.10"])
    assert [(i.action, i.links, i.warnings) for i in items] == [("create", ["6.1"], []),
                                                                ("create", ["6.2", "6.10"], [])]
    assert result["linked"] == 3 and links(two) == {("6.1", "U-5.1"), ("6.2", "U-5.2"), ("6.10", "U-5.2")}
    supplier, = two.subcontractors("OUT-1")["suppliers"]
    assert {r["key"]: r["state"] for r in supplier["requirements"]} == {
        "6.1": "LOOSER", "6.2": "NO_FIGURES", "6.10": "NO_FIGURES", "7.10": "NOT_PASSED_ON"}
    assert two.verify_audit()["ok"]


def test_links_are_added_to_those_that_are_here_and_never_removed(two):
    row = ["U-5.1", "Within 24 hours", None]
    under(two, [*row, "6.1"])
    assert under(two, [*row, "6.1"])[1]["same"] == 1 and under(two, [*row, None])[1]["same"] == 1
    items, result = under(two, [*row, "6.2"])
    assert items[0].changes == {"fulfils": (["6.1"], ["6.1", "6.2"])} and result["linked"] == 0      # only when asked
    assert under(two, [*row, "6.2"], update=True, reason="More")[1]["linked"] == 1
    assert links(two) == {("6.1", "U-5.1"), ("6.2", "U-5.1")} and by_key(two)["U-5.1"]["version"].number == 1
    assert under(two, [*row, "6.2; 6.1"])[1]["same"] == 1


@pytest.mark.parametrize("written, said", [
    ("9.9", "not in the project"), ("U-5.1", "fulfil itself"), (7.1, "not in the project"), (6.1, "'6.1' or '6.10'"),
    (dt.datetime(2026, 1, 6), "a date"), ("6.1-6.2", "not in the project")])
def test_a_number_that_is_not_certain_is_not_linked_and_it_is_said(two, written, said):
    items, result = under(two, ["U-5.1", "Text", None, written])
    assert items[0].links == [] and said in items[0].warnings[0] and (result["created"], result["linked"]) == (1, 0)


def test_a_link_outside_a_suppliers_contract_is_said_to_show_nothing(two):
    for contract in ("K-1", None):
        items, _ = under(two, [f"X-{contract}", "Text", None, "6.1"], contract=contract)
        assert items[0].links == ["6.1"] and "choose the subcontractor's contract" in items[0].warnings[0]
    under(two, ["U-1", "Text", None, None])                       # one that is here keeps its own contract
    assert under(two, ["U-1", "Text", None, "6.1"], contract=None)[0][0].warnings == []


def test_links_within_one_sheet_and_to_rows_that_fail(cm, project):
    items, result = under(cm, ["U-1", "Theirs", None, "1\n2"], ["1", "Ours", None, None], ["2", "A", None, None],
                          ["2", "B", None, None], contract=None, skip_errors=True)
    assert items[0].links == ["1"] and "'2'" in items[0].warnings[0] and result["linked"] == 1
    assert links(cm) == {("1", "U-1")}


def test_numbers_that_excel_has_changed_are_said(cm, project):
    a, b, c = plan(cm, [4.1, "A", "Text a"], [dt.datetime(2026, 2, 4), "B", "Text b"], [7, "C", "Text c"])
    assert a.key == "4.1" and "4.10 reads as 4.1" in a.warnings[0]
    assert b.action == "error" and "a date" in b.problems[0]
    assert (c.key, c.warnings) == ("7", [])


def test_rows_that_cannot_be_used_stop_everything_unless_left_out(cm, project):
    rows = [BACKUP, ["SEC-2", "Twice", "One"], ["sec-2", "Twice", "Two"], [None, "No number", "Text"],
            ["4", "A heading"]]
    items = plan(cm, *rows)
    assert [i.action for i in items] == ["create", "error", "error", "error", "skip"]
    assert "rows 3, 4" in items[1].problems[0] and items[3].problems == ["it has no number"]
    with pytest.raises(ValidationError, match="nothing was written"):
        apply(cm, *rows)
    assert cm.count(models.Requirement) == 0
    result = apply(cm, *rows, skip_errors=True)
    assert (result["created"], result["left_out"]) == (1, 4) and set(by_key(cm)) == {"SEC-1"}


def test_the_source_must_be_known(cm, project):
    assert "where it comes from" in plan(cm, BACKUP, source=None)[0].problems[0]
    header = ["Requirement ID", "Requirement", "Source"]
    item = imp.plan(cm, "OUT-1", imp.read(book(["R1", "Encrypt data. Always.", "Appendix 2"], header=header)))[0]
    assert (item.action, item.title, item.fields["source"]) == ("create", "Encrypt data", "Appendix 2")


def test_parents_in_any_order_and_no_ring(cm, project):
    header = ["No", "Text", "Parent"]

    def run(*rows, **kw):
        return imp.apply(cm, "OUT-1", imp.read(book(*rows, header=header)), source="B", **kw)
    assert run(["1.1.1", "c", "1.1"], ["1.1", "b", "1"], ["1", "a", None])["created"] == 3
    got = by_key(cm)
    assert got["1.1.1"]["requirement"].parent_id == got["1.1"]["requirement"].id
    items = imp.plan(cm, "OUT-1", imp.read(book(["1", "a", "1.1.1"], ["2", "x", "3"], ["3", "y", "2"], ["4", "z", "9"],
                                                ["5", "w", "4"], header=header)), source="B")
    assert [i.action for i in items] == ["error"] * 5
    assert items[0].problems == ["it is below itself"] and "'9' is not in" in items[3].problems[0]


def test_a_new_edition_makes_new_versions_only_when_asked_and_flags_what_was_assessed(cm, project):
    apply(cm, BACKUP, ["SEC-2", "Log", "Logs are kept a year."])
    rid = by_key(cm)["SEC-1"]["requirement"].id
    cm.assess_compliance(rid, "NON_COMPLIANT", "No backup seen", "Ann")
    new = ["SEC-1", "Backup", "Leverandøren tager backup hver time.", "4.1", None, "Kritisk", None]
    item = plan(cm, new)[0]
    assert item.action == "change" and set(item.changes) == {"text", "priority"}      # the empty owner changes nothing
    assert apply(cm, new)["not_changed"] == 1 and by_key(cm)["SEC-1"]["version"].number == 1
    with pytest.raises(ValidationError, match="Say why"):
        apply(cm, new, update=True)
    result = apply(cm, new, source="Bilag 7, 1.3", update=True, reason="Version 1.3")
    assert (result["changed"], result["new_versions"]) == (1, 1)
    r = by_key(cm)["SEC-1"]
    assert (r["version"].number, r["requirement"].priority, r["requirement"].owner) == (2, "CRITICAL", "Sikkerhed")
    assert r["version"].source_reference == "Bilag 7, 1.3" and "Version 1.3" in r["version"].change_reason
    assert "version 2" in r["needs_review"] and r["compliance"] == "NON_COMPLIANT"
    assert len(by_key(cm)) == 2                                            # one that is not in the sheet stays


def test_a_date_takes_the_place_of_a_number_of_days(cm, project):
    apply(cm, [*BACKUP[:6], "30 dage efter ikrafttræden"])
    apply(cm, [*BACKUP[:6], "2026-05-01"], update=True, reason="Fixed date")
    r = by_key(cm)["SEC-1"]["requirement"]
    assert (r.deadline, r.deadline_days) == (dt.date(2026, 5, 1), None)
    assert apply(cm, [*BACKUP[:6], "2026-05-01"])["same"] == 1


def test_columns_by_hand_and_what_is_wrong_with_them(cm, project):
    content = book(["R1", "Wording", "Someone"], header=["Our code", "What", "Owner"])
    with pytest.raises(ValidationError, match="Name the columns by hand"):
        imp.read(content)
    sheet = imp.read(content, columns={"key": "our code", "text": "What", "owner": ""})
    assert sheet.rows[0].values == {"key": "R1", "text": "Wording"} and sheet.unused == ["Owner"]
    for columns, said in (({"nonsense": "x"}, "Unknown column"),
                          ({"key": "Our code", "text": "What", "notes": "None such"}, "no column for notes")):
        with pytest.raises(ValidationError, match=said):
            imp.read(content, columns=columns)
    with pytest.raises(ValidationError, match="no sheet called"):
        imp.read(content, sheet="Other")


def test_other_files_projects_and_contracts(cm, project):
    with pytest.raises(ValidationError, match="not a readable Excel workbook"):
        imp.read(b"not a workbook")
    with pytest.raises(NotFoundError):
        plan(cm, BACKUP, contract="K9")
    contract = cm.create_contract("OUT-1", "K1", "Main contract")
    apply(cm, BACKUP, contract="K1")
    assert by_key(cm)["SEC-1"]["requirement"].contract_id == contract.id


def test_a_viewer_cannot_import(cm, project):
    from coremesh.errors import PermissionDenied
    cm.act_as("Vera", role="viewer")
    assert plan(cm, BACKUP)[0].action == "create"
    with pytest.raises(PermissionDenied):
        apply(cm, BACKUP)


def test_the_command_line(cm, project, database_url, tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("CONTRACTMESH_DB", database_url)   # the database cm uses, SQLite or PostgreSQL
    file = tmp_path / "krav.xlsx"
    file.write_bytes(book(BACKUP, ["SEC-2", "Log", "Logs kept.", None, None, None, "snarest"]))
    command = ["requirement", "import", "OUT-1", str(file), "--source", "Bilag 7"]
    assert cli.main(command) == 0
    shown = capsys.readouterr()
    assert "not read: 'Pris'" in shown.out and "2 new, 0 changed" in shown.out
    assert "note: the deadline 'snarest'" in shown.out
    assert "Nothing written" in shown.err and cm.count(models.Requirement) == 0
    assert cli.main([*command, "--apply"]) == 0 and cm.count(models.Requirement) == 2
    file.write_bytes(book(["SEC-1", BACKUP[2], "Loss of data: at most 1 day"], header=LIMITS_HEADER))
    capsys.readouterr()
    assert cli.main(command) == 0
    assert "terms: (nothing)  ->  Loss of data: at most 1 days" in capsys.readouterr().out
    assert cli.main([*command, "--column", "text"]) == 1
    assert "FIELD=HEADER" in capsys.readouterr().err


def test_a_cell_with_very_many_numbers_or_limits_is_not_used():
    row = imp.Row(1)
    imp._fulfils(row, ";".join(str(n) for n in range(5000)))
    imp._terms(row, ";".join(f"Limit {n}: at most 4 hours" for n in range(5000)))
    assert row.values == {} and len(row.warnings) == 2

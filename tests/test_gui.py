"""The desktop program, without a screen. Skipped where PySide6 is not installed."""

import ast
import datetime as dt
import os
import string
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from conftest import OBJECTIVE, objective_status  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from test_import_requirements import BACKUP, book  # noqa: E402

from contractmesh import adapters, cli, models  # noqa: E402
from contractmesh import assurance as statuses  # noqa: E402
from contractmesh import import_requirements as imp  # noqa: E402
from contractmesh.gui import dialogs, evidence, i18n, pages, parties, records, risks, widgets  # noqa: E402
from contractmesh.gui.app import MainWindow  # noqa: E402

CONTRACTS, GAPS, PLAN, IMPORT, ANALYSIS, EVIDENCE, PARTIES = 2, 3, 4, 5, 6, 7, 8
ATTENTION, REQUIREMENTS = 0, 1


@pytest.fixture
def said(monkeypatch):
    """What the message boxes said. Without this a message box would wait for a click."""
    out = []
    monkeypatch.setattr(widgets.QMessageBox, "warning", lambda parent, title, text: out.append(text))
    monkeypatch.setattr(i18n, "store_language", lambda code: None)
    i18n.set_language("en")
    yield out
    i18n.set_language("en")


@pytest.fixture
def app():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(app, cm, project, said):
    w = MainWindow(cm, "here.db")
    assert w.stack.currentIndex() == ATTENTION         # what needs someone comes first
    w.nav.setCurrentRow(REQUIREMENTS)
    yield w
    w.deleteLater()


def cells(table, column):
    return [table.item(r, column).text() for r in range(table.rowCount())]


def fill(form, **values):
    for name, value in values.items():
        field = getattr(form, name)
        if hasattr(field, "setPlainText"):
            field.setPlainText(value)
        elif hasattr(field, "setCurrentIndex"):
            field.setCurrentIndex(field.findData(value))
            assert field.currentData() == value
        else:
            field.setText(value)
    form.accept()
    return form.result_value


# -- language ---------------------------------------------------------------------------------------------

def test_every_text_in_the_code_has_a_danish_one_with_the_same_values():
    danish, used = i18n.load("da"), set()
    for file in Path(i18n.__file__).parent.glob("*.py"):
        for n in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "tr" and isinstance(n.args[0], ast.Constant):
                used.add(n.args[0].value)
    for names in (widgets.COMPLIANCE, widgets.APPLICABILITY, widgets.KIND, widgets.PRIORITY, widgets.DAYS,
                  widgets.EVIDENCE, widgets.EVIDENCE_KIND, pages.ACTIONS, dialogs.FIELD_NAMES, widgets.CONTRACT_STATUS,
                  widgets.MAPPING_KIND, widgets.COVERAGE, widgets.REVIEW, widgets.GAP_KIND, widgets.GAP_STATE,
                  widgets.ACTIVITY_STATE, widgets.VERIFICATION, widgets.CONTROL_DIMENSION, widgets.CONTROL_CONCLUSION,
                  widgets.LINK, widgets.LINK_BACK):
        used |= set(names.values())
    used |= set(evidence.CORRECTED.values()) | {name for name, _ in pages.PAGES} | {x[1] for x in pages.ATTENTION}
    used |= {t for spec in parties.FIELDS.values() for _, title, _, hint in spec for t in (title, hint) if t}
    used |= {*parties.KINDS, *parties.NEW.values(), *parties.TIER.values(), *parties.CRITICALITY.values(),
             *parties.REGULATION.values()}
    assert sorted(used - set(danish)) == []

    def values(text):
        return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)
    for english, text in danish.items():
        if "{}" in english:
            assert english.count("{}") == text.count("{}") + text.count("{!}") or english.startswith("A {} with")
        else:
            assert values(english) == values(text), english


def test_every_state_has_a_name():
    assert tuple(widgets.COMPLIANCE) == models.COMPLIANCE and tuple(widgets.APPLICABILITY) == models.APPLICABILITY
    assert tuple(widgets.KIND) == models.REQUIREMENT_KINDS and tuple(widgets.PRIORITY) == models.PRIORITY
    assert tuple(widgets.EVIDENCE) == models.EVIDENCE_STATES and tuple(widgets.EVIDENCE_KIND) == models.EVIDENCE_KINDS
    assert set(widgets.DAYS) == set(models.DAY_KINDS) and set(dialogs.FIELD_NAMES) >= {*imp.FIELDS, *imp.CHANGEABLE}
    assert tuple(widgets.MAPPING_KIND) == models.MAPPING_KINDS and tuple(widgets.COVERAGE) == models.COVERAGE
    assert tuple(widgets.REVIEW) == models.REVIEW and tuple(widgets.GAP_KIND) == models.GAP_KINDS
    assert tuple(widgets.GAP_STATE) == models.GAP_STATES and tuple(widgets.ACTIVITY_STATE) == models.ACTIVITY_STATES
    assert tuple(widgets.VERIFICATION) == models.VERIFICATION and models.SEVERITY == models.PRIORITY
    assert set(widgets.CONTRACT_STATUS) == {"DRAFT", "ACTIVE", "EXPIRED", "TERMINATED"}
    assert {kind for kind in pages.OPENS} >= {"requirement", "gap", "activity", "milestone"}
    assert [pages.PAGES[i][0] for i in sorted(set(pages.OPENS.values()))] == ["Requirements", "Contracts", "Gaps",
                                                                              "Plan"]


def test_what_is_wrong_with_a_workbook_is_said_in_danish(cm, project, said):
    i18n.set_language("da")
    rows = [[None, "No number", "Text"], [4.1, "A", "Text"], [dt.datetime(2026, 2, 4), "B", "Text"],
            ["X", "C", "Text", None, None, "Must", "efter aftale"], ["Y", "", "Text"], ["y", "", "Text"], ["Z", "Only"]]
    items = imp.plan(cm, "OUT-1", imp.read(book(*rows)))
    messages = [m for i in items for m in (*i.problems, *i.warnings)]
    assert len(messages) >= 10 and [m for m in messages if i18n.tr_message(m) == m] == []
    assert i18n.tr_message("the deadline 'x' is either of two dates: it is kept in the notes, and no date is set"
                           ) == "fristen 'x' er en af to datoer: den bevares i noterne, og der sættes ingen dato"
    for content in (b"no", book(["a"], header=["Nothing"])):
        with pytest.raises(ValueError) as e:
            imp.read(content)
        assert i18n.tr_message(str(e.value)) != str(e.value)


def test_what_the_user_wrote_is_not_translated(window, cm, said):
    cm.create_requirement("OUT-1", "R1", "Title", "Owner", source_reference="Source", owner="Critical")
    window.language.setCurrentIndex(window.language.findData("da"))
    window.change_language()
    page = window.pages[REQUIREMENTS]
    assert window.nav.item(REQUIREMENTS).text() == "Krav" and page.table.horizontalHeaderItem(1).text() == "Titel"
    assert (cells(page.table, 1), cells(page.table, 5)) == (["Title"], ["Critical"])
    assert i18n.tr_message("The requirement changed to version 2: Title") == "Kravet er ændret til version 2: Title"


# -- requirements ------------------------------------------------------------------------------------------

def test_the_requirements_are_shown_searched_and_filtered(window, cm, requirement):
    cm.create_requirement("OUT-1", "SEC-9", "Logs", "Logs are kept.", source_reference="A", deadline="2020-01-01")
    cm.decide_applicability(requirement.id, "APPLICABLE", "Lead")
    page = window.pages[REQUIREMENTS]
    window.refresh()
    assert cells(page.table, 0) == ["SEC-4.2", "SEC-9"] and page.count.text() == "2 of 2 requirements"
    page.search.setText("customer DAILY")
    assert cells(page.table, 0) == ["SEC-4.2"]
    page.table.choose(requirement.id)
    assert "The supplier backs up customer data daily." in page.text.toPlainText()
    page.search.clear()
    page.applies.setCurrentIndex(page.applies.findData("APPLICABLE"))
    assert cells(page.table, 0) == ["SEC-4.2"]
    page.choose(requirement.id)
    assert page.table.rowCount() == 2 and page.table.key() == requirement.id


def test_a_title_can_be_read_also_in_a_narrow_window(window, app, cm, requirement):
    cm.update_requirement(requirement.id, owner="The one who is responsible for security", priority="CRITICAL")
    window.resize(900, 600)
    window.show()
    for index in (0, GAPS, PLAN):
        window.nav.setCurrentRow(index)
        app.processEvents()
        for table in window.pages[index].findChildren(widgets.Table):
            assert table.columnWidth(table.stretch) >= widgets.MIN_STRETCH


def test_numbers_are_sorted_as_numbers(window, cm, project):
    for key in ("7.10", "7.2", "A-1", "7.2.1"):
        cm.create_requirement("OUT-1", key, key, "Text", source_reference="A")
    window.refresh()
    table = window.pages[REQUIREMENTS].table
    assert cells(table, 0) == ["7.2", "7.2.1", "7.10", "A-1"]
    table.sortItems(0, Qt.SortOrder.DescendingOrder)
    assert cells(table, 0) == ["A-1", "7.10", "7.2.1", "7.2"]


def test_a_contracts_wording_is_not_read_as_markup(window, cm, project):
    bad = '<img src="file:///c:/x.png"><b>Bold</b> & more'
    r = cm.create_requirement("OUT-1", "R1", bad, bad, source_reference=bad, owner=bad, notes=bad)
    cm.add_note(r.id, bad)
    window.refresh()
    window.pages[REQUIREMENTS].choose(r.id)
    text = window.pages[REQUIREMENTS].text
    assert text.toPlainText().count(bad) == 5 and "<img" not in text.toHtml()


def test_a_requirement_from_new_to_concluded(window, cm, project, said):
    page = window.pages[REQUIREMENTS]
    form = dialogs.RequirementForm(page, cm, project.id)
    assert fill(form, key="7.1", title="Logs", text="Logs are kept.", deadline="soon") is None
    assert "write the date as" in said.pop()
    assert fill(form, deadline="", days="30", day_kind="WORKING") is None
    assert "Say where the requirement comes from" in said.pop()
    r = fill(form, source="Appendix 7", priority="HIGH")
    assert (r.deadline_days, r.deadline_day_kind, r.priority, r.owner) == (30, "WORKING", "HIGH", None)

    fill(dialogs.RequirementForm(page, cm, project.id, r), owner="Lead", deadline="31.3.2026", days="")
    r = cm.requirement(r.id)["requirement"]
    assert (r.owner, r.deadline, r.deadline_days) == ("Lead", dt.date(2026, 3, 31), None)

    form = dialogs.AssessmentForm(page, cm, r)
    assert fill(form, conclusion="COMPLIANT", why="The report says so.") is None and "must rest on" in said.pop()
    e = fill(dialogs.EvidenceForm(form, cm, project.id, r.id), title="Report", reference="Case 7", kind="SOC_2")
    form._offer(e).setCheckState(Qt.CheckState.Checked)
    assert fill(form).evidence_ids == [e.id]
    assert dialogs.AssessmentForm(page, cm, r).basis.item(0).checkState() == Qt.CheckState.Unchecked

    form = dialogs.WordingForm(page, cm, r, cm.requirement(r.id)["versions"][-1])
    assert fill(form) is None and "same as before" in said.pop()
    assert fill(form, text="Logs are kept a year.") is None and "Say why" in said.pop()
    v = fill(form, reason="Version 1.3")
    assert (v.number, v.source_reference) == (2, "Appendix 7")
    fill(dialogs.ApplicabilityForm(page, cm, r), state="APPLICABLE")
    fill(dialogs.NoteForm(page, cm, r), kind="QUESTION", text="Which logs?")
    window.refresh()
    page.choose(r.id)
    text = page.text.toPlainText()
    assert "Compliant · to review" in cells(page.table, 2) and "on version 1, not the current" in text
    assert "Which logs?" in text and "Not answered" in text and not page.answer.isHidden()
    fill(dialogs.AnswerForm(page, cm, page.question()), answer="All.", by="The customer")
    window.refresh()
    assert page.answer.isHidden() and "Answer: All." in page.text.toPlainText() and said == []


def test_a_document_version_as_source_is_kept_with_a_new_wording(window, cm, project):
    c = cm.create_contract("OUT-1", "K1", "Main")
    v = cm.add_document_version(cm.add_document(c.id, "Appendix 7").id, "1.0")
    r = cm.create_requirement("OUT-1", "R1", "T", "Old", source_version_id=v.id, source_section="4")
    form = dialogs.WordingForm(window, cm, r, cm.requirement(r.id)["versions"][-1])
    new = fill(form, text="New", reason="Corrected")
    assert (new.source_version_id, new.source_reference, new.source_section) == (v.id, None, "4")


# -- what needs attention -------------------------------------------------------------------------------------

def test_what_needs_attention_opens_what_it_is_about(window, cm, requirement, said, monkeypatch):
    cm.update_requirement(requirement.id, deadline="2020-01-01")
    e = cm.register_evidence("Report", "Case 7", project_id=requirement.project_id)
    cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION", target_date="2020-01-01")
    window.nav.setCurrentRow(ATTENTION)
    page = window.pages[ATTENTION]
    assert cells(page.kinds, 0)[:2] == ["Deadline passed", "Gap past its target date"]
    assert page.kinds.key() == "deadlines_passed" and cells(page.items, 2) == ["2020-01-01"]
    page.kinds.choose("gaps_past_target")
    assert cells(page.items, 1) == ["No restore test"]

    def review(form):
        fill(form, state="INSUFFICIENT", limits="Half the period.")
        return True
    monkeypatch.setattr(dialogs.EvidenceReviewForm, "exec", review)
    page.kinds.choose("evidence_not_reviewed")
    page.items.setCurrentCell(0, 0)
    page.open_item()
    assert cm.evidence()[0].state == "INSUFFICIENT" and e.id and page.kinds.key() != "evidence_not_reviewed"
    page.kinds.choose("deadlines_passed")
    page.items.setCurrentCell(0, 0)
    page.open_item()
    assert window.stack.currentIndex() == REQUIREMENTS and said == []
    assert window.pages[REQUIREMENTS].table.key() == requirement.id


def test_evidence_is_reviewed_and_corrected_and_both_are_shown(window, cm, project, requirement, said):
    window.nav.setCurrentRow(EVIDENCE)
    page = window.pages[EVIDENCE]
    e = cm.register_evidence("Restore log", "case 17", project_id=project.id, requirement_ids=[requirement.id])
    page.refresh()
    page.choose(e.id)
    assert cells(page.table, 5) == [requirement.key]
    assert fill(dialogs.EvidenceReviewForm(page, cm, page.chosen()), state="SUFFICIENT", by="Ann").state == "SUFFICIENT"
    page.refresh()
    form = evidence.EvidenceCorrectionForm(page, cm, page.chosen(), page.requirements)
    assert fill(form, reference="case 71") is None and "Say why it is corrected" in said.pop()
    assert fill(form, reason="Mistyped").requirement_ids == [requirement.id]
    page.refresh()
    text = page.text.toPlainText()
    assert "case 17 → case 71" in text and "Mistyped" in text and "review it again" in text and "Ann" in text
    assert cells(page.table, 0) == ["Sufficient · look again"]
    page.state.setCurrentIndex(page.state.findData("EXPIRED"))
    assert cells(page.table, 0) == []
    i18n.set_language("da")
    window.build()
    window.nav.setCurrentRow(EVIDENCE)
    page = window.pages[EVIDENCE]
    page.choose(e.id)
    assert "Rettelser" in page.text.toPlainText() and "Mistyped" in page.text.toPlainText() and said == []


def test_the_page_knows_every_list_of_the_dashboard(cm, project):
    board = cm.dashboard("OUT-1")
    assert {k for k, v in board.items() if isinstance(v, list)} == {x[0] for x in pages.ATTENTION}


# -- from a workbook ----------------------------------------------------------------------------------------

@pytest.fixture
def page(window):
    window.nav.setCurrentRow(IMPORT)
    return window.pages[IMPORT]


def opened(page, tmp_path, content):
    file = tmp_path / "krav.xlsx"
    file.write_bytes(content)
    page.open_file(str(file))


def test_a_workbook_is_shown_and_then_stored(page, cm, tmp_path, said):
    opened(page, tmp_path, book(BACKUP, ["SEC-2", "Heading"]))
    assert cells(page.table, 1) == ["Cannot be used", "Left out"] and not page.store_button.isEnabled()
    page.source.setText("Bilag 7")
    page.source.editingFinished.emit()
    assert cells(page.table, 1) == ["New", "Left out"] and cm.count(models.Requirement) == 0
    page.store_button.click()
    assert cm.count(models.Requirement) == 1 and page.summary.text().startswith("Stored: 1 new")
    assert not page.store_button.isEnabled() and said == []


def test_limits_from_a_workbook_are_shown_before_and_after(page, cm, tmp_path, said):
    from test_import_requirements import LIMITS_HEADER
    page.source.setText("Bilag 7")
    opened(page, tmp_path, book(["1", "Text", "Notice: højst 4 timer"], header=LIMITS_HEADER))
    page.table.choose(2)
    assert "Notice: at most 4 hours" in page.detail.toPlainText()
    page.store_button.click()
    opened(page, tmp_path, book(["1", "Text", "Notice: højst 2 timer"], header=LIMITS_HEADER))
    page.table.choose(2)
    shown = page.detail.toPlainText()
    assert "Before: Notice: at most 4 hours" in shown and "Now: Notice: at most 2 hours" in shown and said == []


def test_links_from_a_workbook_are_shown_and_stored(page, cm, tmp_path, said):
    from test_import_requirements import LINK_HEADER
    page.source.setText("Bilag 7")
    opened(page, tmp_path, book(["1", "Ours", None, None], ["U-1", "Theirs", None, "1"], header=LINK_HEADER))
    page.table.choose(3)
    assert "Fulfils" in page.detail.toPlainText() and "choose the subcontractor's contract" in page.detail.toPlainText()
    page.store_button.click()
    assert "1 links" in page.summary.text() and said == []


def test_changes_need_a_tick_and_a_reason_and_bad_rows_a_tick(page, cm, tmp_path, said):
    imp.apply(cm, "OUT-1", imp.read(book(BACKUP)), source="Bilag 7")
    opened(page, tmp_path, book(["SEC-1", "Backup", "Backup hver time."], [None, "x", "No number"]))
    assert cells(page.table, 1) == ["Changed", "Cannot be used"] and not page.store_button.isEnabled()
    page.table.choose(2)
    assert "Backup hver time." in page.detail.toPlainText()
    page.skip_errors.setChecked(True)
    page.update_changed.setChecked(True)
    assert not page.store_button.isEnabled()
    page.reason.setText("Version 1.3")
    assert page.store_button.isEnabled()
    page.store_button.click()
    versions = cm.requirement(cm.requirements("OUT-1")[0]["requirement"].id)["versions"]
    assert [v.text for v in versions][1:] == ["Backup hver time."] and "Version 1.3" in versions[1].change_reason
    assert said == []


def test_columns_that_are_not_recognised_are_chosen_by_hand(page, tmp_path, said, monkeypatch):
    opened(page, tmp_path, book(["R1", "Wording", "A"], header=["Our code", "What", "Who"], before=[["A list"]]))
    assert "Name the columns by hand" in said.pop() and page.columns.isEnabled() and page.items == []

    def choose(form):
        assert form.sheets == {"Krav": ["Our code", "What", "Who"]}
        form.accept()
        assert "Choose the columns" in said.pop()
        for f, h in (("key", "Our code"), ("text", "What"), ("owner", "What")):
            form.columns[f].setCurrentText(h)
        form.accept()
        assert "chosen twice" in said.pop()
        form.columns["owner"].setCurrentText("Who")
        form.accept()
        return True
    monkeypatch.setattr(dialogs.ColumnsForm, "exec", choose)
    page.choose_columns()
    assert page.items[0].fields["owner"] == "A" and "Our code" in page.read_from.text()


def test_an_unreadable_file_and_another_project(page, window, cm, tmp_path, said):
    opened(page, tmp_path, b"not a workbook")
    assert "could not be used" in said.pop() and page.items == []
    opened(page, tmp_path, book(BACKUP))
    assert page.items
    other = cm.create_project("OUT-2", "Other")
    window.load_projects(other.id)
    assert page.items == [] and page.content is None


# -- the window ---------------------------------------------------------------------------------------------

def test_without_a_project_nothing_can_be_done_until_one_is_made(app, cm, said, monkeypatch):
    w = MainWindow(cm)
    for i, p in enumerate(w.pages):
        w.nav.setCurrentRow(i)
        assert p.isEnabled() is (i == PARTIES)          # suppliers and customers belong to no project

    def make(form):
        fill(form, key="NEW", name="New", commencement="1.2.2026")
        return True
    monkeypatch.setattr(dialogs.ProjectForm, "exec", make)
    w.add_project()
    assert w.project().key == "NEW" and w.pages[ANALYSIS].isEnabled() is False and said == []
    w.nav.setCurrentRow(ANALYSIS)
    assert w.pages[ANALYSIS].isEnabled()


def test_the_command_opens_the_window(app, cm, project, said, tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACTMESH_DB", str(tmp_path / "cm.db"))
    shown = []
    monkeypatch.setattr(QtWidgets.QApplication, "exec", lambda *a: shown.extend(app.topLevelWidgets()) or 0)
    assert cli.main(["gui", "--language", "da"]) == 0
    assert any(isinstance(w, MainWindow) and w.isVisible() for w in shown) and i18n.language() == "da"


# -- contracts, gaps and the plan --------------------------------------------------------------------------

def test_a_contract_with_a_customer_is_recorded_and_changed(window, cm, project, said):
    customer = cm.create_party(models.Customer, name="Kommune (invented)")
    window.nav.setCurrentRow(CONTRACTS)
    page = window.pages[CONTRACTS]
    assert page.count.text() == "No contracts yet."
    form = records.ContractForm(page, cm, project.id)
    form.party.setCurrentIndex(form.party.findData(f"customer:{customer.id}"))
    c = fill(form, key="K-1", name="Operations", status="ACTIVE", effective="1.2.2026", expires="2025-12-31")
    assert c is None and "expire before it takes effect" in said[-1]
    c = fill(form, expires="2028-01-31")
    window.refresh()
    assert cells(page.table, 0) == ["K-1"] and cells(page.table, 3) == ["Customer: Kommune (invented)"]
    page.table.choose(c.id)
    assert "2026-02-01" in page.text.toPlainText()
    fill(records.ContractForm(page, cm, project.id, c), name="Operations and support")
    assert cm.contracts("OUT-1")[0].name == "Operations and support" and cm.contracts("OUT-1")[0].customer_id


def assurancemesh(*controls, available=True):
    """AssuranceMesh with these controls (number, title, implementation scopes), as its API answers."""
    mock = adapters.AssuranceMeshMock(available)
    for n, (key, title, *scopes) in enumerate(controls):
        mock.controls[f"uuid-{n}"] = {
            "control": {"app": "assurancemesh", "type": "control", "id": f"uuid-{n}", "label": f"{key} {title}"},
            "state": "ACTIVE", "version": 1,
            "implementations": [{"id": f"uuid-{n}-{i}", "scope": s, "state": "IN_PLACE"} for i, s in enumerate(scopes)]}
    return lambda: mock


def test_a_requirement_is_mapped_to_a_control_chosen_by_number_and_title(window, cm, requirement, said):
    page = window.pages[REQUIREMENTS]
    page.assurance = assurancemesh(("CTL-10", "Restore test"), ("CTL-01", "Backup", "Data centre"))
    window.refresh()
    page.choose(requirement.id)
    assert not page.buttons[6].isEnabled()
    form = dialogs.MappingForm(page, cm, requirement, page.assurance)
    box = form.control.box
    assert [box.itemText(i) for i in range(box.count())] == ["CTL-01 Backup", "CTL-01 Backup: Data centre",
                                                              "CTL-10 Restore test"]
    assert not hasattr(form.control, "note") and not hasattr(form.control, "id")
    assert fill(form, coverage="PARTIAL") is None and "rationale" in said[-1]
    m = fill(form, why="Covers the backup, not the restore.", review="REVIEWED")
    assert m.control == {"app": "assurancemesh", "type": "control", "id": "uuid-1", "label": "CTL-01 Backup"}
    assert m.reviewed_by == "tester" and m.coverage == "PARTIAL"
    form = dialogs.MappingForm(page, cm, requirement, page.assurance)
    form.control.box.setCurrentIndex(form.control.box.findText("CTL-01 Backup: Data centre"))
    assert fill(form).control["type"] == "control_implementation"           # not assessed needs no rationale
    window.refresh()
    page.choose(requirement.id)
    assert "CTL-01 Backup: Implements it, covers it in part" in page.text.toPlainText() and page.buttons[6].isEnabled()
    form = dialogs.EndMappingForm(page, cm, [x for x in cm.requirement(requirement.id)["mappings"] if not x.ended])
    assert fill(form) is None and "no longer holds" in said[-1]
    fill(form, reason="The control was replaced.")
    assert sum(not x.ended for x in cm.requirement(requirement.id)["mappings"]) == 1


def test_without_assurancemesh_the_form_says_what_to_do(window, cm, requirement, said):
    for assurance, says in ((None, "CONTRACTMESH_ASSURANCEMESH_URL"),
                            (assurancemesh(("CTL-01", "Backup"), available=False), "did not answer")):
        form = dialogs.MappingForm(window, cm, requirement, assurance)
        assert form.control.box.count() == 0 and says in form.control.note.text()
        assert fill(form) is None and says in said[-1]
    cm.map_control(requirement.id, {"app": "assurancemesh", "type": "control", "id": "u", "label": "CTL-01 Backup"})
    cm.sync_controls(type("A", (), {"statuses": lambda self: [{"control": {"id": "u", "label": "CTL-01 Backup"}}],
                                    "control": lambda self, i: None})())
    form = dialogs.MappingForm(window, cm, requirement, None)
    assert [form.control.box.itemText(i) for i in range(form.control.box.count())] == ["CTL-01 Backup"]


def assessed(conclusion, assessment, **more):
    return {"conclusion": conclusion, "assessment_id": assessment, "assessed_on": "2026-03-01", **more}


def test_a_conclusion_rests_on_the_mapped_controls_and_confirms_the_mappings(window, cm, requirement, said):
    page = window.pages[REQUIREMENTS]
    page.assurance = assurancemesh(("CTL-01", "Backup"), ("CTL-02", "Restore test"), ("CTL-03", "Alerts"))
    controls = page.assurance().controls
    controls["uuid-0"]["dimensions"] = {"DESIGN": assessed("EFFECTIVE", "a-0"),
                                        "OPERATING_EFFECTIVENESS": assessed("EFFECTIVE", "a-1")}
    controls["uuid-1"]["dimensions"] = {"OPERATING_EFFECTIVENESS": assessed("EFFECTIVE", "a-2")}
    for c in controls.values():
        cm.map_control(requirement.id, c["control"])
    cm.sync_controls(page.assurance())
    controls["uuid-1"]["dimensions"]["OPERATING_EFFECTIVENESS"]["failed_tests_since"] = 1
    controls["uuid-1"]["open_findings"] = {"HIGH": 1}
    cm.sync_controls(page.assurance())
    window.refresh()
    page.choose(requirement.id)

    def form(assurance=page.assurance):
        d = cm.requirement(requirement.id)
        return dialogs.AssessmentForm(page, cm, requirement, (d["assessments"] or [None])[-1], d["mappings"], assurance)

    def offered(f):
        return [f.basis.item(i).text() for i in range(f.basis.count())]
    f = form()
    assert offered(f) == [
        "CTL-01 Backup: Works over time: Effective (2026-03-01)", "CTL-01 Backup: Design: Effective (2026-03-01)",
        "CTL-02 Restore test: Works over time: Effective (2026-03-01) · "
        "operating effectiveness: a test failed after it was assessed"]
    assert any("CTL-03 Alerts" in x.text() for x in f.findChildren(QtWidgets.QLabel))
    assert offered(form(None)) == offered(form(assurancemesh(available=False))) == offered(f)     # as last read
    f.basis.item(2).setCheckState(Qt.CheckState.Checked)
    a = fill(f, conclusion="PARTIALLY_COMPLIANT", why="The restore took too long.")
    assert a.control_assessments == [{
        "app": "assurancemesh", "type": "control_assessment", "id": "a-2", "status": "EFFECTIVE",
        "label": "CTL-02 Restore test: Works over time: Effective"}]
    assert cm.requirements("OUT-1")[0]["needs_review"]                      # nobody has said that the mapping holds
    f = form()
    f.basis.item(2).setCheckState(Qt.CheckState.Checked)
    f.hold.setChecked(True)
    fill(f, conclusion="PARTIALLY_COMPLIANT", why="The restore took too long.")
    assert cm.requirements("OUT-1")[0]["needs_review"] is None and form().marked == [] and said == []
    controls["uuid-1"]["dimensions"]["OPERATING_EFFECTIVENESS"]["assessment_id"] = "a-3"
    assert offered(form())[-1] == "Used before: CTL-02 Restore test: Works over time: Effective"


def test_a_requirement_is_mapped_to_an_objective_and_shows_its_target(window, cm, project, requirement, said):
    page = window.pages[REQUIREMENTS]
    page.assurance = assurancemesh(("CTL-01", "Backup"))
    page.assurance().objectives["obj-1"] = objective_status()
    window.refresh()
    page.choose(requirement.id)
    form = dialogs.MappingForm(page, cm, requirement, page.assurance)
    assert [form.control.box.itemText(i) for i in range(form.control.box.count())] == [
        "CTL-01 Backup", "Objective: OBJ-BACKUP Restored"]
    gap = records.GapForm(page, cm, project.id, assurance=page.assurance)
    assert gap.control.box.count() == 2                                      # none, and the control
    form.control.box.setCurrentIndex(1)
    assert fill(form).control == OBJECTIVE
    cm.sync_controls(page.assurance())
    window.refresh()
    page.choose(requirement.id)
    text = page.text.toPlainText()
    for said_there in ("Data can be restored.", "At least 98 %", "99.5 % (2026-02-28), reaches the target", "Met",
                       "Ops lead", "CTL-1 Backup", "As read from AssuranceMesh"):
        assert said_there in text
    form = dialogs.AssessmentForm(page, cm, requirement, None, cm.requirement(requirement.id)["mappings"],
                                  page.assurance)
    assert [form.basis.item(i).text() for i in range(form.basis.count())] == ["OBJ-BACKUP Restored: Met (2026-03-01)"]
    form.basis.item(0).setCheckState(Qt.CheckState.Checked)
    a = fill(form, conclusion="COMPLIANT", why="Measured and concluded.")
    assert a.control_assessments[0]["type"] == "objective_assessment" and a.control_assessments[0]["status"] == "MET"


def test_what_changed_about_an_objective_is_said_in_danish():
    i18n.set_language("da")
    old = next(iter(statuses.targets(objective_status()).values()))
    controls = [{"id": "c-1", "key": "CTL-1", "state": "ACTIVE", "dimensions": dict.fromkeys(statuses.DIMENSIONS,
                                                                                           "INEFFECTIVE")}]
    new = next(iter(statuses.targets(objective_status(
        state="RETIRED", version=2, conclusion="NOT_MET", missed_since=1, overdue_review=True,
        on_current_version=False, controls=controls)).values()))
    none = next(iter(statuses.targets(objective_status(controls=[], conclusion="PARTIALLY_MET")).values()))
    reasons = [*statuses.changes(old, new), *statuses.attention(new), *statuses.changes(old, none),
               *statuses.attention(none)]
    assert len(reasons) == 20
    for r in reasons:
        danish = i18n.tr_message(r)
        assert danish != r
        assert not any(w in danish for w in ("EFFECTIVE", "MET", "RETIRED", " was ", "objective", " is "))
    assert i18n.tr_message(f"The objective changed: {reasons[2]}") == (
        "Kontrolmålet er ændret: konklusionen på kontrolmålet er nu ikke opfyldt (før opfyldt)")


def test_why_something_must_be_looked_at_is_said_in_danish():
    i18n.set_language("da")
    old = {"state": "ACTIVE", "version": 1, "in_place": "PLANNED", "implementations": {}, "open_findings": 0,
           "severe_findings": {"2": {"key": "F-2", "severity": "HIGH"}},
           "dimensions": {d: assessed("EFFECTIVE", "a", failed_tests_since=0, overdue_review=False,
                                      on_current_version=True) for d in statuses.DIMENSIONS}}
    new = {"state": "RETIRED", "version": 2, "in_place": "IMPLEMENTED", "implementations": {"x": 1}, "open_findings": 1,
           "severe_findings": {"1": {"key": "F-1", "severity": "HIGH"}, "2": {"key": "F-2", "severity": "CRITICAL"}},
           "dimensions": {d: assessed("PARTIALLY_EFFECTIVE", "b", failed_tests_since=1, overdue_review=True,
                                      on_current_version=False) for d in statuses.DIMENSIONS}}
    reasons = [*statuses.changes(old, new), *statuses.attention(new), "it is no longer in AssuranceMesh",
               "it is in AssuranceMesh again", "it was changed on 2026-03-01, after this was recorded"]
    assert len(reasons) == 34
    for r in reasons:
        assert i18n.tr_message(r) != r
        assert not any(w in i18n.tr_message(r) for w in ("EFFECTIVE", "RETIRED", "assessed", " was ", "HIGH", "finding",
                                                          "effectiveness"))
    both = "The control changed: a test of design failed after it was assessed; open findings: 1 (was 0)"
    assert i18n.tr_message(f"{both}; {both}") == "; ".join(2 * [
        "Kontrollen er ændret: en test af design er ikke bestået, efter at den blev vurderet; åbne fund: 1 (før 0)"])


def test_requirements_are_linked_and_each_shows_the_other(window, cm, requirement, said, monkeypatch):
    page = window.pages[REQUIREMENTS]
    other = cm.create_requirement("OUT-1", "U-5.1", "Notice", "We are told within 24 hours.", source_reference="Annex")
    window.refresh()
    page.choose(requirement.id)
    assert not page.buttons[9].isEnabled()
    monkeypatch.setattr(dialogs.LinkForm, "exec", lambda f: fill(f, other=other.id) is not None)
    page.link()
    assert "Depends on U-5.1 Notice" in page.text.toPlainText()
    assert "We are told within 24 hours." in page.text.toPlainText()
    page.choose(other.id)
    assert f"Needed by {requirement.key}" in page.text.toPlainText() and said == []
    page.choose(requirement.id)
    page.link()
    assert "already linked" in said.pop()
    monkeypatch.setattr(dialogs.UnlinkForm, "exec", lambda f: fill(f) is not None)
    page.unlink()
    assert "U-5.1" not in page.text.toPlainText() and not page.buttons[9].isEnabled() and said == []


def test_a_control_to_look_at_opens_its_requirement(window, cm, requirement, said):
    cm.map_control(requirement.id, {"app": "assurancemesh", "type": "control", "id": "u", "label": "CTL-01 Backup"})
    window.nav.setCurrentRow(ATTENTION)
    page = window.pages[ATTENTION]
    page.kinds.choose("controls_to_review")
    assert cells(page.items, 3) == [f"requirement {requirement.key}; never read from AssuranceMesh"]
    page.items.setCurrentCell(0, 0)
    page.open_item()
    assert window.stack.currentIndex() == REQUIREMENTS and said == []
    assert window.pages[REQUIREMENTS].table.key() == requirement.id


def test_a_gap_from_a_requirement_to_closed(window, cm, project, requirement, said, monkeypatch):
    opened = []
    monkeypatch.setattr(records.GapForm, "exec", lambda form: opened.append(
        fill(form, key="GAP-1", description="No restore test", target="2020-01-01")) or True)
    page = window.pages[REQUIREMENTS]
    window.refresh()
    page.choose(requirement.id)
    page.new_gap()
    gaps = window.pages[GAPS]
    assert window.stack.currentIndex() == GAPS and gaps.table.key() == opened[0].id
    assert opened[0].requirement_id == requirement.id and opened[0].control is None
    assert "SEC-4.2 Daily backup" in gaps.text.toPlainText() and cells(gaps.table, 4) == ["Open"]
    form = records.GapStateForm(gaps, cm, opened[0])
    assert fill(form, state="CLOSED") is None and "closure criteria" in said[-1]
    g = fill(records.GapForm(gaps, cm, project.id, opened[0]), criteria="A restore test has passed.")
    assert g.closure_criteria and g.requirement_id == requirement.id
    form = records.GapStateForm(gaps, cm, g)
    assert fill(form, state="CLOSED") is None and "evidence" in said[-1]
    e = cm.register_evidence("Restore test", "Case 9", project_id=project.id)
    form = records.GapStateForm(gaps, cm, g)
    widgets.tick(form.evidence.list, e.id)
    g = fill(form, state="CLOSED")
    assert g.state == "CLOSED" and g.closure_evidence_ids == [e.id]
    gaps.state.setCurrentIndex(0)                                     # opening it showed every state
    window.refresh()
    assert gaps.table.rowCount() == 0 and gaps.count.text() == "0 of 1 gaps"
    gaps.choose(g.id)
    assert cells(gaps.table, 4) == ["Closed"] and "Restore test" in gaps.text.toPlainText()


def test_a_milestone_and_an_activity_from_planned_to_verified(window, cm, project, said):
    gap = cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION")
    window.nav.setCurrentRow(PLAN)
    page = window.pages[PLAN]
    assert fill(records.MilestoneForm(page, cm, project.id), key="M1", name="Go-live", date="2026-03-01",
                days="10") is None and "not both" in said[-1]
    m = fill(records.MilestoneForm(page, cm, project.id), key="M1", name="Go-live", days="10", day_kind="WORKING")
    form = records.ActivityForm(page, cm, project.id)
    widgets.tick(form.gaps, gap.id)
    form.milestone.setCurrentIndex(form.milestone.findData(m.id))
    a = fill(form, key="A-1", description="Run a restore test", days="20", owner="Operations")
    assert a.gap_ids == [gap.id] and a.milestone_id == m.id and a.target_days == 20
    window.refresh()
    assert cells(page.milestone_table, 2) == ["2026-01-19"]           # ten working days after 5 January
    page.table.choose(a.id)
    assert cells(page.table, 2) == ["Not started"] and not page.buttons[2].isEnabled()
    assert "GAP-1 No restore test" in page.text.toPlainText()
    form = records.ActivityStateForm(page, cm, a)
    assert form.state.findData("VERIFIED") == -1
    assert fill(form, state="BLOCKED") is None and "blocks" in said[-1]
    a = fill(records.ActivityStateForm(page, cm, a), state="IMPLEMENTED", done_on="2026-02-01")
    assert (a.completed_on, a.done_by) == (dt.date(2026, 2, 1), "Operations")
    window.refresh()
    assert page.buttons[2].isEnabled()
    e = cm.register_evidence("Restore log", "Case 10", project_id=project.id)
    form = records.VerifyForm(page, cm, a)
    widgets.tick(form.evidence.list, e.id)
    assert fill(form, outcome="VERIFIED", by="operations") is None and "Nobody verifies their own work" in said.pop()
    a = fill(form, outcome="VERIFIED", by="Auditor", comment="Read the log")
    assert (a.state, a.verification, a.verified_by, a.evidence_ids) == ("VERIFIED", "VERIFIED", "Auditor", [e.id])
    fill(records.MilestoneForm(page, cm, project.id, m), reached="2026-01-20")
    window.refresh()
    assert cells(page.milestone_table, 3) == ["2026-01-20"] and cells(page.table, 5) == ["Verified"]
    text = page.text.toPlainText()
    assert "Verified: version 2" in text and "Read the log" in text and "It said then" not in text
    fill(records.ActivityForm(page, cm, project.id, a), description="Run two restore tests")
    window.refresh()
    text = page.text.toPlainText()
    assert cells(page.table, 2) == ["In progress"] and "It said then" in text and "Run a restore test" in text


def test_what_needs_attention_opens_gaps_and_activities(window, cm, project, said):
    g = cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION", target_date="2020-01-01")
    a = cm.create_activity("OUT-1", "A-1", "Restore", target_date="2020-01-01")
    window.nav.setCurrentRow(ATTENTION)
    page = window.pages[ATTENTION]
    for kind, record, where in (("gaps_past_target", g, GAPS), ("activities_overdue", a, PLAN)):
        window.nav.setCurrentRow(ATTENTION)
        page.kinds.choose(kind)
        page.items.setCurrentCell(0, 0)
        page.open_item()
        assert window.stack.currentIndex() == where and window.pages[where].table.key() == record.id
    assert said == []


def test_a_projects_holidays_are_kept(window, cm, project, said):
    form = dialogs.ProjectForm(window, cm, project)
    assert form.holidays.text() == "2026-04-03"
    p = fill(form, holidays="2026-04-02; 3.4.2026, 2026-04-02")
    assert p.holidays == ["2026-04-02", "2026-04-03"]
    assert fill(dialogs.ProjectForm(window, cm, p), holidays="Easter") is None and "Holidays" in said[-1]


def test_every_page_opens_in_danish(window, cm, project, requirement, said):
    cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION")
    cm.create_contract("OUT-1", "K-1", "Main")
    window.language.setCurrentIndex(window.language.findData("da"))
    window.change_language()
    names = [window.nav.item(i).text() for i in range(window.nav.count())]
    assert names[:5] == ["Kræver handling", "Krav", "Kontrakter", "Gaps", "Plan"]
    for i in range(window.nav.count()):
        window.nav.setCurrentRow(i)
    assert said == []


# -- contract documents, risks in RiskMesh and analysis requests ---------------------------------------------

RISK = {"app": "riskmesh", "type": "risk", "id": "risk-42", "label": "Loss of customer data"}


def riskmesh(*names, available=True):
    """RiskMesh with these risks, by name."""
    mock = adapters.RiskMeshMock(available)
    for n, name in enumerate(names):
        mock.risks[f"risk-{n}"] = {"id": f"risk-{n}", "name": name}
    return lambda: mock


def offered(box):
    return [box.itemText(i) for i in range(box.count())]


def test_the_new_texts_have_danish_ones():
    danish = i18n.load("da")
    names = [*risks.ANALYSIS_STATE.values(), *records.DOCUMENT_KIND.values(), *(n for _, n in risks.FIGURE_NAMES),
             risks.NOT_SET_UP, "Risk analysis"]
    assert [n for n in names if n not in danish] == []


def test_a_contract_gets_documents_and_their_versions(window, cm, project, said):
    c = cm.create_contract("OUT-1", "K-1", "Operations")
    page = window.pages[CONTRACTS]
    window.nav.setCurrentRow(CONTRACTS)
    page.table.choose(c.id)
    assert page.document_button.isEnabled() and not page.version_button.isEnabled()
    form = records.DocumentForm(page, cm, c)
    assert fill(form) is None and "title" in said[-1]
    d = fill(form, title_="Security requirements", number="Appendix 7")
    assert (d.title, d.kind, d.number) == ("Security requirements", "APPENDIX", "Appendix 7")
    window.refresh()
    page.table.choose(c.id)
    assert page.version_button.isEnabled() and "No version recorded yet" in page.text.toPlainText()
    form = records.DocumentVersionForm(page, cm, c, page.documents)
    assert offered(form.document) == ["Appendix 7 Security requirements"]
    assert fill(form, label_="1.0", sha256="not a checksum") is None and "sha256" in said[-1]
    v = fill(form, label_="1.0", issued="2026-03-01", location="dms://contracts/K-1/7", sha256="a" * 64)
    assert v.issued.isoformat() == "2026-03-01" and v.document_id == d.id
    window.refresh()
    page.table.choose(c.id)
    text = page.text.toPlainText()
    assert "Appendix 7 Security requirements" in text and "1.0 · 2026-03-01 · dms://contracts/K-1/7" in text
    assert "SHA-256 " + "a" * 64 in text


def test_a_gap_is_linked_to_a_risk_chosen_by_name(window, cm, requirement, said):
    gap = cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION", requirement_id=requirement.id)
    page = window.pages[GAPS]
    page.riskmesh = riskmesh("Ransomware", "Loss of customer data")
    window.nav.setCurrentRow(GAPS)
    page.choose(gap.id)
    assert page.buttons[2].text() == "Link to a risk…" and page.buttons[2].isEnabled()
    form = risks.RiskLinkForm(page, cm, "OUT-1", page.riskmesh, gap=gap)
    assert offered(form.risk.box) == ["Loss of customer data", "Ransomware"] and not hasattr(form.risk, "note")
    link = fill(form, why="Lost files cannot be restored.")
    assert link.risk == {"app": "riskmesh", "type": "risk", "id": "risk-1", "label": "Loss of customer data"}
    assert link.gap_id == gap.id and link.rationale == "Lost files cannot be restored."
    window.refresh()
    page.choose(gap.id)
    assert "Risks in RiskMesh\nLoss of customer data · Lost files cannot be restored." in page.text.toPlainText()

    requirements = window.pages[REQUIREMENTS]
    requirements.riskmesh = page.riskmesh
    window.nav.setCurrentRow(REQUIREMENTS)
    requirements.choose(requirement.id)
    assert requirements.buttons[10].text() == "Link to a risk…" and requirements.buttons[10].isEnabled()
    form = risks.RiskLinkForm(requirements, cm, "OUT-1", requirements.riskmesh, requirement=requirement)
    form.risk.box.setCurrentIndex(form.risk.box.findText("Ransomware"))
    assert fill(form).requirement_id == requirement.id
    window.refresh()
    requirements.choose(requirement.id)
    assert "Risks\nRansomware" in requirements.text.toPlainText()


def test_without_riskmesh_the_form_says_what_to_do(window, cm, requirement, said):
    gap = cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION")
    for made, says in ((None, "CONTRACTMESH_RISKMESH_URL"),
                       (riskmesh("Ransomware", available=False), "did not answer")):
        form = risks.RiskLinkForm(window, cm, "OUT-1", made, gap=gap)
        assert form.risk.box.count() == 0 and says in form.risk.note.text()
        assert fill(form) is None and says in said[-1]
    cm.link_risk(RISK, requirement_id=requirement.id)       # what is already linked here can still be chosen
    form = risks.RiskLinkForm(window, cm, "OUT-1", None, gap=gap)
    assert offered(form.risk.box) == ["Loss of customer data"]
    assert fill(form).risk == RISK


def test_an_analysis_is_asked_for_sent_and_answered(window, cm, requirement, said):
    gap = cm.create_gap("OUT-1", "GAP-1", "No restore test", "IMPLEMENTATION")
    made = riskmesh("Ransomware", "Loss of customer data")
    page = window.pages[ANALYSIS]
    page.riskmesh = made
    window.nav.setCurrentRow(ANALYSIS)
    assert window.nav.item(ANALYSIS).text() == "Risk analysis" and "No analysis requests yet." in page.count.text()
    form = risks.AnalysisForm(page, cm, "OUT-1", made, [gap.id])
    assert [form.risks.item(i).text() for i in range(form.risks.count())] == ["Loss of customer data", "Ransomware"]
    assert fill(form, question="What does it cost?") is None and "risks" in said[-1]
    widgets.tick(form.risks, "risk-1")
    r = fill(form, question="What does it cost?")
    assert [x["label"] for x in r.risks] == ["Loss of customer data"] and r.gap_ids == [gap.id]
    window.refresh()
    page.choose(r.id)
    assert cells(page.table, 3) == ["Prepared"] and page.send_button.isEnabled() and not page.fetch_button.isEnabled()
    page.send()
    assert cm.analysis_requests("OUT-1")[0].state == "SENT" and page.fetch_button.isEnabled()
    page.fetch()
    assert cm.analysis_requests("OUT-1")[0].state == "ANSWERED"
    text = page.text.toPlainText()
    assert "Invented" in text and "Loss of customer data" in text and "Expected loss" in text
    assert not page.send_button.isEnabled() and not page.fetch_button.isEnabled()


def test_an_analysis_request_is_kept_when_riskmesh_is_not_there(window, cm, project, said):
    r = cm.prepare_analysis("OUT-1", "How much?", risks=[RISK])
    page = window.pages[ANALYSIS]
    window.nav.setCurrentRow(ANALYSIS)
    page.choose(r.id)
    page.send()                                          # not set up: nothing is sent
    assert "CONTRACTMESH_RISKMESH_URL" in said[-1] and cm.analysis_requests("OUT-1")[0].state == "PREPARED"
    page.riskmesh = riskmesh(available=False)
    page.send()
    assert "kept to send again" in said[-1] and cm.analysis_requests("OUT-1")[0].state == "FAILED"
    page.choose(r.id)
    assert cells(page.table, 3) == ["Not sent"] and "switched off" in page.text.toPlainText()
    assert page.send_button.isEnabled()


def test_the_program_is_in_english_until_another_language_is_chosen(monkeypatch):
    stored = {}
    monkeypatch.setattr(i18n, "_settings", lambda: type("S", (), {"value": staticmethod(stored.get)}))
    assert i18n.stored_language() == "en"
    stored["language"] = "da"
    assert i18n.stored_language() == "da"


# -- suppliers, services, customers and agreements ------------------------------------------------------------

LEI = "5493001KJTIIGC8Y1R12"


def party_form(page, record=None):
    return parties.PartyForm(page, page.cm, page.cls, record)


def put(form, **values):
    """Writes in the form's fields by the name of what they hold, and saves."""
    for name, value in values.items():
        field = form.inputs[name]
        if isinstance(field, QtWidgets.QCheckBox):
            field.setChecked(value)
        elif isinstance(field, QtWidgets.QListWidget):
            for i in range(field.count()):
                field.item(i).setCheckState(Qt.CheckState.Checked if field.item(i).data(Qt.ItemDataRole.UserRole)
                                            in value else Qt.CheckState.Unchecked)
        else:
            fill_one(field, value)
    form.result_value = None
    form.accept()
    return form.result_value


def refused(said):
    return said.pop().removeprefix("<p>").removesuffix("</p>")


def fill_one(field, value):
    if hasattr(field, "setPlainText"):
        field.setPlainText(value)
    elif hasattr(field, "setCurrentIndex"):
        field.setCurrentIndex(field.findData(value))
    else:
        field.setText(value)


def test_a_supplier_and_its_exit_plan_are_kept_in_the_desktop_program(window, cm, said, monkeypatch):
    window.nav.setCurrentRow(PARTIES)
    page = window.pages[PARTIES]
    sub = cm.create_party(models.Supplier, name="Data centre (invented)")
    form = party_form(page)
    assert put(form) is None and refused(said) == "Give it a name."
    s = put(form, name="Hosting (invented)", tier="CRITICAL", lei=LEI.lower(), data_locations="DK, SE",
            subcontractor_ids=[sub.id], next_review="1.2.2026", exit_weeks="26", exit_cost="1250000",
            exit_alternative="In-house", notes="<b>Not bold</b>")
    assert (s.lei, s.data_locations, s.subcontractor_ids, s.next_review) == (
        LEI, ["DK", "SE"], [sub.id], dt.date(2026, 2, 1))
    assert s.exit_plan is True and s.exit_cost == 1250000                   # its details say that there is a plan
    page.refresh()
    page.choose(s.id)
    text = page.text.toPlainText()
    for shown_there in ("Data centre (invented)", "In-house", "1,250,000", "<b>Not bold</b>"):
        assert shown_there in text
    monkeypatch.setattr(parties.PartyForm, "exec", lambda f: put(f, exit_tested="2026-03-01") is not None)
    page.edit()
    assert page.chosen().exit_tested == dt.date(2026, 3, 1) and said == []
    log = [e for e in cm.audit_log(entity_type="Supplier") if e["action"] == "UPDATE"]
    assert list(log[0]["changes"]) == ["exit_tested"]                        # only what was changed
    form = party_form(page, s)
    for values, expected in (({"lei": LEI[:-1] + "3"}, "not a valid LEI"), ({"exit_cost": "1.250"}, "separators"),
                             ({"exit_cost": "x"}, "separators"), ({"exit_tested": "2099-01-01"}, "in the future"),
                             ({"contract_start": "2026-02-01", "contract_end": "2026-01-01"}, "before it starts")):
        assert put(party_form(page, s), **values) is None and expected in said.pop()
    assert form.inputs["exit_cost"].text() == "1250000" and form.inputs["subcontractor_ids"].count() == 1


def test_what_is_agreed_with_a_customer_and_what_is_still_used(window, cm, project, said, monkeypatch):
    window.nav.setCurrentRow(PARTIES)
    page = window.pages[PARTIES]
    supplier = cm.create_party(models.Supplier, name="Hosting (invented)")
    made = {}
    for kind, values in (("Services", {"name": "Portal", "supplier_ids": [supplier.id], "rto_hours": "2,5"}),
                         ("Customers", {"name": "Bank (invented)", "regulations": ["DORA"],
                                        "critical_function": True})):
        page.kind.setCurrentIndex(page.kind.findData(kind))
        made[kind] = put(party_form(page), **values)
    assert made["Services"].rto_hours == 2.5 and made["Customers"].regulations == ["DORA"]
    page.kind.setCurrentIndex(page.kind.findData("Agreements with customers"))
    assert put(party_form(page), contract_value="5000000") is None and refused(said) == "Choose the customer."
    a = put(party_form(page), customer_id=made["Customers"].id, service_ids=[made["Services"].id],
            notification_hours="4", audit_rights=True)
    page.refresh()
    page.choose(a.id)
    assert cells(page.table, 0) == ["Bank (invented)"] and cells(page.table, 2) == ["Portal"]
    assert "They may audit us" in page.text.toPlainText()
    monkeypatch.setattr(parties.DeleteForm, "exec", lambda f: fill(f, reason="Entered twice") is not None)
    page.kind.setCurrentIndex(page.kind.findData("Suppliers"))
    page.choose(supplier.id)
    page.delete()
    assert refused(said) == "Still used by: Portal." and cells(page.table, 0) == ["Hosting (invented)"]
    cm.update_party(models.Service, made["Services"].id, supplier_ids=[])
    page.delete()
    assert cells(page.table, 0) == [] and "Entered twice" in [
        e["reason"] for e in cm.audit_log(entity_type="Supplier") if e["action"] == "DELETE"]


def test_parties_need_no_project_and_say_it_in_danish(app, cm, said):
    w = MainWindow(cm, "here.db")
    page = w.pages[PARTIES]
    w.nav.setCurrentRow(PARTIES)
    assert page.isEnabled() and page.new.isEnabled()
    i18n.set_language("da")
    for message in ("Still used by: Portal.", "'X' is not a valid LEI (20 characters with check digits).",
                    "The exit plan cannot have been tested in the future.", "The contract ends before it starts.",
                    "A supplier cannot be its own subcontractor.", "An agreement needs a customer."):
        assert i18n.tr_message(message) != message
    assert parties.shown(1250000) == "1.250.000" and parties.shown(2.5) == "2,5"
    w.deleteLater()


def test_a_limit_is_written_as_a_figure_and_the_subcontractors_page_compares(window, cm, project, said, monkeypatch):
    from contractmesh.gui import subcontractors as page_of
    from contractmesh.models import Supplier
    ops = cm.create_party(Supplier, name="Fjordby")
    under = cm.create_contract("OUT-1", "U-1", "Operation", supplier_id=ops.id, status="ACTIVE")
    theirs = cm.create_requirement("OUT-1", "U-5.1", "Notice", "Within 24 hours.", source_reference="B",
                                   contract_id=under.id, terms=[{"what": "Notice", "comparison": "AT_MOST", "value": 24,
                                                                 "unit": "HOURS"}])
    ours = cm.create_requirement("OUT-1", "6.1", "Notice", "Within 4 hours.", source_reference="A",
                                 supplier_ids=[ops.id])
    form = dialogs.RequirementForm(window, cm, project.id, ours)
    what, _, value, _ = form.limits[0]
    what.setText("notice")
    value.setText("four")
    form.accept()
    assert "write a number" in said[-1]
    value.setText("4")
    form.accept()
    assert form.result() and cm.requirement(ours.id)["requirement"].terms[0]["value"] == 4

    names = [name for name, _ in pages.PAGES]
    window.nav.setCurrentRow(names.index("Subcontractors"))
    page = window.pages[names.index("Subcontractors")]
    assert page.chosen()["state"] == "NOT_PASSED_ON" and page.not_needed.isEnabled()

    def decide(form):
        form.reason.setPlainText("Ours only")
        form.accept()
        return form.result()
    monkeypatch.setattr(page_of.NotNeededForm, "exec", decide)
    page.decide()
    assert page.chosen()["state"] == "NOT_NEEDED" and "Ours only" in page.text.toPlainText()
    page.take_back()
    cm.link_requirements(ours.id, theirs.id)
    window.refresh()
    assert page.chosen()["state"] == "LOOSER" and "theirs is at most 24 hours" in page.text.toPlainText()
    page.open_chosen()
    assert window.nav.currentRow() == pages.OPENS["requirement"]
    i18n.set_language("da")
    window.build()
    window.nav.setCurrentRow(names.index("Subcontractors"))
    page = window.pages[names.index("Subcontractors")]
    assert "vores er højst 4 timer, deres er højst 24 timer" in page.text.toPlainText()

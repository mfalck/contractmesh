"""The desktop program, without a screen. Skipped where PySide6 is not installed."""

import ast
import datetime as dt
import os
import string
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from PySide6.QtCore import Qt  # noqa: E402
from test_import_requirements import BACKUP, book  # noqa: E402

from contractmesh import cli, models  # noqa: E402
from contractmesh import import_requirements as imp  # noqa: E402
from contractmesh.gui import dialogs, i18n, pages, widgets  # noqa: E402
from contractmesh.gui.app import MainWindow  # noqa: E402

ATTENTION, IMPORT = 1, 2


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
                  widgets.EVIDENCE, widgets.EVIDENCE_KIND, pages.ACTIONS, dialogs.FIELD_NAMES):
        used |= set(names.values())
    used |= {name for name, _ in pages.PAGES} | {x[1] for x in pages.ATTENTION}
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
    page = window.pages[0]
    assert window.nav.item(0).text() == "Krav" and page.table.horizontalHeaderItem(1).text() == "Titel"
    assert (cells(page.table, 1), cells(page.table, 5)) == (["Title"], ["Critical"])
    assert i18n.tr_message("The requirement changed to version 2: Title") == "Kravet er ændret til version 2: Title"


# -- requirements ------------------------------------------------------------------------------------------

def test_the_requirements_are_shown_searched_and_filtered(window, cm, requirement):
    cm.create_requirement("OUT-1", "SEC-9", "Logs", "Logs are kept.", source_reference="A", deadline="2020-01-01")
    cm.decide_applicability(requirement.id, "APPLICABLE", "Lead")
    page = window.pages[0]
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


def test_numbers_are_sorted_as_numbers(window, cm, project):
    for key in ("7.10", "7.2", "A-1", "7.2.1"):
        cm.create_requirement("OUT-1", key, key, "Text", source_reference="A")
    window.refresh()
    table = window.pages[0].table
    assert cells(table, 0) == ["7.2", "7.2.1", "7.10", "A-1"]
    table.sortItems(0, Qt.SortOrder.DescendingOrder)
    assert cells(table, 0) == ["A-1", "7.10", "7.2.1", "7.2"]


def test_a_contracts_wording_is_not_read_as_markup(window, cm, project):
    bad = '<img src="file:///c:/x.png"><b>Bold</b> & more'
    r = cm.create_requirement("OUT-1", "R1", bad, bad, source_reference=bad, owner=bad, notes=bad)
    cm.add_note(r.id, bad)
    window.refresh()
    window.pages[0].choose(r.id)
    text = window.pages[0].text
    assert text.toPlainText().count(bad) == 5 and "<img" not in text.toHtml()


def test_a_requirement_from_new_to_concluded(window, cm, project, said):
    page = window.pages[0]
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
    assert window.stack.currentIndex() == 0 and window.pages[0].table.key() == requirement.id and said == []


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
        assert not p.isEnabled()

    def make(form):
        fill(form, key="NEW", name="New", commencement="1.2.2026")
        return True
    monkeypatch.setattr(dialogs.ProjectForm, "exec", make)
    w.add_project()
    assert w.project().key == "NEW" and w.pages[w.stack.currentIndex()].isEnabled() and said == []


def test_the_command_opens_the_window(app, cm, project, said, tmp_path, monkeypatch):
    monkeypatch.setenv("CONTRACTMESH_DB", str(tmp_path / "cm.db"))
    shown = []
    monkeypatch.setattr(QtWidgets.QApplication, "exec", lambda *a: shown.extend(app.topLevelWidgets()) or 0)
    assert cli.main(["gui", "--language", "da"]) == 0
    assert any(isinstance(w, MainWindow) and w.isVisible() for w in shown) and i18n.language() == "da"

"""Suggested memberships never enlarge financial selection or the staged set."""

import gc
import json
from types import SimpleNamespace

import pytest
from parsetrail.core.v2_profile_service import ProfileCommitUncertain
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.gui.v2_global_review import _Group
from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
from PySide6.QtCore import QItemSelectionModel, Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPlainTextEdit

from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .test_v2_account_documents_browser import close_window
from .test_v2_document_browser import wait_for_inventory
from .test_v2_multirow_review import workspace_rows
from .test_v2_ordinary_review_async import DEFINITION
from .v2_job_wait import wait_for_jobs


@pytest.fixture(autouse=True)
def discard_only_unsaved_test_choices_on_teardown(monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)


def merchant_workspace(tmp_path):
    workspace, _, _ = workspace_rows(tmp_path)
    raw = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"11/01/2026,Checking A,Orchard Market ref 100001,-$4.00,$996.00\n"
        b"11/02/2026,Checking A,ORCHARD MARKET REF 100002,-$6.00,$990.00\n"
        b"11/03/2026,Checking A,Orchard Market Ref 100003,-$8.00,$982.00\n"
        b"11/04/2026,Checking A,Ridge Books ref 3001,-$5.00,$977.00\n"
        b"11/05/2026,Checking A,Orchard Market refund ref 100004,$2.00,$979.00\n"
    )
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with V2ProfileStore.open(workspace.profile_path) as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    return workspace


def open_global(qtbot, workspace, size=(1280, 800)):
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    wait_for_jobs(view)
    return window, view


def similar(qtbot, view):
    view.descriptions.setCurrentIndex(view.descriptions.findData("similar"))
    qtbot.waitUntil(lambda: view._cluster_result is not None and not view.cluster_jobs.pending, timeout=20000)


def orchard_group(view):
    return next(
        (position, node)
        for position, node in enumerate(view.model.nodes)
        if isinstance(node, _Group)
        and node.definition is not None
        and node.definition.method == "similar"
        and len(node.definition.member_ids) == 3
    )


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_similar_group_exclusion_search_sort_details_and_stage_exact_ids(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    workspace = merchant_workspace(tmp_path)
    window, view = open_global(qtbot, workspace, size)
    assert view.descriptions.currentData() == "ungrouped"
    item = next(row for row in view.snapshot.rows if row.description == "Orchard Market ref 100001")
    view._select_ids({item.row_id})
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.stage_button.click()
    assert set(view.staged) == {item.row_id}
    submitted = []
    submit = view.cluster_jobs.submit

    def tracked(*args):
        submitted.append(args[0])
        return submit(*args)

    monkeypatch.setattr(view.cluster_jobs, "submit", tracked)
    similar(qtbot, view)
    assert {row.row_id for row in view.selected_items()} == {item.row_id}
    assert set(view.staged) == {item.row_id}
    position, group = orchard_group(view)
    members = {row.row_id for row in group.rows}
    assert len(members) == 3
    assert not view.table.uniformRowHeights() and not isinstance(view.model.nodes[0], _Group)
    assert view.table.visualRect(view.model.index(position, 1)).height() >= 2 * view.table.fontMetrics().lineSpacing()
    assert view.model.data(view.model.index(position, 2)) == "-$18.00 total"
    view._group_clicked(view.model.index(position, 0))
    assert {row.row_id for row in view.selected_items()} == members
    excluded = next(index for index, row in enumerate(group.rows) if row.row_id != item.row_id)
    child = view.model.index(excluded, 0, view.model.index(position, 0))
    excluded_id = child.internalPointer().row_id
    view.table.selectionModel().setCurrentIndex(child, QItemSelectionModel.NoUpdate)
    view.table.setFocus()
    modifiers_before = QApplication.keyboardModifiers()
    assert modifiers_before == Qt.NoModifier
    try:
        qtbot.keyClick(view.table, Qt.Key_D, Qt.ControlModifier | Qt.ShiftModifier)
    finally:
        # QtTest leaves Shift active after this combined-modifier keyClick.
        # Release this gesture's keys before later programmatic row selection.
        qtbot.keyRelease(view.table, Qt.Key_Shift, Qt.NoModifier)
        qtbot.keyRelease(view.table, Qt.Key_Control, Qt.NoModifier)
        assert QApplication.keyboardModifiers() == modifiers_before
    assert {row.row_id for row in view.selected_items()} == members - {excluded_id}
    assert "Partly selected" in view.selection_label.text()
    assert "2 of 3 shown selected" in view.model.data(view.model.index(position, 6))
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-similar-original-variants-partial-selection", window)
    result = view._cluster_result
    view.search.setText("100001")
    position, filtered = orchard_group(view)
    assert len(filtered.rows) == 1
    assert "1 of 3 shown" in view.model.data(view.model.index(position, 1))
    artifacts.capture("01c-filtered-group-one-of-three-shown", window)
    view._group_clicked(view.model.index(position, 0))
    assert {row.row_id for row in view.selected_items()} == {item.row_id}
    view.search.clear()
    assert {row.row_id for row in view.selected_items()} == {item.row_id}
    view.table.sortByColumn(2, Qt.DescendingOrder)
    assert view._cluster_result is result and len(submitted) == 1
    view.table.sortByColumn(2, Qt.AscendingOrder)
    position, _ = orchard_group(view)
    assert position == 0 and not view.table.uniformRowHeights()
    artifacts.capture("01b-similar-group-first-header", window)
    observed = []

    def inspect_details():
        dialog = QApplication.activeModalWidget()
        assert isinstance(dialog, QDialog)
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        observed.append(text)
        artifacts.capture("02-why-grouped-original-descriptions", dialog)
        dialog.reject()

    QTimer.singleShot(0, window, inspect_details)
    view.group_details.click()
    assert observed and "Orchard Market ref 100001" in observed[0] and "ORCHARD MARKET REF 100002" in observed[0]
    assert "Ignored recognized noise" in observed[0] and "3 in scope" in observed[0]
    view._select_ids(members - {excluded_id})
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.stage_button.click()
    assert set(view.staged) == members - {excluded_id}
    assert view.table.header().visualIndex(6) == 3
    for position, node in enumerate(view.model.nodes):
        if isinstance(node, _Group) and node.definition is not None:
            parent = view.model.index(position, 0)
            assert "\n– 2026-11-03" in view.model.data(parent)
            for child, row in enumerate(node.rows):
                choice = view.model.index(child, 6, parent)
                assert view.table.visualRect(choice).center().x() < view.table.viewport().width()
                if row.row_id in view.staged:
                    assert view.model.data(choice) == "Expense · Food · staged"
                else:
                    assert "Unreviewed" in view.model.data(choice)
    assert (window.width(), window.height()) == size
    assert view.table.height() >= 100
    artifacts.capture("03-exact-two-staged-not-saved", window)
    previews = []
    show_preview = view._show_preview

    def observed_preview(preview):
        previews.append(preview)
        return show_preview(preview)

    def cancel_exact_set(dialog):
        body = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "2026-11-01" in body and "2026-11-03" in body and "2026-11-02" not in body
        assert "100001" in body and "100003" in body and "100002" not in body
        artifacts.capture("04-review-set-original-dates-and-choices", dialog)
        dialog.reject()

    monkeypatch.setattr(view, "_show_preview", observed_preview)
    modals = ModalSteps(qtbot)
    modals.arm((QDialog, cancel_exact_set))
    view.preview_button.click()
    wait_for_jobs(view)
    modals.finish()
    assert {choice.row_id for preview in previews for choice in preview.selections} == members - {excluded_id}
    assert set(view.staged) == members - {excluded_id}
    view.staged.clear()  # Explicitly discard the unsaved test set before closing.
    close_window(window, qtbot)
    assert gc.isenabled()


def test_modes_and_strength_are_local_and_failure_falls_back_without_hiding_rows(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui import v2_description_cluster_jobs as workers

    workspace = merchant_workspace(tmp_path)
    window, view = open_global(qtbot, workspace)
    preferences = workspace.preferences_path.read_bytes()
    expected = {row.row_id for row in view._visible_items()}

    def failed(future, _inputs, _preset, _cancellation):
        future.set_exception(ValueError("synthetic unavailable grouping"))

    monkeypatch.setattr(workers, "_calculate", failed)
    view.descriptions.setCurrentIndex(view.descriptions.findData("similar"))
    qtbot.waitUntil(lambda: not view.cluster_jobs.pending)
    assert "Exact matches are shown" in view.grouping_notice.text()
    assert {row.row_id for row in view._visible_items()} == expected
    assert view.grouping_action.text() == "Retry grouping"
    assert workspace.preferences_path.read_bytes() == preferences
    state = json.loads(view._description_presentation.read_bytes())
    assert state == {"mode": "similar", "preset": "standard"}
    close_window(window, qtbot)


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_captured_choices_are_neutral_until_replacement_and_set_feedback_tracks_changes(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace = merchant_workspace(tmp_path)
    window, view = open_global(qtbot, workspace, size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    similar(qtbot, view)
    orchard = sorted(
        (row for row in view.snapshot.rows if row.description.casefold().startswith("orchard market ref ")),
        key=lambda row: row.posting_date,
    )
    first, excluded, last = orchard
    view.reason.setText("Reviewed the original descriptions; leave November 2 out")
    note = view.reason.text()
    for item in (first, last):
        view._select_ids({item.row_id})
        view.purpose.setCurrentIndex(view.purpose.findData("expense"))
        view.category.setCurrentIndex(view.category.findData("expense:food"))
        view.stage_button.click()
    staged = dict(view.staged)
    before = workspace.profile_path.read_bytes()

    # Search changes visible selection, never the captured choices or note.
    view.purpose.setCurrentIndex(0)
    view.search.setText("Ridge")
    assert "2 hidden" in view.summary.text()
    view.search.setText("100001")
    view._select_ids({first.row_id})
    assert view.purpose.currentData() is None and view.category.currentData() is None
    assert view.purpose.property("formState") == view.category.property("formState") == "neutral"
    assert "Already staged. To replace" in view.status.text()
    assert "Staged choices are shown in the table" in view.purpose.accessibleDescription()
    assert not view.stage_button.isEnabled() and view.reason.text() == note
    assert all(view.staged[row_id] is choice for row_id, choice in staged.items())
    artifacts.capture("09-captured-choice-neutral-replacement-editor", window)

    # Starting a replacement restores validation; regrouping retains the draft.
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    assert view.purpose.property("formState") == "ready"
    assert view.category.property("formState") == "required" and not view.stage_button.isEnabled()
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    assert view.purpose.currentData() == "expense" and view.category.currentData() is None
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    assert not view.stage_button.isEnabled()  # The same choice needs no replacement.
    assert view.staged == staged and view.reason.text() == note

    # A partly staged selection must still ask for the missing choices.
    view.search.setText("Orchard")
    view._select_ids({first.row_id, excluded.row_id})
    view.purpose.setCurrentIndex(0)
    assert view.purpose.property("formState") == view.category.property("formState") == "required"
    assert "Already staged" not in view.status.text()
    assert view.staged == staged

    modals = ModalSteps(qtbot)
    modals.arm((QDialog, lambda dialog: dialog.reject()))
    view.preview_button.click()
    wait_for_jobs(view)
    modals.finish()
    assert "Your 2 staged transactions are retained" in view.status.text()
    assert view.staged == staged and view.reason.text() == note
    view._select_ids({first.row_id})
    assert "Already staged. To replace" in view.status.text()
    view.remove_button.click()
    assert view.status.text() == "Removed 1 transaction from staged set. 1 remains. Nothing saved."
    assert view.staged == {last.row_id: staged[last.row_id]}
    artifacts.capture("10-unstage-replaces-canceled-preview-feedback", window)
    modals.arm((QDialog, lambda dialog: dialog.reject()))
    view.preview_button.click()
    wait_for_jobs(view)
    modals.finish()
    assert "Your 1 staged transaction is retained" in view.status.text()
    view.clear_button.click()
    assert not view.staged and view.status.text() == "Staged set cleared. Nothing saved."
    assert "0 staged" in view.summary.text() and view.reason.text() == note
    assert workspace.profile_path.read_bytes() == before
    artifacts.capture("11-clear-replaces-canceled-preview-feedback", window)
    close_window(window, qtbot)
    assert gc.isenabled()


def test_mixed_captured_choices_never_prefill_or_replace_each_other(qtbot, tmp_path):
    workspace = merchant_workspace(tmp_path)
    window, view = open_global(qtbot, workspace)
    rows = [row for row in view._visible_items() if row.description.casefold().startswith("orchard market ref ")]
    choices = (("expense", "expense:food"), ("expense", "builtin:loan-interest"), ("transfer", None))
    for row, (purpose, category) in zip(rows, choices, strict=True):
        view._select_ids({row.row_id})
        view.purpose.setCurrentIndex(view.purpose.findData(purpose))
        if category is not None:
            view.category.setCurrentIndex(view.category.findData(category))
        assert view.stage_button.isEnabled()
        view.stage_button.click()
    captured = dict(view.staged)
    view.purpose.setCurrentIndex(0)
    view._select_ids(set(captured))
    assert view.purpose.property("formState") == view.category.property("formState") == "neutral"
    assert view.purpose.currentData() is None and view.category.currentData() is None
    assert not view.stage_button.isEnabled()
    view.purpose.setCurrentIndex(view.purpose.findData("transfer"))
    assert view.category.currentData() is None and view.category.property("formState") == "neutral"
    assert view.stage_button.isEnabled()  # Only this explicit action could replace the mixed choices.
    assert all(view.staged[row_id] is choice for row_id, choice in captured.items())
    view._clear()
    close_window(window, qtbot)


@pytest.mark.parametrize("error", [ProfileCommitUncertain("synthetic uncertain save"), ValueError("synthetic refusal")])
def test_staged_editor_and_removal_keep_unconfirmed_or_refused_save_notice(qtbot, tmp_path, error):
    workspace = merchant_workspace(tmp_path)
    window, view = open_global(qtbot, workspace)
    rows = tuple(row for row in view._visible_items() if row.description.casefold().startswith("orchard market ref "))[
        :2
    ]
    view._select_ids({row.row_id for row in rows})
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.stage_button.click()
    captured = dict(view.staged)
    view._failed("save", error)
    notice = view.status.text()
    assert "Reload" in notice
    if isinstance(error, ProfileCommitUncertain):
        assert "unconfirmed" in notice
    view.purpose.setCurrentIndex(0)
    view._select_ids({rows[0].row_id})
    assert view.status.text() == notice and view.staged == captured
    view.remove_button.click()
    assert set(view.staged) == {rows[1].row_id} and view.status.text().endswith(notice)
    assert "Removed 1 transaction" in view.status.text() and "Nothing saved" not in view.status.text()
    assert not view.stage_button.isEnabled() and not view.preview_button.isEnabled()
    view.clear_button.click()
    assert not view.staged and view.status.text() == "Staged set cleared. " + notice
    assert not view.stage_button.isEnabled() and not view.preview_button.isEnabled()
    close_window(window, qtbot)


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_scope_and_applied_strength_refit_but_never_restore_hidden_selection(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    from parsetrail.gui.v2_profile_jobs import _SERVICES
    from PySide6.QtWidgets import QComboBox

    workspace = merchant_workspace(tmp_path)
    window, view = open_global(qtbot, workspace, size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    before_preferences = workspace.preferences_path.read_bytes()
    first = next(row for row in view.snapshot.rows if row.description == "Orchard Market ref 100001")
    view._select_ids({first.row_id})
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.stage_button.click()
    similar(qtbot, view)
    first_key = view._cluster_key
    view.start.setText("2026-11-02")
    view.kind.setCurrentIndex(view.kind.findData("cash"))
    qtbot.waitUntil(lambda: view._cluster_result is not None and not view.cluster_jobs.pending)
    assert view._cluster_key != first_key and not view.selected_items()
    qtbot.waitUntil(lambda: view.tag_bar.snapshot is not None and not view.tag_bar.jobs.pending)
    assert not view.tag_bar.selected_row_ids and not view.tag_bar.edit.isEnabled()
    assert "Select transactions to edit tags" in view.tag_bar.context.toolTip()
    assert set(view.staged) == {first.row_id} and "1 hidden by filters" in view.summary.text()
    assert "(2)" in view.date_toggle.text()
    assert "From 2026-11-02" in view.counts.text() and "Cash" in view.counts.text()
    assert "2 active" in view.date_toggle.accessibleName() and "2026-11-02" in view.date_toggle.toolTip()
    current_fit = view._cluster_key
    view.date_toggle.setChecked(True)
    view.date_toggle.setChecked(False)
    assert view._cluster_key == current_fit and not view.cluster_jobs.pending
    assert not view.extra_filters.isVisible()
    assert view.table.height() >= 100 and (window.width(), window.height()) == size
    artifacts.capture("05-scope-change-retains-hidden-staged-row", window)
    view.start.clear()
    qtbot.waitUntil(lambda: view._cluster_result is not None and not view.cluster_jobs.pending)
    assert not view.selected_items() and set(view.staged) == {first.row_id}
    previous = view._cluster_key

    def cancel_options():
        dialog = QApplication.activeModalWidget()
        combo = dialog.findChild(QComboBox)
        combo.setCurrentIndex(combo.findData("broader"))
        artifacts.capture("06-matching-options-before-cancel", dialog)
        dialog.reject()

    QTimer.singleShot(0, window, cancel_options)
    view.matching_options.click()
    assert view._matching_preset == "standard" and view._cluster_key == previous

    def apply_options():
        dialog = QApplication.activeModalWidget()
        combo = dialog.findChild(QComboBox)
        combo.setCurrentIndex(combo.findData("stricter"))
        artifacts.capture("07-matching-options-before-apply", dialog)
        dialog.accept()

    QTimer.singleShot(0, window, apply_options)
    view.matching_options.click()
    qtbot.waitUntil(lambda: view._cluster_result is not None and not view.cluster_jobs.pending)
    assert view._matching_preset == "stricter" and view._cluster_key != previous
    assert not view.selected_items() and set(view.staged) == {first.row_id}
    assert workspace.preferences_path.read_bytes() == before_preferences
    assert json.loads(view._description_presentation.read_bytes()) == {"mode": "similar", "preset": "stricter"}
    artifacts.capture("08-applied-strength-retains-staged-set", window)
    view.staged.clear()
    close_window(window, qtbot)
    qtbot.waitUntil(lambda: workspace.profile_path.resolve() not in _SERVICES)
    reopened, restored = open_global(qtbot, workspace)
    assert restored.descriptions.currentData() == "similar" and restored._matching_preset == "stricter"
    qtbot.waitUntil(lambda: restored._cluster_result is not None and not restored.cluster_jobs.pending)
    assert not restored.staged
    close_window(reopened, qtbot)


def test_gui_cohorts_allow_ready_cash_card_but_separate_date_attention_and_saved(qtbot, tmp_path, monkeypatch):
    workspace = merchant_workspace(tmp_path)
    window, view = open_global(qtbot, workspace)
    captured = []

    def capture(_key, inputs, _preset):
        captured.extend(inputs)
        return True

    monkeypatch.setattr(view.cluster_jobs, "submit", capture)
    view.descriptions.setCurrentIndex(view.descriptions.findData("similar"))
    captured.clear()

    def item(
        identifier,
        kind="cash",
        *,
        posting="2026-11-01",
        provenance="observed",
        pending=True,
        actions=("expense",),
        entry=None,
        transfer=False,
        status="Ready for purpose review",
    ):
        view._capabilities[identifier] = SimpleNamespace(
            allowed_purposes=(*actions, "transfer") if transfer else actions,
            can_classify=bool(actions),
            state="pending" if pending else "saved",
        )
        return SimpleNamespace(
            row_id=identifier,
            kind=kind,
            description="Orchard Market",
            pending=pending,
            status=status,
            posting_date=posting,
            eligible_transfer=transfer,
            row=SimpleNamespace(
                restriction=SimpleNamespace(allowed_purposes=actions),
                entry_key=entry,
                date_provenance=provenance,
                status="Ready for purpose review",
            ),
        )

    assert not view.snapshot.preferences.allow_assumed_posting_dates
    view._similar_groups(
        (
            item("cash", transfer=True),
            item("card", "card"),
            item("card-missing", "card", posting=None),
            item("card-assumed", "card", provenance="assumed"),
            item("blocked", actions=()),
            item("attention-with-actions", status="Cross-source occurrence needs review"),
            item("posted", pending=False, entry="saved:synthetic"),
        )
    )
    by_id = {record.row_id: record for record in captured}
    assert by_id["cash"].cohort == by_id["card"].cohort
    assert by_id["cash"].allowed_actions == frozenset({"expense", "transfer"})
    assert by_id["card"].allowed_actions == frozenset({"expense"})
    assert by_id["card-missing"].cohort == by_id["card-assumed"].cohort != by_id["cash"].cohort
    assert len({by_id[key].cohort for key in ("cash", "blocked", "posted")}) == 3
    assert by_id["attention-with-actions"].cohort == by_id["blocked"].cohort != by_id["cash"].cohort
    close_window(window, qtbot)

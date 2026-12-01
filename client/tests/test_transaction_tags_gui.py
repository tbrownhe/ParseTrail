"""Synthetic tag journeys through the current shared desktop adapters."""

import csv
from dataclasses import replace
from datetime import date
from threading import Event, get_ident
from uuid import uuid4

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.transaction_tags import TagFilter
from parsetrail.gui import reviewed_reports as reports_gui
from parsetrail.gui import transaction_tags as tags_gui
from parsetrail.gui.global_review import GlobalReview
from parsetrail.gui.profile_jobs import ProfileJobs, finish_profile_jobs
from parsetrail.gui.reviewed_reports import ReviewedReportsDialog
from parsetrail.gui.tagged_report import TaggedReportDrilldown
from parsetrail.gui.transaction_tags import (
    CreateTag,
    EditTransactionTags,
    TagFilterDialog,
    TagManager,
    filter_summary,
    matches_tags,
)
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, activate, choose_combo, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_multirow_review import choices as financial_choices
from .test_multirow_review import select, workspace_rows
from .test_report_drilldown import _profile
from .test_reports_responsiveness import wait_for_reports
from .test_review_cues import open_review


def seed(profile, *, assigned=()):
    with ProfileStore.open(profile) as store:
        snapshot = store.tag_snapshot()
        travel = next(kind.id for kind in snapshot.kinds if kind.name == "Travel")
        business = next(kind.id for kind in snapshot.kinds if kind.name == "Business")
        result = store.save_transaction_tag(
            None, travel, "Japan 2026", expected_basis_sha256=snapshot.basis_sha256, request_id=uuid4().hex
        )
        japan = result.saved_tag_id
        result = store.save_transaction_tag(
            None,
            business,
            "Aiku Apothecary",
            expected_basis_sha256=result.snapshot.basis_sha256,
            request_id=uuid4().hex,
        )
        aiku = result.saved_tag_id
        result = store.save_transaction_tag(
            None,
            travel,
            "Long trip with a readable name " + "x" * 60,
            expected_basis_sha256=result.snapshot.basis_sha256,
            request_id=uuid4().hex,
        )
        if assigned:
            preview = store.preview_transaction_tags(
                tuple(assigned), add_tag_ids=(japan,), expected_basis_sha256=result.snapshot.basis_sha256
            )
            result = store.apply_transaction_tags(preview, request_id=uuid4().hex)
        return result.snapshot, japan, aiku


def confirm_save(qtbot, modals, dialog, *, accept=True, artifacts=None):
    def confirmation(box):
        assert "exactly" in box.text() and "Other memberships" in box.text()
        if artifacts:
            artifacts.capture("tag-change-confirmation", box)
        qtbot.mouseClick(box.button(QMessageBox.Save if accept else QMessageBox.Cancel), Qt.LeftButton)

    modals.arm((QMessageBox, confirmation))
    qtbot.mouseClick(dialog.save, Qt.LeftButton)
    assert "not confirmed" not in dialog.status.text(), dialog.status.text()
    modals.finish()


@pytest.mark.parametrize("size", [(620, 510), (920, 650)])
def test_editor_exact_members_coverage_cancel_add_remove_and_gui_disposal(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    snapshot, japan, aiku = seed(workspace.profile_path)
    ids = tuple(row.transaction_id for row in snapshot.transactions[:2])
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    dialog = EditTransactionTags(
        workspace.profile_path, snapshot, ids, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    # The actual entry point has a persistent review-bar service lease.
    lease = ProfileJobs(
        dialog, workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    activate(qtbot, dialog)
    choose_combo(qtbot, dialog.choices[japan], "add")
    choose_combo(qtbot, dialog.choices[aiku], "add")
    enter_text(qtbot, dialog.search, "Japan")
    assert sum(not dialog.table.isRowHidden(i) for i in range(dialog.table.rowCount())) == 1
    qtbot.keyClick(dialog.search, Qt.Key_A, Qt.ControlModifier)
    qtbot.keyClick(dialog.search, Qt.Key_Backspace)
    assert not dialog.search.text()
    artifacts.capture("mixed-add-editor", dialog)
    qtbot.mouseClick(dialog.member_toggle, Qt.LeftButton)
    assert dialog.members.isVisible() and "Transaction reference" in dialog.members.toPlainText()
    artifacts.capture("exact-members-disclosure", dialog)
    qtbot.mouseClick(dialog.member_toggle, Qt.LeftButton)
    modals = ModalSteps(qtbot)
    confirm_save(qtbot, modals, dialog, accept=False, artifacts=artifacts)
    assert not dialog.changed and dialog.choices[japan].currentData() == "add"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert all(not row.tag_ids for row in store.tag_snapshot().transactions)
    confirm_save(qtbot, modals, dialog)
    assert dialog.result() == QDialog.Accepted and dialog.changed
    current = dialog.snapshot
    assert {row.transaction_id for row in current.transactions if row.tag_ids} == set(ids)
    assert all(set(row.tag_ids) == {japan, aiku} for row in current.transactions if row.transaction_id in ids)
    second = EditTransactionTags(
        workspace.profile_path, current, ids, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(second)
    second.show()
    choose_combo(qtbot, second.choices[japan], "remove")
    confirm_save(qtbot, modals, second)
    assert all(row.tag_ids == (aiku,) for row in second.snapshot.transactions if row.transaction_id in ids)
    destroyed = []
    gui_thread = get_ident()
    second.destroyed.connect(lambda: destroyed.append(get_ident()))
    second.deleteLater()
    qapp.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(second) and destroyed == [gui_thread]
    lease.close()
    finish_profile_jobs()


def test_manager_validation_archive_restore_move_and_stale_editor_recovery(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    snapshot, japan, _aiku = seed(workspace.profile_path)
    ids = tuple(row.transaction_id for row in snapshot.transactions[:2])
    with ProfileStore.open(workspace.profile_path) as store:
        preview = store.preview_transaction_tags(ids, add_tag_ids=(japan,), expected_basis_sha256=snapshot.basis_sha256)
        snapshot = store.apply_transaction_tags(preview, request_id=uuid4().hex).snapshot
    editor = EditTransactionTags(
        workspace.profile_path, snapshot, ids, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(editor)
    editor.show()
    choose_combo(qtbot, editor.choices[japan], "remove")
    manager = TagManager(
        workspace.profile_path, snapshot, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(manager)
    manager.show()
    manager._new("kind")
    enter_text(qtbot, manager.name, " travel ")
    qtbot.mouseClick(manager.save, Qt.LeftButton)
    assert "already exists" in manager.status.text()
    enter_text(qtbot, manager.name, "Conference")
    qtbot.mouseClick(manager.save, Qt.LeftButton)
    assert manager.changed and any(kind.name == "Conference" for kind in manager.snapshot.kinds)
    tag_row = next(
        i for i in range(manager.table.rowCount()) if manager.table.item(i, 0).data(Qt.UserRole) == ("tag", japan)
    )
    manager.table.selectRow(tag_row)
    enter_text(qtbot, manager.name, "Japan summer 2026")
    manager.archived.setChecked(True)
    qtbot.mouseClick(manager.save, Qt.LeftButton)
    assert next(tag for tag in manager.snapshot.tags if tag.id == japan).archived
    tag_row = next(
        i for i in range(manager.table.rowCount()) if manager.table.item(i, 0).data(Qt.UserRole) == ("tag", japan)
    )
    manager.table.selectRow(tag_row)
    manager.archived.setChecked(False)
    qtbot.mouseClick(manager.save, Qt.LeftButton)
    tag_row = next(
        i for i in range(manager.table.rowCount()) if manager.table.item(i, 0).data(Qt.UserRole) == ("tag", japan)
    )
    manager.table.selectRow(tag_row)
    conference = next(kind.id for kind in manager.snapshot.kinds if kind.name == "Conference")
    choose_combo(qtbot, manager.kind, conference)
    modals = ModalSteps(qtbot)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (760, 590))
    artifacts.capture("manager-rename-archive-and-move", manager)

    def move_preview(box):
        assert "historical" in box.text() and "2 assigned transactions" in box.text()
        assert "Japan summer 2026" in box.text() and "either kind" in box.text()
        artifacts.capture("kind-move-preview", box)
        qtbot.mouseClick(box.button(QMessageBox.Save), Qt.LeftButton)

    modals.arm((QMessageBox, move_preview))
    qtbot.mouseClick(manager.move, Qt.LeftButton)
    modals.finish()
    assert next(tag for tag in manager.snapshot.tags if tag.id == japan).kind_id == conference
    manager.close()
    qtbot.mouseClick(editor.save, Qt.LeftButton)
    assert "changed since" in editor.status.text() and editor.choices[japan].currentData() == "remove"
    artifacts.capture("stale-refused-choices-retained", editor)
    qtbot.mouseClick(editor.reload_button, Qt.LeftButton)
    assert editor.choices[japan].currentData() == "remove"
    confirm_save(qtbot, modals, editor)
    assert not any(japan in row.tag_ids for row in editor.snapshot.transactions)
    finish_profile_jobs()


def test_filter_picker_any_all_exclusions_archived_and_untagged(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    snapshot, japan, aiku = seed(workspace.profile_path)
    picker = TagFilterDialog(snapshot)
    qtbot.addWidget(picker)
    picker.show()
    choose_combo(qtbot, picker.choices[japan], "include")
    choose_combo(qtbot, picker.choices[aiku], "include")
    choose_combo(qtbot, picker.mode, "all")
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (700, 560))
    artifacts.capture("tag-filter-picker-any-all-and-kind-exclusions", picker)
    picker.untagged.setChecked(True)
    assert not picker.apply.isEnabled() and "Untagged cannot match" in picker.validation.text()
    artifacts.capture("contradictory-tag-filter-retains-choices", picker)
    picker.untagged.setChecked(False)
    travel = next(tag.kind_id for tag in snapshot.tags if tag.id == japan)
    picker.kind_checks[travel].setChecked(True)
    assert not picker.apply.isEnabled() and "conflict" in picker.validation.text()
    picker.kind_checks[travel].setChecked(False)
    picker.accept()
    predicate = picker.predicate
    assert predicate.include_mode == "all"
    assert not matches_tags((japan,), snapshot, predicate)
    assert matches_tags((japan, aiku), snapshot, predicate)
    assert matches_tags((japan,), snapshot, replace(predicate, include_mode="any"))
    assert not matches_tags((japan, aiku), snapshot, replace(predicate, exclude_tag_ids=(aiku,)))
    travel = next(tag.kind_id for tag in snapshot.tags if tag.id == japan)
    assert not matches_tags((japan, aiku), snapshot, TagFilter(exclude_kind_ids=(travel,)))
    assert matches_tags((aiku,), snapshot, TagFilter(exclude_kind_ids=(travel,)))
    assert matches_tags((), snapshot, TagFilter(untagged=True))
    assert not matches_tags((japan,), snapshot, TagFilter(untagged=True))
    assert "All" in filter_summary(snapshot, predicate)


def test_profile_bar_save_preserves_explicit_selection_financial_drafts_and_group_members(qtbot, tmp_path):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    snapshot, japan, _aiku = seed(workspace.profile_path)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    qtbot.waitUntil(lambda: view.tag_bar.snapshot is not None and not view.tag_bar.jobs.pending, timeout=15000)
    choose_combo(qtbot, view.descriptions, "exact")
    view.table.selectAll()
    selected = tuple(item.row_id for item in view.selected_items())
    assert selected
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    view.reason.setText("Financial draft stays exactly here")
    qtbot.mouseClick(view.stage_button, Qt.LeftButton)
    assert view.staged
    before = (view.reason.text(), view.purpose.currentData(), view.category.currentData(), dict(view.staged), selected)
    modals = ModalSteps(qtbot)

    def edit(dialog):
        assert len(dialog.transaction_ids) == len(selected)
        dialog.member_toggle.setChecked(True)
        assert "Coffee" in dialog.members.toPlainText() and "Everyday checking" in dialog.members.toPlainText()
        choose_combo(qtbot, dialog.choices[japan], "add")
        confirm_save(qtbot, modals_inner, dialog)

    modals_inner = ModalSteps(qtbot)
    modals.arm((EditTransactionTags, edit))
    qtbot.mouseClick(view.tag_bar.edit, Qt.LeftButton)
    modals.finish()
    assert before == (
        view.reason.text(),
        view.purpose.currentData(),
        view.category.currentData(),
        dict(view.staged),
        tuple(item.row_id for item in view.selected_items()),
    )
    assert "Japan 2026" in view.tag_bar.context.toolTip()
    assert view.tag_bar.context.text().startswith(f"({len(selected)}/{len(selected)})")
    view.staged.clear()
    view.reason.clear()
    assert view.shutdown()


def test_tagged_report_filters_do_not_affect_budgets_and_frozen_drilldown(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts
):
    profile = tmp_path / "posted.db"
    _profile(profile)
    snapshot, japan, aiku = seed(profile)
    ids = tuple(row.transaction_id for row in snapshot.transactions[:2])
    with ProfileStore.open(profile) as store:
        preview = store.preview_transaction_tags(
            ids, add_tag_ids=(japan, aiku), expected_basis_sha256=snapshot.basis_sha256
        )
        store.apply_transaction_tags(preview, request_id=uuid4().hex)
    preferences = tmp_path / "synthetic-preferences.json"
    dialog = ReviewedReportsDialog(profile, preferences_paths=isolated_preferences(preferences))
    qtbot.addWidget(dialog)
    dialog.resize(900, 670)
    dialog.show()
    dialog.set_period(date(2026, 10, 1), date(2026, 11, 1))
    dialog.tag_filter = TagFilter(include_tag_ids=(japan, aiku), include_mode="all")
    dialog.invalidate()
    wait_for_reports(dialog)
    assert dialog.spending_report.total_minor == 700
    assert "in this period" in dialog.qualification.text()
    frozen = dialog.spending_report
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 670))
    artifacts.capture("filtered-reviewed-expenses", dialog)
    seen = []

    def inspect(tagged):
        tagged.show()
        qtbot.waitUntil(lambda: tagged.tag_bar.snapshot is not None and not tagged.tag_bar.jobs.pending, timeout=15000)
        assert isinstance(tagged, TaggedReportDrilldown)
        assert tagged.report.rows == tuple(row for row in frozen.rows if row.category_id == tagged.category_id)
        assert tagged.report.total_minor == sum(row.amount_minor for row in tagged.report.rows)
        seen.append(tagged.report)
        artifacts.capture("frozen-filtered-category-drilldown", tagged)
        tagged.reject()
        return QDialog.Rejected

    monkeypatch.setattr(TaggedReportDrilldown, "exec", inspect)
    dialog.table.selectRow(0)
    dialog._inspect_current()
    assert seen
    destination = tmp_path / "exact-filtered-report.csv"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(destination), "CSV files (*.csv)")
    )
    notices = []
    monkeypatch.setattr(reports_gui, "show_path_notice", lambda *_args, **_kwargs: notices.append(_args))
    dialog._export_reviewed_rows()
    qtbot.waitUntil(lambda: not dialog.export_jobs.pending, timeout=15000)
    assert notices and destination.is_file()
    with destination.open(encoding="utf-8-sig", newline="") as stream:
        records = list(csv.DictReader(stream))
    assert records[0]["Tag filter"] == frozen.filter_summary
    postings = [row for row in records if row["Record type"] == "Posting"]
    assert len(postings) == len(frozen.rows)
    assert sum(int(row["Amount minor units"]) for row in postings) == frozen.total_minor
    dialog.tabs.setCurrentIndex(2)
    wait_for_reports(dialog)
    assert dialog.budget_report is not None and not dialog.tag_controls.isVisible()
    dialog.tabs.setCurrentIndex(1)
    wait_for_reports(dialog)
    assert dialog.account_report is not None and not dialog.tag_controls.isVisible()
    dialog.close()
    finish_profile_jobs()


@pytest.mark.parametrize("size", [(1024, 768), (1280, 800)])
def test_statement_tag_save_keeps_staged_choice_note_selection_and_visible_placement(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    _snapshot, japan, _aiku = seed(workspace.profile_path)
    window, view = open_review(qtbot, workspace, size=size)
    qtbot.waitUntil(lambda: view.tag_bar.snapshot is not None and not view.tag_bar.jobs.pending, timeout=15000)
    select(qtbot, view, "Coffee")
    financial_choices(qtbot, view)
    qtbot.mouseClick(view.batch.stage_button, Qt.LeftButton)
    assert view.batch.staged
    before = (dict(view.batch.staged), view.reason.text(), tuple(row.row_id for row in view.navigation.selected()))
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("statement-review-tags-alongside-staged-financial-choice", window)
    modals = ModalSteps(qtbot)
    confirmation = ModalSteps(qtbot)

    def edit(dialog):
        dialog.member_toggle.setChecked(True)
        assert "Coffee" in dialog.members.toPlainText() and "Everyday checking" in dialog.members.toPlainText()
        choose_combo(qtbot, dialog.choices[japan], "add")
        confirm_save(qtbot, confirmation, dialog)

    modals.arm((EditTransactionTags, edit))
    qtbot.mouseClick(view.tag_bar.edit, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: not view.tag_bar.jobs.pending, timeout=15000)
    assert before == (
        dict(view.batch.staged),
        view.reason.text(),
        tuple(row.row_id for row in view.navigation.selected()),
    )
    artifacts.capture("statement-tags-saved-financial-staging-retained", window)
    view.batch.staged.clear()
    view.reason.clear()


def test_tagged_drilldown_sorts_money_numerically_and_keeps_explicit_scope(qtbot, tmp_path):
    profile = tmp_path / "posted.db"
    _profile(profile)
    snapshot, japan, _aiku = seed(profile)
    with ProfileStore.open(profile) as store:
        report = store.tagged_category_report(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1))
    rows = tuple(
        replace(
            report.rows[0],
            amount_minor=amount,
            description=f"Amount {amount}",
            accounting_date=date(2026, 10, day),
            tag_ids=tag_ids,
            entry_key=f"public-sort-{index}",
        )
        for index, (amount, day, tag_ids) in enumerate(
            zip((900, 10000, -300, 0), (3, 1, 4, 2), ((japan,), (_aiku,), (), (japan,)), strict=True)
        )
    )
    report = replace(report, rows=rows, total_minor=sum(row.amount_minor for row in rows))
    dialog = TaggedReportDrilldown(profile, report, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.table.sortByColumn(3, Qt.AscendingOrder)
    assert [dialog.proxy.index(i, 3).data(Qt.UserRole) for i in range(4)] == [-300, 0, 900, 10000]
    for order, days in ((Qt.AscendingOrder, (1, 2, 3, 4)), (Qt.DescendingOrder, (4, 3, 2, 1))):
        dialog.table.sortByColumn(0, order)
        assert [dialog.proxy.index(i, 0).data() for i in range(4)] == [f"2026-10-{day:02d}" for day in days]
        first = dialog.proxy.index(0, 0)
        expected = next(row for row in rows if row.accounting_date.day == days[0])
        assert dialog._original(first).entry_id == expected.entry_key
    for order, reverse in ((Qt.AscendingOrder, False), (Qt.DescendingOrder, True)):
        dialog.table.sortByColumn(4, order)
        labels = [dialog.proxy.index(i, 4).data() for i in range(4)]
        assert labels == sorted(labels, key=str.casefold, reverse=reverse)
    assert dialog.category_id is None
    dialog.reject()
    finish_profile_jobs()


@pytest.mark.parametrize("refresh_fails", [False, True])
def test_committed_noncurrent_tag_save_reconciles_before_publishing(qtbot, tmp_path, monkeypatch, refresh_fails):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    snapshot, japan, _aiku = seed(workspace.profile_path)
    identifiers = tuple(row.transaction_id for row in snapshot.transactions[:2])
    dialog = EditTransactionTags(
        workspace.profile_path,
        snapshot,
        identifiers,
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    qtbot.addWidget(dialog)
    dialog.show()
    dialog.choices[japan].setCurrentIndex(dialog.choices[japan].findData("add"))
    original = tags_gui.run_profile_request
    writes = []
    reads = []

    def superseded(*args, **kwargs):
        command = args[2]
        if command.method == "tag_snapshot":
            reads.append(command)
            if refresh_fails:
                raise OSError("synthetic refresh unavailable")
        outcome = original(*args, **kwargs)
        if command.method == "apply_transaction_tags":
            writes.append(outcome)
            return replace(outcome, current=False, publication_error="synthetic superseding publication")
        return outcome

    monkeypatch.setattr(tags_gui, "run_profile_request", superseded)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.Save)
    qtbot.mouseClick(dialog.save, Qt.LeftButton)
    assert writes and writes[0].committed and reads and dialog.changed
    if refresh_fails:
        assert "Tags were saved" in dialog.status.text() and not dialog.current_available
        assert not dialog.save.isEnabled() and not dialog.table.isEnabled()
        assert dialog.snapshot == snapshot
        monkeypatch.setattr(tags_gui, "run_profile_request", original)
        qtbot.mouseClick(dialog.reload_button, Qt.LeftButton)
        assert dialog.current_available and dialog.save.isEnabled()
    else:
        assert dialog.result() == QDialog.Accepted and dialog.current_available
    assert all(japan in row.tag_ids for row in dialog.snapshot.transactions if row.transaction_id in identifiers)
    finish_profile_jobs()


def test_active_kind_filter_saved_unavailable_retains_rows_and_rejects_stale_read_failure(qtbot, tmp_path, monkeypatch):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    snapshot, japan, _aiku = seed(workspace.profile_path)
    view = GlobalReview(workspace)
    qtbot.addWidget(view)
    view.show()
    wait_for_jobs(view)
    qtbot.waitUntil(lambda: view.tag_bar.snapshot is not None and not view.tag_bar.jobs.pending, timeout=15000)
    bar = view.tag_bar
    travel = next(tag.kind_id for tag in snapshot.tags if tag.id == japan)
    bar.predicate = TagFilter(exclude_kind_ids=(travel,))
    view._filter()
    view.table.selectAll()
    assert view.selected_items()
    before = view.model.rowCount()
    original = tags_gui.run_profile_request

    def unavailable(*args, **kwargs):
        command = args[2]
        if command.method == "tag_snapshot":
            raise OSError("synthetic current tag read failed")
        outcome = original(*args, **kwargs)
        return replace(outcome, current=False) if command.method == "apply_transaction_tags" else outcome

    monkeypatch.setattr(tags_gui, "run_profile_request", unavailable)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args, **_kwargs: QMessageBox.Save)

    def edit(dialog):
        dialog.choices[japan].setCurrentIndex(dialog.choices[japan].findData("add"))
        dialog._save()
        assert "Tags were saved" in dialog.status.text()
        dialog.reject()
        return QDialog.Rejected

    monkeypatch.setattr(EditTransactionTags, "exec", edit)
    monkeypatch.setattr(
        bar, "reload", lambda: bar._failed(bar._generation, OSError("synthetic current tag read failed"))
    )
    qtbot.mouseClick(bar.edit, Qt.LeftButton)
    assert bar.snapshot is None and not bar._by_row
    assert "all financial rows are retained" in bar.context.toolTip()
    assert not bar.edit.isEnabled() and not bar.filters.isEnabled()
    view.search.setText("Coffee")
    view.search.clear()
    assert view.model.rowCount() == before
    bar.set_snapshot(snapshot)
    bar._failed(bar._generation - 1, OSError("stale failure"))
    assert bar.snapshot == snapshot
    view.reason.clear()
    assert view.shutdown()


def test_inline_tag_creation_replaces_empty_editor_guidance(qtbot, tmp_path):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        snapshot = store.tag_snapshot()
    ids = tuple(row.transaction_id for row in snapshot.transactions[:2])
    editor = EditTransactionTags(
        workspace.profile_path, snapshot, ids, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(editor)
    editor.show()
    assert "No assignable tags" in editor.status.text()
    modals = ModalSteps(qtbot)

    def create(manager):
        travel = next(kind.id for kind in manager.snapshot.kinds if kind.name == "Travel")
        choose_combo(qtbot, manager.kind, travel)
        enter_text(qtbot, manager.name, "Japan 2026")
        qtbot.mouseClick(manager.save, Qt.LeftButton)
        assert manager.changed
        manager.reject()

    modals.arm((TagManager, create))
    qtbot.mouseClick(editor.manage, Qt.LeftButton)
    modals.finish()
    assert editor.table.rowCount() == 1 and editor.changed
    assert "No assignable tags" not in editor.status.text()
    assert "Save tags" in editor.status.text()
    editor.reject()
    finish_profile_jobs()


def test_direct_create_requires_explicit_add_and_independent_save_confirmation(qtbot, tmp_path):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        snapshot = store.tag_snapshot()
    ids = tuple(row.transaction_id for row in snapshot.transactions[:2])
    editor = EditTransactionTags(
        workspace.profile_path, snapshot, ids, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(editor)
    editor.show()
    modals = ModalSteps(qtbot)

    def create(dialog):
        travel = next(kind.id for kind in snapshot.kinds if kind.name == "Travel")
        choose_combo(qtbot, dialog.kind, travel)
        enter_text(qtbot, dialog.name, "Directly created")
        qtbot.mouseClick(dialog.save, Qt.LeftButton)

    modals.arm((CreateTag, create))
    qtbot.mouseClick(editor.create, Qt.LeftButton)
    modals.finish()
    created = next(tag.id for tag in editor.snapshot.tags if tag.name == "Directly created")
    assert editor.choices[created].currentData() == "keep"
    assert all(not row.tag_ids for row in editor.snapshot.transactions)
    assert "Choose Add" in editor.status.text()
    choose_combo(qtbot, editor.choices[created], "add")
    confirmation = ModalSteps(qtbot)
    confirm_save(qtbot, confirmation, editor, accept=False)
    assert all(not row.tag_ids for row in editor.snapshot.transactions)
    confirm_save(qtbot, confirmation, editor)
    assert all(created in row.tag_ids for row in editor.snapshot.transactions if row.transaction_id in ids)
    finish_profile_jobs()


def test_kind_color_updates_open_review_views_reopens_and_preserves_financial_and_tag_state(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts
):
    workspace, evidence, _raw = workspace_rows(tmp_path)
    snapshot, _japan, _aiku = seed(workspace.profile_path)
    window, statement = open_review(qtbot, workspace, size=(1050, 700))
    profile = GlobalReview(workspace)
    qtbot.addWidget(profile)
    profile.resize(1050, 700)
    profile.show()
    wait_for_jobs(profile)
    qtbot.waitUntil(
        lambda: all(
            view.tag_bar.snapshot is not None
            and not view.tag_bar.jobs.pending
            and view.columns.presentation.snapshot is not None
            for view in (statement, profile)
        ),
        timeout=15000,
    )
    select(qtbot, statement, "Coffee")
    financial_choices(qtbot, statement)
    qtbot.mouseClick(statement.batch.stage_button, Qt.LeftButton)
    statement.reason.setText("Keep this exact note")
    qtbot.waitUntil(lambda: not statement.review_pending, timeout=15000)
    before_draft = (
        dict(statement.batch.staged),
        statement.reason.text(),
        tuple(row.row_id for row in statement.navigation.selected()),
    )
    before_snapshots = (statement.tag_bar.snapshot, profile.tag_bar.snapshot)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        financial = store.source_interpretation_snapshot(evidence.source_sha256, kind="cash").basis_sha256
        tag_state = store.connection.execute("SELECT * FROM TagState").fetchall()
        profile_state = store.connection.execute("SELECT * FROM ProfileState").fetchall()
        receipts = store.connection.execute("SELECT COUNT(*) FROM TagMutationReceipts").fetchone()
    manager = TagManager(
        workspace.profile_path, snapshot, statement, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(manager)
    manager.show()
    qtbot.waitUntil(
        lambda: manager.presentation.snapshot is not None and not manager.presentation.pending, timeout=15000
    )
    travel = next(kind.id for kind in snapshot.kinds if kind.name == "Travel")
    row = next(
        i for i in range(manager.table.rowCount()) if manager.table.item(i, 0).data(Qt.UserRole) == ("kind", travel)
    )
    manager.table.selectRow(row)
    manager.name.setText("Unsaved kind name")
    choose_combo(qtbot, manager.kind_color, "#9333EA")
    # A display-only action must never ask either review bar to reload tags.
    reloads = []
    submitted = []
    original_submit = statement.jobs.submit

    def trace_submit(*args, **kwargs):
        submitted.append(args)
        return original_submit(*args, **kwargs)

    monkeypatch.setattr(statement.jobs, "submit", trace_submit)
    monkeypatch.setattr(statement.tag_bar, "reload", lambda *_: reloads.append("statement"))
    monkeypatch.setattr(profile.tag_bar, "reload", lambda *_: reloads.append("profile"))
    qtbot.mouseClick(manager.save_color, Qt.LeftButton)
    qtbot.waitUntil(lambda: not manager.presentation.pending, timeout=15000)
    qtbot.waitUntil(
        lambda: all(
            view.columns.delegate.style_snapshot == manager.presentation.snapshot for view in (statement, profile)
        ),
        timeout=15000,
    )
    manager.show_kind_names.setFocus()
    qtbot.keyClick(manager.show_kind_names, Qt.Key_Space)
    qtbot.waitUntil(lambda: not manager.presentation.pending, timeout=15000)
    assert all(view.columns.delegate.style_snapshot.show_kind_names for view in (statement, profile))
    assert not manager.changed and manager.name.text() == "Unsaved kind name"
    assert "Display style saved" in manager.status.text()
    assert before_snapshots == (statement.tag_bar.snapshot, profile.tag_bar.snapshot)
    assert before_draft == (
        dict(statement.batch.staged),
        statement.reason.text(),
        tuple(row.row_id for row in statement.navigation.selected()),
    )
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.source_interpretation_snapshot(evidence.source_sha256, kind="cash").basis_sha256 == financial
        assert store.connection.execute("SELECT * FROM TagState").fetchall() == tag_state
        assert store.connection.execute("SELECT * FROM ProfileState").fetchall() == profile_state
        assert store.connection.execute("SELECT COUNT(*) FROM TagMutationReceipts").fetchone() == receipts
        reopened = store.review_presentation_snapshot()
    assert next(item.color for item in reopened.kind_colors if item.kind_id == travel) == "#9333EA"
    assert reopened.show_kind_names
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    artifacts.capture("kind-color-manager-preserves-unsaved-definition", manager)
    manager.reject()
    reset = TagManager(
        workspace.profile_path, snapshot, statement, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    qtbot.addWidget(reset)
    reset.show()
    qtbot.waitUntil(lambda: reset.presentation.snapshot is not None and not reset.presentation.pending, timeout=15000)
    reset.table.selectRow(row)
    assert reset.kind_color.currentData() == "#9333EA" and reset.show_kind_names.isChecked()
    qtbot.mouseClick(reset.reset_color, Qt.LeftButton)
    qtbot.waitUntil(lambda: not reset.presentation.pending, timeout=15000)
    assert all(item.kind_id != travel for item in reset.presentation.snapshot.kind_colors)
    assert reset.name.text() == "Travel" and not reset.changed
    reset.reject()
    assert not reloads, (reloads, submitted)
    monkeypatch.undo()
    statement.batch.staged.clear()
    statement.reason.clear()
    assert profile.shutdown()
    assert statement.request_cancel()
    finish_profile_jobs()


@pytest.mark.parametrize("writer_kind", ["financial", "tags"])
@pytest.mark.parametrize("review_scope", ["statement", "profile"])
def test_refused_close_retains_both_controllers_until_confirmed_write_finishes(
    qtbot, tmp_path, monkeypatch, writer_kind, review_scope
):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    if review_scope == "statement":
        window, view = open_review(qtbot, workspace, size=(1050, 700))
        cancel = view.request_cancel
    else:
        window = view = GlobalReview(workspace)
        qtbot.addWidget(view)
        view.resize(1050, 700)
        view.show()
        wait_for_jobs(view)
        cancel = view.shutdown
    qtbot.waitUntil(lambda: view.tag_bar.snapshot is not None and not view.tag_bar.jobs.pending, timeout=15000)
    if review_scope == "profile":
        assert view.tag_bar.geometry().bottom() <= view.queue_tabs.geometry().top()
    entered, release = Event(), Event()
    method = "add_category_account" if writer_kind == "financial" else "save_tag_kind"
    original = getattr(ProfileStore, method)

    def blocked(store, *args, **kwargs):
        entered.set()
        assert release.wait(10), "Synthetic confirmed write was not released"
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, method, blocked)
    # The profile controller's completion protocol accepts ordinary review
    # results only. A child financial dialog owns its own generic controller.
    child_writer = (
        ProfileJobs(view, workspace.profile_path) if review_scope == "profile" and writer_kind == "financial" else None
    )
    writer = (child_writer or view.jobs) if writer_kind == "financial" else view.tag_bar.jobs
    before = writer.commit_count
    command = (
        StoreCommand(method, ("expense:confirmed-close", "Confirmed close", "expense"))
        if writer_kind == "financial"
        else StoreCommand(
            method,
            (None, "Confirmed close"),
            {"expected_basis_sha256": view.tag_bar.snapshot.basis_sha256, "request_id": uuid4().hex},
        )
    )
    try:
        writer.submit("confirmed-close-probe", command, write=True)
        qtbot.waitUntil(entered.is_set, timeout=10000)
        assert not cancel()
        if review_scope == "statement":
            assert not view.close()
        assert not view.jobs._closed and not view.tag_bar.jobs._closed
        assert window.isVisible()
    finally:
        release.set()
        qtbot.waitUntil(lambda: not writer.pending, timeout=15000)
    assert writer.commit_count == before + 1
    view.tag_bar.reload()
    qtbot.waitUntil(lambda: not view.tag_bar.jobs.pending, timeout=15000)
    assert view.tag_bar.snapshot is not None and not view.tag_bar.jobs._closed
    if writer_kind == "tags":
        assert any(kind.name == "Confirmed close" for kind in view.tag_bar.snapshot.kinds)
    if child_writer is not None:
        assert child_writer.close()
    assert cancel()


def test_statement_four_member_tag_coverage_tracks_restored_selection_and_stays_compact(
    qtbot, qapp, tmp_path, journey_artifacts
):
    workspace, evidence, _raw = workspace_rows(tmp_path)
    snapshot, japan, _aiku = seed(workspace.profile_path)
    coffee_row_id = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    coffee_id = next(row.transaction_id for row in snapshot.transactions if row.row_id == coffee_row_id)
    with ProfileStore.open(workspace.profile_path) as store:
        preview = store.preview_transaction_tags(
            (coffee_id,), add_tag_ids=(japan,), expected_basis_sha256=snapshot.basis_sha256
        )
        store.apply_transaction_tags(preview, request_id=uuid4().hex)
    window, view = open_review(qtbot, workspace, size=(1050, 700))
    qtbot.waitUntil(lambda: view.tag_bar.snapshot is not None and not view.tag_bar.jobs.pending, timeout=15000)
    select(qtbot, view, "Coffee")
    for description in ("Tea", "Snack", "Unassigned"):
        select(qtbot, view, description, Qt.ControlModifier)
    selected = tuple(row.row_id for row in view.navigation.selected())
    assert len(selected) == 4 and set(view.tag_bar.selected_row_ids) == set(selected)
    assert "(1/4)" in view.tag_bar.context.toolTip()
    modals = ModalSteps(qtbot)
    confirm = ModalSteps(qtbot)

    def edit(dialog):
        assert len(dialog.transaction_ids) == 4
        choose_combo(qtbot, dialog.choices[japan], "add")
        confirm_save(qtbot, confirm, dialog)

    modals.arm((EditTransactionTags, edit))
    qtbot.mouseClick(view.tag_bar.edit, Qt.LeftButton)
    modals.finish()
    assert view.refresh_preserving_draft()
    qtbot.waitUntil(lambda: not view.review_pending and not view.tag_bar.jobs.pending, timeout=15000)
    assert {row.row_id for row in view.navigation.selected()} == set(selected)
    assert set(view.tag_bar.selected_row_ids) == set(selected)
    assert "(4/4)" in view.tag_bar.context.toolTip()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    artifacts.capture("four-member-tag-coverage-after-save-and-restore", window)
    # Programmatic exact-scope restoration blocks native selection signals.
    view.navigation.select_id(coffee_row_id)
    view.navigation.select_ids(selected)
    assert set(view.tag_bar.selected_row_ids) == set(selected)
    assert "(4/4)" in view.tag_bar.context.toolTip()
    # Even a missed presentation notification cannot narrow the NEXT mutation.
    view.tag_bar.selection((coffee_row_id,))
    assert len(view.navigation.selected()) == 4 and len(view.tag_bar.selected_row_ids) == 1

    def reopened(dialog):
        expected = {row.transaction_id for row in dialog.snapshot.transactions if row.row_id in selected}
        assert set(dialog.transaction_ids) == expected and len(dialog.transaction_ids) == 4
        artifacts.capture("reopened-editor-keeps-all-four-explicit-members", dialog)
        dialog.reject()

    modals.arm((EditTransactionTags, reopened))
    qtbot.mouseClick(view.tag_bar.edit, Qt.LeftButton)
    modals.finish()
    assert set(view.tag_bar.selected_row_ids) == set(selected)
    # Filtering can retain only part of an existing selection without emitting
    # a useful native selection delta. Context must follow the final projection.
    view.navigation.search.setText("Tea")
    assert len(view.navigation.selected()) == 1
    assert set(view.tag_bar.selected_row_ids) == {row.row_id for row in view.navigation.selected()}
    assert "(1/1)" in view.tag_bar.context.toolTip()
    artifacts.capture("tag-coverage-after-description-filter", window)
    view.navigation.search.clear()
    assert len(view.navigation.selected()) == 1  # Hidden members are not reselected.
    view.navigation.select_ids(selected)
    travel_kind = next(tag.kind_id for tag in view.tag_bar.snapshot.tags if tag.id == japan)
    view.tag_bar.predicate = TagFilter(exclude_kind_ids=(travel_kind,))
    view.tag_bar.filter_changed.emit()
    assert not view.navigation.selected() and not view.tag_bar.selected_row_ids
    assert "(4/4)" not in view.tag_bar.context.toolTip()
    view.tag_bar.predicate = TagFilter()
    view.tag_bar.filter_changed.emit()
    assert not view.navigation.selected()
    view.navigation.select_ids(selected)
    bar = view.tag_bar
    long_tags = tuple(replace(tag, name=tag.name + " very long contextual tag" * 8) for tag in bar.snapshot.tags)
    long_snapshot = replace(
        bar.snapshot,
        tags=long_tags,
        transactions=tuple(
            replace(row, tag_ids=tuple(tag.id for tag in long_tags)) for row in bar.snapshot.transactions
        ),
    )
    prior_height = bar.height()
    bar.set_snapshot(long_snapshot)
    window.layout().activate()
    assert bar.height() == prior_height
    assert bar.context.height() <= bar.edit.height()
    assert "very long contextual tag" in bar.context.toolTip()
    artifacts.capture("bounded-context-with-many-long-tag-labels", window)
    view.batch.staged.clear()
    view.reason.clear()

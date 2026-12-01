"""Current same-day source groups remain inspectable and correctable."""

from __future__ import annotations

import hashlib
import json

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.gui.source_overlap_review import SourceOverlapReview
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QMessageBox

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences
from .test_source_overlap_dialog import DEFINITION


@pytest.fixture
def app(qapp):
    return qapp


def _profile(profile, days, *, roles=None):
    sources = []
    with ProfileStore.create(profile) as store:
        add_test_financial_account(store, FinancialAccount("cash", "Synthetic checking", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        for index, day in enumerate(days):
            definition = json.loads(DEFINITION)
            definition["date_role"] = roles[index] if roles else "posting_date"
            definition = json.dumps(definition).encode()
            content = (
                "Date,Account,Description,Amount,ReportedBalance\n"
                f"{day},Checking A,Revised merchant description {index},-$4.00,$996.00\n"
            ).encode()
            evidence = build_source_evidence(content, definition, suffix=".csv")
            store.import_source(content, definition, evidence, suffix=".csv")
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
            sources.append(evidence)
    return tuple(source_observation_reference(source, source.payload.rows[0].row_id) for source in sources)


def _review(profile, left, right, decision, retained=None):
    with ProfileStore.open(profile) as store:
        pair = store.source_overlap_pair(left, right)
        return store.record_source_overlap_review(
            left,
            right,
            decision=decision,
            retained_row_id=retained,
            reason="Explicit synthetic source comparison",
            expected_basis_sha256=pair.basis_sha256,
        )


def _select(dialog, left, right):

    for index in range(dialog.table.rowCount()):
        pair = dialog.candidates[dialog.table.item(index, 0).data(Qt.UserRole)]
        if {pair.left.row_id, pair.right.row_id} == {left, right}:
            dialog.table.selectRow(index)
            from time import monotonic, sleep

            from PySide6.QtWidgets import QApplication

            deadline = monotonic() + 10
            while dialog._selection_timer.isActive() or dialog.jobs.pending:
                QApplication.processEvents()
                sleep(0.005)
                assert monotonic() < deadline
            return dialog._current()
    pytest.fail("Expected actual row pair is not reachable")


def _choose(dialog, choice):
    dialog.decision.setCurrentIndex(dialog.decision.findData(choice))
    dialog.reason.setText("Compared immutable dates, descriptions and locations")


def _accept(dialog):
    dialog.deleteLater()
    return QDialog.Accepted


def test_same_day_roles_are_qualified_and_cross_day_purchases_are_not_candidates(tmp_path, app):
    profile = tmp_path / "dates.db"
    rows = _profile(
        profile, ("01/01/2026", "01/01/2026", "01/02/2026"), roles=("posting_date", "activity_date", "posting_date")
    )
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    try:
        assert dialog.table.rowCount() == 1
        pair = _select(dialog, *rows[:2])
        wait_for_jobs(dialog)
        assert "Same source date" in dialog.details_state.text() and "roles differ" in dialog.details_state.text()
        assert {pair.left.row_id, pair.right.row_id} == set(rows[:2])
        with ProfileStore.open(profile, read_only=True) as store:
            assert rows[2] not in store.source_overlap_posting_blocks(rows)
    finally:
        dialog.close()
        app.processEvents()


@pytest.mark.parametrize("decision", ["pending", "distinct"])
def test_implicit_group_is_inspectable_but_only_direct_relationship_can_be_cleared(
    tmp_path, app, monkeypatch, decision
):
    profile = tmp_path / "group.db"
    root, first, second = _profile(profile, ("01/01/2026",) * 3)
    _review(profile, root, first, "repeat", root)
    _review(profile, root, second, "repeat", root)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("all"))
    monkeypatch.setattr("parsetrail.gui.source_overlap_review.exec_disposable", _accept)
    try:
        _select(dialog, first, second)
        wait_for_jobs(dialog)
        _choose(dialog, "pending")
        assert not dialog.save_button.isEnabled() and "implicit group" in dialog.status.text()
        index = next(i for i in range(dialog.saved_pair.count()) if set(dialog.saved_pair.itemData(i)) == {root, first})
        dialog.saved_pair.setCurrentIndex(index)
        dialog.open_saved_pair.click()
        wait_for_jobs(dialog)
        assert {dialog._current().left.row_id, dialog._current().right.row_id} == {root, first}
        _choose(dialog, decision)
        assert dialog.save_button.isEnabled()
        dialog.save_button.click()
        wait_for_jobs(dialog)
        assert dialog.saved_changes
        with ProfileStore.open(profile, read_only=True) as store:
            assert store.source_overlap_pair(root, second).state == "repeat"
            assert store.source_overlap_pair(root, first).state == decision
            assert not store._active_journal_entries()
    finally:
        dialog.close()
        app.processEvents()


def test_saved_edge_opens_without_inventory_display_cap(tmp_path, app, monkeypatch):
    from dataclasses import replace

    profile = tmp_path / "capped.db"
    root, alias, outsider = _profile(profile, ("01/01/2026",) * 3)
    _review(profile, root, alias, "repeat", root)
    original = ProfileStore.source_overlap_inventory

    def capped(store, **kwargs):
        result = original(store, **kwargs)
        pair = next(pair for pair in result.candidates if {pair.left.row_id, pair.right.row_id} == {alias, outsider})
        return replace(result, candidates=(pair,), truncated=True)

    monkeypatch.setattr(ProfileStore, "source_overlap_inventory", capped)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    try:
        assert dialog.table.rowCount() == 1 and "Display limit" in dialog.summary.text()
        _select(dialog, alias, outsider)
        wait_for_jobs(dialog)
        assert dialog.open_saved_pair.isEnabled()
        dialog.open_saved_pair.click()
        wait_for_jobs(dialog)
        assert {dialog._current().left.row_id, dialog._current().right.row_id} == {root, alias}
        assert "independently of the display limit" in dialog.summary.text()
    finally:
        dialog.close()
        app.processEvents()


@pytest.mark.parametrize("accept", [False, True])
def test_posted_repeat_monetary_repair_stays_individual_and_preserves_history(tmp_path, app, monkeypatch, accept):
    profile = tmp_path / "posted.db"
    retained, redundant = _profile(profile, ("01/01/2026",) * 2)
    _review(profile, retained, redundant, "distinct")
    with ProfileStore.open(profile) as store:
        kept = store.post_reviewed_cash_category(retained, "expense:food", reason="Reviewed first observation")
        old = store.post_reviewed_cash_category(redundant, "expense:food", reason="Reviewed second observation")
    questions = []

    def answer(_parent, _title, text):
        questions.append(text)
        return QMessageBox.Yes if accept else QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", answer)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("all"))
    try:
        pair = _select(dialog, retained, redundant)
        wait_for_jobs(dialog)
        _choose(dialog, "retain_left" if pair.left.row_id == retained else "retain_right")
        assert dialog.repair_button.isEnabled() and not dialog.save_button.isEnabled()
        before = hashlib.sha256(profile.read_bytes()).hexdigest()
        dialog.repair_button.click()
        wait_for_jobs(dialog)
        assert questions and "commit together" in questions[0]
        if not accept:
            assert hashlib.sha256(profile.read_bytes()).hexdigest() == before
            return
        with ProfileStore.open(profile, read_only=True) as store:
            assert store._active_consumed() == {retained: -400}
            assert store.source_overlap_pair(retained, redundant).state == "repeat"
            keys = {entry.key for entry in store._active_journal_entries()}
            assert kept in keys and old not in keys
    finally:
        dialog.close()
        app.processEvents()

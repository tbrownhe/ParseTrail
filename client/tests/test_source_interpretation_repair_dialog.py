"""Source interpretations are withdrawn and posted repeats repaired by explicit review."""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import date

import pytest
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.storage_schema import PRESENTATION_TABLES
from parsetrail.core.workspace import Workspace

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs as _wait_for_jobs
from .ordinary_staging_helpers import review_action, review_reason, stage_and_confirm
from .scoped_preferences_helpers import isolated_preferences
from .test_card_purchase_review import _chase_profile
from .test_cash_activity_review import DEFINITION, SOURCE
from .test_source_overlap_dialog import _profile as overlap_profile
from .test_transfers import _profile as transfer_profile


def books_digest(profile):
    """All schema/domain bytes stay exact; independent display saves may finish."""
    connection = sqlite3.connect(profile.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("BEGIN")
        schema = tuple(connection.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name"))
        tables = tuple(
            name
            for (name,) in connection.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
            if name not in PRESENTATION_TABLES
        )
        contents = tuple(
            (name, tuple(sorted(connection.execute('SELECT * FROM "' + name.replace('"', '""') + '"'), key=repr)))
            for name in tables
        )
        version = connection.execute("PRAGMA user_version").fetchone()
        return hashlib.sha256(repr((version, schema, contents)).encode()).hexdigest()
    finally:
        connection.close()


def wait_for_jobs(view, timeout=15):
    """Wait for both actor reads and the deferred row/common editor selection."""
    import time

    from PySide6.QtTest import QTest

    deadline = time.monotonic() + timeout
    _wait_for_jobs(view, timeout)
    while getattr(view, "review_pending", view.jobs.pending) and time.monotonic() < deadline:
        QTest.qWait(5)
    assert not getattr(view, "review_pending", view.jobs.pending), "Review selection did not settle"


def dispose(dialog, app):
    """The caller retains the parentless review until GUI-thread destruction."""
    from parsetrail.gui.profile_jobs import finish_profile_jobs
    from PySide6.QtCore import QCoreApplication, QEvent, QThread
    from shiboken6 import isValid

    destroyed = []
    dialog.destroyed.connect(lambda: destroyed.append(QThread.currentThread() == app.thread()))
    dialog.close()
    finish_profile_jobs()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    assert destroyed == [True] and not isValid(dialog)


def _accept_occurrence_preview(dialog):
    from PySide6.QtWidgets import QDialog

    dialog.deleteLater()
    return QDialog.Accepted


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QMessageBox

    def unexpected(_parent, title, message):
        pytest.fail(f"{title}: {message}")

    monkeypatch.setattr(QMessageBox, "warning", unexpected)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    return QApplication.instance() or QApplication([])


def _cash(profile, *, row_index=0, posted=True, corrected=False):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    with ProfileStore.create(profile) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        for identity, name, kind in (
            ("expense:food", "Food", "expense"),
            ("expense:travel", "Travel", "expense"),
            ("income:pay", "Pay", "income"),
            ("income:gift", "Gift", "income"),
        ):
            store.add_category_account(identity, name, kind)
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        key = None
        if posted:
            category, other = ("expense:food", "expense:travel") if row_index == 0 else ("income:pay", "income:gift")
            key = store.post_reviewed_cash_category(
                source_observation_reference(evidence, evidence.payload.rows[row_index].row_id),
                category,
                reason="Initial reviewed classification",
            )
            if corrected:
                key = store.correct_reviewed_cash_category(key, other, reason="First correction")
                key = store.correct_reviewed_cash_category(key, category, reason="Second correction")
    return evidence, key


def _workspace(profile):
    return Workspace.open(
        profile,
        profile.parent / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(profile.parent / "preferences.json"),
    )


def _card(profile):
    evidence = _chase_profile(profile)
    with ProfileStore.open(profile) as store:
        account = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, account.source_identity, account.source_identity_form, "card")
        key = store.post_reviewed_card_purchase(
            source_observation_reference(evidence, account.rows[0].row_id),
            "expense:food",
            reason="Initial best guess review",
            preferences=Preferences(False, True),
        )
        key = store.correct_reviewed_card_purchase(
            key, "expense:food", reason="Corrected accounting date", accounting_date=date(2026, 4, 1)
        )
        key = store.correct_reviewed_card_purchase(key, "expense:travel", reason="Corrected expense category")
    return evidence, key


def _double_posted(profile):
    sources = overlap_profile(profile)
    with ProfileStore.open(profile) as store:
        store.add_category_account("expense:travel", "Travel", "expense")
        pair = store.source_overlap_inventory().candidates[0]
        store.record_source_overlap_review(
            pair.left.row_id,
            pair.right.row_id,
            decision="distinct",
            reason="Originally reviewed as distinct",
            expected_basis_sha256=pair.basis_sha256,
        )
        keys = [
            store.post_reviewed_cash_category(
                source_observation_reference(source, source.payload.rows[0].row_id),
                "expense:food",
                reason="Originally reviewed purchase",
            )
            for source in sources
        ]
        store.correct_reviewed_cash_category(keys[1], "expense:travel", reason="Corrected redundant category")
    return sources


@pytest.mark.parametrize("row_index", [0, 1])
def test_corrected_cash_withdrawal_uses_active_entry_then_reposts_fresh(tmp_path, app, monkeypatch, row_index):
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "cash.db"
    evidence, old_key = _cash(profile, row_index=row_index, corrected=True)
    questions = []

    def confirm(_parent, _title, message):
        questions.append(message)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    dialog = CashActivityReview(
        profile, evidence.source_sha256, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    wait_for_jobs(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    wait_for_jobs(dialog)
    try:
        dialog.table.selectRow(row_index)
        wait_for_jobs(dialog)
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("needs_review"))
        assert not dialog.batch.stage_button.isEnabled()
        review_reason(dialog).setText("Withdraw the corrected interpretation")
        wait_for_jobs(dialog)
        assert dialog.batch.stage_button.isEnabled()
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert dialog.history[-1].entry_key == old_key
        assert "1 reversals" in questions[0]
        assert "Accounting date: 2026-10-0" in questions[0]
        assert (
            "Checking: $4.00 debit signed" in questions[0]
            if row_index == 0
            else "Checking: -$10.00 debit signed" in questions[0]
        )
        assert dialog.model.rows[row_index].entry_key is None
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("classify"))
        assert "withdraw" in dialog.history_details.text()
        assert not review_action(dialog).isEnabled()
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense" if row_index == 0 else "income"))
        wait_for_jobs(dialog)
        dialog.category.setCurrentIndex(dialog.category.findData("expense:food" if row_index == 0 else "income:pay"))
        wait_for_jobs(dialog)
        review_reason(dialog).setText("Freshly reviewed after withdrawal")
        wait_for_jobs(dialog)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert dialog.model.rows[row_index].entry_key not in {None, old_key}
        with ProfileStore.open(profile, read_only=True) as store:
            expected = -400 if row_index == 0 else 1000
            assert (
                store._active_consumed()[
                    source_observation_reference(evidence, evidence.payload.rows[row_index].row_id)
                ]
                == expected
            )
    finally:
        dispose(dialog, app)


def test_card_withdrawal_uses_recorded_corrected_date_and_category_then_reposts_explicit_date(
    tmp_path, app, monkeypatch
):
    from parsetrail.gui.card_purchase_review import CardPurchaseReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "card.db"
    evidence, old_key = _card(profile)
    questions = []

    def confirm(_parent, _title, message):
        questions.append(message)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    dialog = CardPurchaseReview(_workspace(profile), evidence.source_sha256)
    wait_for_jobs(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    wait_for_jobs(dialog)
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        dialog.accounting_date.setText("2026-04-30")
        wait_for_jobs(dialog)
        dialog.category.setCurrentIndex(dialog.category.findData("expense:food"))
        wait_for_jobs(dialog)
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("needs_review"))
        review_reason(dialog).setText("Withdraw active corrected expense")
        wait_for_jobs(dialog)
        assert dialog.batch.stage_button.isEnabled()
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert "Accounting date: 2026-04-01" in questions[0]
        assert "2026-04-30" not in questions[0]
        assert "Travel: -$10.00 debit signed" in questions[0]
        assert "Card: $10.00 debit signed" in questions[0]
        assert dialog.model.rows[0].entry_key is None
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("classify"))
        assert not review_action(dialog).isEnabled()
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense"))
        wait_for_jobs(dialog)
        dialog.category.setCurrentIndex(dialog.category.findData("expense:food"))
        wait_for_jobs(dialog)
        dialog.accounting_date.setText("2026-04-02")
        wait_for_jobs(dialog)
        review_reason(dialog).setText("Fresh explicit date review")
        wait_for_jobs(dialog)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert dialog.model.rows[0].entry_key not in {None, old_key}
        assert dialog.model.rows[0].effective_date == "2026-04-02"
    finally:
        dispose(dialog, app)


@pytest.mark.parametrize("kind", ["cash", "card"])
def test_cancel_withdrawal_and_failed_snapshot_preserve_books_and_clear_actions(tmp_path, app, monkeypatch, kind):
    from parsetrail.gui.card_purchase_review import CardPurchaseReview
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "cancel.db"
    evidence, _key = _cash(profile, corrected=True) if kind == "cash" else _card(profile)
    before = books_digest(profile)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.No)
    dialog = (
        CashActivityReview(
            profile, evidence.source_sha256, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
        )
        if kind == "cash"
        else CardPurchaseReview(_workspace(profile), evidence.source_sha256)
    )
    wait_for_jobs(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("needs_review"))
        review_reason(dialog).setText("Considered withdrawal")
        wait_for_jobs(dialog)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert books_digest(profile) == before

        def unavailable(*_args, **_kwargs):
            raise sqlite3.OperationalError("Synthetic snapshot read failure")

        monkeypatch.setattr(ProfileStore, "source_interpretation_snapshot", unavailable)
        dialog.refresh()
        wait_for_jobs(dialog)
        assert dialog.model.rowCount() == 0 and dialog.basis is None
        assert not dialog.withdraw_button.isEnabled() and not review_action(dialog).isEnabled()
    finally:
        dispose(dialog, app)
    assert books_digest(profile) == before


@pytest.mark.parametrize("action", ["post", "correct", "withdraw"])
def test_stale_cash_context_cannot_post_correct_or_withdraw(tmp_path, app, monkeypatch, action):
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "stale.db"
    evidence, _key = _cash(profile, posted=action != "post")
    warnings = []
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))
    dialog = CashActivityReview(
        profile, evidence.source_sha256, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
    )
    wait_for_jobs(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    wait_for_jobs(dialog)
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense"))
        wait_for_jobs(dialog)
        dialog.category.setCurrentIndex(dialog.category.findData("expense:travel"))
        wait_for_jobs(dialog)
        if action == "withdraw":
            dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("needs_review"))
        review_reason(dialog).setText("From loaded review frame")
        wait_for_jobs(dialog)
        old_basis = dialog.basis
        with ProfileStore.open(profile) as store:
            if action == "post":
                add_test_financial_account(store, FinancialAccount("other", "Other checking", "asset", "synthetic"))
                store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "other")
            else:
                store.rename_category_account("expense:travel", "Concurrent renamed category")
        before = books_digest(profile)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert len(warnings) == 1
        assert "changed" in warnings[0]
        assert dialog.batch.staged and "staged choices are kept" in dialog.operation_status.text()
        dialog.refresh(selected_row_id=dialog.model.rows[0].row_id)
        wait_for_jobs(dialog)
        assert dialog.basis != old_basis
        assert books_digest(profile) == before
        if action == "post":
            assert dialog.model.rows[0].financial_account == "Other checking"
    finally:
        dispose(dialog, app)


def test_single_row_review_never_withdraws_a_transfer_leg(tmp_path, app):
    from parsetrail.gui.cash_activity_review import CashActivityReview

    profile = tmp_path / "transfer.db"
    outgoing, incoming = transfer_profile(profile, bank_date="01/03/2026")
    with ProfileStore.open(profile) as store:
        store.post_reviewed_transfer(outgoing, incoming, preferences=Preferences(), reason="Confirmed whole event")
        source_id = decode_source_allocation(outgoing).source_sha256
    dialog = CashActivityReview(profile, source_id, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    wait_for_jobs(dialog)
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        review_reason(dialog).setText("Cannot cancel one transfer leg")
        wait_for_jobs(dialog)
        assert dialog.model.rows[0].entry_key is None
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("classify"))
        assert not dialog.withdraw_button.isEnabled()
        assert review_action(dialog).isEnabled() and review_action(dialog).text() == "Open transfer review"
    finally:
        dispose(dialog, app)


@pytest.mark.parametrize("accept", [False, True])
def test_posted_repeat_repair_retains_one_corrected_interpretation_and_reopen_never_reposts(
    tmp_path, app, monkeypatch, accept
):
    from parsetrail.gui.source_overlap_review import SourceOverlapReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "repair.db"
    sources = _double_posted(profile)
    retained_id, redundant_id = (
        source_observation_reference(source, source.payload.rows[0].row_id) for source in sources
    )
    questions = []

    def answer(_parent, _title, message):
        questions.append(message)
        return QMessageBox.Yes if accept else QMessageBox.No

    monkeypatch.setattr(QMessageBox, "question", answer)
    before = books_digest(profile)
    monkeypatch.setattr("parsetrail.gui.source_overlap_review.exec_disposable", _accept_occurrence_preview)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("all"))
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        pair = dialog._current()
        choice = "retain_left" if pair.left.row_id == retained_id else "retain_right"
        dialog.decision.setCurrentIndex(dialog.decision.findData(choice))
        review_reason(dialog).setText("Compared both originals; one coffee movement")
        assert not dialog.save_button.isEnabled()
        assert dialog.repair_button.isEnabled()
        dialog.repair_button.click()
        wait_for_jobs(dialog)
        assert "Travel: reviewed expense change -$4.00" in questions[0]
        assert "commit together" in questions[0]
        if not accept:
            assert books_digest(profile) == before
            return
        with ProfileStore.open(profile, read_only=True) as store:
            assert store._active_consumed() == {retained_id: -400}
            assert redundant_id not in store._active_consumed()
            journal_count = store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone()[0]
        assert dialog._current().retained_row_id == retained_id
        assert not dialog.repair_button.isEnabled()
        monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
        for decision in ("distinct", "pending"):
            dialog.decision.setCurrentIndex(dialog.decision.findData(decision))
            review_reason(dialog).setText("Explicit subsequent evidence review")
            assert dialog.save_button.isEnabled()
            dialog.save_button.click()
            wait_for_jobs(dialog)
            with ProfileStore.open(profile, read_only=True) as store:
                assert store._active_consumed() == {retained_id: -400}
                assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone()[0] == journal_count
    finally:
        dispose(dialog, app)


def test_posted_repeat_repair_stale_preview_refuses_without_book_changes(tmp_path, app, monkeypatch):
    from parsetrail.gui.source_overlap_review import SourceOverlapReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "stale-repair.db"
    _double_posted(profile)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    monkeypatch.setattr("parsetrail.gui.source_overlap_review.exec_disposable", _accept_occurrence_preview)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("all"))
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        dialog.decision.setCurrentIndex(dialog.decision.findData("retain_left"))
        review_reason(dialog).setText("Loaded repeat preview")
        assert dialog.repair_button.isEnabled()
        with ProfileStore.open(profile) as store:
            store.rename_category_account("expense:travel", "Changed after preview")
        before = books_digest(profile)
        dialog.repair_button.click()
        wait_for_jobs(dialog)
        assert books_digest(profile) == before
        assert "not repaired" in dialog.status.text()
        assert not dialog.repair_button.isEnabled()
    finally:
        dispose(dialog, app)


def test_card_preference_change_during_confirmation_reloads_without_posting(tmp_path, app, monkeypatch):
    from parsetrail.gui.card_purchase_review import CardPurchaseReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "preference-race.db"
    evidence = _chase_profile(profile)
    with ProfileStore.open(profile) as store:
        account = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, account.source_identity, account.source_identity_form, "card")
    workspace = _workspace(profile)
    warnings = []

    def concurrent_preference_change(*_args):
        workspace.set_allow_assumed_posting_dates(True)
        return QMessageBox.Yes

    monkeypatch.setattr(QMessageBox, "question", concurrent_preference_change)
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))
    before = books_digest(profile)
    dialog = CardPurchaseReview(workspace, evidence.source_sha256)
    wait_for_jobs(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    wait_for_jobs(dialog)
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        dialog.purpose.setCurrentIndex(dialog.purpose.findData("expense"))
        wait_for_jobs(dialog)
        dialog.category.setCurrentIndex(dialog.category.findData("expense:food"))
        wait_for_jobs(dialog)
        dialog.accounting_date.setText("2026-03-17")
        wait_for_jobs(dialog)
        review_reason(dialog).setText("Review from initial date preference")
        wait_for_jobs(dialog)
        assert review_action(dialog).isEnabled()
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert len(warnings) == 1 and "changed" in warnings[0]
        assert dialog.assumed_dates.isChecked()
        assert dialog.model.rows[0].entry_key is None
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("classify"))
        assert dialog.review_preferences == workspace.preferences()
    finally:
        dispose(dialog, app)
    assert books_digest(profile) == before


@pytest.mark.parametrize("intermediate", ["pending", "distinct"])
def test_validated_repair_can_reconfirm_repeat_after_later_evidence_review_without_reposting(
    tmp_path, app, monkeypatch, intermediate
):
    from parsetrail.gui.source_overlap_review import SourceOverlapReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "reconfirm.db"
    sources = _double_posted(profile)
    retained_id, redundant_id = (
        source_observation_reference(source, source.payload.rows[0].row_id) for source in sources
    )
    with ProfileStore.open(profile) as store:
        pair = store.source_overlap_inventory().candidates[0]
        store.repair_posted_repeat(
            retained_id, redundant_id, expected_basis_sha256=pair.basis_sha256, reason="Confirmed duplicate movement"
        )
        pair = store.source_overlap_inventory().candidates[0]
        store.record_source_overlap_review(
            pair.left.row_id,
            pair.right.row_id,
            decision=intermediate,
            expected_basis_sha256=pair.basis_sha256,
            reason="Subsequent evidence review",
        )
        journal_count = store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone()[0]
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    monkeypatch.setattr("parsetrail.gui.source_overlap_review.exec_disposable", _accept_occurrence_preview)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("all"))
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        pair = dialog._current()
        supporting = pair.right if pair.left.row_id == retained_id else pair.left
        assert supporting.has_journal_history and supporting.active_allocated_minor == 0
        assert supporting.repeat_support_history_validated
        choice = "retain_left" if pair.left.row_id == retained_id else "retain_right"
        dialog.decision.setCurrentIndex(dialog.decision.findData(choice))
        review_reason(dialog).setText("Reconfirmed same movement from validated repair history")
        assert dialog.save_button.isEnabled()
        assert not dialog.repair_button.isEnabled()
        dialog.save_button.click()
        wait_for_jobs(dialog)
        assert dialog._current().state == "repeat"
        assert dialog._current().retained_row_id == retained_id
        with ProfileStore.open(profile, read_only=True) as store:
            assert store._active_consumed() == {retained_id: -400}
            assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone()[0] == journal_count
    finally:
        dispose(dialog, app)


def test_unproven_inactive_journal_history_cannot_be_excluded_by_ordinary_repeat_review(tmp_path, app):
    from parsetrail.gui.source_overlap_review import SourceOverlapReview

    profile = tmp_path / "unproven-history.db"
    sources = _double_posted(profile)
    retained_id, redundant_id = (
        source_observation_reference(source, source.payload.rows[0].row_id) for source in sources
    )
    with ProfileStore.open(profile) as store:
        snapshot = store.source_interpretation_snapshot(sources[1].source_sha256, kind="cash")
        row = next(row for row in snapshot.rows if row.row_id == redundant_id)
        store.withdraw_reviewed_interpretation(
            row.entry_key,
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Ordinary withdrawal supplies no repeat-repair proof",
        )
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("all"))
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        pair = dialog._current()
        supporting = pair.right if pair.left.row_id == retained_id else pair.left
        assert supporting.has_journal_history and supporting.active_allocated_minor == 0
        assert not supporting.repeat_support_history_validated
        choice = "retain_left" if pair.left.row_id == retained_id else "retain_right"
        dialog.decision.setCurrentIndex(dialog.decision.findData(choice))
        review_reason(dialog).setText("An unproven history must still be refused")
        assert not dialog.save_button.isEnabled()
        assert not dialog.repair_button.isEnabled()
    finally:
        dispose(dialog, app)


@pytest.mark.parametrize("kind", ["cash", "card"])
def test_prior_withdrawal_retry_after_fresh_repost_reports_current_state_truthfully(tmp_path, app, monkeypatch, kind):
    from parsetrail.gui.card_purchase_review import CardPurchaseReview
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "withdraw-retry.db"
    evidence, old_key = _cash(profile, corrected=True) if kind == "cash" else _card(profile)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    dialog = (
        CashActivityReview(
            profile, evidence.source_sha256, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
        )
        if kind == "cash"
        else CardPurchaseReview(_workspace(profile), evidence.source_sha256)
    )
    wait_for_jobs(dialog)
    dialog.navigation.status_filter.setCurrentIndex(dialog.navigation.status_filter.findData("all"))
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        dialog.batch.action.setCurrentIndex(dialog.batch.action.findData("needs_review"))
        reason = "Same selected-entry withdrawal request"
        review_reason(dialog).setText(reason)
        wait_for_jobs(dialog)
        with ProfileStore.open(profile) as store:
            store.withdraw_reviewed_interpretation(old_key, expected_basis_sha256=dialog.basis, reason=reason)
            if kind == "cash":
                fresh_key = store.post_reviewed_cash_category(
                    source_observation_reference(evidence, evidence.payload.rows[0].row_id),
                    "expense:food",
                    reason="Fresh confirmed posting",
                )
            else:
                fresh_key = store.post_reviewed_card_purchase(
                    source_observation_reference(evidence, evidence.payload.accounts[0].rows[0].row_id),
                    "expense:travel",
                    reason="Fresh confirmed posting",
                    preferences=Preferences(),
                    accounting_date=date(2026, 4, 2),
                )
        warnings = []
        monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, text: warnings.append(text))
        before = books_digest(profile)
        stage_and_confirm(dialog)
        wait_for_jobs(dialog)
        assert warnings and "changed" in warnings[0]
        assert books_digest(profile) == before
        assert dialog.batch.staged
        dialog.refresh(selected_row_id=dialog.model.rows[0].row_id)
        wait_for_jobs(dialog)
        assert dialog.model.rows[0].entry_key == fresh_key
        assert "remains pending" not in dialog.operation_status.text()
        with ProfileStore.open(profile, read_only=True) as store:
            assert len(store._active_consumed()) == 1
    finally:
        dispose(dialog, app)


def test_prior_repair_retry_after_retained_withdrawal_does_not_claim_one_active_interpretation(
    tmp_path, app, monkeypatch
):
    from parsetrail.gui.source_overlap_review import SourceOverlapReview
    from PySide6.QtWidgets import QMessageBox

    profile = tmp_path / "repair-retry.db"
    sources = _double_posted(profile)
    retained_id, redundant_id = (
        source_observation_reference(source, source.payload.rows[0].row_id) for source in sources
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    monkeypatch.setattr("parsetrail.gui.source_overlap_review.exec_disposable", _accept_occurrence_preview)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    wait_for_jobs(dialog)
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("all"))
    try:
        dialog.table.selectRow(0)
        wait_for_jobs(dialog)
        pair = dialog._current()
        choice = "retain_left" if pair.left.row_id == retained_id else "retain_right"
        dialog.decision.setCurrentIndex(dialog.decision.findData(choice))
        reason = "Same selected-pair repair request"
        review_reason(dialog).setText(reason)
        assert dialog.repair_button.isEnabled()
        with ProfileStore.open(profile) as store:
            store.repair_posted_repeat(
                retained_id, redundant_id, expected_basis_sha256=pair.basis_sha256, reason=reason
            )
            snapshot = store.source_interpretation_snapshot(sources[0].source_sha256, kind="cash")
            entry_key = next(row.entry_key for row in snapshot.rows if row.row_id == retained_id)
            store.withdraw_reviewed_interpretation(
                entry_key, expected_basis_sha256=snapshot.basis_sha256, reason="Retained interpretation withdrawn later"
            )
            assert store._active_consumed() == {}
        before = books_digest(profile)
        dialog.repair_button.click()
        wait_for_jobs(dialog)
        assert books_digest(profile) == before
        assert "not repaired" in dialog.status.text()
        assert "One interpretation remains active" not in dialog.status.text()
        assert dialog._current().left.active_allocated_minor == dialog._current().right.active_allocated_minor == 0
        assert not dialog.repair_button.isEnabled()
    finally:
        dispose(dialog, app)

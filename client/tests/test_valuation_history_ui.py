"""Synthetic native/offscreen checks for explicit valuation history mutations."""

from datetime import date
from threading import Event

import pytest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.gui.valuation_history import ValuationHistory
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QMessageBox, QPlainTextEdit

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .test_asset_purchase_desktop import own_views as own_views
from .test_asset_purchase_desktop import workspace


def history_workspace(tmp_path, *, rate=0):
    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        store.create_tangible_asset(
            FinancialAccount(
                "tangible:bicycle",
                "Practice bicycle with a deliberately long descriptive nickname",
                "asset",
                None,
                product_type="tangible_asset",
            ),
            value_date=date(2026, 11, 30),
            amount_minor=12345,
            annual_rate_basis_points=rate,
            reason="Misdated independent observation; original full note retained.",
        )
    return current


def open_history(current, own_views, *, as_of=date(2026, 12, 5)):
    dialog = own_views(
        ValuationHistory(
            current.profile_path,
            account_id="tangible:bicycle",
            account_name="Practice bicycle with a deliberately long descriptive nickname",
            preferences_paths=current.preferences_paths,
            as_of=as_of,
        )
    )
    dialog.show()
    wait_for_jobs(dialog)
    return dialog


def select_revision(view, *, status="active", day=None):
    for row in range(view.table.rowCount()):
        revision = view._rows[view.table.item(row, 0).data(Qt.UserRole + 1)][1]
        if revision.status == status and (day is None or revision.value_date == day):
            view.table.selectRow(row)
            return revision
    raise AssertionError("Missing requested valuation revision")


def confirm_draft(qtbot, view, *, accept=True, inspect=None):
    modals = ModalSteps(qtbot)

    def confirm(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "No journals, purchase cost or ownership dates change" in text
        if inspect:
            inspect(dialog, text)
        buttons = dialog.findChild(QDialogButtonBox)
        if accept:
            button = next(b for b in buttons.buttons() if buttons.buttonRole(b) == QDialogButtonBox.AcceptRole)
        else:
            button = buttons.button(QDialogButtonBox.Cancel)
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, confirm))
    qtbot.mouseClick(view.review_button, Qt.LeftButton)
    wait_for_jobs(view)
    modals.finish()


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_backdated_correction_cancel_save_withdraw_reopen_and_retained_history(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, size
):
    current = history_workspace(tmp_path)
    view = open_history(current, own_views)
    view.resize(*size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    assert not view.table.selectedItems()
    assert not view.correct_button.isEnabled()
    original = select_revision(view)
    qtbot.mouseClick(view.correct_button, Qt.LeftButton)
    assert "Unsaved correction of 2026-11-30" in view.mode_label.text()
    assert view.form.amount.text() == "123.45" and view.form.rate.text() == "0"
    view.form.value_date.setDate(QDate(2026, 11, 1))
    view.form.reason.setText("Correct purchase-day date; full original retained.")
    artifacts.capture("01-backdated-unsaved-correction", view)
    view.scroll.ensureWidgetVisible(view.form.reason)
    artifacts.capture("01b-scroll-to-rate-and-note", view)

    def inspect(dialog, text):
        assert "2026-11-30" in text and "2026-11-01" in text
        assert "Other active observations remain unchanged" in text
        artifacts.capture("02-confirm-actual-winner-after-correction", dialog)

    confirm_draft(qtbot, view, accept=False, inspect=inspect)
    assert view.form.value_date.date().toPython() == date(2026, 11, 1)
    assert view._mode == "correct" and view.table.rowCount() == 1
    confirm_draft(qtbot, view, inspect=inspect)
    assert view.changed and view._mode is None and "Saved." in view.status.text()
    assert view.table.rowCount() == 2
    assert "observation 2026-11-01" in view.summary.text()
    assert view.snapshot.observations[0].revisions[0].revision_id == original.revision_id
    select_revision(view, status="corrected")
    assert not view.correct_button.isEnabled() and not view.withdraw_button.isEnabled()
    assert view.copy_button.isEnabled() and "Misdated independent observation" in view.details.toPlainText()
    qtbot.mouseClick(view.copy_button, Qt.LeftButton)
    assert view._mode == "add" and view._target is None
    assert view.form.value_date.date().toPython() == date(2026, 11, 30)
    qtbot.mouseClick(view.cancel_draft_button, Qt.LeftButton)
    select_revision(view)
    qtbot.mouseClick(view.withdraw_button, Qt.LeftButton)
    assert not view.review_button.isEnabled()
    view.withdraw_reason.setText("Synthetic withdrawal of mistaken independent observation")

    def withdrawal(dialog, text):
        assert "Excludes this observation" in text
        assert "After, as of 2026-12-05: Unknown" in text
        artifacts.capture("03-withdrawal-fallback-unknown", dialog)

    confirm_draft(qtbot, view, inspect=withdrawal)
    assert "Unknown" in view.summary.text()
    assert {r.status for o in view.snapshot.observations for r in o.revisions} == {"corrected", "withdrawn"}
    assert {view.table.item(row, 3).text(): view.table.item(row, 4).text() for row in range(2)} == {
        "Corrected": "Replaced by correction; retained for history",
        "Withdrawn": "Withdrawn observation; retained for history",
    }
    artifacts.capture("04-retained-withdrawn-history", view)
    reopened = open_history(current, own_views)
    assert reopened.table.rowCount() == 2 and "Unknown" in reopened.summary.text()
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert store.tangible_asset_values(as_of=date(2026, 12, 5)) == ()
        assert store._active_journal_entries() == ()
        store.audit_profile()


@pytest.mark.parametrize("rate", [None, 0])
def test_future_history_unknown_and_flat_are_distinct_and_add_starts_blank(qtbot, tmp_path, own_views, rate):
    current = history_workspace(tmp_path, rate=rate)
    view = open_history(current, own_views, as_of=date(2026, 10, 1))
    assert "Unknown" in view.summary.text()
    assert view.table.item(0, 4).text() == "After as of"
    select_revision(view)
    qtbot.mouseClick(view.correct_button, Qt.LeftButton)
    assert view.form.rate.text() == ("" if rate is None else "0")
    qtbot.mouseClick(view.add_button, Qt.LeftButton)
    assert view._mode == "add" and view.form.amount.text() == view.form.rate.text() == view.form.reason.text() == ""
    assert not view.review_button.isEnabled()


def test_dirty_mode_and_close_keep_editing_discard_and_stale_selection(qtbot, tmp_path, own_views):
    current = history_workspace(tmp_path)
    view = open_history(current, own_views)
    target = select_revision(view)
    qtbot.mouseClick(view.correct_button, Qt.LeftButton)
    view.form.amount.setText("50.00")
    modals = ModalSteps(qtbot)

    def keep(message):
        assert isinstance(message, QMessageBox)
        qtbot.mouseClick(message.button(QMessageBox.Cancel), Qt.LeftButton)

    modals.arm((QMessageBox, keep))
    qtbot.mouseClick(view.add_button, Qt.LeftButton)
    modals.finish()
    assert view._mode == "correct" and view.form.amount.text() == "50.00"
    modals.arm((QMessageBox, keep))
    assert not view.close()
    modals.finish()
    assert view.isVisible()
    with ProfileStore.open(current.profile_path) as store:
        history = store.tangible_asset_value_history("tangible:bicycle")
        store.correct_tangible_asset_value(
            target.observation_id,
            expected_revision_id=target.revision_id,
            expected_version=target.version,
            value_date=date(2026, 11, 2),
            amount_minor=6000,
            annual_rate_basis_points=None,
            reason="Other confirmed correction",
            expected_profile_revision=history.profile_revision,
            expected_history_sha256=history.proof_sha256,
            request_id="synthetic-external-correction",
        )
    qtbot.mouseClick(view.review_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert "changed since you selected" in view.status.text()
    assert view.form.amount.text() == "50.00"

    def discard(message):
        qtbot.mouseClick(message.button(QMessageBox.Discard), Qt.LeftButton)

    modals.arm((QMessageBox, discard))
    qtbot.mouseClick(view.cancel_draft_button, Qt.LeftButton)
    modals.finish()
    assert view._mode is None


def test_failed_save_retains_draft_and_confirmation_cannot_double_submit(qtbot, tmp_path, own_views, monkeypatch):
    current = history_workspace(tmp_path)
    view = open_history(current, own_views)
    select_revision(view)
    qtbot.mouseClick(view.correct_button, Qt.LeftButton)
    view.form.amount.setText("55.55")

    def fail(*_args, **_kwargs):
        raise ValueError("Synthetic refused correction")

    monkeypatch.setattr(ProfileStore, "correct_tangible_asset_value", fail)
    confirm_draft(qtbot, view)
    assert "Synthetic refused correction" in view.status.text()
    assert view.form.amount.text() == "55.55" and view._mode == "correct"
    assert len(view.snapshot.actions) == 0


def test_empty_and_disposed_history_keep_all_points_discoverable(qtbot, qapp, tmp_path, own_views, journey_artifacts):
    from parsetrail.core.asset_disposition_types import AssetEventRequest

    current, _ = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        store.add_financial_account(
            FinancialAccount("tangible:bicycle", "Practice bicycle", "asset", None, product_type="tangible_asset")
        )
    empty = open_history(current, own_views)
    empty.resize(900, 700)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 700))
    assert empty.table.rowCount() == 0 and "No eligible" in empty.summary.text()
    assert empty.add_button.isEnabled() and not empty.correct_button.isEnabled()
    artifacts.capture("01-empty-history-clear-add-action", empty)
    with ProfileStore.open(current.profile_path) as store:
        store.set_tangible_asset_value(
            "tangible:bicycle",
            value_date=date(2026, 11, 1),
            amount_minor=4000,
            annual_rate_basis_points=0,
            reason="Independent synthetic observation",
        )
        store.set_tangible_asset_value(
            "tangible:bicycle",
            value_date=date(2026, 12, 30),
            amount_minor=3000,
            annual_rate_basis_points=0,
            reason="Future independent observation",
        )
        store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    "theft", "Lost bicycle", date(2026, 12, 1), "No insurance", ("tangible:bicycle",), has_claim=False
                )
            )
        )
    disposed = open_history(current, own_views)
    disposed.resize(900, 700)
    assert disposed.table.rowCount() == 2
    assert "Outside confirmed ownership" in disposed.summary.text()
    artifacts.capture("02-disposed-history-retains-future-points", disposed)
    select_revision(disposed, day=date(2026, 11, 1))
    qtbot.mouseClick(disposed.correct_button, Qt.LeftButton)
    disposed.form.reason.setText("Correct original note while retaining disposed state")

    def inspect(_dialog, text):
        assert "holding remains ended or unconfirmed" in text
        assert "After, as of 2026-12-05: Excluded from this scope" in text
        artifacts.capture("03-correction-does-not-reactivate-ownership", _dialog)

    confirm_draft(qtbot, disposed, inspect=inspect)
    assert "Outside confirmed ownership" in disposed.summary.text()


def test_close_during_confirmed_write_waits_and_double_save_is_blocked(qtbot, tmp_path, own_views, monkeypatch):
    current = history_workspace(tmp_path)
    view = open_history(current, own_views)
    select_revision(view)
    view._start("correct")
    view.form.amount.setText("99.99")
    release = Event()
    original = ProfileStore.correct_tangible_asset_value
    calls = []

    def slow(store, *args, **kwargs):
        calls.append(True)
        if not release.wait(5):
            raise TimeoutError("Synthetic write gate")
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "correct_tangible_asset_value", slow)
    checked = []

    def inspect(_dialog, _text):
        def pending_close():
            checked.append(view.jobs.writing)
            assert not view.review_button.isEnabled()
            assert not view.close()
            assert "Finishing" in view.status.text()
            view._review()
            release.set()

        QTimer.singleShot(0, view, pending_close)

    try:
        confirm_draft(qtbot, view, inspect=inspect)
    finally:
        release.set()
    assert checked == [True] and calls == [True]
    assert view.isVisible() and view.changed


def test_observed_comparison_requires_explicit_pair_and_use_in_draft(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    current = history_workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        store.set_tangible_asset_value(
            "tangible:bicycle",
            value_date=date(2025, 11, 30),
            amount_minor=10000,
            annual_rate_basis_points=None,
            reason="Earlier independent observation",
        )
        store.set_tangible_asset_value(
            "tangible:bicycle",
            value_date=date(2026, 12, 1),
            amount_minor=2**63 - 1,
            annual_rate_basis_points=None,
            reason="Extreme one-day ratio",
        )
    view = open_history(current, own_views)
    view.resize(900, 700)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 700))
    assert view.compare_first.currentData() is None and view.compare_second.currentData() is None
    qtbot.mouseClick(view.comparison_toggle, Qt.LeftButton)
    ids = {r.value_date: r.revision_id for o in view.snapshot.observations for r in o.revisions}
    view.compare_first.setCurrentIndex(view.compare_first.findData(ids[date(2025, 11, 30)]))
    view.compare_second.setCurrentIndex(view.compare_second.findData(ids[date(2026, 11, 30)]))
    assert "365.2425-day" in view.comparison_result.text() and not view.use_comparison.isEnabled()
    artifacts.capture("01-explicit-pair-observed-change-only", view)
    qtbot.mouseClick(view.add_button, Qt.LeftButton)
    assert view.form.rate.text() == "" and view.use_comparison.isEnabled()
    qtbot.mouseClick(view.use_comparison, Qt.LeftButton)
    assert view.form.rate.text() != "" and not view.changed
    view.scroll.ensureWidgetVisible(view.form.reason)
    artifacts.capture("02-explicit-rounded-rate-in-unsaved-draft", view)
    view.compare_first.setCurrentIndex(view.compare_first.findData(ids[date(2026, 11, 30)]))
    view.compare_second.setCurrentIndex(view.compare_second.findData(ids[date(2026, 12, 1)]))
    assert "outside the supported" in view.comparison_result.text()
    assert len(view.comparison_result.text()) < 500 and not view.use_comparison.isEnabled()
    view.scroll.ensureWidgetVisible(view.comparison_result)
    artifacts.capture("03-extreme-rate-bounded-and-refused", view)


def test_unconfirmed_add_retry_replays_exact_request_without_duplicate(qtbot, tmp_path, own_views, monkeypatch):
    current = history_workspace(tmp_path)
    view = open_history(current, own_views)
    view._start("add")
    view.form.amount.setText("50.00")
    view.form.reason.setText("Synthetic independent add with interrupted delivery")
    original = ProfileStore.add_tangible_asset_value
    requests = []

    def uncertain(store, *args, **kwargs):
        requests.append(kwargs.copy())
        result = original(store, *args, **kwargs)
        if len(requests) == 1:
            raise OSError("Synthetic delivery interruption")
        return result

    # The service owns the transaction; a raised operation rolls back. Exact
    # replay also covers the store's durable retry boundary after a committed
    # request, exercised by the headless tests.
    monkeypatch.setattr(ProfileStore, "add_tangible_asset_value", uncertain)
    confirm_draft(qtbot, view)
    assert view.review_button.text() == "Retry confirmed save"
    assert not view.form.isEnabled() and not view.add_button.isEnabled()
    qtbot.mouseClick(view.review_button, Qt.LeftButton)
    wait_for_jobs(view)
    assert len(requests) == 2, view.status.text()
    assert requests[0] == requests[1]
    assert view.changed and view.table.rowCount() == 2

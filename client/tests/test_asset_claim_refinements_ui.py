"""Contextual loan-loss review keeps dated estimates and choices explicit."""

import gzip
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from threading import Event

import pytest
from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.schema_migrations import upgrade_profile
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.gui.asset_disposition import AssetEventEditor, AssetHistory, AssetReceiptPicker
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QMessageBox

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_asset_purchase_desktop import own_views as own_views
from .test_asset_purchase_desktop import workspace
from .test_ordinary_batch import DEFINITION


def _save(store, request):
    return store.confirm_asset_event(store.preview_asset_event(request))


def _watch(store, *, rate=-1000):
    return _save(
        store,
        AssetEventRequest(
            kind="gift",
            name="Watch received",
            event_date=date(2024, 9, 9),
            reason="Gift received",
            new_asset=FinancialAccount("watch", "Gold watch", "asset", None, product_type="tangible_asset"),
            gift_value_minor=100000,
            gift_value_date=date(2024, 9, 9),
            gift_annual_rate_basis_points=rate,
        ),
    )


def _values_ready(qtbot, view):
    qtbot.waitUntil(lambda: not view._value_timer.isActive() and not view.value_jobs.pending, timeout=15000)


def test_values_follow_each_selected_end_date_and_saved_loss_uses_pre_disposition_inspection(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        _watch(store)
        original = store.asset_disposition_values((("watch", date(2025, 9, 9)),))[0]
        later = store.asset_disposition_values((("watch", date(2026, 9, 9)),))[0]
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", asset_account_id="watch"
        )
    )
    view.show()
    wait_for_jobs(view)
    enter_text(qtbot, view.name, "Watch lost")
    view.event_date.setDate(QDate(2025, 9, 9))
    _values_ready(qtbot, view)
    row = next(
        i for i in range(view.asset_table.rowCount()) if view.asset_table.item(i, 0).data(Qt.UserRole) == "watch"
    )
    assert view.asset_table.item(row, 5).text() == f"${original.estimated_minor / 100:,.2f}"
    assert "2024-09-09" in view.asset_table.item(row, 5).toolTip()
    assert "-10.00%" in view.asset_table.item(row, 5).toolTip()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    view.resize(900, 672)
    view.asset_table.selectRow(row)
    artifacts.capture("02-projected-value-at-selected-loss-date", view)
    view.asset_table.cellWidget(row, 2).setDate(QDate(2026, 9, 9))
    _values_ready(qtbot, view)
    assert view.asset_table.item(row, 5).text() == f"${later.estimated_minor / 100:,.2f}"
    view.asset_table.cellWidget(row, 2).setDate(QDate(2025, 9, 9))
    view.tabs.setCurrentIndex(1)
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(False))
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.saved
    reopened = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", event_id=view.event_id
        )
    )
    reopened.show()
    wait_for_jobs(reopened)
    _values_ready(qtbot, reopened)
    assert reopened.asset_table.item(row, 5).text() == f"${original.estimated_minor / 100:,.2f}"
    assert "holding remains ended" in reopened.asset_table.item(row, 5).toolTip()
    reopened.resize(900, 672)
    reopened.asset_table.selectRow(row)
    artifacts.capture("03-saved-loss-pre-disposition-value-inspection", reopened)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert store.estimated_net_worth_snapshot(as_of=date(2025, 9, 9), account_ids=("watch",)).known_total_minor == 0


def test_missing_rate_stays_unknown_and_claim_question_gates_both_review_paths(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        _watch(store, rate=None)
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", asset_account_id="watch"
        )
    )
    view.show()
    wait_for_jobs(view)
    enter_text(qtbot, view.name, "Uninsured loss")
    view.event_date.setDate(QDate(2025, 9, 9))
    _values_ready(qtbot, view)
    assert view.asset_table.item(0, 5).text() == "Unknown"
    assert "annual change is missing" in view.asset_table.item(0, 5).toolTip()
    assert view.claim_choice.currentData() is None
    qtbot.mouseClick(view.review, Qt.LeftButton)
    assert view.tabs.currentIndex() == 1 and view.preview is None
    assert "Choose Yes or No" in view.status.text()
    view.resize(900, 672)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    artifacts.capture("04-explicit-claim-answer-required", view)
    view.tabs.setCurrentIndex(2)
    assert view.tabs.currentIndex() == 1 and not view.confirm.isEnabled()
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(False))
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is not None and view.confirm.isEnabled()
    assert [effect.description for effect in view.preview.effects if effect.action == "claim_choice"] == [
        "Insurance claim: No"
    ]


def test_no_preserves_conflicting_claim_details_until_explicit_clear(qtbot, tmp_path, own_views):
    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        _watch(store)
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", asset_account_id="watch"
        )
    )
    view.show()
    wait_for_jobs(view)
    enter_text(qtbot, view.name, "Watch claim")
    view.tabs.setCurrentIndex(1)
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(True))
    enter_text(qtbot, view.insurer, "Example insurer")
    enter_text(qtbot, view.expected, "1234.56")
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(False))
    qtbot.mouseClick(view.review, Qt.LeftButton)
    assert view.tabs.currentIndex() == 1 and not view.confirm.isEnabled()
    assert view.claim_fields.isVisible() and view.insurer.text() == "Example insurer"
    assert view.expected.text() == "1234.56"
    assert "Clear claim details" in view.status.text()
    qtbot.mouseClick(view.clear_claim, Qt.LeftButton)
    assert not view.insurer.text() and not view.expected.text()
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is not None and view.preview.request.has_claim is False


def test_legacy_unanswered_claim_is_visible_and_withdrawal_does_not_invent_an_answer(
    qtbot, tmp_path, own_views, monkeypatch
):
    path = tmp_path / "legacy.db"
    fixture = Path(__file__).with_name("fixtures") / "current_profile_0043_claim_refinements.sql.gz"
    with sqlite3.connect(path) as connection:
        connection.executescript(gzip.decompress(fixture.read_bytes()).decode())
    upgrade_profile(path)
    preferences = isolated_preferences(tmp_path / "preferences.json")
    save_preferences(preferences, Preferences())
    with ProfileStore.open(path, read_only=True) as store:
        event = next(
            event
            for event in store.asset_events_snapshot().events
            if event.kind in {"theft", "total_loss"} and event.status == "active"
        )
        assert event.has_claim is None
    history = own_views(AssetHistory(path, preferences_paths=preferences))
    history.show()
    wait_for_jobs(history)
    row = next(i for i, item in enumerate(history.events) if item.event_id == event.event_id)
    assert history.table.item(row, 5).text() == "Unanswered"
    view = own_views(AssetEventEditor(path, preferences_paths=preferences, kind=event.kind, event_id=event.event_id))
    view.show()
    wait_for_jobs(view)
    assert view.claim_choice.currentData() is None
    assert "saved loss is retained" in view.status.text()
    assert "No payout is required" not in view.status.text()
    monkeypatch.setattr(
        "parsetrail.gui.asset_disposition.QInputDialog.getText", lambda *_args: ("Withdraw legacy review", True)
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    qtbot.mouseClick(view.withdraw, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.saved
    with ProfileStore.open(path, read_only=True) as store:
        saved = next(item for item in store.asset_events_snapshot().events if item.event_id == event.event_id)
        assert saved.status == "withdrawn" and saved.has_claim is None


def _receipt_profile(tmp_path):
    current, _evidence = workspace(tmp_path)
    raw = b"Date,Account,Description,Amount,ReportedBalance\n"
    raw += b"10/07/2025,Checking A,Exact insurance payout,$1234.56,Unavailable\n"
    raw += b"09/10/2025,Checking A,Closer but wrong,$1234.55,Unavailable\n"
    for number in range(700):
        day = date(2026, 1, 1) + timedelta(days=number)
        raw += f"{day:%m/%d/%Y},Checking A,Newer unrelated {number},$25.00,Unavailable\n".encode()
    source = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.open(current.profile_path) as store:
        store.import_source(raw, DEFINITION, source, suffix=".csv")
        store.bind_source_account(source.source_sha256, "Checking A", "opaque", "cash")
    return current, source


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_contextual_search_finds_exact_payout_28_days_later_before_700_newer_rows(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, size
):
    current, _source = _receipt_profile(tmp_path)
    view = own_views(
        AssetReceiptPicker(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            reference_date=date(2025, 9, 9),
            comparison_amount_minor=123456,
            comparison_label="Agreed compensation",
        )
    )
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert len(view.candidates) == 2
    assert view.candidates[0].description == "Exact insurance payout"
    assert view.table.item(0, 3).text() == "$0.00" and view.table.item(0, 4).text() == "28"
    assert (
        "2025-09-09" in view.reference_note.text() and "agreed compensation is unchanged" in view.reference_note.text()
    )
    assert view.comparison_caption.text() == "Compare amount (USD)"
    assert "exact amounts first" in view.order.toolTip()
    assert not view.use.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-exact-28-day-insurance-match-visible", view)
    qtbot.mouseClick(
        view.table.viewport(), Qt.LeftButton, pos=view.table.visualItemRect(view.table.item(0, 0)).center()
    )
    assert view.use.isEnabled()
    view.order.setCurrentIndex(view.order.findData("closest_date"))
    wait_for_jobs(view)
    assert view.candidates[0].description == "Closer but wrong"
    assert not view.use.isEnabled() and not view.table.selectionModel().selectedRows()
    view.window_enabled.setChecked(False)
    wait_for_jobs(view)
    assert view.search_result.total_count >= 702
    assert "All dates" in view.status.text() and view.next_page.isEnabled()


def test_owned_exact_match_remains_inspectable_but_cannot_link(qtbot, tmp_path, own_views, monkeypatch):
    current, source = _receipt_profile(tmp_path)
    identity = source_observation_reference(source, source.payload.rows[0].row_id)
    with ProfileStore.open(current.profile_path) as store:
        _save(
            store,
            AssetEventRequest(
                kind="sale",
                name="Existing allocation",
                event_date=date(2025, 10, 7),
                reason="Earlier reviewed allocation",
                receipts=(AssetReceiptSelection("bank", identity),),
            ),
        )
    view = own_views(
        AssetReceiptPicker(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            reference_date=date(2025, 9, 9),
            comparison_amount_minor=123456,
        )
    )
    view.show()
    wait_for_jobs(view)
    assert view.candidates[0].description == "Exact insurance payout"
    qtbot.mouseClick(
        view.table.viewport(), Qt.LeftButton, pos=view.table.visualItemRect(view.table.item(0, 0)).center()
    )
    assert not view.use.isEnabled() and view.owner_review.isEnabled()
    assert "Existing allocation" in view.candidate_details.text()
    opened = []
    monkeypatch.setattr(
        "parsetrail.gui.asset_disposition.open_asset_event", lambda *args, **kwargs: opened.append(kwargs)
    )
    qtbot.mouseClick(view.owner_review, Qt.LeftButton)
    wait_for_jobs(view)
    assert opened[-1]["source_row_id"] == identity


def test_editor_passes_event_date_and_remaining_agreement_as_editable_ranking_context(qtbot, tmp_path, own_views):
    from .qt_journey_helpers import ModalSteps

    current, source = workspace(tmp_path)
    receipt = source_observation_reference(source, source.payload.rows[1].row_id)
    with ProfileStore.open(current.profile_path) as store:
        _watch(store)
    view = own_views(
        AssetEventEditor(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            kind="theft",
            asset_account_id="watch",
            source_row_id=receipt,
        )
    )
    view.show()
    wait_for_jobs(view)
    view.event_date.setDate(QDate(2026, 10, 2))
    view.tabs.setCurrentIndex(1)
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(True))
    enter_text(qtbot, view.expected, "10.00")
    modal = ModalSteps(qtbot)

    def inspect_picker(dialog):
        wait_for_jobs(dialog)
        assert dialog.reference_date.date().toPython() == date(2026, 10, 2)
        assert dialog.comparison.text() == "5.99"
        assert dialog.search_result.scope.target_amount_minor == 599
        assert dialog.comparison.isEnabled()
        dialog.reject()

    modal.arm((AssetReceiptPicker, inspect_picker))
    qtbot.mouseClick(view.bank_button, Qt.LeftButton)
    modal.finish()
    assert view.expected.text() == "10.00" and len(view._receipts) == 1
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(False))
    qtbot.mouseClick(view.review, Qt.LeftButton)
    assert view.tabs.currentIndex() == 1 and not view.confirm.isEnabled()
    assert len(view._receipts) == 1 and view.expected.text() == "10.00"


def test_oversized_scope_explains_refinement_instead_of_silently_omitting_rows(tmp_path, own_views, monkeypatch):
    current, _source = _receipt_profile(tmp_path)
    monkeypatch.setattr("parsetrail.core.asset_receipt_search.MAX_SEARCH_ROWS", 1)
    view = own_views(
        AssetReceiptPicker(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            reference_date=date(2025, 9, 9),
            comparison_amount_minor=123456,
        )
    )
    view.show()
    wait_for_jobs(view)
    assert not view.search_result.complete and view.search_result.total_count == 2
    assert view.table.rowCount() == 0 and not view.use.isEnabled()
    assert "Narrow dates, account or description" in view.status.text()


def test_date_change_clears_old_value_and_close_retains_owner_until_inspection_finishes(
    qtbot, tmp_path, own_views, monkeypatch
):
    from parsetrail.gui.profile_jobs import _SERVICES

    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        _watch(store)
    entered, release = Event(), Event()
    original = ProfileStore.asset_disposition_values

    def held_value(store, dates):
        entered.set()
        if not release.wait(10):
            raise RuntimeError("Synthetic value inspection was not released")
        return original(store, dates)

    monkeypatch.setattr(ProfileStore, "asset_disposition_values", held_value)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", asset_account_id="watch"
        )
    )
    view.show()
    try:
        wait_for_jobs(view)
        qtbot.waitUntil(entered.is_set, timeout=10000)
        view.event_date.setDate(QDate(2025, 9, 9))
        assert view.asset_table.item(0, 5).text() == "Checking dated value…"
        qtbot.mouseClick(view.close_button, Qt.LeftButton)
        assert view.isVisible() and view._value_close_requested
        assert "before closing" in view.status.text()
    finally:
        release.set()
    qtbot.waitUntil(lambda: not view.isVisible(), timeout=10000)
    assert not view.value_jobs.pending
    qtbot.waitUntil(lambda: current.profile_path.resolve() not in _SERVICES, timeout=10000)
    reopened = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", asset_account_id="watch"
        )
    )
    reopened.show()
    wait_for_jobs(reopened)
    reopened.event_date.setDate(QDate(2025, 10, 7))
    _values_ready(qtbot, reopened)
    assert reopened._dated_values[("watch", date(2025, 10, 7))].as_of == date(2025, 10, 7)

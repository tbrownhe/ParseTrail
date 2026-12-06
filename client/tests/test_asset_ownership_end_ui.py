"""Explicit noncash ownership ends preserve review, recovery and native lifetimes."""

from datetime import date
from threading import Event

import pytest
from parsetrail.core.asset_disposition_types import AssetAttribution, AssetEventRequest, AssetReceiptSelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_service import ProfileCommitUncertain
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.gui.asset_disposition import KIND_LABELS, AssetEventEditor, AssetHistory
from PySide6.QtCore import QDate, Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, activate, enter_text
from .test_asset_acquisitions import preview as purchase_preview
from .test_asset_acquisitions import select as purchase_choice
from .test_asset_history_desktop import _review_and_save
from .test_asset_purchase_desktop import own_views as own_views
from .test_asset_purchase_desktop import workspace


def holdings(tmp_path):
    current, evidence = workspace(tmp_path)
    bought, receipt = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(current.profile_path) as store:
        store.post_ordinary_changes(purchase_preview(store, [purchase_choice(bought)]))
        store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    "gift",
                    "Inherited workshop tools",
                    date(2026, 10, 1),
                    "Inherited; complete cost unknown",
                    new_asset=FinancialAccount(
                        "tools",
                        "Inherited workshop tools with a long recognizable family description",
                        "asset",
                        None,
                        product_type="tangible_asset",
                    ),
                )
            )
        )
    return current, receipt


def asset_row(view, account):
    return next(
        i for i in range(view.asset_table.rowCount()) if view.asset_table.item(i, 0).data(Qt.UserRole) == account
    )


@pytest.mark.parametrize("kind", ["gift_given", "retirement"])
@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_direct_menu_two_steps_multiple_dates_correction_withdrawal(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, monkeypatch, kind, size
):
    current, _receipt = holdings(tmp_path)
    history = own_views(
        AssetHistory(
            current.profile_path, preferences_paths=current.preferences_paths, asset_account_id="tangible:watch"
        )
    )
    history.resize(*size)
    history.show()
    wait_for_jobs(history)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    assert [action.data() for action in history.record_menu.actions()] == list(KIND_LABELS)
    assert history.scope.currentData() == "tangible:watch"
    artifacts.capture("01-asset-history-entry", history)
    modals = ModalSteps(qtbot)

    def record(view):
        view.resize(*size)
        wait_for_jobs(view)
        assert view.kind.currentData() == kind
        assert view.asset_table.item(asset_row(view, "tangible:watch"), 0).checkState() == Qt.Checked
        assert not view.tabs.isTabVisible(1) and not view.tabs.isTabEnabled(1)
        assert view.tabs.tabText(0) == "1  Ownership end" and view.tabs.tabText(2) == "2  Review changes"
        assert not view.claim_question.isVisible() and not view.loan_button.isVisible()
        assert "Not applicable" in view.ownership_note.text() and "Loans remain unchanged" in view.ownership_note.text()
        enter_text(qtbot, view.name, KIND_LABELS[kind] + " - workshop items")
        # Authored context stays a review note, including donation and recipient.
        enter_text(
            qtbot, view.reason, "Donated to a family member; inherited tools retired after wear. " + "Context " * 35
        )
        view.event_date.setDate(QDate(2026, 10, 3))
        tools = asset_row(view, "tools")
        view.asset_table.item(tools, 0).setCheckState(Qt.Checked)
        view.asset_table.cellWidget(tools, 2).setDate(QDate(2026, 10, 4))
        view.asset_table.selectRow(tools)
        qtbot.waitUntil(lambda: not view._value_timer.isActive() and not view.value_jobs.pending, timeout=15000)
        assert view.asset_table.item(tools, 1).text() in view.value_details.text()
        assert view.asset_table.item(tools, 1).toolTip() == view.asset_table.item(tools, 1).text()
        assert "unknown" in view.asset_table.item(tools, 4).text().lower()
        assert view.asset_table.item(tools, 5).text() == "Unknown"
        # Hidden payment/claim widgets cannot be reached through keyboard focus.
        view.name.setFocus()
        for _ in range(24):
            qtbot.keyClick(QApplication.focusWidget(), Qt.Key_Tab)
            assert QApplication.focusWidget() not in (
                view.claim_choice,
                view.insurer,
                view.bank_button,
                view.loan_button,
            )
        assert not view.confirm.isDefault() and not view.withdraw.isDefault()
        assert view.rect().contains(view.close_button.geometry()) and view.width() == size[0]
        artifacts.capture("02-ownership-end-individual-dates-unknown-cost", view)
        event_id = _review_and_save(qtbot, view)
        assert "Loans remain unchanged" in view.status.text()
        artifacts.capture("03-confirmed-noncash-ownership-end", view)
        with ProfileStore.open(current.profile_path, read_only=True) as store:
            event = next(item for item in store.asset_events_snapshot().events if item.event_id == event_id)
            assert event.kind == kind and not event.receipts and event.has_claim is None
            assert {item.account_id: item.effective_date for item in event.assets} == {
                "tangible:watch": date(2026, 10, 3),
                "tools": date(2026, 10, 4),
            }
        qtbot.mouseClick(view.close_button, Qt.LeftButton)

    modals.arm((AssetEventEditor, record))
    action = next(action for action in history.record_menu.actions() if action.data() == kind)
    activate(qtbot, history.record_event)

    def choose_event():
        artifacts.capture("01b-direct-event-menu", history.record_menu)
        qtbot.mouseClick(history.record_menu, Qt.LeftButton, pos=history.record_menu.actionGeometry(action).center())

    QTimer.singleShot(0, choose_event)
    qtbot.mouseClick(history.record_event, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(history)
    assert history.scope.currentData() == "tangible:watch" and len(history.events) == 1
    assert history.table.item(0, 4).text() == "Not applicable"
    assert "Loans remain unchanged" in history.details.text()
    event = history.events[0]
    corrected = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, event_id=event.event_id, kind=kind
        )
    )
    corrected.resize(*size)
    corrected.show()
    wait_for_jobs(corrected)
    corrected.asset_table.cellWidget(asset_row(corrected, "tangible:watch"), 2).setDate(QDate(2026, 10, 5))
    qtbot.mouseClick(corrected.review, Qt.LeftButton)
    wait_for_jobs(corrected)
    assert corrected.preview and any(effect.action == "reverse_prior" for effect in corrected.preview.effects)
    assert "Complete cost unknown" in corrected.preview_cost_note.text()
    assert "Inherited workshop tools" in corrected.preview_cost_note.text()
    assert "Watch" in corrected.preview_cost_note.text()
    reverse_row = next(
        i
        for i in range(corrected.effects.rowCount())
        if corrected.effects.item(i, 0).text() == "Undo prior review entry"
    )
    corrected.effects.selectRow(reverse_row)
    assert corrected.effects.item(reverse_row, 4).text() in corrected.effect_details.text()
    assert corrected.effects.item(reverse_row, 1).text() in corrected.effect_details.text()
    assert dict(corrected.preview.request.disposition_dates) == {
        "tools": date(2026, 10, 4),
        "tangible:watch": date(2026, 10, 5),
    }
    artifacts.capture("04-correction-inverse-and-replacement", corrected)
    _review_and_save(qtbot, corrected)
    monkeypatch.setattr(
        "parsetrail.gui.asset_disposition.QInputDialog.getText", lambda *_args: ("Restore retained holdings", True)
    )
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    qtbot.mouseClick(corrected.withdraw, Qt.LeftButton)
    wait_for_jobs(corrected)
    assert "withdrawn" in corrected.status.text().lower()
    reopened = own_views(
        AssetEventEditor(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            kind=kind,
            asset_account_id="tangible:watch",
        )
    )
    reopened.show()
    wait_for_jobs(reopened)
    enter_text(qtbot, reopened.name, "Ownership end after withdrawal")
    reopened.event_date.setDate(QDate(2026, 10, 6))
    qtbot.mouseClick(reopened.review, Qt.LeftButton)
    wait_for_jobs(reopened)
    assert reopened.preview and reopened.confirm.isEnabled()


@pytest.mark.parametrize("target", ["gift_given", "retirement", "sale"])
def test_kind_switch_requires_explicit_clear_cancel_retains_saved_claim_and_receipt(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, target
):
    current, receipt = holdings(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        result = store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    "theft",
                    "Insured watch",
                    date(2026, 10, 2),
                    "Reviewed insurance",
                    asset_account_ids=("tangible:watch",),
                    has_claim=True,
                    claim_status="open",
                    insurer="Example insurer",
                    claim_reference="Synthetic claim",
                    expected_compensation_minor=500,
                    receipts=(AssetReceiptSelection("bank", receipt),),
                    attributions=(AssetAttribution(receipt, 401, "tangible:watch"),),
                )
            )
        )
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, event_id=result.event_id, kind="theft"
        )
    )
    view.show()
    wait_for_jobs(view)
    original = view._request()
    modals = ModalSteps(qtbot)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))

    def cancel(box):
        assert "insurance claim answer and details" in box.text()
        assert "amount attributions" in box.text()
        if target != "sale":
            assert "linked receipt" in box.text()
        assert box.defaultButton() == box.button(QMessageBox.Cancel)
        artifacts.capture("01-incompatible-draft-details-explicit-clear-cancel-default", box)
        qtbot.keyClick(box, Qt.Key_Escape)

    modals.arm((QMessageBox, cancel))
    view.kind.setCurrentIndex(view.kind.findData(target))
    modals.finish()
    assert view.kind.currentData() == "theft" and view._request() == original

    def clear(box):
        button = next(
            button for button in box.buttons() if button.text() == "Clear incompatible draft details and switch"
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QMessageBox, clear))
    view.kind.setCurrentIndex(view.kind.findData(target))
    modals.finish()
    assert view.kind.currentData() == target
    request = view._request()
    assert (
        request.has_claim is None and request.claim_status is None and not request.insurer and not request.attributions
    )
    assert len(request.receipts) == (1 if target == "sale" else 0)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        saved = next(item for item in store.asset_events_snapshot().events if item.event_id == result.event_id)
        assert saved.kind == "theft" and saved.insurer == "Example insurer" and saved.receipts and saved.attributions
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview and view.confirm.isEnabled()
    _review_and_save(qtbot, view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        saved = next(item for item in store.asset_events_snapshot().events if item.event_id == result.event_id)
        assert saved.kind == target and saved.has_claim is None and not saved.attributions


@pytest.mark.parametrize("kind", ["gift_given", "retirement"])
def test_missing_selection_stale_preview_refused_and_uncertain_save_remain_explicit(qtbot, tmp_path, own_views, kind):
    current, _receipt = holdings(tmp_path)
    view = own_views(AssetEventEditor(current.profile_path, preferences_paths=current.preferences_paths, kind=kind))
    view.show()
    wait_for_jobs(view)
    enter_text(qtbot, view.name, "Review required")
    qtbot.mouseClick(view.review, Qt.LeftButton)
    assert "Choose an affected tangible asset" in view.status.text() and not view.confirm.isEnabled()
    view.tabs.setCurrentIndex(0)
    view.asset_table.item(asset_row(view, "tangible:watch"), 0).setCheckState(Qt.Checked)
    view.event_date.setDate(QDate(2026, 10, 2))
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview and view.confirm.isEnabled()
    # A second admitted writer changes this asset while this exact preview is open.
    with ProfileStore.open(current.profile_path) as store:
        store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    kind,
                    "Other reviewed ownership end",
                    date(2026, 10, 2),
                    "Synthetic conflicting writer",
                    asset_account_ids=("tangible:watch",),
                )
            )
        )
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert not view.saved and not view.confirm.isEnabled() and "not confirmed" in view.status.text()
    assert "Close and reopen" in view.status.text()
    assert view.status.toolTip() == "profile_command_stale"
    view._load()
    wait_for_jobs(view)
    view.asset_table.item(asset_row(view, "tangible:watch"), 0).setCheckState(Qt.Checked)
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is None and not view.confirm.isEnabled()
    assert "not confirmed" in view.status.text()
    assert "Open asset history to correct or withdraw" in view.status.text()
    assert view.status.toolTip() == "asset_ownership_already_recorded"
    view._failed("save", ProfileCommitUncertain("Synthetic unknown completion"))
    assert "unconfirmed" in view.status.text() and not view.review.isEnabled() and not view.confirm.isEnabled()


@pytest.mark.parametrize("kind", ["gift_given", "retirement"])
def test_no_tangible_assets_explains_next_required_choice(qtbot, tmp_path, own_views, kind):
    current, _evidence = workspace(tmp_path)
    view = own_views(AssetEventEditor(current.profile_path, preferences_paths=current.preferences_paths, kind=kind))
    view.show()
    wait_for_jobs(view)
    assert view.asset_table.rowCount() == 0 and not view.tabs.isTabVisible(1)
    enter_text(qtbot, view.name, "No holding available")
    qtbot.mouseClick(view.review, Qt.LeftButton)
    assert not view.confirm.isEnabled() and "Choose an affected tangible asset" in view.status.text()


@pytest.mark.parametrize("kind", ["gift_given", "retirement"])
def test_close_waits_for_pending_selected_value_inspection(qtbot, tmp_path, own_views, monkeypatch, kind):
    current, _receipt = holdings(tmp_path)
    entered, release = Event(), Event()
    original = ProfileStore.asset_disposition_values

    def delayed(store, dates):
        entered.set()
        if not release.wait(10):
            raise RuntimeError("Synthetic inspection not released")
        return original(store, dates)

    monkeypatch.setattr(ProfileStore, "asset_disposition_values", delayed)
    monkeypatch.setattr(QMessageBox, "question", lambda *_args: QMessageBox.Yes)
    view = own_views(
        AssetEventEditor(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            kind=kind,
            asset_account_id="tangible:watch",
        )
    )
    view.show()
    try:
        wait_for_jobs(view)
        qtbot.waitUntil(entered.is_set, timeout=10000)
        qtbot.mouseClick(view.close_button, Qt.LeftButton)
        assert view.isVisible() and view._value_close_requested and "before closing" in view.status.text()
    finally:
        release.set()
    qtbot.waitUntil(lambda: not view.isVisible(), timeout=10000)
    assert not view.value_jobs.pending

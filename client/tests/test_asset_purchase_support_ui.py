"""Acquisition budgets and asset cost/value views stay distinct and guarded."""

from datetime import date

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.gui.asset_acquisition_history import AssetAcquisitionHistory
from parsetrail.gui.asset_purchase_budget import AssetPurchaseBudget
from parsetrail.gui.tangible_assets import TangibleAssets
from parsetrail.gui.valuation_history import ValuationHistory
from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import QDialogButtonBox
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_asset_purchase_desktop import own_views as own_views
from .test_asset_purchase_desktop import workspace
from .test_valuation_history_ui import confirm_draft


def post(store, selections):
    from parsetrail.core.preferences import Preferences

    frame = store.ordinary_change_snapshot(preferences=Preferences())
    return store.post_ordinary_changes(
        store.preview_ordinary_changes(
            tuple(selections),
            reason="Explicit synthetic review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=frame.preferences,
        )
    )


def test_budget_group_target_is_editable_without_expense_or_financial_entries(qtbot, tmp_path, own_views):
    current, _evidence = workspace(tmp_path)
    view = own_views(
        AssetPurchaseBudget(
            current.profile_path,
            month=date(2026, 10, 1),
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )
    view.show()
    wait_for_jobs(view)
    assert not view.save.isEnabled()
    enter_text(qtbot, view.amount, "75.00")
    qtbot.mouseClick(view.save, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.saved and "saved" in view.status.text()
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        row = next(row for row in store.monthly_budget_summary(date(2026, 10, 1)).categories if row.is_planning_group)
        assert row.category_id == "group:asset_purchases" and row.target_minor == 7500
        assert not any(category.id == "group:asset_purchases" for category in store.category_accounts())
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    qtbot.mouseClick(view.clear, Qt.LeftButton)
    wait_for_jobs(view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert store.asset_purchase_budget_history()[-1].amount_minor is None


def test_budget_stale_read_cannot_overwrite_an_external_target(qtbot, tmp_path, own_views):
    current, _evidence = workspace(tmp_path)
    view = own_views(
        AssetPurchaseBudget(
            current.profile_path,
            month=date(2026, 10, 1),
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )
    view.show()
    wait_for_jobs(view)
    with ProfileStore.open(current.profile_path) as store:
        store.set_asset_purchase_budget_rate(date(2026, 10, 1), 10000)
    enter_text(qtbot, view.amount, "75.00")
    qtbot.mouseClick(view.save, Qt.LeftButton)
    wait_for_jobs(view)
    assert "not updated" in view.status.text()
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert store.asset_purchase_budget_history()[-1].amount_minor == 10000


def test_asset_selection_follows_identity_through_sort_save_refresh_and_create(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        for account_id, name, amount in (
            ("tangible:camera", "Camera", 10000),
            ("tangible:watch", "Gold watch", 20000),
        ):
            store.create_tangible_asset(
                FinancialAccount(account_id, name, "asset", None, product_type="tangible_asset"),
                value_date=date(2026, 10, 2),
                amount_minor=amount,
                annual_rate_basis_points=0,
                reason="Independent synthetic estimate",
            )
    view = own_views(TangibleAssets(current))
    # Callers can preselect an account before the initial asynchronous snapshot arrives.
    view.selected_account_id = "tangible:watch"
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))

    def assert_selected(account_id):
        assert view.account.currentData() == account_id
        assert {item.data(Qt.UserRole + 1) for item in view.table.selectedItems()} == (
            {account_id} if account_id is not None else set()
        )
        if account_id is None:
            assert view.table.currentRow() == -1

    assert_selected("tangible:watch")
    view.table.sortItems(2, Qt.AscendingOrder)
    assert view.table.item(0, 0).text() == "Camera"
    assert view.table.item(1, 0).text() == "Gold watch"
    assert_selected("tangible:watch")
    artifacts.capture("01-selected-asset-before-sorted-save", view)
    modals = ModalSteps(qtbot)

    def add_value(history):
        wait_for_jobs(history)
        qtbot.mouseClick(history.add_button, Qt.LeftButton)
        history.form.amount.setText("0.00")
        history.form.rate.setText("0")
        history.form.reason.setText("Independent zero value for Gold watch")
        confirm_draft(qtbot, history)
        history.reject()

    modals.arm((ValuationHistory, add_value))
    qtbot.mouseClick(view.edit_value_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert view.table.item(0, 0).text() == "Gold watch"
    assert view.table.item(1, 0).text() == "Camera"
    assert_selected("tangible:watch")
    artifacts.capture("02-saved-asset-remains-selected-after-moving-row", view)
    view.refresh()
    wait_for_jobs(view)
    assert_selected("tangible:watch")

    # A subsequent explicit table choice replaces the saved asset identity.
    qtbot.mouseClick(
        view.table.viewport(), Qt.LeftButton, pos=view.table.visualItemRect(view.table.item(1, 0)).center()
    )
    assert_selected("tangible:camera")
    assert view.selected_account_id == "tangible:watch"
    assert "Estimate saved" not in view.status.text()
    view.refresh()
    wait_for_jobs(view)
    assert_selected("tangible:camera")
    view.account.setCurrentIndex(view.account.findData("tangible:watch"))
    assert_selected("tangible:watch")

    # Create is an explicit selection too: no old asset may remain highlighted or return on refresh.
    view.account.setCurrentIndex(0)
    enter_text(qtbot, view.name, "Draft bicycle")
    assert_selected(None)
    assert view.selected_account_id == "tangible:watch"
    assert view.save.text() == "Create asset"
    view.refresh()
    wait_for_jobs(view)
    assert_selected(None)
    assert view.name.text() == "Draft bicycle" and view.save.isEnabled()
    artifacts.capture("03-create-draft-clears-existing-asset-selection", view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert {item.account_id: item.amount_minor for item in store.tangible_asset_values()} == {
            "tangible:camera": 10000,
            "tangible:watch": 0,
        }
        assert len([account for account in store.financial_accounts() if account.product_type == "tangible_asset"]) == 2
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


@pytest.mark.parametrize("save_asset", [False, True])
def test_asset_modal_result_preserves_saved_asset_when_browsing_then_closing(qtbot, tmp_path, own_views, save_asset):
    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        store.add_financial_account(
            FinancialAccount("tangible:camera", "Camera", "asset", None, product_type="tangible_asset")
        )
    view = own_views(TangibleAssets(current))
    view.show()
    wait_for_jobs(view)
    saved_account_id = None
    if save_asset:
        enter_text(qtbot, view.name, "Saved bicycle")
        qtbot.mouseClick(view.save, Qt.LeftButton)
        wait_for_jobs(view)
        saved_account_id = view.selected_account_id
        assert saved_account_id is not None and saved_account_id != "tangible:camera"
    view.account.setCurrentIndex(view.account.findData("tangible:camera"))
    assert view.selected_account_id == saved_account_id
    view.refresh()
    wait_for_jobs(view)
    assert view.account.currentData() == "tangible:camera"
    view.account.setCurrentIndex(0)
    enter_text(qtbot, view.name, "Unsaved draft")
    qtbot.mouseClick(view.findChild(QDialogButtonBox).button(QDialogButtonBox.Close), Qt.LeftButton)
    assert not view.isVisible()
    # Loan setup consumes this field after exec(): browsing must not replace its saved result.
    assert view.selected_account_id == saved_account_id
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert len([account for account in store.financial_accounts() if account.product_type == "tangible_asset"]) == (
            2 if save_asset else 1
        )


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_recorded_cost_current_value_return_warning_and_history_are_readable(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, size
):
    current, evidence = workspace(tmp_path)
    purchase, refund = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(current.profile_path) as store:
        post(
            store,
            [
                OrdinaryChangeSelection(
                    purchase,
                    "classify",
                    "asset_purchase",
                    asset_account_id="tangible:watch",
                    new_asset_name="Vintage watch",
                )
            ],
        )
        acquisition = store.acquisition_snapshot().acquisitions[0]
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=date(2026, 10, 2),
            amount_minor=500,
            annual_rate_basis_points=0,
            reason="Independent synthetic estimate",
        )
    view = own_views(TangibleAssets(current))
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert view.table.item(0, 4).text() == "$5.00"
    assert view.table.item(0, 5).text() == "$4.01"
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-recorded-cost-and-value-separate", view)
    with ProfileStore.open(current.profile_path) as store:
        post(
            store,
            [
                OrdinaryChangeSelection(
                    refund, "classify", "asset_purchase_return", return_acquisition_id=acquisition.acquisition_id
                )
            ],
        )
    view.refresh()
    wait_for_jobs(view)
    assert view.table.item(0, 5).text() == "$0.00"
    assert view.table.item(0, 4).text() == "Review after return"
    artifacts.capture("02-return-does-not-retain-stale-current-value", view)
    history = own_views(
        AssetAcquisitionHistory(
            current.profile_path,
            asset_account_id="tangible:watch",
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )
    history.resize(*size)
    history.show()
    wait_for_jobs(history)
    assert history.table.rowCount() == 2
    assert {history.table.item(row, 2).text() for row in range(2)} == {"Synthetic checking"}
    assert "net recorded cost change $0.00" in history.summary.text()
    assert "ownership/value" in history.status.text()
    artifacts.capture("03-source-linked-acquisition-history", history)
    assert history.original_button.isEnabled()
    qtbot.mouseClick(history.original_button, Qt.LeftButton)
    operation = history.original_open
    qtbot.waitUntil(lambda: not operation.pending, timeout=15000)
    assert operation.error is None
    original = operation.viewer
    assert original is not None and original.isVisible()
    assert original.csv_model.rowCount() == 3
    assert original.csv_model.data(original.csv_model.index(0, 2)) == "Coffee"
    artifacts.capture("04-acquisition-original-csv-is-readable", original)
    qtbot.mouseClick(original.findChild(QDialogButtonBox).button(QDialogButtonBox.Close), Qt.LeftButton)
    qtbot.waitUntil(lambda: not isValid(original))
    assert history.original_button.isEnabled()
    view.account.setCurrentIndex(view.account.findData("tangible:watch"))
    modals = ModalSteps(qtbot)

    def remaining_value(values):
        wait_for_jobs(values)
        qtbot.mouseClick(values.add_button, Qt.LeftButton)
        values.form.value_date.setDate(QDate(2026, 10, 3))
        values.form.amount.setText("0.00")
        values.form.rate.setText("0")
        values.form.reason.setText("Full return confirmed; no remaining holding")

        def inspect(_dialog, text):
            before, after = text.split("After, as of")
            assert "Review after purchase return required" in before
            assert "Review after purchase return required" not in after

        confirm_draft(qtbot, values, inspect=inspect)
        values.reject()

    modals.arm((ValuationHistory, remaining_value))
    qtbot.mouseClick(view.edit_value_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    assert view.table.item(0, 4).text() == "$0.00"
    assert view._acquisitions.valuation_review_required == ()
    artifacts.capture("05-explicit-same-day-remaining-value-clears-warning", view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert len(store.tangible_asset_values()) == 1
        assert store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone() == (2,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (2,)
    qtbot.mouseClick(history.original_button, Qt.LeftButton)
    closing_operation = history.original_open
    history.reject()
    qtbot.waitUntil(lambda: not history.isVisible() and not closing_operation.pending)
    assert closing_operation.viewer is None

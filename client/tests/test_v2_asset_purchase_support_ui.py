"""Acquisition budgets and asset cost/value views stay distinct and guarded."""

from datetime import date

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_asset_acquisition_history import V2AssetAcquisitionHistory
from parsetrail.gui.v2_asset_purchase_budget import V2AssetPurchaseBudget
from parsetrail.gui.v2_tangible_assets import V2TangibleAssets
from PySide6.QtCore import QDate, QPoint, Qt
from PySide6.QtWidgets import QDialogButtonBox
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, enter_text
from .test_v2_asset_purchase_desktop import own_views as own_views
from .test_v2_asset_purchase_desktop import workspace
from .v2_job_wait import wait_for_jobs


def post(store, selections):
    from parsetrail.core.v2_preferences import V2Preferences

    frame = store.ordinary_change_snapshot(preferences=V2Preferences())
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
        V2AssetPurchaseBudget(current.profile_path, month=date(2026, 10, 1), preferences_path=current.preferences_path)
    )
    view.show()
    wait_for_jobs(view)
    assert not view.save.isEnabled()
    enter_text(qtbot, view.amount, "75.00")
    qtbot.mouseClick(view.save, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.saved and "saved" in view.status.text()
    with V2ProfileStore.open(current.profile_path, read_only=True) as store:
        row = next(row for row in store.monthly_budget_summary(date(2026, 10, 1)).categories if row.is_planning_group)
        assert row.category_id == "group:asset_purchases" and row.target_minor == 7500
        assert not any(category.id == "group:asset_purchases" for category in store.category_accounts())
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    qtbot.mouseClick(view.clear, Qt.LeftButton)
    wait_for_jobs(view)
    with V2ProfileStore.open(current.profile_path, read_only=True) as store:
        assert store.asset_purchase_budget_history()[-1].amount_minor is None


def test_budget_stale_read_cannot_overwrite_an_external_target(qtbot, tmp_path, own_views):
    current, _evidence = workspace(tmp_path)
    view = own_views(
        V2AssetPurchaseBudget(current.profile_path, month=date(2026, 10, 1), preferences_path=current.preferences_path)
    )
    view.show()
    wait_for_jobs(view)
    with V2ProfileStore.open(current.profile_path) as store:
        store.set_asset_purchase_budget_rate(date(2026, 10, 1), 10000)
    enter_text(qtbot, view.amount, "75.00")
    qtbot.mouseClick(view.save, Qt.LeftButton)
    wait_for_jobs(view)
    assert "not updated" in view.status.text()
    with V2ProfileStore.open(current.profile_path, read_only=True) as store:
        assert store.asset_purchase_budget_history()[-1].amount_minor == 10000


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_recorded_cost_current_value_return_warning_and_history_are_readable(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, size
):
    current, evidence = workspace(tmp_path)
    purchase, refund = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with V2ProfileStore.open(current.profile_path) as store:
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
    view = own_views(V2TangibleAssets(current))
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    assert view.table.item(0, 3).text() == "$5.00"
    assert view.table.item(0, 4).text() == "$4.01"
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-recorded-cost-and-value-separate", view)
    with V2ProfileStore.open(current.profile_path) as store:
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
    assert view.table.item(0, 4).text() == "$0.00"
    assert view.table.item(0, 3).text() == "Review after return"
    artifacts.capture("02-return-does-not-retain-stale-current-value", view)
    history = own_views(
        V2AssetAcquisitionHistory(
            current.profile_path, asset_account_id="tangible:watch", preferences_path=current.preferences_path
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
    qtbot.mouseClick(view.valuation, Qt.LeftButton, pos=QPoint(9, 9))
    assert view.valuation.isChecked()
    view.value_date.setDate(QDate(2026, 10, 3))
    enter_text(qtbot, view.amount, "0.00")
    enter_text(qtbot, view.rate, "0")
    enter_text(qtbot, view.reason, "Full return confirmed; no remaining holding")
    qtbot.mouseClick(view.save, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.table.item(0, 3).text() == "$0.00"
    assert view._acquisitions.valuation_review_required == ()
    artifacts.capture("05-explicit-same-day-remaining-value-clears-warning", view)
    with V2ProfileStore.open(current.profile_path, read_only=True) as store:
        assert len(store.tangible_asset_values()) == 1
        assert store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone() == (2,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (2,)
    qtbot.mouseClick(history.original_button, Qt.LeftButton)
    closing_operation = history.original_open
    history.reject()
    qtbot.waitUntil(lambda: not history.isVisible() and not closing_operation.pending)
    assert closing_operation.viewer is None

"""Tangible estimate navigation preserves identity and separates observations."""

from datetime import date
from threading import get_ident

import pytest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.gui.account_anchors import AccountAnchors
from parsetrail.gui.profile_jobs import _SERVICES
from parsetrail.gui.tangible_assets import TangibleAssets
from parsetrail.gui.valuation_history import ValuationHistory
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QDate, QEvent, Qt
from PySide6.QtWidgets import QDialogButtonBox
from shiboken6 import isValid

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .scoped_preferences_helpers import isolated_preferences
from .test_asset_purchase_desktop import own_views as own_views
from .test_document_browser import wait_for_inventory
from .test_reports_responsiveness import wait_for_reports
from .test_valuation_history_ui import select_revision
from .test_workspace_window import _workspace


def asset_workspace(tmp_path):
    workspace = _workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        for identifier in ("tangible:first", "tangible:second"):
            store.create_tangible_asset(
                FinancialAccount(identifier, "Practice watch", "asset", None, product_type="tangible_asset"),
                value_date=date(2026, 10, 2),
                amount_minor=0,
                annual_rate_basis_points=525,
                reason="Original zero-valued holding with annual growth",
            )
        store.set_tangible_asset_value(
            "tangible:second",
            value_date=date(2026, 11, 2),
            amount_minor=4000,
            annual_rate_basis_points=-1000,
            reason="Later independent estimate",
        )
        add_test_financial_account(store, FinancialAccount("cash", "Tangible asset estimate", "asset", "synthetic"))
    return workspace


@pytest.fixture
def native_lifetimes(qtbot, qapp):
    watched = []
    gui_thread = get_ident()

    def watch(view):
        assert view.thread() == qapp.thread()
        destroyed = []
        view.destroyed.connect(lambda: destroyed.append(get_ident()), Qt.DirectConnection)
        watched.append((view, destroyed))
        return view

    yield watch
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qtbot.waitUntil(lambda: all(not isValid(view) for view, _destroyed in watched), timeout=15000)
    assert all(destroyed == [gui_thread] for _view, destroyed in watched)


def close_modal(qtbot, dialog):
    qtbot.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Close), Qt.LeftButton)


def close_window(qtbot, window):
    wait_for_inventory(window)
    assert window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qtbot.waitUntil(lambda: not isValid(window))


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_accounts_context_action_uses_product_metadata_and_exact_selected_id(
    qtbot, qapp, tmp_path, journey_artifacts, native_lifetimes, size
):
    current = asset_workspace(tmp_path)
    before = current.profile_path.read_bytes()
    window = native_lifetimes(WorkspaceWindow(current))
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    try:
        items = {
            window.accounts_list.item(i).data(Qt.UserRole): window.accounts_list.item(i)
            for i in range(window.accounts_list.count())
        }
        assert items["cash"].data(Qt.UserRole + 1) != "tangible_asset"
        window.accounts_list.setCurrentItem(items["cash"])
        assert window.account_primary.text() == "Review openings / values…"
        window.accounts_list.setCurrentItem(items["tangible:second"])
        assert window.account_primary.isVisible() and window.account_primary.isEnabled()
        assert items["tangible:second"].data(Qt.UserRole + 1) == "tangible_asset"
        # Presentation text grants no identity or product authority.
        items["tangible:second"].setText("Ordinary account label")
        assert window.account_primary.isVisible()
        artifacts.capture("01-selected-asset-context-action", window)
        assert window.tangible_assets_action in window.account_more_menu.actions()
        modals = ModalSteps(qtbot)

        def inspect_manager(dialog):
            native_lifetimes(dialog)
            wait_for_jobs(dialog)
            assert dialog.selected_account_id == dialog.account.currentData() == "tangible:second"
            assert {item.data(Qt.UserRole + 1) for item in dialog.table.selectedItems()} == {"tangible:second"}
            assert dialog._values["tangible:second"].amount_minor == 4000
            assert dialog._values["tangible:second"].annual_rate_basis_points == -1000
            assert dialog.jobs.preferences_paths == current.preferences_paths.resolved()
            dialog.resize(*size)
            artifacts.capture("02-account-action-opens-exact-saved-asset", dialog)
            close_modal(qtbot, dialog)

        modals.arm((TangibleAssets, inspect_manager))
        qtbot.mouseClick(window.account_primary, Qt.LeftButton)
        modals.finish()
        assert window.accounts_list.currentItem().data(Qt.UserRole) == "tangible:second"
        window.accounts_list.setCurrentItem(items["cash"])
        assert window.account_primary.text() == "Review openings / values…"
        assert current.profile_path.read_bytes() == before
    finally:
        close_window(qtbot, window)
    qtbot.waitUntil(lambda: current.profile_path.resolve() not in _SERVICES, timeout=15000)


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_report_to_empty_observations_to_tangible_estimate_preserves_as_of_zero_rate_and_id(
    qtbot, qapp, tmp_path, journey_artifacts, native_lifetimes, size
):
    current = asset_workspace(tmp_path)
    before = current.profile_path.read_bytes()
    window = native_lifetimes(WorkspaceWindow(current))
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    selected = next(
        window.accounts_list.item(i)
        for i in range(window.accounts_list.count())
        if window.accounts_list.item(i).data(Qt.UserRole) == "tangible:second"
    )
    window.accounts_list.setCurrentItem(selected)
    window.navigation.setCurrentRow(window.REPORTS)
    reports = window._reports_view
    reports.tabs.setCurrentIndex(4)
    wait_for_reports(reports)
    reports.as_of.setDate(QDate(2026, 10, 15))
    wait_for_reports(reports)
    index = next(i for i, row in enumerate(reports.positions_model.rows) if row.account_id == "tangible:second")
    reports.positions_table.selectRow(index)
    assert reports.source_value_button.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    modals = ModalSteps(qtbot)

    def inspect_anchors(dialog):
        native_lifetimes(dialog)
        wait_for_jobs(dialog)
        assert dialog.snapshot.account.id == "tangible:second"
        assert dialog._as_of == date(2026, 10, 15)
        assert dialog.preferences_paths == current.preferences_paths.resolved()
        dialog.resize(*size)
        dialog.tabs.setCurrentIndex(1)
        assert dialog.value_history.rowCount() == 0 and dialog.snapshot.dated_values == ()
        assert "No current statement/manual account observation" in dialog.value_state.text()
        assert "excludes tangible asset estimates" in dialog.value_state.text()
        assert "Practice watch" in dialog.tangible_value_notice.text()
        assert dialog.tangible_value_button.isVisible() and dialog.tangible_value_button.isEnabled()
        artifacts.capture("03-empty-observation-list-with-separate-estimate-action", dialog)
        nested = ModalSteps(qtbot)

        def inspect_estimate(manager):
            native_lifetimes(manager)
            wait_for_jobs(manager)
            assert manager.workspace is None and manager.profile_path == current.profile_path
            assert manager.selected_account_id == manager.account.currentData() == "tangible:second"
            assert manager._as_of == date(2026, 10, 15)
            point = manager._values["tangible:second"]
            assert (point.value_date, point.amount_minor, point.annual_rate_basis_points) == (date(2026, 10, 2), 0, 525)
            assert point.as_of == date(2026, 10, 15)
            assert "2026-10-15" in manager.table.horizontalHeaderItem(4).text()
            manager.resize(*size)
            history_modals = ModalSteps(qtbot)

            def inspect_history(history):
                native_lifetimes(history)
                wait_for_jobs(history)
                assert history.table.rowCount() == 2
                select_revision(history, day=date(2026, 10, 2))
                qtbot.mouseClick(history.correct_button, Qt.LeftButton)
                assert history.form.amount.text() == "0.00" and history.form.rate.text() == "5.25"
                assert history.form.value_date.date().toPython() == date(2026, 10, 2)
                artifacts.capture("04-original-zero-and-rate-through-report-as-of", history)
                history.reject()

            history_modals.arm((ValuationHistory, inspect_history))
            qtbot.mouseClick(manager.edit_value_button, Qt.LeftButton)
            history_modals.finish()
            close_modal(qtbot, manager)

        nested.arm((TangibleAssets, inspect_estimate))
        qtbot.mouseClick(dialog.tangible_value_button, Qt.LeftButton)
        nested.finish()
        assert dialog.snapshot.account.id == "tangible:second" and dialog.value_history.rowCount() == 0
        close_modal(qtbot, dialog)

    try:
        modals.arm((AccountAnchors, inspect_anchors))
        qtbot.mouseClick(reports.source_value_button, Qt.LeftButton)
        modals.finish()
        assert current.profile_path.read_bytes() == before
    finally:
        close_window(qtbot, window)
    qtbot.waitUntil(lambda: current.profile_path.resolve() not in _SERVICES, timeout=15000)


def test_plain_account_observations_hide_tangible_action_and_profile_entry_requires_preferences(tmp_path, own_views):
    current = asset_workspace(tmp_path)
    with pytest.raises(ValueError, match="preferences path"):
        TangibleAssets(profile_path=current.profile_path)
    view = own_views(
        AccountAnchors(
            current.profile_path,
            "cash",
            initial_tab="values",
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )
    view.show()
    wait_for_jobs(view)
    assert not view.tangible_value_button.isVisible() and not view.tangible_value_notice.isVisible()
    assert view.value_history.rowCount() == 0
    view.account.setCurrentIndex(view.account.findData("tangible:second"))
    wait_for_jobs(view)
    assert view.tangible_value_button.isVisible() and view.tangible_value_button.isEnabled()
    assert view.snapshot.account.id == "tangible:second" and view.value_history.rowCount() == 0
    view.account.setCurrentIndex(view.account.findData("cash"))
    wait_for_jobs(view)
    assert not view.tangible_value_button.isVisible() and not view.tangible_value_button.isEnabled()


def test_historical_scope_before_saved_point_is_explicitly_unknown(tmp_path, own_views):
    current = asset_workspace(tmp_path)
    before = current.profile_path.read_bytes()
    manager = own_views(
        TangibleAssets(
            profile_path=current.profile_path,
            preferences_paths=isolated_preferences(current.preferences_paths),
            as_of=date(2026, 10, 1),
        )
    )
    manager.selected_account_id = "tangible:second"
    manager.show()
    wait_for_jobs(manager)
    assert manager.account.currentData() == manager.selected_account_id == "tangible:second"
    assert manager._values == {} and manager.edit_value_button.isEnabled()
    row = next(
        row
        for row in range(manager.table.rowCount())
        if manager.table.item(row, 0).data(Qt.UserRole + 1) == "tangible:second"
    )
    assert [manager.table.item(row, column).text() for column in (1, 2, 3, 4)] == ["Unknown"] * 4
    assert "on or before 2026-10-01" in manager.table.item(row, 4).toolTip()
    assert "2026-10-01" in manager.table.horizontalHeaderItem(4).text()
    assert current.profile_path.read_bytes() == before

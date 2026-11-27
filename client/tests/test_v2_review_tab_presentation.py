"""Native Review tabs retain distinct selection, bounds and keyboard focus."""

import gc

import pytest
from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
from PySide6.QtCore import Qt

from .qt_journey_helpers import JourneyArtifacts
from .test_v2_account_documents_browser import close_window
from .test_v2_document_browser import wait_for_inventory
from .test_v2_global_review import historical_workspace
from .v2_job_wait import wait_for_jobs


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_review_workflow_and_queue_tabs_remain_clear_with_keyboard_and_lost_focus(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, _, _ = historical_workspace(tmp_path)
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    wait_for_jobs(view)
    workflow, queues = window.review_tabs.tabBar(), view.queue_tabs
    assert workflow.property("reviewNavigation") and queues.property("reviewNavigation")
    assert workflow.count() == 2 and queues.count() == 5
    assert workflow.accessibleName() == "Review workflow tabs"
    assert queues.accessibleName() == "Transaction review queues"
    assert window.review_tabs.tabText(0) == view.heading.text() == "Transaction review"
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    view.search.setFocus()
    qapp.processEvents()
    artifacts.capture("01-selected-review-tabs-without-focus", window)
    queues.setFocus()
    qtbot.keyClick(queues, Qt.Key_Right)
    assert queues.currentIndex() == 1 and queues.hasFocus()
    artifacts.capture("02-keyboard-focused-queue", window)
    workflow.setFocus()
    qtbot.keyClick(workflow, Qt.Key_Right)
    assert window.review_tabs.currentIndex() == 1
    if window._review_widget is not None:
        wait_for_jobs(window._review_widget)
    artifacts.capture("03-keyboard-focused-statement-review", window)
    qtbot.keyClick(workflow, Qt.Key_Left)
    assert window.review_tabs.currentIndex() == 0 and queues.currentIndex() == 1
    view.search.setFocus()
    qapp.processEvents()
    assert not workflow.hasFocus() and not queues.hasFocus()
    assert (window.width(), window.height()) == size
    close_window(window, qtbot)
    assert gc.isenabled()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_attention_reason_stays_visible_when_state_columns_need_horizontal_scroll(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, _, _ = historical_workspace(tmp_path)
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.REVIEW)
    view = window._global_review
    wait_for_jobs(view)
    view.queue_tabs.setCurrentIndex(view._queue_keys.index("attention"))
    view.table.setCurrentIndex(view.model.index(0, 0))
    qapp.processEvents()
    selected = view.selected_items()
    assert len(selected) == 1 and selected[0].financial_account_id is None
    assert "Cash" in view.selection_status.text()
    assert "Assign a financial account first" in view.selection_status.text()
    assert view.selection_status.isVisible()
    bottom = view.selection_status.mapTo(window, view.selection_status.rect().bottomRight())
    assert window.rect().contains(bottom)
    assert (window.width(), window.height()) == size
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    assert window.review_tabs.tabText(0) == view.heading.text() == "Transaction review"
    view.state.setCurrentIndex(view.state.findData("pending"))
    view.table.setCurrentIndex(view.model.index(0, 0))
    qapp.processEvents()
    JourneyArtifacts(journey_artifacts, qapp, size).capture("attention-status-without-horizontal-scroll", window)
    close_window(window, qtbot)


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_transfer_tab_selection_stays_visible_without_keyboard_focus(qtbot, qapp, tmp_path, journey_artifacts, size):
    from .test_v2_transfer_workspace import prepared

    workspace, _, _ = prepared(tmp_path, posted_bank=True)
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.TRANSFERS)
    view = window._transfers_view
    wait_for_jobs(view)
    assert view.tabs.property("reviewNavigation")
    assert view.tabs.accessibleName() == "Transfer review views"
    view.tabs.setFocus()
    qtbot.keyClick(view.tabs, Qt.Key_Right)
    assert view.tabs.currentIndex() == 1 and view.tabs.hasFocus()
    view.reason.setFocus()
    qapp.processEvents()
    assert view.tabs.currentIndex() == 1 and not view.tabs.hasFocus()
    JourneyArtifacts(journey_artifacts, qapp, size).capture("selected-transfer-conflicts-tab-without-focus", window)
    close_window(window, qtbot)

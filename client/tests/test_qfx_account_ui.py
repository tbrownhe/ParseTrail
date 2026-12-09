"""Native-capable investment evidence and dated-zero closure without invented cash."""

from datetime import date

import pytest
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.original_navigation import OriginalNodeRequest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui import original_navigation
from parsetrail.gui.account_activity import AccountActivity
from parsetrail.gui.account_closure import AccountClosure
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import Qt

from .qfx_account_helpers import make_workspace
from .qt_journey_helpers import JourneyArtifacts
from .test_account_closure_ui import dialog_for, dispose_dialog, finish, protected
from .test_account_documents_browser import select_account
from .test_account_workspace_ui import dispose, settled
from .test_document_browser import wait_for_inventory


def real_original(qtbot, owner, workspace, expected):
    manager = original_navigation.navigation_manager(
        owner, profile=workspace.profile_path, preferences_paths=workspace.preferences_paths
    )
    qtbot.waitUntil(
        lambda: any(op.viewer is not None and op.viewer.ready for op in manager.operations.values()),
        timeout=15000,
    )
    assert not manager.choices, "A unique source field should open directly, without errors or a location chooser"
    viewer = next(op.viewer for op in manager.operations.values() if op.viewer is not None)
    qtbot.waitUntil(lambda: viewer.original_text.textCursor().selectedText() == expected, timeout=15000)
    assert viewer.isVisible()
    return manager, viewer


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_qfx_activity_and_observation_are_distinct_and_open_exact_source(
    qtbot, qapp, tmp_path, journey_artifacts, monkeypatch, size
):
    workspace = make_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    window.resize(*size)
    window.show()
    captures = JourneyArtifacts(journey_artifacts, qapp, size)
    requests = []
    navigate = original_navigation.navigate_to_original

    def inspect(parent, selected, **kwargs):
        requests.extend(selected)
        return navigate(parent, selected, **kwargs)

    monkeypatch.setattr(
        "parsetrail.gui.original_navigation.navigate_to_original",
        inspect,
    )
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "retirement")
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        assert "0.00" in view.overview.facts.text() and "2026-12-07" in view.overview.facts.text()
        captures.capture("01-qfx-dated-zero-overview", window)
        view.tabs.setCurrentIndex(view.ACTIVITY)
        settled(qtbot, view, "activity")
        activity = view.activity
        index = activity.kind.findText("Investment evidence")
        assert index >= 0, [activity.kind.itemText(i) for i in range(activity.kind.count())]
        activity.kind.setCurrentIndex(index)
        qtbot.waitUntil(lambda: view._loaded.get("activity") == view._key("activity"), timeout=15000)
        assert len(activity.rows) == 4
        row_index = next(
            index
            for index in range(activity.table.rowCount())
            if "transfer out" in activity.table.item(index, 2).text().casefold()
        )
        activity.table.selectRow(row_index)
        assert activity.table.item(row_index, 3).text() == "—"
        assert activity.details.toPlainText().startswith(
            "Investment evidence only; no account-balance movement applied."
        )
        assert activity.table.columnWidth(2) >= 200
        assert "12.345" in activity.details.toPlainText()
        assert "2025-07-29" in activity.details.toPlainText()
        captures.capture("02-qfx-investment-evidence", window)
        first_button = activity.actions.itemAt(0).widget()
        qtbot.mouseClick(first_button, Qt.LeftButton)
        assert isinstance(requests[-1], OriginalNodeRequest)
        manager, viewer = real_original(qtbot, window, workspace, "OUT")
        captures.capture("02b-actual-transfer-original", viewer)
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            targets = store.transaction_original_targets((requests[-1],))
            assert targets.targets[0].location.kind == "structured_span"
            assert len(targets.targets) == 1
        manager.close()
        assert (window.width(), window.height()) == size
    finally:
        dispose(qtbot, window)


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_qfx_zero_closure_preserves_unknown_date_and_all_financial_records(
    qtbot, qapp, tmp_path, journey_artifacts, monkeypatch, size
):
    workspace = make_workspace(tmp_path)
    before = protected(workspace.profile_path)
    requests = []
    navigate = original_navigation.navigate_to_original

    def inspect(parent, selected, **kwargs):
        requests.extend(selected)
        return navigate(parent, selected, **kwargs)

    monkeypatch.setattr(
        "parsetrail.gui.account_closure.navigate_to_original",
        inspect,
    )
    captures = JourneyArtifacts(journey_artifacts, qapp, size)
    view = dialog_for(qtbot, workspace, "retirement")
    view.resize(*size)
    try:
        assert view._zero_mode and not view.tabs.isTabVisible(AccountClosure.FIND)
        assert "QFX observed zero" in view.zero_fact.text()
        assert "2026-12-07" in view.zero_fact.text()
        assert not view.next.isEnabled()
        qtbot.mouseClick(view.source_button, Qt.LeftButton)
        assert isinstance(requests[-1], OriginalNodeRequest)
        assert requests[-1].reference == decode_source_allocation(
            view.snapshot.zero_reference.reference.structured_node_reference
        )
        manager, viewer = real_original(qtbot, view, workspace, "0.00")
        captures.capture("03a-actual-zero-original", viewer)
        manager.close()
        view.closed_confirmation.setChecked(True)
        view.date_basis.setCurrentIndex(view.date_basis.findData("unknown"))
        view.reason.setText("Provider confirms account closed; actual closing date unavailable")
        captures.capture("03-qfx-zero-closure-details", view)
        qtbot.mouseClick(view.next, Qt.LeftButton)
        finish(qtbot, view)
        assert view.preview is not None and view.preview.request.effective_date is None
        review = {
            view.review_table.item(i, 0).text(): view.review_table.item(i, 1).text()
            for i in range(view.review_table.rowCount())
        }
        assert "QFX observed zero" in review["Existing zero"]
        assert review["Actual closure date"] == "Unknown"
        captures.capture("04-qfx-zero-closure-review", view)
        qtbot.mouseClick(view.confirm, Qt.LeftButton)
        finish(qtbot, view)
        assert view.saved
    finally:
        dispose_dialog(qtbot, view)
    assert protected(workspace.profile_path) == before
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        record = store.account_closure_snapshot("retirement").current
        assert record.effective_date is None
        assert record.zero_reference.date == date(2026, 12, 7)
        assert record.terminal_value_id is None
        store.audit_profile()


def test_activity_kind_labels_remain_readable(qtbot):
    view = AccountActivity()
    try:
        view.set_kinds(("investment_activity", "portfolio_observation"))
        assert view.kind.itemText(1) == "Investment evidence"
        assert view.kind.itemText(2) == "Portfolio balance evidence"
    finally:
        dispose_dialog(qtbot, view)


def test_structured_locator_crosses_scalar_boundary_without_admitting_full_evidence():
    from parsetrail.core.original_navigation import OriginalResolution, OriginalTarget
    from parsetrail.core.profile_service import _data
    from parsetrail.core.source_evidence import StructuredSpan
    from parsetrail.core.structured_import import parse_structured

    from devtools.parser_engine_pilot.structured_fixtures import definition

    from .qfx_account_helpers import source

    location = StructuredSpan(kind="structured_span", start=1, end=4, ordinal=1)
    resolution = OriginalResolution("synthetic", (OriginalTarget("a" * 64, ".qfx", location),))
    assert _data(resolution) is resolution
    evidence = parse_structured(definition(".qfx"), source(), suffix=".qfx")
    with pytest.raises(TypeError, match="profile_command_requires_data"):
        _data(evidence)
    with pytest.raises(TypeError, match="profile_command_requires_data"):
        _data(evidence.payload.facts[0])

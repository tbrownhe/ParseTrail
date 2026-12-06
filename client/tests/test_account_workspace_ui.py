"""Integrated selected-account scope, cancellation, return and presentation state."""

from datetime import date
from threading import Event, get_ident

import pytest
from parsetrail.core.account_workspace import AccountActivityPage, AccountActivityRow
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.account_activity import AccountActivity
from parsetrail.gui.report_drilldown import ReviewedEntryDrilldown
from parsetrail.gui.tangible_assets import TangibleAssets
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QDate, QEvent, QPoint, QRect, Qt
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .scoped_preferences_helpers import isolated_preferences
from .test_account_documents_browser import select_account
from .test_document_browser import wait_for_inventory
from .test_occu_batch_import import choose_occu, occu_workspace
from .test_report_drilldown import _profile
from .test_statement_browser import loaded
from .test_tangible_asset_navigation import asset_workspace
from .test_workspace_window import _workspace


def settled(qtbot, view, *kinds):
    qtbot.waitUntil(
        lambda: (
            all(not controller.pending for controller in view.jobs.values())
            and all(kind in view._loaded for kind in kinds)
        ),
        timeout=15000,
    )


def dispose(qtbot, window):
    thread_id = get_ident()
    destroyed = []
    window.destroyed.connect(lambda: destroyed.append(get_ident()), Qt.DirectConnection)
    assert window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qtbot.waitUntil(lambda: not isValid(window), timeout=15000)
    assert destroyed == [thread_id]


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_account_tabs_empty_documents_tangible_scope_and_search(qtbot, qapp, tmp_path, journey_artifacts, size):
    window = WorkspaceWindow(asset_workspace(tmp_path))
    window.resize(*size)
    window.show()
    try:
        wait_for_inventory(window)
        view = window.account_workspace
        assert view._chart is None
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "cash")
        settled(qtbot, view, "overview", "history")
        assert view.tabs.currentIndex() == view.OVERVIEW
        assert view.tabs.isTabVisible(view.DOCUMENTS)
        assert (window.width(), window.height()) == size
        assert view.selector.isEditable()
        view.search.setText("no account matches")
        assert view.account_id == "cash"
        view.search.clear()
        view.tabs.setCurrentIndex(view.DOCUMENTS)
        assert view.browser.table.model().rowCount() == 0
        assert view.tabs.isTabVisible(view.DOCUMENTS)
        select_account(window, "tangible:second")
        settled(qtbot, view, "overview", "history")
        assert view.tabs.currentIndex() == view.OVERVIEW
        assert not view.tabs.isTabVisible(view.DOCUMENTS)
        assert "Recorded ownership" in view.overview.fact_boxes[1].title()
        assert "Confirmed" not in view.overview.fact_labels[1].text()
        view.tabs.setCurrentIndex(view.ACTIVITY)
        settled(qtbot, view, "activity")
        assert {row.kind for row in view.activity.rows.values()} == {"valuation"}
        select_account(window, "cash")
        settled(qtbot, view, "overview", "activity")
        assert view.tabs.currentIndex() == view.ACTIVITY
        artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
        artifacts.capture("01-empty-financial-activity", window)
        select_account(window, "tangible:second")
        view.tabs.setCurrentIndex(view.OVERVIEW)
        settled(qtbot, view, "overview", "history")
        window.repaint()
        qapp.processEvents()
        plot = view._chart.plot
        viewport = view.overview_scroll.viewport()
        plot_rect = QRect(plot.mapTo(viewport, QPoint(0, 0)), plot.size())
        assert viewport.rect().contains(plot_rect), "The complete plot and calendar axis must fit the first view"
        assert plot.getViewBox().sceneBoundingRect().height() >= 120
        artifacts.capture("02-tangible-overview", window)
    finally:
        dispose(qtbot, window)


@pytest.mark.parametrize(
    "kind,method",
    [
        ("overview", "account_overview_snapshot"),
        ("history", "account_history_snapshot"),
        ("activity", "account_activity_page"),
    ],
)
def test_leaving_during_read_resubmits_on_return(qtbot, tmp_path, monkeypatch, kind, method):
    window = WorkspaceWindow(asset_workspace(tmp_path))
    window.show()
    entered, release = Event(), Event()
    calls = []
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "cash")
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        if kind == "activity":
            view.tabs.setCurrentIndex(view.ACTIVITY)
            settled(qtbot, view, "activity")
        original = getattr(ProfileStore, method)

        def delayed(store, *args, **kwargs):
            calls.append(args[0])
            if len(calls) == 1:
                entered.set()
                assert release.wait(5)
            return original(store, *args, **kwargs)

        monkeypatch.setattr(ProfileStore, method, delayed)
        view.invalidate()
        qtbot.waitUntil(entered.is_set, timeout=10000)
        window.navigation.setCurrentRow(window.DOCUMENTS)
        release.set()
        qtbot.waitUntil(lambda: all(not item.pending for item in view.jobs.values()), timeout=10000)
        assert kind not in view._loaded
        window.navigation.setCurrentRow(window.ACCOUNTS)
        settled(qtbot, view, "overview", kind)
        assert len(calls) == 2 and view.account_id == "cash"
    finally:
        release.set()
        dispose(qtbot, window)


def test_overview_loads_one_verified_bundle_and_range_changes_only_history(qtbot, tmp_path, monkeypatch):
    window = WorkspaceWindow(asset_workspace(tmp_path))
    window.show()
    try:
        wait_for_inventory(window)
        commands = []
        service = window.profile_jobs.service
        submit = service.submit

        def tracked(operation, command, **kwargs):
            commands.append(command)
            return submit(operation, command, **kwargs)

        monkeypatch.setattr(service, "submit", tracked)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "cash")
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        bundles = [
            command
            for command in commands
            if isinstance(command, CompoundCommand) and command.name == "account_workspace_overview"
        ]
        assert len(bundles) == 1
        assert not any(
            isinstance(command, StoreCommand)
            and command.method in ("account_overview_snapshot", "account_history_snapshot")
            for command in commands
        )
        snapshot = view._overview
        commands.clear()
        view.range_start.setDate(view.range_start.date().addDays(5))
        settled(qtbot, view, "overview", "history")
        assert view._overview is snapshot
        assert [command.method for command in commands if isinstance(command, StoreCommand)] == [
            "account_history_snapshot"
        ]
        assert not any(isinstance(command, CompoundCommand) for command in commands)
    finally:
        dispose(qtbot, window)


def test_optional_history_failure_keeps_overview_and_refresh_recovers(qtbot, tmp_path, monkeypatch):
    window = WorkspaceWindow(asset_workspace(tmp_path))
    window.show()
    try:
        wait_for_inventory(window)
        original = ProfileStore.account_history_snapshot
        calls = []

        def unavailable(_store, *args, **_kwargs):
            calls.append(args[0])
            raise ValueError("Synthetic history unavailable")

        monkeypatch.setattr(ProfileStore, "account_history_snapshot", unavailable)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "cash")
        view = window.account_workspace
        settled(qtbot, view, "overview")
        assert view._overview.account_id == "cash"
        assert "history" not in view._loaded
        assert view._chart.snapshot is None
        assert calls == ["cash"]
        monkeypatch.setattr(ProfileStore, "account_history_snapshot", original)
        view.retry.click()
        settled(qtbot, view, "overview", "history")
        assert view._chart.snapshot.account_id == "cash"
    finally:
        dispose(qtbot, window)


@pytest.mark.parametrize("change", ["range", "account"])
def test_pending_bundle_never_publishes_old_account_or_range(qtbot, tmp_path, monkeypatch, change):
    window = WorkspaceWindow(asset_workspace(tmp_path))
    window.show()
    entered, release = Event(), Event()
    try:
        wait_for_inventory(window)
        view = window.account_workspace
        history = ProfileStore.account_history_snapshot
        calls, presented = [], []
        show = view.overview.set_snapshot

        def delayed(store, *args, **kwargs):
            calls.append(args[0])
            if len(calls) == 1:
                entered.set()
                assert release.wait(5)
            return history(store, *args, **kwargs)

        def display(snapshot):
            presented.append(snapshot.account_id)
            show(snapshot)

        monkeypatch.setattr(ProfileStore, "account_history_snapshot", delayed)
        monkeypatch.setattr(view.overview, "set_snapshot", display)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "cash")
        qtbot.waitUntil(entered.is_set, timeout=10000)
        assert view._overview is None and presented == []
        if change == "range":
            view.range_start.setDate(view.range_start.date().addDays(10))
            expected_account = "cash"
        else:
            select_account(window, "tangible:second")
            expected_account = "tangible:second"
        expected_start = view.range_start.date().toPython()
        release.set()
        settled(qtbot, view, "overview", "history")
        assert presented == [expected_account]
        assert view._overview.account_id == view._chart.snapshot.account_id == expected_account
        assert view._chart.snapshot.start == expected_start
        assert len(calls) == 2
    finally:
        release.set()
        dispose(qtbot, window)


def test_reopen_restores_context_and_new_profile_resets_it(qtbot, tmp_path):
    workspace = asset_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    window.show()
    wait_for_inventory(window)
    window.navigation.setCurrentRow(window.ACCOUNTS)
    select_account(window, "tangible:second")
    view = window.account_workspace
    view.as_of.setDate(QDate(2026, 10, 15))
    view.range_start.setDate(QDate(2026, 9, 1))
    view.tabs.setCurrentIndex(view.ACTIVITY)
    settled(qtbot, view, "overview", "activity")
    dispose(qtbot, window)
    window = WorkspaceWindow(workspace)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        view = window.account_workspace
        settled(qtbot, view, "overview", "activity")
        assert view.account_id == "tangible:second"
        assert view.tabs.currentIndex() == view.ACTIVITY
        assert view.as_of.date() == QDate(2026, 10, 15)
        assert view.range_start.date() == QDate(2026, 9, 1)
        assert view.range_preset.currentData() == -1
        other_root = tmp_path / "other-profile"
        other_root.mkdir()
        other = _workspace(other_root)
        window._select_workspace(other)
        wait_for_inventory(window)
        assert view.account_id is None
        assert view.as_of.date() == QDate.currentDate()
        assert view.range_preset.currentData() == 365
        assert view.tabs.currentIndex() == view.OVERVIEW
    finally:
        dispose(qtbot, window)


def test_account_switch_starts_overview_at_top_but_same_account_dialog_keeps_scroll(qtbot, tmp_path):
    window = WorkspaceWindow(asset_workspace(tmp_path))
    window.resize(900, 700)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "tangible:second")
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        scrollbar = view.overview_scroll.verticalScrollBar()
        qtbot.waitUntil(lambda: scrollbar.maximum() > 100)
        scrollbar.setValue(100)
        modals = ModalSteps(qtbot)

        def cancel(dialog):
            wait_for_jobs(dialog)
            dialog.reject()

        modals.arm((TangibleAssets, cancel))
        window.account_primary.click()
        modals.finish()
        assert scrollbar.value() == 100
        window.navigation.setCurrentRow(window.DOCUMENTS)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        settled(qtbot, view, "overview", "history")
        assert scrollbar.value() == 100
        select_account(window, "tangible:first")
        settled(qtbot, view, "overview", "history")
        qtbot.waitUntil(lambda: scrollbar.value() == 0)
        assert view.account_id == "tangible:first"
    finally:
        dispose(qtbot, window)


def test_all_available_uses_semantic_minimum_and_survives_reopen(qtbot, tmp_path, monkeypatch):
    workspace = asset_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "tangible:second")
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        starts = []
        history = ProfileStore.account_history_snapshot

        def tracked(store, *args, **kwargs):
            starts.append(kwargs["start"])
            return history(store, *args, **kwargs)

        monkeypatch.setattr(ProfileStore, "account_history_snapshot", tracked)
        custom_start = view.range_start.date()
        view.range_preset.setCurrentIndex(view.range_preset.findData(None))
        settled(qtbot, view, "overview", "history")
        assert starts == [date.min]
        assert view._key("history")[4] == date.min
        assert view.range_start.isHidden()
        assert view.range_label.text() == "Chart range"
        assert view.range_start.date() == custom_start
        view.range_preset.setCurrentIndex(view.range_preset.findData(-1))
        settled(qtbot, view, "overview", "history")
        assert not view.range_start.isHidden()
        assert starts[-1] == custom_start.toPython()
        view.range_preset.setCurrentIndex(view.range_preset.findData(None))
        settled(qtbot, view, "overview", "history")
    finally:
        dispose(qtbot, window)
    window = WorkspaceWindow(workspace)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        assert view.range_preset.currentData() is None
        assert view.range_start.isHidden()
        assert view._chart.snapshot.start == date.min
        assert starts[-1] == date.min
    finally:
        dispose(qtbot, window)


def test_activity_sorts_exact_large_amounts_and_keeps_unknown(qtbot):
    view = AccountActivity()
    qtbot.addWidget(view)
    amount = 2**54
    rows = tuple(
        AccountActivityRow(str(index), date(2026, 1, 1), "journal", "Synthetic exact activity", value, "current")
        for index, value in enumerate((amount + 1, amount, None))
    )
    view.set_snapshot(AccountActivityPage("asset", 1, rows, 3, 0, 100, None))
    view.table.sortItems(3, Qt.AscendingOrder)
    assert [view.table.item(row, 3).amount for row in range(3)] == [None, amount, amount + 1]
    assert "Unknown" == view.table.item(0, 3).text()


def test_journal_activity_inspection_uses_existing_source_correction_and_returns(qtbot, tmp_path):
    profile = tmp_path / "reviewed.db"
    _evidence, corrected_key, _tea_key = _profile(profile)
    workspace = Workspace.open(
        profile,
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    window = WorkspaceWindow(workspace)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "cash")
        view = window.account_workspace
        view.tabs.setCurrentIndex(view.ACTIVITY)
        settled(qtbot, view, "overview", "activity")
        row = next(
            row
            for row in view.activity.rows.values()
            if any(ref.entry_key == corrected_key and ref.route == "review" for ref in row.references)
        )
        reference = next(ref for ref in row.references if ref.entry_key == corrected_key and ref.route == "review")
        assert reference.source_sha256 is None
        for index in range(view.activity.table.rowCount()):
            if view.activity.table.item(index, 0).data(Qt.UserRole) == row.row_id:
                view.activity.table.selectRow(index)
                break
        modals = ModalSteps(qtbot)

        def inspect(dialog):
            assert dialog.focus_entry_key == corrected_key
            index = dialog.table.currentIndex()
            assert dialog.drilldown.entries[index.row()].key == corrected_key
            assert dialog.review_source_button.isEnabled()
            dialog.review_source_button.click()

        modals.arm((ReviewedEntryDrilldown, inspect))
        window._account_workspace_route(reference)
        modals.finish()
        wait_for_jobs(window._review_widget)
        assert window.navigation.currentRow() == window.REVIEW
        assert window.back_to_account_documents.isVisible()
        window.back_to_account_documents.click()
        assert view.tabs.currentIndex() == view.ACTIVITY
        assert view.account_id == "cash"
        assert view.activity.selected_id() == row.row_id
    finally:
        dispose(qtbot, window)


def test_historical_journal_inspection_keeps_exact_entry_out_of_current_totals(qtbot, tmp_path):
    profile = tmp_path / "historical.db"
    _profile(profile)
    with ProfileStore.open(profile, read_only=True) as store:
        historical = store.connection.execute(
            "SELECT original.key FROM JournalCorrections c JOIN JournalEntries original ON original.entry_id=c.original_id"
        ).fetchone()[0]
    dialog = ReviewedEntryDrilldown(
        profile,
        "cash",
        start=date(2026, 10, 1),
        end=date(2026, 11, 1),
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
        focus_entry_key=historical,
        review_available=True,
    )
    dialog.show()
    try:
        assert dialog.drilldown.selected_entry.key == historical
        assert not dialog.drilldown.selected_entry_active
        assert dialog.drilldown.entries[dialog.table.currentIndex().row()].key == historical
        assert "Excluded from this period's non-opening reviewed activity total" in dialog.total.text()
        assert "corrected, reversed or withdrawn" in dialog.qualification.text()
        assert "Pending activity, account balance and profile coverage are not measured" in dialog.qualification.text()
        assert dialog.review_source_button.isEnabled()
        assert historical in dialog.details.toPlainText()
    finally:
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qtbot.waitUntil(lambda: not isValid(dialog))


def test_document_filter_selection_and_pdf_page_survive_account_and_tab_return(qtbot, tmp_path):
    from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page

    workspace, paths = occu_workspace(tmp_path)
    source = pdf_document(
        (
            text_page(
                "Oregon Community Credit Union MemberNumber",
                "FROM 01/01/26",
                "TO 01/31/26",
                "XXXXXX1234 - PRIMARY SAVINGS .",
                "Previous Balance.................... $100.00",
                "Ending Balance...................... $100.00",
                "XXXXXX5678 - REMARKABLE CHECKING .",
                "Previous Balance.................... $200.00",
                "Ending Balance...................... $195.00",
                "01/10 # Payment ($5.00) $195.00",
            ),
            text_page("Supplemental synthetic statement page"),
        )
    )
    for index, path in enumerate(paths):
        path.write_bytes(source + f"\n% distinct synthetic {index}\n".encode())
    result = workspace.import_files(paths, review_import=choose_occu, preparation_workers=1)
    assert all(row.status == "imported" for row in result.files)
    window = WorkspaceWindow(workspace)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        view = window.account_workspace
        select_account(window, "occu-checking")
        view.tabs.setCurrentIndex(view.DOCUMENTS)
        browser = view.browser
        loaded(qtbot, browser)
        browser.search.setText("2026-01")
        source = browser.selected_source
        viewer = browser._operation.viewer
        assert viewer.pdf_document.pageCount() >= 2
        viewer.page.setValue(2)
        qtbot.waitUntil(lambda: viewer.pdf_view.pageNavigator().currentPage() == 1)
        view.tabs.setCurrentIndex(view.OVERVIEW)
        view.tabs.setCurrentIndex(view.DOCUMENTS)
        loaded(qtbot, browser)
        assert browser._operation.viewer.pdf_view.pageNavigator().currentPage() == 1
        select_account(window, "occu-savings")
        browser.search.setText("2026-02")
        select_account(window, "occu-checking")
        loaded(qtbot, browser)
        assert browser.search.text() == "2026-01"
        assert browser.selected_source == source
        assert browser._operation.viewer.pdf_view.pageNavigator().currentPage() == 1
    finally:
        dispose(qtbot, window)

"""Post-import loan setup remains discoverable, including waiting prerequisites."""

from pathlib import Path
from threading import get_ident

import pytest
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import BatchFileResult, BatchImportResult, Workspace
from parsetrail.gui.batch_import import BatchImportReport
from parsetrail.gui.loan_setup_tasks import LoanSetupTasks
from parsetrail.gui.profile_jobs import _SERVICES
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QTableView
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_account_anchors import manual
from .test_loan_setup import preview, setup_profile
from .test_origination import origination_profile


@pytest.fixture
def own_view(qtbot, qapp):
    """Own one-shot test views through native disposal and service termination."""
    owned = []
    profiles = set()
    gui_thread = get_ident()

    def own(view):
        assert view.thread() == qapp.thread()
        widgets = [view, *view.findChildren(QTableView)]
        destroyed_on = []
        for widget in widgets:
            widget.destroyed.connect(lambda: destroyed_on.append(get_ident()), Qt.DirectConnection)
        owned.append((view, widgets, destroyed_on))
        workspace = getattr(view, "workspace", None)
        profiles.add(workspace.profile_path.resolve() if workspace is not None else view.jobs.profile)
        return view

    yield own
    for view, _widgets, _destroyed_on in reversed(owned):
        for name in ("jobs", "profile_jobs", "import_settings_jobs"):
            jobs = getattr(view, name, None)
            if jobs is not None:
                qtbot.waitUntil(lambda jobs=jobs: not jobs.pending, timeout=15000)
        view.close()
        qtbot.waitUntil(lambda view=view: getattr(view, "_inventory_worker", None) is None, timeout=15000)
        assert view.close()
        view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    for _view, widgets, destroyed_on in owned:
        assert all(not isValid(widget) for widget in widgets)
        assert destroyed_on == [gui_thread] * len(widgets)
    qtbot.waitUntil(lambda: all(profile not in _SERVICES for profile in profiles), timeout=15000)


def workspace(path, tmp_path):
    preferences = tmp_path / "preferences.json"
    save_preferences(isolated_preferences(preferences), Preferences())
    return Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(preferences)
    )


@pytest.mark.parametrize("kind", ["capital", "waiting", "ready", "blocked"])
def test_queue_explains_next_step_without_posting(qtbot, qapp, own_view, tmp_path, journey_artifacts, kind):
    path = tmp_path / "setup.db"
    if kind == "capital":
        origination_profile(path)
    else:
        setup_profile(path, bank=kind != "waiting")
        if kind == "blocked":
            with ProfileStore.open(path) as store:
                manual(store, account="loan", amount=-10000)
    current = workspace(path, tmp_path)
    before = path.read_bytes()
    dialog = LoanSetupTasks(current)
    own_view(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.table.rowCount() == 1 and dialog.action.isEnabled()
    assert dialog.tasks[0].status == {"capital": "ready", "waiting": "waiting_for_funding"}.get(kind, kind)
    assert dialog.details.text() and dialog.table.item(0, 2).text()
    assert "origination" in dialog.action.text() if kind == "capital" else True
    assert "prerequisite" in dialog.action.text() if kind == "blocked" else True
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture(f"loan-queue-{kind}", dialog)
    dialog.reject()
    assert path.read_bytes() == before


def test_cancelled_batch_preserves_completed_import_and_links_its_loan_setup(
    qtbot, qapp, own_view, tmp_path, journey_artifacts
):
    path = tmp_path / "setup.db"
    source, _ = setup_profile(path, bank=False)
    current = workspace(path, tmp_path)
    result = BatchImportResult(
        (
            BatchFileResult(Path("public-loan.pdf"), "imported", source),
            BatchFileResult(Path("later.pdf"), "cancelled"),
        ),
        True,
    )
    dialog = BatchImportReport(result, workspace=current)
    own_view(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.loan_setup_action.isVisible() and "(1)" in dialog.loan_setup_action.text()
    assert "imports are saved" in dialog.loan_setup_notice.text()
    JourneyArtifacts(journey_artifacts, qapp, (780, 480)).capture("batch-loan-handoff", dialog)
    qtbot.mouseClick(dialog.loan_setup_action, Qt.LeftButton)
    assert dialog.review_loan_setups and current.source_ids() == (source,)


def test_posting_removes_task_and_withdrawal_restores_it(qtbot, own_view, tmp_path):
    path = tmp_path / "setup.db"
    _, bank = setup_profile(path)
    current = workspace(path, tmp_path)
    dialog = LoanSetupTasks(current)
    own_view(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    task_id = dialog.tasks[0].task_id
    with ProfileStore.open(path) as store:
        event = store.post_loan_setup_funding(preview(store, bank))
    dialog.refresh()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.table.rowCount() == 0 and not dialog.action.isEnabled()
    assert "No loan setup is waiting" in dialog.status.text()
    with ProfileStore.open(path) as store:
        store.withdraw_loan_setup_funding(event.event_id, expected_version=event.version, reason="Correct setup")
    dialog.refresh()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert dialog.tasks[0].task_id == task_id and dialog.action.isEnabled()
    dialog.reject()


def test_source_handoff_waits_for_inventory_then_reveals_selected_statement(qtbot, own_view, tmp_path, monkeypatch):
    from parsetrail.gui.workspace_window import WorkspaceWindow

    path = tmp_path / "setup.db"
    source, _ = setup_profile(path, bank=False)
    current = workspace(path, tmp_path)
    window = WorkspaceWindow(current)
    own_view(window)
    opened = []
    monkeypatch.setattr(window, "_review_document", lambda: opened.append(window._selected_source()))
    window._loan_task_source_requested(source)
    qtbot.waitUntil(lambda: opened == [source])
    assert window.navigation.currentRow() == window.REVIEW
    assert window._pending_loan_task_source is None
    window.close()


def test_scoped_queue_can_reveal_saved_setup_outside_the_batch(qtbot, own_view, tmp_path, journey_artifacts, qapp):
    path = tmp_path / "setup.db"
    setup_profile(path, bank=False)
    current = workspace(path, tmp_path)
    before = path.read_bytes()
    dialog = LoanSetupTasks(current, source_sha256s=())
    own_view(dialog)
    dialog.show()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert not dialog.tasks and dialog.scope.isVisible() and dialog.show_all.isEnabled()
    assert "for accounts in this import" in dialog.status.text()
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("import-account-scope", dialog)
    dialog.show_all.click()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert len(dialog.tasks) == 1 and dialog.tasks[0].kind == "funding_setup"
    assert not dialog.scope.isVisible() and not dialog.show_all.isVisible()
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("all-outstanding-loan-setup", dialog)
    dialog.reject()
    assert path.read_bytes() == before


def test_saved_wells_setup_remains_discoverable_after_batch_results_close(own_view, tmp_path):
    from parsetrail.gui.workspace_window import WorkspaceWindow

    from .test_document_browser import wait_for_inventory

    path = tmp_path / "setup.db"
    setup_profile(path, bank=False)
    window = WorkspaceWindow(workspace(path, tmp_path))
    own_view(window)
    window.show()
    wait_for_inventory(window)
    assert window.outstanding_loan_setup_button.isVisible()
    assert window.outstanding_loan_setup_button.isEnabled()
    assert window.sources.documents_model.rows[0].pending_loan_setups == 1
    window.close()


@pytest.mark.parametrize("operation", ["cancel", "post", "post_withdraw"])
def test_return_from_setup_refreshes_only_after_profile_change(qtbot, own_view, tmp_path, monkeypatch, operation):
    from parsetrail.gui.loan_funding_review import LoanFundingReview
    from PySide6.QtWidgets import QDialog

    path = tmp_path / "return.db"
    _, bank = setup_profile(path)
    current = workspace(path, tmp_path)
    dialog = own_view(LoanSetupTasks(current))
    dialog.show()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    initial = dialog.tasks
    changed, refreshed = [], []
    dialog.changed.connect(lambda: changed.append(True))
    original_refresh = dialog.refresh

    def refresh():
        refreshed.append(True)
        original_refresh()

    def inspect(child):
        qtbot.waitUntil(lambda: not child.jobs.pending)
        if operation != "cancel":
            # A real committed change on another connection must also refresh;
            # the presentation hint does not rely on a child success flag.
            with ProfileStore.open(path) as store:
                event = store.post_loan_setup_funding(preview(store, bank))
                if operation == "post_withdraw":
                    store.withdraw_loan_setup_funding(
                        event.event_id, expected_version=event.version, reason="Correct synthetic funding"
                    )
        child.reject()
        return QDialog.Rejected

    monkeypatch.setattr(dialog, "refresh", refresh)
    monkeypatch.setattr(LoanFundingReview, "exec", inspect)
    dialog._review()
    qtbot.waitUntil(lambda: not dialog.jobs.pending)
    assert changed == refreshed == ([] if operation == "cancel" else [True])
    assert dialog.tasks == (() if operation == "post" else initial)
    with ProfileStore.open(path, read_only=True) as store:
        events = store.origination_snapshot().events
        assert len(events) == int(operation != "cancel")
        if events:
            assert events[0].status == ("active" if operation == "post" else "withdrawn")
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (
            {"cancel": 0, "post": 2, "post_withdraw": 4}[operation],
        )

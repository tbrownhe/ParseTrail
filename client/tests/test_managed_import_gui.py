"""Managed import controls use real preferences and cancellable file workers."""

import gc
import threading
from dataclasses import replace
from threading import Event

import pytest
from parsetrail.core import import_settings as import_settings
from parsetrail.core import managed_originals as managed
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import BatchFileResult, BatchImportResult
from parsetrail.gui.batch_import import BatchImportReport, ImportProgress
from parsetrail.gui.import_account_review import ImportAccountReview
from parsetrail.gui.managed_import import FolderImportDialog, OriginalsFolderDialog
from parsetrail.gui.profile_jobs import _JOBS, _SERVICES
from parsetrail.gui.workspace_help import GettingStarted
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QThread
from PySide6.QtWidgets import QDialog, QDialogButtonBox
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_account_import_helpers import confirm_new_import
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, close_dialog, enter_text
from .test_document_browser import wait_for_inventory
from .test_workspace_window import SOURCE, _workspace


@pytest.mark.parametrize("size", [(900, 672), (1050, 700)])
def test_originals_settings_future_only_copyable_long_path_save_reset_cancel(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace = _workspace(tmp_path)
    original = tmp_path / "unimported.csv"
    original.write_bytes(b"Public synthetic unimported source")
    profile_before = workspace.profile_path.read_bytes()
    custom = (
        tmp_path
        / "Public synthetic archive with a long recognizable account holder independent directory"
        / "Originals"
    )
    dialog = OriginalsFolderDialog(workspace)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    enter_text(qtbot, dialog.path, custom)
    assert dialog.save_button.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-originals-future-only-copyable-path", dialog)
    qtbot.mouseClick(dialog.save_button, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.result() == QDialog.Accepted
    assert workspace.managed_originals_path() == custom
    assert original.read_bytes() == b"Public synthetic unimported source"
    assert not custom.exists() and workspace.profile_path.read_bytes() == profile_before
    qtbot.waitUntil(lambda: not _SERVICES, timeout=15000)
    canceled = OriginalsFolderDialog(workspace)
    qtbot.addWidget(canceled)
    canceled.show()
    wait_for_jobs(canceled)
    qtbot.mouseClick(canceled.reset, Qt.LeftButton)
    assert canceled.path.text() == str(workspace.profile_path.parent / "Originals")
    canceled.reject()
    assert workspace.managed_originals_path() == custom
    qtbot.waitUntil(lambda: not _SERVICES, timeout=15000)
    reset = OriginalsFolderDialog(workspace)
    qtbot.addWidget(reset)
    reset.show()
    wait_for_jobs(reset)
    qtbot.mouseClick(reset.reset, Qt.LeftButton)
    qtbot.mouseClick(reset.save_button, Qt.LeftButton)
    wait_for_jobs(reset)
    assert workspace.import_settings().managed_originals_directory is None
    assert workspace.managed_originals_path() == workspace.profile_path.parent / "Originals"
    assert workspace.profile_path.read_bytes() == profile_before and gc.isenabled()


@pytest.mark.parametrize("recursive", [True, False])
def test_folder_dialog_scans_real_snapshot_off_gui_thread_and_keeps_inputs_unchanged(
    qtbot, tmp_path, monkeypatch, recursive
):
    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    (root / "deeper").mkdir(parents=True)
    (root / "one.csv").write_bytes(b"public one")
    (root / "deeper" / "two.PDF").write_bytes(b"public two")
    (root / "unrelated.txt").write_text("untouched")
    original = managed.discover_imports
    thread = threading.get_ident()
    worker_threads = []

    def discover(*args, **kwargs):
        worker_threads.append(threading.get_ident())
        assert threading.get_ident() != thread
        return original(*args, **kwargs)

    monkeypatch.setattr(managed, "discover_imports", discover)
    dialog = FolderImportDialog(workspace)
    qtbot.addWidget(dialog)
    dialog.show()
    enter_text(qtbot, dialog.root, root)
    if not recursive:
        qtbot.mouseClick(dialog.recursive, Qt.LeftButton, pos=QPoint(8, dialog.recursive.height() // 2))
    assert dialog.destination.isReadOnly()
    qtbot.mouseClick(dialog.import_button, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.result() == QDialog.Accepted, (dialog.status.text(), dialog.issues.toPlainText())
    assert (
        dialog.discovery.paths == tuple(sorted((root / "one.csv", root / "deeper" / "two.PDF")))
        if recursive
        else dialog.discovery.paths == (root / "one.csv",)
    )
    assert worker_threads and all(value != thread for value in worker_threads)
    assert (root / "one.csv").read_bytes() == b"public one" and (
        root / "deeper" / "two.PDF"
    ).read_bytes() == b"public two"
    assert workspace.import_settings().include_import_subfolders == recursive
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.source_ids() == ()
    qtbot.waitUntil(lambda: not _JOBS, timeout=15000)
    qtbot.waitUntil(lambda: not _SERVICES, timeout=15000)
    qtbot.waitUntil(lambda: not _SERVICES, timeout=15000)
    assert gc.isenabled()


def test_folder_scan_cancel_waits_worker_termination_and_reports_incomplete_scope(qtbot, tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    root.mkdir()
    (root / "one.csv").write_bytes(b"public one")
    started, release, ended = Event(), Event(), Event()
    original = managed.discover_imports

    def slow(path, *args, cancelled=None, **kwargs):
        started.set()
        while not release.wait(0.01):
            if cancelled():
                break
        result = original(path, *args, cancelled=cancelled, **kwargs)
        ended.set()
        return result

    monkeypatch.setattr(managed, "discover_imports", slow)
    dialog = FolderImportDialog(workspace)
    qtbot.addWidget(dialog)
    dialog.show()
    enter_text(qtbot, dialog.root, root)
    qtbot.mouseClick(dialog.import_button, Qt.LeftButton)
    qtbot.waitUntil(started.is_set, timeout=15000)
    qtbot.mouseClick(dialog.buttons.button(QDialogButtonBox.Cancel), Qt.LeftButton)
    assert "Stopping scan" in dialog.status.text()
    qtbot.waitUntil(lambda: not dialog.jobs.pending, timeout=15000)
    assert ended.is_set() and dialog.result() == QDialog.Rejected
    assert (root / "one.csv").read_bytes() == b"public one"
    qtbot.waitUntil(lambda: not _JOBS, timeout=15000)

    def incomplete(path, *args, **kwargs):
        result = original(path, *args, **kwargs)
        return replace(result, issues=(managed.DiscoveryIssue(root / "locked", "synthetic_permission_denied"),))

    monkeypatch.setattr(managed, "discover_imports", incomplete)
    issue = FolderImportDialog(workspace)
    qtbot.addWidget(issue)
    issue.show()
    enter_text(qtbot, issue.root, root)
    qtbot.mouseClick(issue.import_button, Qt.LeftButton)
    wait_for_jobs(issue)
    assert issue.isVisible() and issue.issues.isVisible() and "Scope is incomplete" in issue.status.text()
    assert "synthetic_permission_denied" in issue.issues.toPlainText()
    assert issue.import_button.text() == "Import 1 found files"
    qtbot.mouseClick(issue.import_button, Qt.LeftButton)
    assert issue.result() == QDialog.Accepted and len(issue.discovery.issues) == 1


@pytest.mark.parametrize("size", [(900, 672), (1050, 700)])
def test_actual_folder_import_new_duplicate_unsupported_and_same_store(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace = _workspace(tmp_path)
    intake = tmp_path / "Intake with a long public synthetic folder name"
    (intake / "Nested").mkdir(parents=True)
    first = intake / "a-new.csv"
    duplicate = intake / "Nested" / "same-bytes.csv"
    refused = intake / "z-unsupported.csv"
    ignored = intake / "leave-this-note.txt"
    first.write_bytes(SOURCE)
    duplicate.write_bytes(SOURCE)
    refused.write_bytes(b"Unsupported,Columns\npublic,synthetic\n")
    ignored.write_text("Unsupported files stay untouched")
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-documents-explains-managed-moves", window)
    modals = ModalSteps(qtbot)
    outcomes = []

    def scope(dialog):
        assert dialog.recursive.isChecked()
        enter_text(qtbot, dialog.root, intake)
        assert dialog.destination.text() == str(workspace.managed_originals_path())
        artifacts.capture("02-folder-scope-with-recursive-choice", dialog)
        qtbot.mouseClick(dialog.import_button, Qt.LeftButton)

    def report(dialog):
        outcomes.extend(dialog.files.item(i).text() for i in range(dialog.files.count()))
        statuses = outcomes
        assert sum("imported" in label and "already" not in label for label in statuses) == 1
        assert sum("already imported" in label for label in statuses) == 1
        assert sum("failed" in label for label in statuses) == 1
        assert any("original moved" in label for label in statuses)
        assert any("duplicate removed" in label for label in statuses)
        artifacts.capture("03-saved-and-filesystem-outcomes-separated", dialog)
        for index in range(dialog.files.count()):
            dialog.files.setCurrentRow(index)
            org = dialog.files.currentItem().data(Qt.UserRole + 3)
            if org is not None:
                assert dialog.destination_path.text() == str(org.destination)
        failed = next(index for index in range(dialog.files.count()) if "failed" in dialog.files.item(index).text())
        dialog.files.setCurrentRow(failed)
        assert dialog.selected_path.text() == str(refused)
        assert "does not match an installed statement format" in dialog.recovery_guidance.text()
        artifacts.capture("03b-failed-intake-path-and-recovery-selected", dialog)
        close_dialog(qtbot, dialog)

    modals.arm(
        (FolderImportDialog, scope),
        (ImportAccountReview, lambda dialog: confirm_new_import(qtbot, dialog)),
        (BatchImportReport, report),
    )
    qtbot.mouseClick(window.import_folder_button, Qt.LeftButton)
    modals.finish()
    qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
    wait_for_inventory(window)
    assert not first.exists() and not duplicate.exists() and not (intake / "Nested").exists()
    assert (
        refused.read_bytes() == b"Unsupported,Columns\npublic,synthetic\n"
        and ignored.read_text() == "Unsupported files stay untouched"
    )
    managed_files = list(workspace.managed_originals_path().rglob("*.csv"))
    assert len(managed_files) == 1 and managed_files[0].read_bytes() == SOURCE
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.source_ids()) == 1 and len(store.financial_accounts()) == 1
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0
    # The canonical retained file remains valid input, never self-deleted.
    same = []

    def retained_report(dialog):
        same.extend(dialog.files.item(i).text() for i in range(dialog.files.count()))
        assert len(same) == 1 and "retained in place" in same[0]
        artifacts.capture("04-same-store-input-keeps-canonical-file", dialog)
        close_dialog(qtbot, dialog)

    modals.arm((BatchImportReport, retained_report))
    window.start_batch_import((managed_files[0], managed_files[0]))
    modals.finish()
    qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
    assert managed_files[0].read_bytes() == SOURCE
    wait_for_inventory(window)
    assert window.close() and gc.isenabled()


@pytest.mark.parametrize("size", [(900, 672), (1050, 700)])
@pytest.mark.parametrize("batch", [False, True], ids=["single", "batch"])
def test_saved_original_pending_is_visible_and_retry_does_not_reimport(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size, batch
):
    workspace = _workspace(tmp_path)
    source = tmp_path / "source.csv"
    source.write_bytes(SOURCE)
    original = managed.ManagedOriginals.organize
    failures = []

    def fail_once(*args, **kwargs):
        if not failures:
            failures.append(True)
            raise OSError("synthetic_filing_permission_failure")
        return original(*args, **kwargs)

    monkeypatch.setattr(managed.ManagedOriginals, "organize", fail_once)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    modals = ModalSteps(qtbot)
    steps = [(ImportAccountReview, lambda dialog: confirm_new_import(qtbot, dialog))]
    if batch:

        def pending_report(dialog):
            assert "original organization pending" in dialog.files.item(0).text()
            assert dialog.selected_path.text() == str(source)
            assert "Use Import files" in dialog.recovery_guidance.text()
            artifacts.capture("00b-batch-pending-intake-path-and-recovery", dialog)
            close_dialog(qtbot, dialog)

        steps.append((BatchImportReport, pending_report))
    modals.arm(*steps)
    window.start_batch_import((source,)) if batch else window.start_import(source)
    modals.finish()
    qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
    wait_for_inventory(window)
    assert "no new source saved" not in window.status.text()
    assert window.pending_originals_panel.isVisible()
    assert window.pending_original_path.text() == str(source) and window.pending_original_path.isReadOnly()
    assert source.read_bytes() == SOURCE
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.source_ids()) == 1 and len(store.financial_accounts()) == 1
    artifacts.capture("01-source-saved-original-organization-pending", window)
    window.start_import(source)
    qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
    wait_for_inventory(window)
    assert "already saved" in window.status.text() and "Original moved" in window.status.text()
    assert not source.exists()
    assert not window.pending_originals_panel.isVisible()
    assert [path.read_bytes() for path in workspace.managed_originals_path().rglob("*.csv")] == [SOURCE]
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.source_ids()) == 1 and len(store.financial_accounts()) == 1
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0
    artifacts.capture("02-retry-files-original-without-reimporting", window)
    assert window.close() and gc.isenabled()


def test_cancel_remaining_waits_confirmed_current_filing_and_leaves_next_input(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts
):
    workspace = _workspace(tmp_path)
    first, second = tmp_path / "first.csv", tmp_path / "second.csv"
    first.write_bytes(SOURCE)
    second.write_bytes(SOURCE.replace(b"Coffee", b"Tea"))
    entered, release = Event(), Event()
    original = managed.ManagedOriginals.organize

    def paused(organizer, path, *args, **kwargs):
        if path == first:
            entered.set()
            assert release.wait(15)
        return original(organizer, path, *args, **kwargs)

    monkeypatch.setattr(managed.ManagedOriginals, "organize", paused)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    wait_for_inventory(window)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    modals = ModalSteps(qtbot)
    results = []

    def result(dialog):
        results.extend(dialog.files.item(i).text() for i in range(dialog.files.count()))
        assert "imported" in results[0] and "not attempted" in results[1]
        artifacts.capture("02-cancelled-batch-retains-confirmed-save", dialog)
        close_dialog(qtbot, dialog)

    modals.arm((ImportAccountReview, lambda dialog: confirm_new_import(qtbot, dialog)))
    try:
        window.start_batch_import((first, second))
        modals.finish()
        qtbot.waitUntil(lambda: entered.is_set() and window.progress.isVisible(), timeout=15000)
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert len(store.source_ids()) == 1
        worker = window.import_worker
        qtbot.mouseClick(window.progress.cancel_button, Qt.LeftButton)
        assert window.import_worker is worker and worker.isRunning()
        assert "Waiting for the current operation to stop safely" in window.progress.phase.text()
        artifacts.capture("01-cancel-waits-for-confirmed-current-file", window.progress)
        modals.arm((BatchImportReport, result))
        release.set()
        modals.finish()
        qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
        wait_for_inventory(window)
        assert not first.exists() and second.read_bytes() == SOURCE.replace(b"Coffee", b"Tea")
        assert len(list(workspace.managed_originals_path().rglob("*.csv"))) == 1
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert (
                len(store.source_ids()) == 1
                and store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0
            )
        assert window.close() and gc.isenabled()
    finally:
        release.set()
        if window.import_worker is not None:
            window._cancel_import()
            qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)


def test_sidecar_io_is_off_gui_and_stale_settings_save_retains_proposal_without_overwrite(qtbot, tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    original_load = import_settings.load_import_settings
    main = threading.get_ident()
    threads = []

    def load(path):
        threads.append(threading.get_ident())
        assert threading.get_ident() != main
        return original_load(path)

    monkeypatch.setattr(import_settings, "load_import_settings", load)
    dialog = OriginalsFolderDialog(workspace)
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)
    proposal = tmp_path / "Proposed originals"
    enter_text(qtbot, dialog.path, proposal)
    external = tmp_path / "Changed by another workspace"
    failures = []

    def write_external():
        try:
            import_settings.save_import_settings(
                workspace.import_settings_path, import_settings.ManagedImportSettings(str(external))
            )
        except BaseException as error:
            failures.append(error)

    writer = threading.Thread(target=write_external)
    writer.start()
    writer.join(5)
    assert not writer.is_alive() and not failures
    qtbot.mouseClick(dialog.save_button, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.result() != QDialog.Accepted and dialog.reload.isVisible()
    assert dialog.path.text() == str(proposal) and not dialog.path.isEnabled()
    assert original_load(workspace.import_settings_path).settings.managed_originals_directory == str(external)
    qtbot.mouseClick(dialog.reload, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.path.text() == str(external) and dialog.path.isEnabled()
    assert threads and all(thread != main for thread in threads)
    dialog.reject()


def test_new_import_windows_dispose_on_gui_thread_with_normal_gc_and_no_jobs(qtbot, qapp, tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    main = threading.get_ident()
    original_load = import_settings.load_import_settings
    loads = []

    def load(path):
        loads.append(threading.get_ident())
        assert threading.get_ident() != main
        return original_load(path)

    monkeypatch.setattr(import_settings, "load_import_settings", load)
    owned = []
    destroyed = []
    try:
        window = WorkspaceWindow(workspace)
        owned.append(window)
        window.show()
        wait_for_inventory(window)
        qtbot.waitUntil(lambda: not window.import_settings_jobs.pending, timeout=15000)
        assert window.import_button.isEnabled()
        settings = OriginalsFolderDialog(workspace, window)
        owned.append(settings)
        settings.show()
        wait_for_jobs(settings)
        settings.reject()
        folder = FolderImportDialog(workspace, window)
        owned.append(folder)
        folder.show()
        wait_for_jobs(folder)
        root = tmp_path / "empty"
        root.mkdir()
        enter_text(qtbot, folder.root, root)
        qtbot.keyClick(folder.root, Qt.Key_Tab)
        assert qapp.focusWidget() is folder.browse
        qtbot.keyClick(folder.browse, Qt.Key_Tab)
        assert qapp.focusWidget() is folder.recursive
        qtbot.keyClick(folder.recursive, Qt.Key_Tab)
        assert qapp.focusWidget() is folder.destination
        qtbot.keyClick(folder.destination, Qt.Key_Tab)
        assert qapp.focusWidget() is folder.import_button
        folder.reject()
        assert loads and all(thread != main for thread in loads)
        for widget in owned:
            widget.destroyed.connect(
                lambda: destroyed.append(QThread.currentThread() == qapp.thread()), Qt.DirectConnection
            )
        assert window.close()
        qtbot.waitUntil(lambda: not _JOBS and not _SERVICES, timeout=15000)
        for widget in reversed(owned):
            widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert all(not isValid(widget) for widget in owned)
        assert destroyed == [True, True, True] and gc.isenabled()
    finally:
        for widget in reversed(owned):
            if isValid(widget):
                widget.close()
                widget.deleteLater()


def test_unconfirmed_batch_outcome_is_not_presented_as_definite_failed_import(qtbot, tmp_path):
    source = tmp_path / "Unconfirmed.csv"
    item = BatchFileResult(source, "failed", error_code="import_outcome_unconfirmed")
    report = BatchImportReport(BatchImportResult((item,), False))
    qtbot.addWidget(report)
    report.show()
    assert "saved outcome unconfirmed" in report.files.item(0).text()
    assert "Reload the profile and retry" in report.recovery_guidance.text()
    assert "no new source saved" not in report.recovery_guidance.text().lower()
    progress = ImportProgress((source,))
    qtbot.addWidget(progress)
    progress.update_outcomes((item,))
    assert "0 failed" in progress.outcomes.text() and "1 saved outcome unconfirmed" in progress.outcomes.text()
    progress.finish()
    report.close()


@pytest.mark.parametrize("size", [(900, 672), (1050, 700)])
def test_first_import_guide_waits_known_destination_and_recovers_read_failure(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    workspace = _workspace(tmp_path)
    preferences_before = workspace.preferences_paths.profile.read_bytes()
    profile_before = workspace.profile_path.read_bytes()
    entered, release = Event(), Event()
    attempts = []
    load = import_settings.load_import_settings

    def transient(path):
        attempts.append(True)
        if len(attempts) == 1:
            entered.set()
            assert release.wait(10)
            raise ValueError("synthetic_import_settings_read_failure")
        return load(path)

    monkeypatch.setattr(import_settings, "load_import_settings", transient)
    guide = GettingStarted(workspace, first_import=True)
    qtbot.addWidget(guide)
    guide.resize(min(760, size[0] - 40), min(650, size[1] - 40))
    guide.show()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    try:
        qtbot.waitUntil(entered.is_set, timeout=15000)
        guide.loan_payments.setChecked(not guide.loan_payments.isChecked())
        assert not guide.save.isEnabled() and guide._managed_destination is None
        guide._save()  # The handler also refuses consent before a known root.
        assert guide.result() != QDialog.Accepted
        assert workspace.preferences_paths.profile.read_bytes() == preferences_before
        artifacts.capture("01-guide-waits-for-destination-check", guide)
        release.set()
        qtbot.waitUntil(lambda: not guide.import_settings_jobs.pending, timeout=15000)
        assert guide.retry_import_settings.isVisible() and not guide.save.isEnabled()
        assert "could not be checked" in guide.status.text()
        artifacts.capture("02-guide-destination-error-with-explicit-retry", guide)
        qtbot.mouseClick(guide.retry_import_settings, Qt.LeftButton)
        qtbot.waitUntil(lambda: not guide.import_settings_jobs.pending, timeout=15000)
        assert guide.save.isEnabled()
        assert guide.import_destination.text() == str(workspace.profile_path.parent / "Originals")
        assert guide._managed_destination == workspace.profile_path.parent / "Originals"
        artifacts.capture("03-guide-known-destination-before-consent", guide)
        qtbot.mouseClick(guide.save, Qt.LeftButton)
        assert guide.result() == QDialog.Accepted
        assert workspace.profile_path.read_bytes() == profile_before
        assert not (workspace.profile_path.parent / "Originals").exists()
    finally:
        release.set()
        guide.reject()


def test_native_pdf_preview_releases_consumers_before_filing_and_embedded_reopens(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts
):
    import json

    from parsetrail.gui.document_viewer import DocumentView

    from .test_import_account_review import group
    from .test_occu_batch_import import occu_workspace
    from .test_occu_batch_import_dialog import create

    workspace, paths = occu_workspace(tmp_path, count=1)
    source = paths[0]
    original_bytes = source.read_bytes()
    workspace.save_import_options(
        loan_payments=False, statement_values=False, expected_preferences=workspace.preferences(), introduce=True
    )
    released = Event()
    target = []
    destruction = []
    filing = []
    main = threading.get_ident()
    release_memory = DocumentView._release_memory
    organize = managed.ManagedOriginals.organize

    def release_view(viewer):
        already_closed = viewer._closed
        consumers = (viewer.pdf_view, viewer.search_model, viewer._auto_search_model)
        release_memory(viewer)
        if target and id(viewer) == target[0] and not already_closed:
            assert threading.get_ident() == main
            assert viewer._closed and viewer._saved is None
            assert all(consumer is not None and not isValid(consumer) for consumer in consumers)
            assert viewer.pdf_view is viewer.search_model is viewer._auto_search_model is None
            assert not viewer.pdf_buffer.isOpen() and viewer.pdf_buffer.data().isEmpty()
            assert viewer.pdf_document.pageCount() == 0
            released.set()

    def file_original(organizer, path, *args, **kwargs):
        assert released.is_set(), "The real PDF preview must release consumers before filing begins"
        result = organize(organizer, path, *args, **kwargs)
        filing.append(result)
        return result

    monkeypatch.setattr(DocumentView, "_release_memory", release_view)
    monkeypatch.setattr(managed.ManagedOriginals, "organize", file_original)
    window = WorkspaceWindow(workspace)
    window.resize(1050, 700)
    window.show()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    try:
        wait_for_inventory(window)
        qtbot.waitUntil(lambda: not window.import_settings_jobs.pending, timeout=15000)
        window.start_import(source)
        qtbot.waitUntil(lambda: window.import_preview is not None and window.import_preview.isVisible(), timeout=20000)
        preview = window.import_preview
        qtbot.waitUntil(
            lambda: (
                preview._original_open is not None
                and preview._original_open.viewer is not None
                and preview._original_open.viewer.ready
            ),
            timeout=15000,
        )
        viewer = preview._original_open.viewer
        assert viewer.pdf_document.pageCount() > 0 and viewer.pdf_buffer.isOpen()
        target.append(id(viewer))
        viewer.pdf_document.destroyed.connect(
            lambda: destruction.append(threading.get_ident() == main), Qt.DirectConnection
        )
        artifacts.capture("01-real-pdf-intake-preview-before-import", preview)
        create(qtbot, preview, "Public savings", "savings")
        group(qtbot, preview, 1)
        create(qtbot, preview, "Public checking", "checking")
        qtbot.mouseClick(preview.next_button, Qt.LeftButton)
        artifacts.capture("02-real-pdf-confirmed-account-assignment", preview)
        qtbot.mouseClick(preview.import_button, Qt.LeftButton)
        assert released.is_set()
        qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
        wait_for_inventory(window)
        assert len(filing) == 1 and filing[0].status == "moved"
        assert not source.exists() and filing[0].destination.read_bytes() == original_bytes
        browser = window.documents_browser
        qtbot.waitUntil(
            lambda: (
                browser._operation is not None
                and browser._operation.viewer is not None
                and browser._operation.viewer.ready
            ),
            timeout=15000,
        )
        embedded = browser._operation.viewer
        assert not browser._operation._selected and embedded.pdf_document.pageCount() > 0
        assert embedded._saved.source == original_bytes
        artifacts.capture("03-embedded-original-renders-after-intake-moved", window)
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert len(store.source_ids()) == 1 and len(store.financial_accounts()) == 2
            assert store.load_import(store.source_ids()[0]).source == original_bytes
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0
        assert window.close()
        qtbot.waitUntil(lambda: not _JOBS and not _SERVICES, timeout=15000)
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(window) and not isValid(viewer) and not isValid(embedded)
        assert destruction == [True] and gc.isenabled()
        (artifacts.directory / "pdf-cleanup.json").write_text(
            json.dumps(
                {
                    "gui_thread_pdf_destruction": destruction,
                    "gc_enabled": True,
                    "jobs": len(_JOBS),
                    "services": len(_SERVICES),
                    "intake_removed": not source.exists(),
                    "organization": filing[0].status,
                    "embedded_source_exact": True,
                }
            ),
            encoding="utf-8",
        )
    finally:
        if isValid(window):
            if window.import_worker is not None:
                window._cancel_import()
                qtbot.waitUntil(lambda: window.import_worker is None, timeout=20000)
            window.close()
            window.deleteLater()

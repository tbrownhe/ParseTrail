"""Combined native/modal/import cleanup through actual interpreter exit."""

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest


@pytest.mark.parametrize("pending_shutdown", [False, True], ids=["fully-closed", "pending-read-without-app-exec"])
def test_modal_import_evidence_and_report_combined_raw_exit(qapp, tmp_path, pending_shutdown):
    script = textwrap.dedent(
        """
        import faulthandler
        import gc
        import json
        import sys
        import threading
        import time
        from pathlib import Path
        from PySide6.QtCore import QCoreApplication, QEvent, Qt, QTimer
        from PySide6.QtWidgets import QApplication, QDialog, QWidget
        from shiboken6 import isValid
        from parsetrail.core.v2_profile_commands import ExternalCommand, PreferencesCommand, StoreCommand
        from parsetrail.core.v2_profile_store import V2ProfileStore
        from parsetrail.gui.v2_batch_import import V2BatchImportWorker
        from parsetrail.gui.v2_evidence_preview import V2EvidencePreview
        from parsetrail.gui.v2_gui_lifetime import exec_disposable
        from parsetrail.gui.v2_profile_jobs import ProfileJobs, _JOBS, _SERVICES, finish_profile_jobs
        from parsetrail.gui.v2_profile_request import run_file_request, run_profile_request
        from parsetrail.gui.v2_reviewed_reports import V2ReviewedReportsDialog
        from parsetrail.gui.v2_source_account_review import V2SourceAccountReview
        from tests.test_v2_occu_batch_import import occu_workspace, choose_occu

        faulthandler.enable()
        faulthandler.dump_traceback_later(25, exit=True)
        assert gc.isenabled()
        directory, marker = map(Path, sys.argv[1:3])
        pending_shutdown = sys.argv[3] == 'True'
        directory.mkdir()
        app = QApplication([])
        app.setQuitOnLastWindowClosed(False)
        gui_thread = threading.get_ident()
        workspace, paths = occu_workspace(directory)
        owner = QWidget()
        owner.workspace = workspace
        owner.jobs = ProfileJobs(owner, workspace.profile_path, preferences_path=workspace.preferences_path)
        watched, destroyed = [], []

        def watch(obj, label):
            watched.append(obj)
            obj.destroyed.connect(lambda: destroyed.append((label, threading.get_ident())), Qt.DirectConnection)

        def wait(predicate):
            deadline = time.monotonic() + 15
            while not predicate() and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(0.003)
            assert predicate(), 'Synthetic combined workflow did not settle'

        watch(owner, 'owner')
        created = directory / 'separate-created-profile.db'
        run_file_request(owner, created, ExternalCommand('create_profile', (created,)), title='Creating separate synthetic profile')
        assert created.is_file() and created.resolve() not in _SERVICES
        run_profile_request(owner, workspace.profile_path, StoreCommand('category_accounts'))
        preferences = run_profile_request(owner, workspace.profile_path, PreferencesCommand())
        preference_saved = run_profile_request(owner, workspace.profile_path,
            PreferencesCommand('patch', {'show_original_for_new_accounts': False}, preferences.file_fingerprint),
            write=True, return_outcome=True)
        assert preference_saved.committed and preference_saved.current
        worker = V2BatchImportWorker(workspace, paths, owner, service=owner.jobs.service)
        watch(worker, 'import-worker')
        worker.import_review_requested.connect(lambda request: request.finish(choose_occu(request.path, request.review)))
        worker.start()
        wait(lambda: not worker.isRunning())
        assert worker.wait(1000)
        assert worker.error is None, str(worker.error)
        assert len(worker.result.files) == 2 and all(item.status == 'imported' for item in worker.result.files)
        source = worker.result.files[0].source_sha256
        run_profile_request(owner, workspace.profile_path, StoreCommand('category_accounts'))
        outcome = run_profile_request(owner, workspace.profile_path,
                                      StoreCommand('add_category_account', ('expense:combined', 'Combined check', 'expense')),
                                      write=True, return_outcome=True)
        assert outcome.committed
        saved = run_profile_request(owner, workspace.profile_path, StoreCommand('load_import', (source,)))
        evidence = V2EvidencePreview(saved, owner)
        watch(evidence, 'evidence')
        QTimer.singleShot(0, evidence, lambda: evidence.done(QDialog.Accepted))
        exec_disposable(evidence)
        del saved
        reports = V2ReviewedReportsDialog(workspace.profile_path, owner)
        watch(reports, 'reports')
        wait(lambda: not reports.reports_pending)
        assert reports.report_error is None
        bindings = V2SourceAccountReview(workspace, source, owner)
        watch(bindings, 'bindings')
        wait(lambda: not bindings.jobs.pending)
        assert bindings.bindings
        assert bindings.close()
        assert reports.shutdown()
        reports.deleteLater()
        worker.deleteLater()
        finish_profile_jobs()
        owner.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        gc.collect()
        assert gc.isenabled() and not _JOBS and not _SERVICES
        assert all(not isValid(obj) for obj in watched)
        assert len(destroyed) == len(watched)
        assert all(thread_id == gui_thread for _label, thread_id in destroyed)

        if pending_shutdown:
            started = threading.Event()
            read = V2ProfileStore.category_accounts
            close = V2ProfileStore.__exit__

            def delayed(store):
                started.set()
                time.sleep(0.2)
                return read(store)

            def closed(store, *args):
                close(store, *args)
                marker.write_text('service-closed')

            V2ProfileStore.category_accounts = delayed
            V2ProfileStore.__exit__ = closed
            tail = ProfileJobs(None, workspace.profile_path, preferences_path=workspace.preferences_path)
            tail.submit('tail', StoreCommand('category_accounts'))
            wait(started.is_set)
            tail.close()
            assert _JOBS
        print(json.dumps({'platform': app.platformName(), 'normal_gc': gc.isenabled(), 'imports': 2,
                          'destroyed_on_gui': len(destroyed), 'pending_shutdown': pending_shutdown}), flush=True)
        faulthandler.cancel_dump_traceback_later()
        # No application exec()/quit(): the real pre-join shutdown must drain.
        """
    )
    root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join((str(root), str(root / "client/src"), str(root / "client")))
    environment["QT_QPA_PLATFORM"] = qapp.platformName()
    marker = tmp_path / "service-closed.txt"
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "fresh"), str(marker), str(pending_shutdown)],
        env=environment,
        capture_output=True,
        text=True,
        timeout=35,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    outcome = json.loads(result.stdout)
    assert outcome == {
        "platform": qapp.platformName(),
        "normal_gc": True,
        "imports": 2,
        "destroyed_on_gui": 5,
        "pending_shutdown": pending_shutdown,
    }
    assert marker.exists() is pending_shutdown

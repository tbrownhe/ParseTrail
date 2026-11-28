"""Opening one original reuses admission even after many public imports."""

import gc
import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path
from threading import Thread

import pytest
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtTest import QTest
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts
from .test_v2_account_documents_browser import close_window, select_account
from .test_v2_document_browser import wait_for_inventory
from .test_v2_occu_batch_import import choose_occu, occu_workspace
from .test_v2_statement_browser import loaded


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_many_imports_originals_reuse_admission_and_survive_another_import(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    assert gc.isenabled()
    workspace, paths = occu_workspace(tmp_path, count=24)
    seed_bytes = paths[0].read_bytes()
    imported = workspace.import_files(paths, review_import=choose_occu, preparation_workers=2)
    assert all(item.status == "imported" for item in imported.files)
    window = V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.resize(*size)
    window.show()
    wait_for_inventory(window)
    documents, accounts = window.documents_browser, window.account_documents_browser
    loaded(qtbot, documents)
    service = documents._original_jobs.service
    assert accounts._original_jobs.service is service
    read = V2ProfileStore.load_original
    details = []

    def selected_detail(store, source, **kwargs):
        details.append(source)
        return read(store, source, **kwargs)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Opening a selected original opened/audited the whole profile")

    monkeypatch.setattr(V2ProfileStore, "open", forbidden)
    monkeypatch.setattr(V2ProfileStore, "audit_profile", forbidden)
    monkeypatch.setattr(V2ProfileStore, "load_original", selected_detail)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    selected = imported.files[-1].source_sha256
    documents.table.select_source(selected)
    documents.sync_selection()
    loaded(qtbot, documents)
    assert details == [selected]
    QTest.qWait(200)  # Allow the native PDF page's asynchronous paint to settle.
    artifacts.capture("01-documents-selected-original-no-audit", window)
    documents._retry()
    loaded(qtbot, documents)
    assert details == [selected, selected]
    window.navigation.setCurrentRow(window.ACCOUNTS)
    select_account(window, "occu-checking")
    accounts.table.select_source(selected)
    accounts.sync_selection()
    loaded(qtbot, accounts)
    assert details == [selected] * 3
    QTest.qWait(200)
    artifacts.capture("02-accounts-selected-original-no-audit", window)
    before_import_viewer = accounts._operation.viewer

    extra = tmp_path / "one-more-statement.pdf"
    extra.write_bytes(seed_bytes + b"\n% another public synthetic export\n")
    result, errors = [], []

    def import_one():
        try:
            result.append(workspace.import_file(extra, review_import=choose_occu, service=service))
        except BaseException as error:
            errors.append(error)

    importer = Thread(target=import_one)
    importer.start()
    # Exercise preview cancellation/reopen while the same actor imports. This
    # must cancel only obsolete reads, never the confirmed source write.
    accounts._retry()
    qtbot.waitUntil(lambda: not importer.is_alive(), timeout=20000)
    importer.join()
    assert not errors and result[0].status == "imported"
    loaded(qtbot, accounts)
    assert accounts._operation.viewer._saved.source_sha256 == selected
    window.refresh(select_source=selected)
    wait_for_inventory(window)
    loaded(qtbot, accounts)
    assert window.sources.documents_model.rowCount() == 25
    assert accounts._original_jobs.service is service
    assert set(details) == {selected}
    close_window(window, qtbot)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()
    assert not isValid(before_import_viewer) and gc.isenabled()


@pytest.mark.parametrize("event_loop", [False, True])
def test_native_shutdown_during_actor_original_read_never_constructs_viewer(tmp_path, qapp, event_loop):
    script = textwrap.dedent(
        """
        import gc,json,sys,threading,time
        from pathlib import Path
        from PySide6.QtCore import QTimer
        from PySide6.QtWidgets import QApplication,QWidget
        from parsetrail.core.v2_profile_store import V2ProfileStore
        from parsetrail.gui.v2_profile_jobs import ProfileJobs
        from parsetrail.gui import v2_original_document as gui
        from tests.test_v2_document_viewer import saved_original
        app=QApplication([]); root=Path(sys.argv[1]); use_loop=sys.argv[2]=='True'
        profile=root/'profile.db'; saved=saved_original()
        with V2ProfileStore.create(profile) as store:
            store.import_source(saved.source,saved.definition,saved.evidence,suffix=saved.suffix)
        owner=QWidget(); jobs=ProfileJobs(owner,profile,preferences_path=root/'preferences.json')
        deadline=time.monotonic()+5
        while not jobs.service.ready.done() and time.monotonic()<deadline:
            app.processEvents();time.sleep(.005)
        jobs.service.ready.result()
        original=V2ProfileStore.load_original; started=threading.Event()
        def delayed(*args,**kwargs):
            started.set(); time.sleep(.4); return original(*args,**kwargs)
        V2ProfileStore.load_original=delayed
        def unexpected(*args,**kwargs):
            (root/'unexpected-viewer').write_text('constructed'); raise AssertionError('late viewer')
        gui.show_saved_document=unexpected
        operation=gui.open_original_document(profile,saved.evidence.source_sha256,owner)
        if use_loop:
            def quit_when_started():
                if started.is_set(): app.quit()
                else: QTimer.singleShot(5,quit_when_started)
            QTimer.singleShot(0,quit_when_started); app.exec()
        else:
            deadline=time.monotonic()+5
            while not started.is_set() and time.monotonic()<deadline:
                app.processEvents();time.sleep(.005)
            assert started.is_set()
            operation.cancel()
        assert gc.isenabled()
        print(json.dumps({'started':started.is_set(),'native':app.platformName()}),flush=True)
        """
    )
    root = Path(__file__).resolve().parents[2]
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join((str(root), str(root / "client/src"), str(root / "client")))
    environment["QT_QPA_PLATFORM"] = qapp.platformName()
    child = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), str(event_loop)],
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert child.returncode == 0, child.stderr
    assert json.loads(child.stdout) == {"started": True, "native": qapp.platformName()}
    assert not (tmp_path / "unexpected-viewer").exists()

"""Inventory and report views share one admitted SQL session and frozen exports."""

import subprocess
import sys
import textwrap
from datetime import date
from threading import Event, get_ident

from parsetrail.core.profile_commands import StoreCommand
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.gui.document_browser import _INVENTORY_READERS, DocumentInventoryWorker
from parsetrail.gui.profile_jobs import ProfileJobs
from parsetrail.gui.reviewed_reports import ReviewedReportsDialog
from PySide6.QtWidgets import QFileDialog, QWidget

from .institution_helpers import add_test_financial_account
from .scoped_preferences_helpers import isolated_preferences
from .test_reviewed_reports_dialog import DEFINITION, SOURCE


def _fresh_profile(tmp_path):
    profile = tmp_path / "synthetic.db"
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    with ProfileStore.create(profile) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Synthetic checking", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    return profile, tmp_path / "explicit-preferences.json"


def test_inventory_reports_reuse_admission_and_connection(qtbot, tmp_path, monkeypatch):
    profile, preferences = _fresh_profile(tmp_path)
    audit = ProfileStore.audit_profile
    audits = []

    def counted(store, **kwargs):
        audits.append(get_ident())
        return audit(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile", counted)
    owner = QWidget()
    jobs = ProfileJobs(owner, profile, preferences_paths=isolated_preferences(preferences))
    qtbot.waitUntil(jobs.service.ready.done)
    jobs.service.ready.result()

    def forbidden(*_args, **_kwargs):
        raise AssertionError("ordinary report or inventory accessed full evidence")

    from parsetrail.core.source_evidence import ObservationEvidence, SourceEvidence

    for method in ("load_import", "_iter_verified_imports", "_verified_saved_import"):
        monkeypatch.setattr(ProfileStore, method, forbidden)
    for model in (SourceEvidence, ObservationEvidence):
        for method in ("__init__", "model_validate", "model_validate_json"):
            monkeypatch.setattr(model, method, forbidden)
    dialog = ReviewedReportsDialog(profile)
    workers = []
    try:
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        assert dialog.spending_report is not None, dialog.total.text()
        assert dialog.budget_report is None and dialog.positions_report is None
        delivered = []
        for generation in (1, 2):
            worker = DocumentInventoryWorker(profile, generation)
            workers.append(worker)
            worker.finished.connect(lambda w=worker: delivered.append((w.result, w.accounts, get_ident())))
            worker.start()
            qtbot.waitUntil(lambda n=generation, w=worker: len(delivered) == n and w not in _INVENTORY_READERS)
        assert len(audits) == 1
        # These commands run under ProfileService's archive-content authorizer;
        # successful results also prove no denied blob read was attempted.
        assert audits[0] != get_ident()
        assert all(len(result) == 1 and accounts[0].name == "Synthetic checking" for result, accounts, _ in delivered)
        assert all(thread == get_ident() for _, _, thread in delivered)
        assert dialog.read_jobs.service is jobs.service
        dialog.tabs.setCurrentIndex(4)
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        assert dialog.positions_report is not None, dialog.total.text()
        assert dialog.positions_model.rows[0].opening_minor is None
        for tab in (1, 2, 3):
            dialog.tabs.setCurrentIndex(tab)
            qtbot.waitUntil(lambda: not dialog.reports_pending)
            assert dialog._loaded.get(tab) == dialog._key(tab), dialog.total.text()
        snapshots = []
        jobs.completed.connect(lambda _key, report: snapshots.append(report))
        jobs.submit(
            "export_snapshot",
            StoreCommand(
                "reviewed_journal_export",
                kwargs={
                    "start": date(2026, 10, 1),
                    "end": date(2026, 11, 1),
                },
            ),
        )
        qtbot.waitUntil(lambda: bool(snapshots))
        assert snapshots[0].activity_rows_without_full_allocation == 2
        assert len(audits) == 1
    finally:
        dialog.close()
        jobs.close()
        owner.deleteLater()


def test_export_formats_frozen_snapshot_without_profile_access(qtbot, tmp_path, monkeypatch):
    from parsetrail.core import report_export

    profile, preferences = _fresh_profile(tmp_path)
    dialog = ReviewedReportsDialog(profile, preferences_paths=isolated_preferences(preferences))
    destination = tmp_path / "reviewed.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(destination), ""))
    notices = []
    monkeypatch.setattr("parsetrail.gui.reviewed_reports.show_path_notice", lambda *args: notices.append(args))
    formatter = report_export.write_reviewed_journal_workbook
    threads = []

    def format_only(report, path):
        threads.append(get_ident())

        # Once the immutable snapshot exists, formatting cannot need a store.
        def forbidden(*_args, **_kwargs):
            raise AssertionError("export formatter opened a profile")

        monkeypatch.setattr(ProfileStore, "open", forbidden)
        return formatter(report, path)

    monkeypatch.setattr(report_export, "write_reviewed_journal_workbook", format_only)
    try:
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        assert dialog.spending_report is not None, dialog.total.text()
        dialog._export_reviewed_rows()
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        assert destination.is_file() and notices
        assert threads and threads[0] != get_ident()
    finally:
        dialog.close()


def test_dirty_hidden_report_rejects_obsolete_delivery(qtbot, tmp_path, monkeypatch):
    profile, preferences = _fresh_profile(tmp_path)
    original = ProfileStore.reviewed_category_summary
    entered, release = Event(), Event()

    def blocked(store, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "reviewed_category_summary", blocked)
    dialog = ReviewedReportsDialog(profile, preferences_paths=isolated_preferences(preferences))
    try:
        qtbot.waitUntil(entered.is_set)
        dialog.invalidate(read=False)
        release.set()
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        assert dialog.spending_report is None and not dialog.export_button.isEnabled()
        dialog.set_period(date(2026, 10, 1), date(2026, 11, 1))
        dialog.invalidate(read=True)
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        assert dialog.spending_report is not None, dialog.total.text()
    finally:
        release.set()
        dialog.close()


def test_cancelled_inventory_delivers_terminal_outcome(qtbot, tmp_path, monkeypatch):
    profile, preferences = _fresh_profile(tmp_path)
    owner = QWidget()
    jobs = ProfileJobs(owner, profile, preferences_paths=isolated_preferences(preferences))
    entered, release = Event(), Event()
    original = ProfileStore.document_summaries

    def blocked(store):
        entered.set()
        assert release.wait(5)
        return original(store)

    monkeypatch.setattr(ProfileStore, "document_summaries", blocked)
    worker = DocumentInventoryWorker(profile, 1)
    delivered = []
    worker.finished.connect(lambda: delivered.append(worker.error))
    try:
        worker.start()
        qtbot.waitUntil(entered.is_set)
        worker.requestInterruption()
        release.set()
        qtbot.waitUntil(lambda: bool(delivered) and worker not in _INVENTORY_READERS)
        assert str(delivered[0]) == "inventory_cancelled"
    finally:
        release.set()
        jobs.close()
        owner.deleteLater()


def test_confirmed_file_output_survives_close(qtbot, tmp_path, monkeypatch):
    from parsetrail.core import report_export

    profile, preferences = _fresh_profile(tmp_path)
    dialog = ReviewedReportsDialog(profile, preferences_paths=isolated_preferences(preferences))
    destination = tmp_path / "confirmed.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(destination), ""))
    notices = []
    monkeypatch.setattr("parsetrail.gui.reviewed_reports.show_path_notice", lambda *args: notices.append(args))
    entered, release = Event(), Event()
    original = report_export.write_reviewed_journal_workbook

    def blocked(report, path):
        entered.set()
        assert release.wait(5)
        return original(report, path)

    monkeypatch.setattr(report_export, "write_reviewed_journal_workbook", blocked)
    try:
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        dialog.show()
        dialog._export_reviewed_rows()
        qtbot.waitUntil(entered.is_set)
        assert not dialog.close()
        assert dialog.isVisible()
        release.set()
        qtbot.waitUntil(lambda: not dialog.reports_pending)
        assert destination.is_file() and len(notices) == 1
        assert dialog.close()
    finally:
        release.set()
        dialog.close()


def test_native_report_sql_views_at_two_sizes(qtbot, tmp_path, journey_artifacts):
    profile, preferences = _fresh_profile(tmp_path)
    dialog = ReviewedReportsDialog(profile, preferences_paths=isolated_preferences(preferences))
    try:
        dialog.show()
        dialog.set_period(date(2026, 10, 1), date(2026, 11, 1))
        for width, height in ((1180, 780), (900, 650)):
            dialog.resize(width, height)
            for tab, label in ((0, "spending"), (4, "positions")):
                dialog.tabs.setCurrentIndex(tab)
                qtbot.waitUntil(lambda: not dialog.reports_pending)
                assert dialog._loaded.get(tab) == dialog._key(tab), dialog.total.text()
                assert dialog.qualification.text()
                assert dialog.grab().save(str(journey_artifacts / f"{label}-{width}.png"))
        dialog.positions_table.setFocus()
        qtbot.waitUntil(dialog.positions_table.hasFocus)
        assert dialog.positions_model.rows[0].opening_minor is None
        assert "pending" in dialog.qualification.text()
    finally:
        dialog.close()


def test_report_shutdown_has_clean_raw_process_exit(tmp_path):
    profile, preferences = _fresh_profile(tmp_path)
    script = textwrap.dedent("""
        import gc
        import sys
        import time
        from pathlib import Path
        from PySide6.QtCore import QCoreApplication, QEvent, QTimer
        from PySide6.QtWidgets import QApplication
        from parsetrail.core.profile_store import ProfileStore
        from parsetrail.gui.profile_jobs import finish_profile_jobs
        from parsetrail.gui.reviewed_reports import ReviewedReportsDialog

        app = QApplication([])
        original = ProfileStore.reviewed_category_summary
        def delayed(store, **kwargs):
            time.sleep(0.1)
            return original(store, **kwargs)
        ProfileStore.reviewed_category_summary = delayed
        from client.tests.scoped_preferences_helpers import isolated_preferences
        dialog = ReviewedReportsDialog(Path(sys.argv[1]), preferences_paths=isolated_preferences(Path(sys.argv[2])))
        dialog.show()
        QTimer.singleShot(30, app.quit)
        app.exec()
        finish_profile_jobs()
        dialog.close()
        dialog.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        gc.collect()
        print("normal-GC report shutdown complete", flush=True)
    """)
    child = subprocess.run(
        [sys.executable, "-c", script, str(profile), str(preferences)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert child.returncode == 0, (child.returncode, child.stdout, child.stderr)
    assert "normal-GC report shutdown complete" in child.stdout

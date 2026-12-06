"""Desktop shell keeps imports pending and routes only explicit 2.0 profiles."""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path
from threading import Event
from time import sleep

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.data_catalog import key_id_for_public_key
from parsetrail.core.import_accounts import (
    ImportAccountChoice,
    compatible_import_accounts,
    import_account_profiles,
    prepare_import_accounts,
)
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_import import ImportCancelled
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from scripts.catalog_release import signed_catalog_bytes

from devtools.parser_engine_pilot.review_accountless_export import DEFINITION as MOHELA_DEFINITION
from devtools.parser_engine_pilot.review_accountless_export import SOURCE as MOHELA_SOURCE

from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory

DEFINITION = (
    Path(__file__).parents[2] / "devtools" / "source_fixtures" / "synthetic-posted-cash-definition.json"
).read_bytes()
SOURCE = b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,Checking A,Coffee,-$4.00,$996.00\n"


@pytest.fixture(autouse=True)
def current_qt_application(qapp, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: pytest.fail(f"{title}: {message}"))
    return qapp


def _workspace(tmp_path: Path) -> Workspace:
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    (definitions / "cash-definition.json").write_bytes(DEFINITION)
    snapshot, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=1, source_revision="a" * 40)
    workspace = Workspace.create(
        tmp_path / "fresh.db",
        tmp_path / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    workspace.catalog_cache.activate(snapshot, signature)
    # These shell tests begin after the separately tested first-import guide.
    workspace.save_import_options(
        loan_payments=False,
        statement_values=False,
        expected_preferences=workspace.preferences(),
        introduce=True,
    )
    return workspace


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_import_resource_and_original_settings_persist_independently(tmp_path):
    app = _app()
    from parsetrail.gui.workspace_window import WorkspaceWindow

    workspace = _workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    try:
        wait_for_inventory(window)
        assert window.show_original_action.isChecked()
        assert window.preparation_workers_actions[None].isChecked()
        window.show_original_action.trigger()
        window.preparation_workers_actions[6].trigger()
        assert not workspace.preferences().show_original_for_new_accounts
        assert workspace.preferences().preparation_workers == 6
        assert not workspace.preferences().auto_post_loan_payments
        window._sync_preference_controls()
        assert not window.show_original_action.isChecked()
        assert window.preparation_workers_actions[6].isChecked()
        window.preparation_workers_actions[None].trigger()
        assert workspace.preferences().preparation_workers is None
    finally:
        window.close()
        app.processEvents()


def _wait_finished(worker, app) -> None:
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    timed_out = []
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(lambda: (timed_out.append(True), loop.quit()))
    worker.finished.connect(loop.quit)
    # These functional worker checks explicitly approve a compatible account and
    # the unique interpretation. Actual account setup/input has native Qt tests.
    preview_timer = QTimer()
    review_parent = worker.parent()

    def approve_request():
        preview = review_parent.import_preview if review_parent is not None else None
        request = preview.request if preview is not None else None
        if request is None or request.decided.is_set() or len(request.recognition.candidates) != 1:
            return
        review = request.review
        choices, accounts = [], []
        for group in review.groups:
            compatible = compatible_import_accounts(review, group.group_id)
            if compatible:
                account = compatible[0]
            else:
                profile = import_account_profiles(review, group.group_id)[0]
                account = FinancialAccount(
                    "test-import:" + group.group_id[:24],
                    "Test account",
                    profile.kind,
                    profile.institution_key,
                    tracking_scope=profile.tracking_scope,
                    product_type=profile.product_type,
                )
                accounts.append(account)
            choices.append(ImportAccountChoice(group.group_id, account.id))
        request.finish(
            prepare_import_accounts(
                review, tuple(choices), request.recognition.candidates[0].parser_id, tuple(accounts)
            )
        )

    preview_timer.timeout.connect(approve_request)
    preview_timer.start(10)
    timer.start(10_000)
    if not worker.isFinished():
        loop.exec()
    preview_timer.stop()
    app.processEvents()
    assert not timed_out


def test_window_imports_pending_evidence_and_reuses_exact_source(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    from parsetrail.gui.categories import CategoryDialog
    from parsetrail.gui.source_account_review import SourceAccountReview
    from parsetrail.gui.workspace_window import WorkspaceWindow

    workspace = _workspace(tmp_path)
    source = tmp_path / "cash.csv"
    source.write_bytes(SOURCE)
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        assert window.sources.model().rowCount() == 0
        category_opens = []

        def inspect_categories(dialog):
            wait_for_jobs(dialog)
            category_opens.append(dialog.categories.count())
            return 0

        monkeypatch.setattr(CategoryDialog, "exec", inspect_categories)
        window.categories_action.trigger()
        assert category_opens == [1]  # Fresh profiles already include Loan interest.
        window._open_reviewed_reports()
        assert window.navigation.currentRow() == window.REPORTS and window._reports_view.embedded
        assert window.import_button.isEnabled()
        window.start_import(source)
        _wait_finished(window.import_worker, app)
        wait_for_inventory(window)
        assert window.sources.model().rowCount() == 1
        assert window.preview_button.isEnabled()
        assert window.cash_review_button.isEnabled()
        assert not window.review_button.isEnabled()
        assert window.source_review_button.isEnabled()
        assert "pending review" in window.status.text()
        opened = []

        def inspect_assignments(dialog):
            wait_for_jobs(dialog)
            opened.append(dialog.identities.count())
            return 0

        monkeypatch.setattr(SourceAccountReview, "exec", inspect_assignments)
        window.source_review_button.click()
        wait_for_inventory(window)
        assert opened == [1]
        window.cash_review_button.click()
        wait_for_inventory(window)
        wait_for_jobs(window._review_widget)
        assert window._review_widget.model.rowCount() == 1
        source.write_bytes(SOURCE)
        window.start_import(source)
        _wait_finished(window.import_worker, app)
        wait_for_inventory(window)
        assert window.sources.model().rowCount() == 1
        assert "already saved" in window.status.text()
    finally:
        window.close()
        app.processEvents()
    assert len(workspace.source_ids()) == 1


def test_window_batch_import_shows_per_file_report_and_retains_successes(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    from parsetrail.gui.batch_import import BatchImportReport
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QFileDialog

    workspace = _workspace(tmp_path)
    good = tmp_path / "cash.csv"
    bad = tmp_path / "bad.csv"
    good.write_bytes(SOURCE)
    bad.write_bytes(b"not a supported statement")
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *_args, **_kwargs: ([str(good), str(bad)], ""))
    reports = []

    def capture_report(dialog):
        reports.append([dialog.files.item(index).text() for index in range(dialog.files.count())])
        assert dialog.selected_path.text() == str(good)
        dialog.files.setCurrentRow(1)
        assert "does not match an installed statement format" in dialog.recovery_guidance.text()
        assert "catalog_no_match" in dialog.recovery_guidance.text()

    monkeypatch.setattr(BatchImportReport, "exec", capture_report)
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        window.import_button.click()
        worker = window.import_worker
        assert worker is not None
        _wait_finished(worker, app)
        wait_for_inventory(window)
        assert window.sources.model().rowCount() == 1
        assert window.import_button.isEnabled()
        assert window.import_folder_button.isEnabled()
        assert len(reports) == 1
        assert "imported" in reports[0][0]
        assert "failed" in reports[0][1]
        assert "1 imported, 1 failed" in window.status.text()
    finally:
        window.close()
        app.processEvents()


def test_profile_menu_backs_up_restores_and_keeps_failed_selection_on_current_profile(
    tmp_path: Path, monkeypatch
) -> None:
    app = _app()
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    workspace = _workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_category_account("expense:food", "Food", "expense")
    backup = tmp_path / "saved.dbb"
    restored = tmp_path / "restored.db"
    legacy = tmp_path / "legacy.db"
    with sqlite3.connect(legacy) as connection:
        connection.execute("CREATE TABLE Sentinel(value TEXT)")
    saved_paths = iter(((str(backup), ""), (str(restored), "")))
    open_paths = iter(((str(backup), ""), (str(backup), ""), (str(workspace.profile_path), ""), (str(legacy), "")))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: next(saved_paths))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: next(open_paths))
    notices = []
    warnings = []
    monkeypatch.setattr(
        "parsetrail.gui.workspace_window.show_path_notice",
        lambda _parent, _title, summary, path, detail: notices.append((summary, path, detail)),
    )
    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, _title, message: warnings.append(message))
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        window.backup_profile_action.trigger()
        wait_for_inventory(window)
        assert backup.is_file()
        assert notices[0][1] == backup.resolve()
        assert "not encrypted" in notices[0][2]
        with ProfileStore.open(workspace.profile_path) as store:
            store.rename_category_account("expense:food", "Changed")
        window.restore_profile_action.trigger()
        wait_for_inventory(window)
        assert window.workspace.profile_path == restored.resolve()
        assert str(restored.resolve()) in window.profile_label.text()
        with ProfileStore.open(restored, read_only=True) as store:
            assert store.category_accounts()[0].name == "Food"
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert store.category_accounts()[0].name == "Changed"
        window.open_profile_action.trigger()
        assert window.workspace.profile_path == restored.resolve()
        assert "Restore .dbb backups first" in warnings[-1]
        window.open_profile_action.trigger()
        assert window.workspace.profile_path == workspace.profile_path
        window.open_profile_action.trigger()
        assert window.workspace.profile_path == workspace.profile_path
        assert warnings and "unsupported_profile_format" in warnings[-1]
    finally:
        window.close()
        app.processEvents()


def test_profile_menu_shows_current_copyable_data_locations_and_privacy(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QDialog, QLabel, QLineEdit

    workspace = _workspace(tmp_path)
    shown = []
    from parsetrail.gui.profile_request import _RequestProgress

    real_exec = QDialog.exec

    def inspect_notice(dialog):
        if isinstance(dialog, _RequestProgress):
            return real_exec(dialog)
        shown.append(dialog)
        return 0

    monkeypatch.setattr(QDialog, "exec", inspect_notice)
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        window.data_locations_action.trigger()
        fields = shown[-1].findChildren(QLineEdit)
        assert [field.text() for field in fields] == [
            str(workspace.profile_path),
            str(workspace.preferences_paths.profile),
            str(workspace.preferences_paths.application),
            str(workspace.preferences_paths.local),
            str(workspace.catalog_cache.root),
            str(workspace.managed_originals_path()),
            str(window.state_path),
        ]
        assert all(field.isReadOnly() for field in fields)
        privacy = " ".join(label.text() for label in shown[-1].findChildren(QLabel))
        assert "does not encrypt" in privacy
        assert "not the separate installed statement formats" in privacy
        second = tmp_path / "second.db"
        with ProfileStore.create(second):
            pass
        window._switch_profile(second)
        window.data_locations_action.trigger()
        assert shown[-1].findChildren(QLineEdit)[0].text() == str(second.resolve())
    finally:
        window.close()
        app.processEvents()


def test_window_cancel_reaches_worker_and_saves_nothing(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    from parsetrail.gui.workspace_window import WorkspaceWindow

    workspace = _workspace(tmp_path)
    started = Event()

    def wait_for_cancel(_path, *, cancelled, review_import=None, service=None, expected_originals_root=None):
        assert review_import is not None
        assert service is window.profile_jobs.service
        assert expected_originals_root == workspace.managed_originals_path()
        started.set()
        while not cancelled():
            sleep(0.001)
        raise ImportCancelled("cancelled")

    monkeypatch.setattr(workspace, "import_file", wait_for_cancel)
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        window.start_import(tmp_path / "unused.csv")
        worker = window.import_worker
        from time import monotonic

        deadline = monotonic() + 5
        while not started.is_set():
            app.processEvents()
            sleep(0.005)
            assert monotonic() < deadline
        from PySide6.QtWidgets import QPushButton

        cancel_button = next(
            button for button in window.progress.findChildren(QPushButton) if "Cancel" in button.text()
        )
        cancel_button.click()
        _wait_finished(worker, app)
        assert "cancelled" in window.status.text()
        assert workspace.source_ids() == ()
        assert window.install_catalog_button.isEnabled()
        assert window.add_financial_account_action.isEnabled()
        assert window.import_button.isEnabled()
    finally:
        window.close()
        app.processEvents()


def test_window_installs_local_signed_catalog_before_enabling_import(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QFileDialog

    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    (definitions / "cash-definition.json").write_bytes(DEFINITION)
    snapshot, signature, _verified = signed_catalog_bytes(
        definitions, private, release_sequence=1, source_revision="a" * 40
    )
    release = tmp_path / "release"
    release.mkdir()
    (release / "catalog.json").write_bytes(snapshot)
    (release / "catalog.sig").write_bytes(signature)
    workspace = Workspace.create(
        tmp_path / "fresh.db",
        tmp_path / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_args: str(release))
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    try:
        assert not window.import_button.isEnabled()
        assert "No verified catalog" in window.catalog_label.text()
        window.install_catalog_button.click()
        wait_for_inventory(window)
        assert window.import_button.isEnabled()
        assert "Verified catalog release 1" in window.catalog_label.text()
    finally:
        window.close()
        app.processEvents()


def test_argument_dispatch_precedes_legacy_profile(monkeypatch) -> None:
    from parsetrail import main

    called = []
    monkeypatch.setattr(main, "run_workspace", lambda args: called.append(args) or 17)
    monkeypatch.setattr(sys, "argv", ["parsetrail", "--profile", "fresh.db", "--catalog-cache", "catalog"])
    assert main.main() == 17
    assert called == [["--profile", "fresh.db", "--catalog-cache", "catalog"]]


def test_accountless_source_opens_review_and_account_creation(tmp_path: Path, monkeypatch) -> None:
    app = _app()
    from parsetrail.gui.workspace_window import FinancialAccountDialog, WorkspaceWindow
    from PySide6.QtWidgets import QDialog, QInputDialog

    workspace = _workspace(tmp_path)
    definition = MOHELA_DEFINITION.read_bytes()
    evidence = build_source_evidence(MOHELA_SOURCE, definition, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(MOHELA_SOURCE, definition, evidence, suffix=".csv")
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    opened = []

    def accept_account(dialog):
        if dialog.existing is None:
            dialog.name.setText("Loan A")
            dialog.product.setCurrentIndex(dialog.product.findData("loan"))
            dialog.institution.setCurrentIndex(dialog.institution.findData("mohela"))
        else:
            assert not dialog.kind.isEnabled()
            dialog.name.setText("Updated loan")
            dialog.institution.setCurrentIndex(dialog.institution.findData("citi"))
            dialog.number.setText("12345678")
        return QDialog.Accepted

    monkeypatch.setattr(FinancialAccountDialog, "exec", accept_account)
    monkeypatch.setattr(QInputDialog, "getItem", lambda *_args: (_args[3][0], True))

    def inspect_binding(dialog):
        wait_for_jobs(dialog)
        opened.append(dialog.model.rowCount())
        return 0

    monkeypatch.setattr(
        "parsetrail.gui.workspace_window.AccountBindingReview.exec",
        inspect_binding,
    )
    try:
        assert window.review_button.isEnabled()
        window.add_financial_account_action.trigger()
        wait_for_inventory(window)
        window.review_button.click()
        assert opened == [6]
        window.edit_financial_account_action.trigger()
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert [
                (account.name, account.kind, account.institution_key, account.full_account_number)
                for account in store.financial_accounts()
            ] == [("Updated loan", "liability", "citi", "12345678")]
    finally:
        window.close()
        app.processEvents()


def test_entry_refuses_missing_profile_without_creating_it(tmp_path: Path) -> None:
    from parsetrail.main import run_workspace

    profile = tmp_path / "missing.db"
    assert run_workspace(["--profile", str(profile), "--catalog-cache", str(tmp_path / "catalog")]) == 2
    assert not profile.exists()


def test_document_actions_capture_original_and_route_batch_without_writes(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from parsetrail.gui import workspace_window as gui
    from PySide6.QtCore import QObject, Signal

    app = _app()
    workspace = _workspace(tmp_path)
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
    window = gui.WorkspaceWindow(workspace)
    wait_for_inventory(window)
    before = workspace.profile_path.read_bytes()
    opened, batches = [], []

    class Operation(QObject):
        status_changed = Signal(str)
        status = "Opening retained originalâ€¦"

    operation = Operation()

    def open_original(profile, source, parent):
        opened.append((profile, source, parent))
        return operation

    def batch(workspace_arg, parent):
        batches.append((workspace_arg, parent))
        return SimpleNamespace(exec=lambda: None, changed=False)

    monkeypatch.setattr(gui, "open_original_document", open_original)
    monkeypatch.setattr(gui, "BatchAccountAssignment", batch)
    try:
        assert window.open_original_button.isEnabled()
        window.open_original_button.click()
        assert opened == [(workspace.profile_path, evidence.source_sha256, window)]
        operation.status_changed.emit("Sent to default application.")
        assert window.statusBar().currentMessage() == "Sent to default application."
        window.batch_accounts_button.click()
        assert batches == [(workspace, window)]
        assert workspace.profile_path.read_bytes() == before
    finally:
        window.close()
        app.processEvents()

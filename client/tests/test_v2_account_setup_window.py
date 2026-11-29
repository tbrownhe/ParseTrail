"""The actual Accounts actions publish and restore fixed-schema JSON asynchronously."""

from parsetrail.core.v2_account_setup import parse_setup
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.gui.v2_account_setup import V2AccountSetupImport
from parsetrail.gui.v2_profile_jobs import _SERVICES
from parsetrail.gui.v2_workspace_window import V2WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtWidgets import QFileDialog
from shiboken6 import isValid

from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .test_v2_account_setup_desktop import source_setup, target
from .test_v2_document_browser import wait_for_inventory
from .v2_job_wait import wait_for_jobs


def test_accounts_menu_file_flow_imports_setup_then_exports_exact_local_json(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts
):
    content = source_setup(tmp_path / "source.db")
    selected_file = tmp_path / "saved-account-setup.json"
    selected_file.write_bytes(content)
    workspace = target(tmp_path)
    window = V2WorkspaceWindow(workspace)
    window.resize(1050, 700)
    window.show()
    modals = ModalSteps(qtbot)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    notices = []
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_args, **_kwargs: (str(selected_file), ""))
    destination = tmp_path / "exported-account-setup.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_args, **_kwargs: (str(destination), ""))
    monkeypatch.setattr("parsetrail.gui.v2_workspace_window.show_path_notice", lambda *_args: notices.append(True))

    def confirm(dialog):
        wait_for_jobs(dialog)
        assert dialog.table.rowCount() == 2 and dialog.confirm.isEnabled()
        artifacts.capture("02-file-import-preview-from-accounts", dialog)
        qtbot.mouseClick(dialog.confirm, Qt.LeftButton)

    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        assert window.import_account_setup_button.isEnabled()
        artifacts.capture("01-empty-accounts-import-setup-discovery", window)
        modals.arm((V2AccountSetupImport, confirm))
        window.import_account_setup_action.trigger()
        modals.finish()
        qtbot.waitUntil(lambda: not window.profile_jobs.pending and window.accounts_list.count() == 2, timeout=15000)
        assert "No financial entries" in window.status.text()
        window.export_account_setup_action.trigger()
        qtbot.waitUntil(lambda: destination.exists() and not window.profile_jobs.pending, timeout=15000)
        assert notices == [True]
        exported = parse_setup(destination.read_bytes())
        assert {item.account.id for item in exported.accounts} == {"cash:checking", "cash:saving"}
        with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert store.source_ids() == ()
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        artifacts.capture("03-imported-accounts-ready-without-financial-history", window)
    finally:
        qtbot.waitUntil(lambda: not window.profile_jobs.pending and not window.inventory_pending, timeout=15000)
        assert window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        qtbot.waitUntil(lambda: workspace.profile_path.resolve() not in _SERVICES, timeout=15000)
        assert not isValid(window)

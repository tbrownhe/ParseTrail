"""Queued workspace actions cannot outlive their native receiving window."""

from parsetrail.core.workspace import Workspace
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QEvent
from shiboken6 import isValid

from .scoped_preferences_helpers import isolated_preferences


def test_destroyed_workspace_cancels_queued_close_and_initial_inventory(qtbot, tmp_path):
    workspace = Workspace.create(
        tmp_path / "synthetic.db",
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    window = WorkspaceWindow(workspace)
    window._close_after_job = True
    window._embedded_busy(False)
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(window)
    # Exercise the pending metacalls/timers; pytest-qt reports any late slot error.
    qtbot.wait(1)
    assert window._inventory_worker is None

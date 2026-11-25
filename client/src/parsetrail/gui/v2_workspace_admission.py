"""Admit a selected descriptor once, then transfer its GUI-owned service lease."""

from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.gui.v2_profile_jobs import ProfileJobs
from parsetrail.gui.v2_profile_request import run_profile_request


def admit_workspace(workspace, parent=None):
    workspace.verify_local_configuration()
    controller = ProfileJobs(parent, workspace.profile_path, preferences_path=workspace.preferences_path)
    try:
        run_profile_request(
            parent,
            workspace.profile_path,
            StoreCommand("source_ids"),
            title="Checking selected profile",
            controller=controller,
        )
        return controller
    except BaseException:
        controller.close()
        controller.deleteLater()
        raise

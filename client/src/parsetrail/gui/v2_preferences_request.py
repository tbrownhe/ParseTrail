"""GUI prompts for preference commands; the profile actor owns publication."""

from PySide6.QtWidgets import QMessageBox

from parsetrail.core.v2_profile_commands import PreferencesCommand
from parsetrail.gui.v2_profile_jobs import ProfileJobs
from parsetrail.gui.v2_profile_request import run_profile_request


def preference_snapshot(workspace, parent=None, *, introduction=False, return_outcome=False):
    return run_profile_request(
        parent,
        workspace.profile_path,
        PreferencesCommand("introduction" if introduction else "snapshot"),
        preferences_path=workspace.preferences_path,
        title="Checking current settings",
        return_outcome=return_outcome,
    )


def update_preferences(workspace, parent=None, *, changes, expected_snapshot=None, introduce=False):
    # The snapshot supplies the current profile token even during a manually
    # paused import. Longer guide consent keeps its original exact file basis.
    owner = getattr(parent, "jobs", None) or getattr(parent, "profile_jobs", None)
    if isinstance(owner, ProfileJobs) and not owner.writing:
        owner.cancel_reads()
    basis = preference_snapshot(workspace, parent, return_outcome=True)
    expected = expected_snapshot or basis.value
    command = PreferencesCommand(
        "import_options" if expected_snapshot is not None else "patch",
        changes,
        expected.file_fingerprint,
        expected.preferences if expected_snapshot is not None else None,
        introduce,
    )
    outcome = run_profile_request(
        parent,
        workspace.profile_path,
        command,
        write=True,
        expected=basis.token,
        preferences_path=workspace.preferences_path,
        title="Saving settings",
        return_outcome=True,
    )
    if not outcome.current:
        reload_required = getattr(parent, "_preferences_reload_required", None)
        if reload_required is not None:
            reload_required()
        QMessageBox.warning(
            parent,
            "Settings saved; reload needed",
            "Your settings were saved. Current settings changed or could not be read. "
            "Reload settings before making another change or confirming a financial review.",
        )
    return outcome


def update_preference(workspace, name, value, parent=None):
    return update_preferences(workspace, parent, changes={name: value}).current

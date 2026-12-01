"""First-import choices are explicit, atomic and independent of posting dates."""

from dataclasses import replace

import pytest
from parsetrail.core.preferences import load_preferences, save_preferences
from parsetrail.core.workspace import Workspace
from parsetrail.gui.workspace_help import GettingStarted
from PySide6.QtCore import Qt

from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_workspace import _workspace as _source_workspace


@pytest.fixture(autouse=True)
def profile_owner(qtbot, qapp):
    from parsetrail.gui.profile_jobs import ProfileJobs, finish_profile_jobs
    from PySide6.QtWidgets import QWidget

    hosts = []

    def create(workspace):
        host = QWidget()
        host.jobs = ProfileJobs(
            host, workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths)
        )
        qtbot.addWidget(host)
        hosts.append(host)
        return host

    yield create
    finish_profile_jobs()
    assert qapp is not None


def _workspace(tmp_path):
    workspace = _source_workspace(tmp_path)
    workspace.preferences_paths = isolated_preferences(tmp_path / "preferences.json")
    return workspace


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_cancel_then_save_current_choices_before_any_import(
    qtbot, qapp, tmp_path, journey_artifacts, size, profile_owner
):
    workspace = _workspace(tmp_path)
    host = profile_owner(workspace)
    assert workspace.import_introduction_needed()
    assert not workspace.preferences_paths.profile.exists()
    dialog = GettingStarted(workspace, host, first_import=True)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    assert dialog.loan_payments.isChecked() and dialog.statement_values.isChecked()
    dialog.loan_payments.setChecked(False)
    dialog.reject()
    assert not workspace.preferences_paths.profile.exists() and workspace.import_introduction_needed()
    fresh = GettingStarted(workspace, host, first_import=True)
    qtbot.addWidget(fresh)
    fresh.resize(*size)
    fresh.show()
    qtbot.waitUntil(lambda: fresh._managed_destination is not None)
    fresh.loan_payments.setChecked(False)
    JourneyArtifacts(journey_artifacts, qapp, size).capture("first-import-options", fresh)
    qtbot.mouseClick(fresh.save, Qt.LeftButton)
    preferences = load_preferences(isolated_preferences(workspace.preferences_paths))
    assert not preferences.auto_post_loan_payments and preferences.auto_record_statement_values
    assert not preferences.allow_assumed_posting_dates
    assert not workspace.import_introduction_needed() and workspace.source_ids() == ()
    reopened = Workspace.open(
        workspace.profile_path,
        workspace.catalog_cache.root,
        trusted_keys=workspace.catalog_cache.trusted_keys,
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    assert not reopened.import_introduction_needed()
    replay = GettingStarted(reopened, host)
    qtbot.addWidget(replay)
    assert not replay.loan_payments.isChecked() and replay.statement_values.isChecked()
    replay.reject()


def test_saved_false_and_estimated_date_permission_are_preserved(qtbot, tmp_path):
    workspace = _workspace(tmp_path)
    expected = replace(
        workspace.preferences(),
        auto_post_loan_payments=False,
        auto_record_statement_values=False,
        allow_assumed_posting_dates=True,
    )
    save_preferences(isolated_preferences(workspace.preferences_paths), expected)
    dialog = GettingStarted(workspace, first_import=True)
    qtbot.addWidget(dialog)
    assert not dialog.loan_payments.isChecked() and not dialog.statement_values.isChecked()
    qtbot.waitUntil(lambda: dialog._managed_destination is not None)
    dialog._save()
    assert workspace.preferences().allow_assumed_posting_dates
    assert not workspace.preferences().auto_post_loan_payments


def test_stale_options_cannot_overwrite_changed_preferences_or_consume_guide(qtbot, tmp_path):
    workspace = _workspace(tmp_path)
    dialog = GettingStarted(workspace, first_import=True)
    qtbot.addWidget(dialog)
    workspace.set_allow_assumed_posting_dates(True)
    before = workspace.preferences_paths.profile.read_bytes()
    qtbot.waitUntil(lambda: dialog._managed_destination is not None)
    dialog._save()
    assert "could not be saved" in dialog.status.text()
    assert workspace.preferences_paths.profile.read_bytes() == before
    assert workspace.import_introduction_needed()


def test_cancelled_first_import_guide_starts_no_worker(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui import workspace_window

    from .test_workspace import SOURCE

    workspace = _workspace(tmp_path)
    selected = tmp_path / "selected.csv"
    selected.write_bytes(SOURCE)
    window = workspace_window.WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    wait_for_inventory(window)
    qtbot.waitUntil(lambda: window._managed_originals_root is not None)
    shown = []
    monkeypatch.setattr(
        workspace_window,
        "show_import_introduction",
        lambda current, _parent, **_kwargs: shown.append(current.profile_path) or False,
    )
    window.start_batch_import((selected,))
    assert shown == [workspace.profile_path]
    assert window.import_worker is None and workspace.source_ids() == ()
    assert not workspace.preferences_paths.profile.exists()
    window.close()

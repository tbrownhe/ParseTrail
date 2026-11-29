"""First-import choices are explicit, atomic and independent of posting dates."""

from dataclasses import replace

import pytest
from parsetrail.core.v2_preferences import load_preferences, save_preferences
from parsetrail.core.v2_workspace import V2Workspace
from parsetrail.gui.v2_workspace_help import V2GettingStarted
from PySide6.QtCore import Qt

from .qt_journey_helpers import JourneyArtifacts
from .test_v2_document_browser import wait_for_inventory
from .test_v2_workspace import _workspace as _source_workspace


@pytest.fixture(autouse=True)
def profile_owner(qtbot, qapp):
    from parsetrail.gui.v2_profile_jobs import ProfileJobs, finish_profile_jobs
    from PySide6.QtWidgets import QWidget

    hosts = []

    def create(workspace):
        host = QWidget()
        host.jobs = ProfileJobs(host, workspace.profile_path, preferences_path=workspace.preferences_path)
        qtbot.addWidget(host)
        hosts.append(host)
        return host

    yield create
    finish_profile_jobs()
    assert qapp is not None


def _workspace(tmp_path):
    workspace = _source_workspace(tmp_path)
    workspace.preferences_path = tmp_path / "preferences.json"
    return workspace


@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_cancel_then_save_current_choices_before_any_import(
    qtbot, qapp, tmp_path, journey_artifacts, size, profile_owner
):
    workspace = _workspace(tmp_path)
    host = profile_owner(workspace)
    assert workspace.import_introduction_needed()
    assert not workspace.preferences_path.exists()
    dialog = V2GettingStarted(workspace, host, first_import=True)
    qtbot.addWidget(dialog)
    dialog.resize(*size)
    dialog.show()
    assert dialog.loan_payments.isChecked() and dialog.statement_values.isChecked()
    dialog.loan_payments.setChecked(False)
    dialog.reject()
    assert not workspace.preferences_path.exists() and workspace.import_introduction_needed()
    fresh = V2GettingStarted(workspace, host, first_import=True)
    qtbot.addWidget(fresh)
    fresh.resize(*size)
    fresh.show()
    qtbot.waitUntil(lambda: fresh._managed_destination is not None)
    fresh.loan_payments.setChecked(False)
    JourneyArtifacts(journey_artifacts, qapp, size).capture("first-import-options", fresh)
    qtbot.mouseClick(fresh.save, Qt.LeftButton)
    preferences = load_preferences(workspace.preferences_path)
    assert not preferences.auto_post_loan_payments and preferences.auto_record_statement_values
    assert not preferences.allow_assumed_posting_dates
    assert not workspace.import_introduction_needed() and workspace.source_ids() == ()
    reopened = V2Workspace.open(
        workspace.profile_path,
        workspace.catalog_cache.root,
        trusted_keys=workspace.catalog_cache.trusted_keys,
        preferences_path=workspace.preferences_path,
    )
    assert not reopened.import_introduction_needed()
    replay = V2GettingStarted(reopened, host)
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
    save_preferences(workspace.preferences_path, expected)
    dialog = V2GettingStarted(workspace, first_import=True)
    qtbot.addWidget(dialog)
    assert not dialog.loan_payments.isChecked() and not dialog.statement_values.isChecked()
    qtbot.waitUntil(lambda: dialog._managed_destination is not None)
    dialog._save()
    assert workspace.preferences().allow_assumed_posting_dates
    assert not workspace.preferences().auto_post_loan_payments


def test_stale_options_cannot_overwrite_changed_preferences_or_consume_guide(qtbot, tmp_path):
    workspace = _workspace(tmp_path)
    dialog = V2GettingStarted(workspace, first_import=True)
    qtbot.addWidget(dialog)
    workspace.set_allow_assumed_posting_dates(True)
    before = workspace.preferences_path.read_bytes()
    qtbot.waitUntil(lambda: dialog._managed_destination is not None)
    dialog._save()
    assert "could not be saved" in dialog.status.text()
    assert workspace.preferences_path.read_bytes() == before
    assert workspace.import_introduction_needed()


def test_cancelled_first_import_guide_starts_no_worker(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui import v2_workspace_window

    from .test_v2_workspace import SOURCE

    workspace = _workspace(tmp_path)
    selected = tmp_path / "selected.csv"
    selected.write_bytes(SOURCE)
    window = v2_workspace_window.V2WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    wait_for_inventory(window)
    qtbot.waitUntil(lambda: window._managed_originals_root is not None)
    shown = []
    monkeypatch.setattr(
        v2_workspace_window,
        "show_import_introduction",
        lambda current, _parent, **_kwargs: shown.append(current.profile_path) or False,
    )
    window.start_batch_import((selected,))
    assert shown == [workspace.profile_path]
    assert window.import_worker is None and workspace.source_ids() == ()
    assert not workspace.preferences_path.exists()
    window.close()

"""Slow loan reads remain visibly busy while the GUI continues processing events."""

from threading import Event
from types import SimpleNamespace

import pytest
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.loan_document_review import LoanDocumentReview
from parsetrail.gui.loan_funding_review import LoanFundingReview
from parsetrail.gui.loan_setup_tasks import LoanSetupTasks
from PySide6.QtCore import QTimer

from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_loan_setup import setup_profile


@pytest.mark.parametrize("screen", ["landing", "queue", "funding"])
def test_delayed_loan_read_shows_busy_feedback_without_blocking_gui(
    screen, qtbot, qapp, tmp_path, monkeypatch, journey_artifacts
):
    path = tmp_path / "pending.db"
    source, _ = setup_profile(path)
    with ProfileStore.open(path, read_only=True) as store:
        setup_id = store.loan_setup_snapshot().rows[0].setup_id
    workspace = SimpleNamespace(
        profile_path=path,
        preferences=Preferences,
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    method = {
        "landing": "loan_document_snapshot",
        "queue": "loan_setup_tasks",
        "funding": "loan_setup_funding_snapshot",
    }[screen]
    original = getattr(ProfileStore, method)
    started, release = Event(), Event()

    def delayed(store, *args, **kwargs):
        started.set()
        if not release.wait(10):
            raise AssertionError("Test did not release its delayed read")
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, method, delayed)
    view = (
        LoanDocumentReview(workspace, source)
        if screen == "landing"
        else LoanSetupTasks(workspace)
        if screen == "queue"
        else LoanFundingReview(workspace, setup_id)
    )
    qtbot.addWidget(view)
    view.resize(1050, 700)
    view.show()
    try:
        qtbot.waitUntil(started.is_set)
        responsive = []
        QTimer.singleShot(0, view, lambda: responsive.append(True))
        qtbot.waitUntil(lambda: bool(responsive))
        assert view.loading.isVisible() and view.loading.minimum() == view.loading.maximum() == 0
        assert "Checking" in view.status.text() or "Loading" in view.status.text()
        JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("loading-" + screen, view)
    finally:
        release.set()
    qtbot.waitUntil(lambda: not view.jobs.pending)
    assert not view.loading.isVisible()
    if screen == "funding":
        assert view.assertion.text() == "This deposit came from this loan"
        assert not view.assertion.isChecked() and not view.confirm.isEnabled()
    assert view.request_cancel() if screen == "landing" else view.jobs.close()
    view.close()

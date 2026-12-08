"""Uncategorized statement evidence reaches the real Accounts chart."""

import json
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.account_workspace import AccountDailyBalanceReconstruction, AccountWorkspaceReference
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QDate, QTimer
from PySide6.QtWidgets import QDialog

from .qt_journey_helpers import JourneyArtifacts
from .test_account_documents_browser import select_account
from .test_account_workspace_ui import dispose, settled
from .test_document_browser import wait_for_inventory
from .test_occu_batch_import import choose_occu, occu_workspace


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_unreviewed_statement_balance_and_calendar_cutoff(qtbot, qapp, tmp_path, journey_artifacts, size):
    workspace, paths = occu_workspace(tmp_path, inactive_savings=True, count=1)
    result = workspace.import_files(paths, review_import=choose_occu)
    assert result.files[0].status == "imported"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    today = QDate.currentDate()
    workspace.presentation_path("accounts-workspace.json").write_text(
        json.dumps(
            {"as_of": today.addYears(1).toString("yyyy-MM-dd"), "preset": 365, "start": today.toString("yyyy-MM-dd")}
        ),
        encoding="utf-8",
    )
    window = WorkspaceWindow(workspace)
    window.resize(*size)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "occu-checking")
        view = window.account_workspace
        assert view.as_of.date() == today
        assert view.range_start.date() == today.addYears(-1)
        view.as_of.setDate(QDate(2026, 12, 6))
        view.range_preset.setCurrentIndex(view.range_preset.findData(None))
        settled(qtbot, view, "overview", "history")
        chart = view._chart
        snapshot = chart.snapshot
        assert view._overview.pending_activity_all_dates == 1
        assert view._overview.position_debit_minor is None
        assert snapshot.reconstruction.debit_minor == 19500
        daily = next(s for s in snapshot.series if s.series_id == "daily_reconstructed")

        def amount_at(day):
            return max((p for p in daily.points if p.date <= day), key=lambda p: p.date).debit_minor

        assert amount_at(date(2026, 1, 9)) == 20000
        assert amount_at(date(2026, 1, 10)) == 19500
        for series in snapshot.series:
            if series.series_id == "source_observed":
                for observation in series.points:
                    assert amount_at(observation.date) == observation.debit_minor
        qtbot.wait(40)
        assert chart.plot.getViewBox().viewRect().right() == pytest.approx(
            max(date(2026, 12, 6), date.today()).toordinal(), rel=0, abs=1e-8
        )
        assert "Parsed source evidence" in view.overview.fact_labels[0].text()
        artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
        artifacts.capture("unreviewed-source-account", window)
        view.range_preset.setCurrentIndex(view.range_preset.findData(365))
        settled(qtbot, view, "overview", "history")
        assert chart.snapshot.start == date(2025, 12, 6)
        gaps = [(item.start, item.end) for item in chart.snapshot.intervals if item.kind == "gap"]
        assert gaps == [(date(2025, 12, 6), date(2026, 1, 1)), (date(2026, 2, 1), date(2026, 12, 7))]
        assert chart.plot.getViewBox().viewRect().right() == pytest.approx(
            max(date(2026, 12, 6), date.today()).toordinal(), rel=0, abs=1e-8
        )
        artifacts.capture("past-year-restored-cutoff", window)
    finally:
        dispose(qtbot, window)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


@pytest.mark.parametrize("route_name", ["source_overlap", "activity", "evidence_choices"])
def test_source_identity_unknown_routes_to_evidence_instead_of_balance_entry(qtbot, tmp_path, monkeypatch, route_name):
    workspace, paths = occu_workspace(tmp_path, inactive_savings=True, count=1)
    assert workspace.import_files(paths, review_import=choose_occu).files[0].status == "imported"
    window = WorkspaceWindow(workspace)
    window.show()
    opened = []

    class RepeatReview(QDialog):
        def __init__(self, profile, parent, *, focus_row_id):
            super().__init__(parent)
            opened.append((profile, focus_row_id))
            self.saved_changes = False
            QTimer.singleShot(0, self.reject)

    monkeypatch.setattr("parsetrail.gui.workspace_window.SourceOverlapReview", RepeatReview)
    evidence_opened = []
    monkeypatch.setattr(window, "_review_evidence_choices", lambda **scope: evidence_opened.append(scope))
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "occu-checking")
        view = window.account_workspace
        settled(qtbot, view, "overview", "history")
        route = AccountWorkspaceReference(route_name, "occu-checking", row_id="synthetic-source-row")
        state = AccountDailyBalanceReconstruction("conflict", date(2026, 12, 6), None, uncertainty_reference=route)
        view.overview.set_snapshot(replace(view._overview, reconstruction=state))
        button = view.overview.balance_reference
        assert button.isVisible()
        assert (
            button.text()
            == {
                "source_overlap": "Check possible repeated rows…",
                "activity": "Inspect source activity…",
                "evidence_choices": "Review evidence choices…",
            }[route_name]
        )
        assert (
            "category review is separate" if route_name != "activity" else "reached its limit"
        ) in view.overview.fact_labels[0].text()
        button.click()
        if route_name == "source_overlap":
            assert opened == [(workspace.profile_path, "synthetic-source-row")]
        elif route_name == "evidence_choices":
            assert evidence_opened == [{"account_id": "occu-checking"}]
            assert not opened
        else:
            settled(qtbot, view, "overview", "activity")
            assert not opened and view.tabs.currentIndex() == view.ACTIVITY
    finally:
        dispose(qtbot, window)

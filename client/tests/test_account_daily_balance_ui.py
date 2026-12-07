"""Calendar ranges and explicit nonposting balance-reference entry on synthetic profiles."""

import json
from datetime import date

import pytest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.gui.account_anchors import AccountAnchors
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QDate, QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDateEdit, QDialogButtonBox, QMessageBox
from shiboken6 import isValid

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, activate
from .test_account_documents_browser import select_account
from .test_account_workspace_ui import dispose, settled
from .test_document_browser import wait_for_inventory
from .test_workspace_window import _workspace


def save_presentation(workspace, **state):
    path = workspace.presentation_path("accounts-workspace.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state), encoding="utf-8")


def test_saved_future_cutoff_clamps_before_preset_and_today_preserves_custom(qtbot, tmp_path):
    workspace = _workspace(tmp_path)
    today = QDate.currentDate()
    save_presentation(
        workspace, as_of=today.addYears(1).toString("yyyy-MM-dd"), preset=365, start=today.toString("yyyy-MM-dd")
    )
    window = WorkspaceWindow(workspace)
    try:
        wait_for_inventory(window)
        view = window.account_workspace
        assert view.as_of.date() == view.as_of.maximumDate() == today
        assert view.range_start.date() == today.addYears(-1)
        # Intentional keyboard edits still work; wheel scrolling is separate.
        view.as_of.setCurrentSection(QDateEdit.YearSection)
        qtbot.keyClick(view.as_of, Qt.Key_Down)
        assert view.as_of.date() == today.addYears(-1)
        qtbot.mouseClick(view.today_button, Qt.LeftButton)
        assert view.as_of.date() == today
        assert view.range_start.date() == today.addYears(-1)
        custom_start = today.addYears(-3)
        view.range_start.setDate(custom_start)
        assert view.range_preset.currentData() == -1
        # Simulate an older maximum retained by a window left open overnight.
        view.as_of.setMaximumDate(today.addDays(-1))
        qtbot.mouseClick(view.today_button, Qt.LeftButton)
        assert view.as_of.date() == view.as_of.maximumDate() == today
        assert view.range_start.date() == custom_start
        assert view.range_preset.currentData() == -1
        assert view.as_of.calendarWidget().maximumDate() == today
        view.as_of.setDate(today.addYears(1))
        assert view.as_of.date() == today
    finally:
        dispose(qtbot, window)
    saved = json.loads(workspace.presentation_path("accounts-workspace.json").read_text(encoding="utf-8"))
    assert saved["as_of"] == today.toString("yyyy-MM-dd")


@pytest.mark.parametrize("focused", [False, True])
def test_account_date_wheels_leave_dates_unchanged_and_scroll_page(qtbot, tmp_path, focused):
    window = WorkspaceWindow(_workspace(tmp_path))
    window.resize(900, 700)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        view = window.account_workspace
        view.overview_layout.addStretch(1)
        view.overview_body.setMinimumHeight(2000)
        qtbot.wait(30)
        scrollbar = view.overview_scroll.verticalScrollBar()
        assert scrollbar.maximum() > 100
        for control in (view.as_of, view.range_start):
            control.setCurrentSection(QDateEdit.YearSection)
            (control if focused else view.retry).setFocus()
            before = (view.as_of.date(), view.range_start.date(), view.range_preset.currentData())
            scrollbar.setValue(0)
            position = control.rect().center()
            QTest.wheelEvent(window.windowHandle(), control.mapTo(window, position), QPoint(0, -120))
            assert (view.as_of.date(), view.range_start.date(), view.range_preset.currentData()) == before
            if control is view.range_start:
                assert scrollbar.value() > 0, "Ignoring the date wheel must preserve parent page scrolling"
    finally:
        dispose(qtbot, window)


@pytest.mark.parametrize(
    "preset,cutoff,expected",
    [
        (365, "2024-02-29", QDate(2023, 2, 28)),
        (90, "2024-05-31", QDate(2024, 2, 29)),
        (1825, "2024-02-29", QDate(2019, 2, 28)),
        (365, "0001-01-01", QDate(1, 1, 1)),
    ],
)
def test_relative_preset_restoration_replaces_stale_start_and_tracks_cutoff(qtbot, tmp_path, preset, cutoff, expected):
    workspace = _workspace(tmp_path)
    save_presentation(workspace, as_of=cutoff, preset=preset, start="2020-01-01")
    window = WorkspaceWindow(workspace)
    try:
        wait_for_inventory(window)
        view = window.account_workspace
        assert view.range_preset.currentData() == preset
        assert view.range_start.date() == expected
        assert view.as_of.date().toPython() == date.fromisoformat(cutoff)
        view.as_of.setDate(QDate(2020, 2, 29))
        assert (
            view.range_start.date()
            == {365: QDate(2019, 2, 28), 90: QDate(2019, 11, 29), 1825: QDate(2015, 2, 28)}[preset]
        )
        assert view.range_preset.currentData() == preset
    finally:
        dispose(qtbot, window)


def test_initial_relative_preset_and_profile_switch_rederive_calendar_start(qtbot, tmp_path):
    first_root, second_root = tmp_path / "first", tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    first, second = _workspace(first_root), _workspace(second_root)
    save_presentation(second, as_of="2024-02-29", preset=365, start="2020-01-01")
    window = WorkspaceWindow(first)
    try:
        wait_for_inventory(window)
        view = window.account_workspace
        assert view.range_start.date() == view.as_of.date().addYears(-1)
        assert view.range_preset.currentData() == 365
        window._select_workspace(second)
        wait_for_inventory(window)
        assert view.range_preset.currentData() == 365
        assert view.range_start.date() == QDate(2023, 2, 28)
        assert view.as_of.date() == QDate(2024, 2, 29)
        view.range_start.setDate(QDate(2022, 3, 4))
        assert view.range_preset.currentData() == -1
        view.as_of.setDate(QDate(2025, 5, 6))
        assert view.range_start.date() == QDate(2022, 3, 4)
    finally:
        dispose(qtbot, window)


@pytest.mark.parametrize(
    "state,preset,cutoff,start",
    [
        ({"start": "2020-01-01"}, 365, QDate.currentDate(), QDate.currentDate().addYears(-1)),
        (
            {"preset": 90, "as_of": "invalid", "start": "2020-01-01"},
            90,
            QDate.currentDate(),
            QDate.currentDate().addMonths(-3),
        ),
        ({"preset": 365, "as_of": "2024-02-29", "start": "invalid"}, 365, QDate(2024, 2, 29), QDate(2023, 2, 28)),
    ],
)
def test_partial_presentation_cannot_override_active_relative_range(qtbot, tmp_path, state, preset, cutoff, start):
    workspace = _workspace(tmp_path)
    save_presentation(workspace, **state)
    window = WorkspaceWindow(workspace)
    try:
        wait_for_inventory(window)
        view = window.account_workspace
        assert view.range_preset.currentData() == preset
        assert view.as_of.date() == cutoff
        assert view.range_start.date() == start
    finally:
        dispose(qtbot, window)
    window = WorkspaceWindow(workspace)
    try:
        wait_for_inventory(window)
        view = window.account_workspace
        assert view.range_preset.currentData() == preset
        assert view.as_of.date() == cutoff
        assert view.range_start.date() == start
    finally:
        dispose(qtbot, window)


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_missing_principal_reference_cancel_confirm_and_return(
    qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size
):
    workspace = _workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        add_test_financial_account(
            store,
            FinancialAccount(
                "loan",
                "Practice education loan",
                "liability",
                "synthetic",
                tracking_scope="principal_component",
                product_type="loan",
            ),
        )
    window = WorkspaceWindow(workspace)
    window.resize(*size)
    window.show()
    dialogs = []
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "loan")
        view = window.account_workspace
        view.as_of.setDate(QDate(2026, 12, 6))
        settled(qtbot, view, "overview", "history")
        assert view.overview.fact_boxes[0].title() == "Reconstructed daily balance"
        assert "Unknown" in view.overview.facts.text()
        assert "principal only" in view.overview.facts.text()
        assert "excludes accrued interest / fees" in view.overview.facts.text()
        assert view.overview.balance_reference.isVisible()
        context = (view.account_id, view.as_of.date(), view.range_start.date(), view.range_preset.currentData())
        artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
        artifacts.capture("01-missing-reference", window)
        plot = view._chart.plot
        viewport = view.overview_scroll.viewport()
        qapp.processEvents()
        window.repaint()
        assert viewport.rect().contains(QRect(plot.mapTo(viewport, QPoint(0, 0)), plot.size()))
        modals = ModalSteps(qtbot)

        def cancel(dialog):
            dialogs.append(dialog)
            wait_for_jobs(dialog)
            dialog.resize(900, 700)
            qapp.processEvents()
            assert (dialog.width(), dialog.height()) == (900, 700)
            assert dialog.tabs.currentIndex() == 1
            assert dialog.account.currentData() == "loan"
            assert "positive remaining principal" in dialog.value_timing_notice.text()
            assert "date's activity is already included" in dialog.value_timing_notice.text()
            assert dialog.profile_path.text() == str(workspace.profile_path)
            close = dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Close)
            assert dialog.rect().contains(QRect(close.mapTo(dialog, QPoint(0, 0)), close.size()))
            qtbot.mouseClick(close, Qt.LeftButton)

        modals.arm((AccountAnchors, cancel))
        qtbot.mouseClick(view.overview.balance_reference, Qt.LeftButton)
        modals.finish()
        assert context == (view.account_id, view.as_of.date(), view.range_start.date(), view.range_preset.currentData())
        assert view._overview.reconstruction.status == "missing"
        confirmations = []

        def confirm(_parent, title, message):
            confirmations.append((title, message))
            return QMessageBox.No if len(confirmations) == 1 else QMessageBox.Yes

        monkeypatch.setattr(QMessageBox, "question", confirm)

        def record(dialog):
            dialogs.append(dialog)
            wait_for_jobs(dialog)
            dialog.resize(900, 700)
            activate(qtbot, dialog)
            qapp.processEvents()
            assert (dialog.width(), dialog.height()) == (900, 700)
            assert dialog.tabs.currentIndex() == 1
            assert dialog.value_date_label.text() == "End-of-day date"
            assert dialog.value_date_label.buddy() is dialog.value_date
            scroll = dialog.tabs.currentWidget()
            assert scroll.verticalScrollBar().maximum() > 0
            scroll.verticalScrollBar().setValue(scroll.verticalScrollBar().maximum())
            dialog.value_target.setFocus(Qt.TabFocusReason)
            qtbot.keyClick(dialog.value_target, Qt.Key_Tab)
            for field, text in (
                (dialog.value_amount, "1234.56"),
                (dialog.value_date, "2026-12-01"),
                (dialog.value_reference, "Synthetic principal reference"),
                (dialog.value_reason, "Reference for daily reconstruction"),
            ):
                assert field.hasFocus(), "Reference fields must be reachable in keyboard order"
                qtbot.keyClicks(field, text)
                qapp.processEvents()
                assert (
                    scroll.viewport().rect().contains(QRect(field.mapTo(scroll.viewport(), QPoint(0, 0)), field.size()))
                )
                qtbot.keyClick(field, Qt.Key_Tab)
            assert dialog.value_ack.hasFocus()
            qtbot.keyClick(dialog.value_ack, Qt.Key_Space)
            qtbot.keyClick(dialog.value_ack, Qt.Key_Tab)
            assert dialog.value_save.hasFocus()
            assert dialog.value_save.isEnabled()
            assert (
                scroll.viewport()
                .rect()
                .contains(QRect(dialog.value_save.mapTo(scroll.viewport(), QPoint(0, 0)), dialog.value_save.size()))
            )
            artifacts.capture("02-reference-form", dialog)
            qtbot.keyClick(dialog.value_save, Qt.Key_Space)
            assert dialog.snapshot.dated_values == ()
            assert dialog.value_amount.text() == "1234.56"
            assert dialog.value_ack.isChecked()
            qtbot.keyClick(dialog.value_save, Qt.Key_Space)
            wait_for_jobs(dialog)
            assert dialog.snapshot.dated_values[-1].amount_minor == -123456
            dialog.reject()

        modals.arm((AccountAnchors, record))
        qtbot.mouseClick(view.overview.balance_reference, Qt.LeftButton)
        modals.finish()
        wait_for_inventory(window)
        settled(qtbot, view, "overview", "history")
        assert context == (view.account_id, view.as_of.date(), view.range_start.date(), view.range_preset.currentData())
        assert view._overview.reconstruction.debit_minor == -123456
        assert "USD $1,234.56 owed" in view.overview.facts.text()
        assert not view.overview.balance_reference.isVisible()
        assert "end-of-day reference" in confirmations[0][1]
        assert "excluding accrued interest and payoff fees" in confirmations[0][1]
        assert "no journal" in confirmations[0][1]
        assert "does not replace an opening" in confirmations[0][1]
        qtbot.waitUntil(lambda: all(not isValid(dialog) for dialog in dialogs))
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone()[0] == 0
            assert store.account_anchor_snapshot("loan").opening is None
        artifacts.capture("03-reconstructed-reference", window)
        qapp.processEvents()
        window.repaint()
        assert viewport.rect().contains(QRect(plot.mapTo(viewport, QPoint(0, 0)), plot.size()))
    finally:
        dispose(qtbot, window)

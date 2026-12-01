"""Source occurrence review uses explicit decisions over disposable ParseTrail profiles."""

from __future__ import annotations

import os
from pathlib import Path

from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .institution_helpers import add_test_financial_account
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory

DEFINITION = (
    Path(__file__).parents[2] / "devtools" / "source_fixtures" / "synthetic-posted-cash-definition.json"
).read_bytes()


def _app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _profile(
    profile: Path, *, amounts: tuple[int, ...] = (-400,), variants: tuple[str, ...] = ("original", "exported")
):
    with ProfileStore.create(profile) as store:
        add_test_financial_account(store, FinancialAccount("checking", "Synthetic checking", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        sources = []
        for suffix in variants:
            data = "Date,Account,Description,Amount,ReportedBalance\n"
            for index, minor in enumerate(amounts, start=1):
                sign = "-" if minor < 0 else ""
                data += (
                    f"10/{index:02}/2026,Checking A,Coffee {suffix} {index},"
                    f"{sign}${abs(minor) // 100}.{abs(minor) % 100:02},$996.00\n"
                )
            content = data.encode()
            evidence = build_source_evidence(content, DEFINITION, suffix=".csv")
            store.import_source(content, DEFINITION, evidence, suffix=".csv")
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "checking")
            sources.append(evidence)
    return sources


def test_empty_inventory_and_workspace_entry(tmp_path: Path, monkeypatch):
    from parsetrail.core.workspace import Workspace
    from parsetrail.gui.source_overlap_review import SourceOverlapReview
    from parsetrail.gui.workspace_window import WorkspaceWindow

    from .job_wait import wait_for_jobs

    app = _app()
    workspace = Workspace.create(
        tmp_path / "empty.db",
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    dialog = SourceOverlapReview(
        workspace.profile_path, preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    wait_for_jobs(dialog)
    assert dialog.table.rowCount() == 0 and not dialog.save_button.isEnabled()
    assert not dialog.preview_left.isEnabled() and "does not establish" in dialog.note.text()
    assert dialog.profile_path.text() == str(workspace.profile_path) and dialog.profile_path.isReadOnly()
    dialog.close()
    from time import monotonic, sleep

    from parsetrail.gui.profile_jobs import _SERVICES

    deadline = monotonic() + 10
    while workspace.profile_path.resolve() in _SERVICES:
        app.processEvents()
        sleep(0.005)
        assert monotonic() < deadline
    opened = []
    monkeypatch.setattr(SourceOverlapReview, "exec", lambda review: opened.append(review.profile))
    window = WorkspaceWindow(workspace)
    wait_for_inventory(window)
    window.overlap_review_button.click()
    assert opened == [workspace.profile_path]
    window.close()
    app.processEvents()


def test_same_day_repeat_preview_and_pending_correction_keep_evidence_and_money(qtbot, tmp_path):
    from parsetrail.gui.source_overlap_review import SourceOverlapReview
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog, QDialogButtonBox, QPlainTextEdit

    from .job_wait import wait_for_jobs
    from .qt_journey_helpers import ModalSteps

    profile = tmp_path / "review.db"
    _profile(profile)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)
    dialog.table.selectRow(0)
    wait_for_jobs(dialog)
    pair = dialog._current()
    assert pair is not None and pair.left.source_date == pair.right.source_date
    assert pair.left.source_sha256 in dialog.left_details.toPlainText()
    assert "posting date, observed" in dialog.left_details.toPlainText()
    assert "Source locations:" in dialog.left_details.toPlainText()
    dialog.decision.setCurrentIndex(dialog.decision.findData("retain_left"))
    dialog.reason_choices.setCurrentText("Same movement in multiple sources")
    modals = ModalSteps(qtbot)

    def accept(preview):
        text = preview.findChild(QPlainTextEdit).toPlainText()
        assert pair.left.source_date in text and "Decision:" in text
        button = next(
            button
            for button in preview.findChild(QDialogButtonBox).buttons()
            if button.text() == "Confirm selected decisions"
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, accept))
    dialog.save_button.click()
    modals.finish()
    wait_for_jobs(dialog)
    with ProfileStore.open(profile, read_only=True) as store:
        saved = store.source_overlap_inventory().candidates[0]
        assert saved.state == "repeat" and saved.retained_row_id == pair.left.row_id
        assert "Repeated supporting" in store.source_overlap_posting_blocks((pair.right.row_id,))[pair.right.row_id]
        assert not store._active_journal_entries()
    dialog.state_filter.setCurrentIndex(dialog.state_filter.findData("reviewed"))
    dialog.table.selectRow(0)
    wait_for_jobs(dialog)
    assert not dialog.reason.text()
    dialog.decision.setCurrentIndex(dialog.decision.findData("pending"))
    dialog.reason_choices.setCurrentText("Needs more evidence")
    modals.arm((QDialog, accept))
    dialog.save_button.click()
    modals.finish()
    wait_for_jobs(dialog)
    with ProfileStore.open(profile, read_only=True) as store:
        assert store.source_overlap_inventory().candidates[0].state == "pending"
        assert not store._active_journal_entries()
    dialog.reject()


def test_stale_batch_confirmation_refuses_after_a_different_saved_decision(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui.source_overlap_review import SourceOverlapReview
    from PySide6.QtWidgets import QDialog

    from .job_wait import wait_for_jobs

    profile = tmp_path / "stale.db"
    _profile(profile)
    dialog = SourceOverlapReview(profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    qtbot.addWidget(dialog)
    dialog.show()
    wait_for_jobs(dialog)
    dialog.table.selectRow(0)
    dialog.decision.setCurrentIndex(dialog.decision.findData("distinct"))
    dialog.reason.setText("My pending decision")
    pair = dialog._current()

    def changed(preview):
        with ProfileStore.open(profile) as store:
            store.record_source_overlap_review(
                pair.left.row_id,
                pair.right.row_id,
                decision="distinct",
                reason="Another confirmed decision",
                expected_basis_sha256=pair.basis_sha256,
            )
        preview.deleteLater()
        return QDialog.Accepted

    monkeypatch.setattr("parsetrail.gui.source_overlap_review.exec_disposable", changed)
    dialog.save_button.click()
    wait_for_jobs(dialog)
    assert not dialog.saved_changes and "not saved" in dialog.status.text()
    assert "source_overlap" not in dialog.status.text()
    with ProfileStore.open(profile, read_only=True) as store:
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone() == (1,)
        assert not store._active_journal_entries()
    dialog.reject()

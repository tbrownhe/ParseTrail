"""School authoring and next-step cues over disposable admitted profiles."""

import pytest
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.loan_resolution_types import LoanAssociationSelection, LoanClearingSelection
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.categories import CategoryDialog
from parsetrail.gui.loan_activity_resolution import _ConfirmChanges, _SelectionDialog
from parsetrail.gui.loan_document_review import LoanDocumentReview
from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt
from PySide6.QtWidgets import QDialog, QMessageBox, QWidget
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .test_loan_activity_resolution import prepared
from .test_loan_activity_resolution import profile_host as profile_host
from .test_loan_resolution_refinements import opened
from .test_mohela_accounting import expense_preview


class WindowShows(QObject):
    def __init__(self):
        super().__init__()
        self.shown = []

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow():
            self.shown.append((type(obj).__name__, obj.windowTitle()))
        return False


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_school_defaults_categories_and_parented_construction(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts, size
):
    workspace, (loan,), (bank,) = prepared(tmp_path, kind="disbursement")
    view = opened(qtbot, workspace, loan, profile_host, size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    observer = WindowShows()
    qapp.installEventFilter(observer)
    disposed = []
    category_ids = []

    def manage(manager):
        assert manager.parent().windowTitle() == "Record school expense"
        wait_for_jobs(manager)
        manager.begin_add()
        manager.add_name.setText("University housing")
        manager.add_button.click()
        wait_for_jobs(manager)
        category_ids.append(manager.categories.currentItem().data(Qt.UserRole))
        manager.rename_name.setText("School housing")
        manager.rename_button.click()
        wait_for_jobs(manager)
        manager.show()
        qapp.processEvents()
        artifacts.capture("school-manage-categories", manager)
        manager.close()
        disposed.append(manager)
        return QDialog.Accepted

    def school(dialog):
        assert not observer.shown, "Constructing hidden form must not show parentless fields"
        assert dialog.amount.text() == "12000.00"
        dialog.amount.setText("119.25")
        dialog.amount.setModified(True)
        dialog.reference.setText("Inspected university account")
        dialog.note.setText("Supported school housing")
        dialog.show()
        qapp.processEvents()
        observer.shown.clear()
        dialog.manage_categories.click()
        assert dialog.category.currentData() == category_ids[-1]
        assert dialog.category.currentText() == "School housing"
        assert dialog.amount.text() == "119.25"
        assert dialog.reference.text() == "Inspected university account"
        assert dialog.note.text() == "Supported school housing"
        assert all(name == "CategoryDialog" for name, _title in observer.shown)
        artifacts.capture("school-default-and-new-category", dialog)
        dialog._accept()
        disposed.append(dialog)
        return dialog.result()

    monkeypatch.setattr(CategoryDialog, "exec", manage)
    monkeypatch.setattr(_SelectionDialog, "exec", school)
    try:
        artifacts.capture("evidence-actions-below-candidates", view)
        assert (
            view.allocate.mapTo(view, view.allocate.rect().topLeft()).y()
            > view.candidates.mapTo(view, view.candidates.rect().bottomLeft()).y()
        )
        view._add_school()
        wait_for_jobs(view)
        assert view._school[0].amount_minor == 11925
        assert view._school[0].category_id == category_ids[-1]
        view.reason.setText("Inspected university reference; remainder remains unexplained")
        view.steps.setCurrentIndex(2)
        view._automatic_preflight()
        wait_for_jobs(view)
        assert view.preview is not None, view.status.text()
        assert view.preview.selection.direct_school[0].category_id == category_ids[-1]
        assert view.preview.residuals[0].remaining_minor == 1188075
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert all(not isValid(dialog) for dialog in disposed)
        observer.shown.clear()

        def cancel(dialog):
            assert not observer.shown
            dialog.show()
            qapp.processEvents()
            assert observer.shown == [("_SelectionDialog", "Record school expense")]
            observer.shown.clear()
            disposed.append(dialog)
            return QDialog.Rejected

        monkeypatch.setattr(_SelectionDialog, "exec", cancel)
        for _ in range(3):
            view._school_dialog(0)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert all(not isValid(dialog) for dialog in disposed)
    finally:
        qapp.removeEventFilter(observer)
        assert view.request_cancel()
        view.close()


def test_school_defaults_remaining_and_preserves_edit(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), (bank,) = prepared(tmp_path, kind="disbursement")
    view = opened(qtbot, workspace, loan, profile_host)
    view._allocations[(loan, bank)] = LoanClearingSelection(loan, bank, 1165000)
    view._draft_changed()

    def add(dialog):
        assert dialog.amount.text() == "350.00"
        dialog.amount.setText("250.00")
        dialog.category.setCurrentIndex(dialog.category.findData("expense:education"))
        dialog.reference.setText("School receipt")
        dialog.note.setText("Exact supported expense")
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_SelectionDialog, "exec", add)
    view._add_school()

    def edit(dialog):
        assert dialog.amount.text() == "250.00"  # not remaining 350 or 100
        assert dialog.reference.text() == "School receipt"
        return QDialog.Rejected

    monkeypatch.setattr(_SelectionDialog, "exec", edit)
    view._school_dialog(0)
    assert view._school[0].amount_minor == 25000
    assert view.request_cancel()
    view.close()


def test_school_default_does_not_release_saved_capacity_without_consent(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), (_bank,) = prepared(tmp_path, kind="disbursement")
    with ProfileStore.open(workspace.profile_path) as store:
        store.post_loan_origination(expense_preview(store, loan))
    view = opened(qtbot, workspace, loan, profile_host)

    def inspect(dialog):
        assert not dialog.amount.text() and not dialog.correct.isChecked()
        assert not view._selection().correct_entry_keys
        dialog.correct.setChecked(True)
        assert dialog.amount.text() == "12000.00"
        # User-entered money survives subsequent consent changes.
        dialog.amount.setText("11000.00")
        dialog.amount.setModified(True)
        dialog.correct.setChecked(False)
        assert dialog.amount.text() == "11000.00" and "exceeds" in dialog.error.text()
        return QDialog.Rejected

    monkeypatch.setattr(_SelectionDialog, "exec", inspect)
    view._add_school()
    assert not view._selection().direct_school and not view._selection().correct_entry_keys
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.category_accounts()
        store.audit_profile()
    assert view.request_cancel()
    view.close()


@pytest.mark.parametrize("kind", ["payment", "disbursement"])
def test_empty_review_explains_without_selecting_evidence(qtbot, tmp_path, monkeypatch, profile_host, kind):
    workspace, (loan,), (bank,) = prepared(tmp_path, kind=kind)
    view = opened(qtbot, workspace, loan, profile_host)
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda _p, _t, text: messages.append(text))
    view.reason.setText("A reason alone does not establish an explanation")
    view.steps.setCurrentIndex(2)
    qtbot.waitUntil(lambda: bool(messages))
    assert len(messages) == 1 and view.steps.currentIndex() == view.pages.currentIndex() == 1
    assert ("school spending" in messages[0]) == (kind == "disbursement")
    assert "leave this activity unreviewed" in messages[0]
    assert view._candidate() is None and view.preview is None and not view._selection().allocations
    view.refresh_preserving_draft()
    assert view.jobs.pending
    view.steps.setCurrentIndex(2)
    wait_for_jobs(view)
    qtbot.waitUntil(lambda: len(messages) == 2)
    assert view.steps.currentIndex() == 1
    view._associations[(loan, bank)] = LoanAssociationSelection(loan, bank, "Inspected relationship only")
    view._draft_changed()
    view.steps.setCurrentIndex(2)
    view._automatic_preflight()
    wait_for_jobs(view)
    assert view.preview is not None and not view.preview.entries
    assert len(messages) == 2 and view.steps.currentIndex() == 2
    # Uncertain-result inspection must remain reachable even with no current choices.
    view.steps.setCurrentIndex(1)
    view._associations.clear()
    view._unconfirmed = True
    view.steps.setCurrentIndex(2)
    qapp = QCoreApplication.instance()
    qapp.processEvents()
    assert view.steps.currentIndex() == 2 and len(messages) == 2
    view._unconfirmed = False
    assert view.request_cancel()
    view.close()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_next_uses_reconciled_visible_other_activity(qtbot, qapp, tmp_path, monkeypatch, journey_artifacts, size):
    workspace, loans, (bank,) = prepared(
        tmp_path, loans=(("01/15/2026", -42000, -8000, -50000), ("01/16/2026", -42000, -8000, -50000))
    )
    source = decode_source_allocation(loans[0]).source_sha256
    hub = LoanDocumentReview(workspace, source)
    qtbot.addWidget(hub)
    hub.resize(*size)
    hub.show()
    wait_for_jobs(hub)
    hub.table.selectRow(next(i for i in range(hub.table.rowCount()) if hub._row_at(i).row_id == loans[0]))
    hub._open_resolution()
    view = hub.resolution
    wait_for_jobs(view)
    assert not view.next.isEnabled()
    view._associations[(loans[0], bank)] = LoanAssociationSelection(loans[0], bank, "Related bank evidence")
    view._draft_changed()
    view.reason.setText("Related evidence only; amounts remain unexplained")
    view.steps.setCurrentIndex(2)
    view._automatic_preflight()
    wait_for_jobs(view)
    assert view.preview is not None
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _d: QDialog.Accepted)
    view._confirm()
    assert not view.next.isEnabled()
    wait_for_jobs(view)
    wait_for_jobs(hub)
    assert view.next.isEnabled() and view.next.property("formState") == "ready"
    view._snapshot_current = False
    view._actions()
    assert not view.next.isEnabled()
    view._snapshot_current = True
    hub._resolution_next_current = False
    hub._selected()
    assert not view.next.isEnabled()
    hub._resolution_next_current = True
    hub._selected()
    assert view.next.isEnabled()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("verified-result-next-activity", hub)
    next_index = hub._next_resolution_index()
    assert hub._row_at(next_index).row_id == loans[1]
    hub.table.setRowHidden(next_index, True)
    hub._selected()
    assert not view.next.isEnabled() and "No other" in view.next.text()
    assert view.next.property("formState") == "neutral"
    assert hub.size().width() == size[0]
    artifacts.capture("no-other-visible-unresolved-activity", hub)
    hub.table.setRowHidden(next_index, False)
    hub._selected()
    view._unconfirmed = True
    view._actions()
    assert not view.next.isEnabled()
    view._unconfirmed = False
    view._actions()
    view.next.click()
    wait_for_jobs(hub.resolution)
    assert hub.resolution.focus_row_id == loans[1]
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        store.audit_profile()
    assert hub.request_cancel()
    hub.close()

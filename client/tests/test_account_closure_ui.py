"""Native-capable closure journey against isolated real source/profile services."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.import_accounts import ImportAccountChoice, prepare_import_accounts
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.gui.account_closure import AccountClosure
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import QCoreApplication, QDate, QEvent, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLineEdit
from shiboken6 import isValid

from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page

from .institution_helpers import add_test_financial_account
from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .scoped_preferences_helpers import isolated_preferences
from .test_account_documents_browser import select_account
from .test_account_workspace_ui import dispose, settled
from .test_document_browser import wait_for_inventory
from .test_occu_batch_import import choose_occu, occu_workspace


def closure_workspace(tmp_path):
    workspace, paths = occu_workspace(tmp_path, inactive_savings=True, count=1)
    assert workspace.import_files(paths, review_import=choose_occu).files[0].status == "imported"
    receipt = tmp_path / "final-funds.pdf"
    receipt.write_bytes(
        pdf_document(
            (
                text_page(
                    "Oregon Community Credit Union MemberNumber",
                    "FROM 02/01/26",
                    "TO 02/28/26",
                    "XXXXXX1234 - PRIMARY SAVINGS .",
                    "Previous Balance.................... $100.00",
                    "Ending Balance...................... $295.00",
                    "02/05 # Final checking proceeds $195.00 $295.00",
                    "XXXXXX9999 - REMARKABLE CHECKING .",
                    "Previous Balance.................... $0.00",
                    "Ending Balance...................... $0.00",
                ),
            )
        )
    )

    def choose_support(_path, review):
        targets = {
            "1234": FinancialAccount("occu-savings", "Primary savings", "asset", "occu", product_type="savings"),
            "9999": FinancialAccount("other-checking", "Spare checking", "asset", "occu", product_type="checking"),
        }
        existing = {account.id for account in review.accounts}
        return prepare_import_accounts(
            review,
            tuple(ImportAccountChoice(group.group_id, targets[group.source_identity].id) for group in review.groups),
            "pdf_occubank_201409",
            new_accounts=tuple(account for account in targets.values() if account.id not in existing),
        )

    result = workspace.import_files((receipt,), review_import=choose_support)
    assert result.files[0].status == "imported", result.files[0].error_code
    return workspace


def protected(profile):
    with ProfileStore.open(profile, read_only=True) as store:
        return tuple(
            tuple(store.connection.execute(f"SELECT * FROM {table} ORDER BY 1"))
            for table in (
                "SourceOriginals",
                "SourceObservations",
                "JournalEntries",
                "JournalPostings",
                "JournalAllocations",
            )
        )


def finish(qtbot, dialog):
    qtbot.waitUntil(lambda: not dialog.jobs.pending, timeout=15000)


def dialog_for(qtbot, workspace, account="occu-checking"):
    view = AccountClosure(workspace.profile_path, account, preferences_paths=workspace.preferences_paths)
    view.show()
    finish(qtbot, view)
    assert view.snapshot is not None, (view.status.text(), view.status.toolTip())
    return view


def dispose_dialog(qtbot, dialog):
    assert dialog.close()
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qtbot.waitUntil(lambda: not isValid(dialog), timeout=15000)


def choose_receipt(qtbot, view):
    index = next(i for i, row in enumerate(view.candidates) if row.amount_minor == 19500)
    view.table.selectRow(index)
    qtbot.mouseClick(view.add, Qt.LeftButton)
    assert len(view.selected) == 1 and view.remaining.currentData() is None


def details(qtbot, view, *, balance="zero"):
    qtbot.mouseClick(view.next, Qt.LeftButton)
    assert view.tabs.currentIndex() == view.DETAILS
    view.remaining.setCurrentIndex(view.remaining.findData(balance))
    view.reason.setText("Final checking transfer; account closed without a final statement")
    qtbot.mouseClick(view.next, Qt.LeftButton)
    finish(qtbot, view)
    assert view.tabs.currentIndex() == view.REVIEW and view.preview is not None, view.status.toolTip()


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_evidence_closure_selection_preview_save_and_correction(
    qtbot, qapp, tmp_path, journey_artifacts, size, monkeypatch
):
    workspace = closure_workspace(tmp_path)
    before = protected(workspace.profile_path)
    view = dialog_for(qtbot, workspace)
    view.resize(*size)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    try:
        assert (view.width(), view.height()) == size
        assert view.remaining.currentData() is None
        assert view.reason.property("formState") == "required"
        view.tabs.setCurrentIndex(view.REVIEW)
        assert view.tabs.currentIndex() == view.FIND and "Add matching evidence" in view.status.text()
        choose_receipt(qtbot, view)
        assert view.effective_date.date().toPython() == date(2026, 2, 5)
        assert view.date_basis.currentData() == "inferred"
        selected = tuple(view.selected)
        view.search.setText("nothing matches")
        finish(qtbot, view)
        assert view.table.rowCount() == 0 and tuple(view.selected) == selected
        assert not view.without_match.isEnabled()
        opened = []
        monkeypatch.setattr(
            "parsetrail.gui.account_closure.navigate_to_original", lambda *args, **kwargs: opened.append(args[1])
        )
        view.selected_table.selectRow(0)
        qtbot.mouseClick(view.open_linked, Qt.LeftButton)
        assert opened[0][0].row_id == selected[0]
        view.search.clear()
        finish(qtbot, view)
        assert not view.table.selectionModel().selectedRows()
        assert tuple(view.selected) == selected
        artifacts.capture("01-linked-closure-evidence", view)
        assert (view.width(), view.height()) == size
        details(qtbot, view)
        assert view.preview.linked_total_minor == 19500 and view.preview.gap_minor == 0
        artifacts.capture("02-current-proposed-closure", view)
        assert (view.width(), view.height()) == size
        qtbot.mouseClick(view.back, Qt.LeftButton)
        assert view.reason.text() and view.remaining.currentData() == "zero"
        qtbot.mouseClick(view.next, Qt.LeftButton)
        finish(qtbot, view)
        qtbot.mouseClick(view.confirm, Qt.LeftButton)
        finish(qtbot, view)
        assert view.saved and view.result() == QDialog.Accepted
    finally:
        dispose_dialog(qtbot, view)
    assert protected(workspace.profile_path) == before

    correction = dialog_for(qtbot, workspace)
    try:
        assert "Saved closure" in correction.saved_context.text()
        assert correction.reopen_button.isVisible()
        correction.effective_date.setDate(QDate(2026, 2, 6))
        details(qtbot, correction)
        qtbot.mouseClick(correction.confirm, Qt.LeftButton)
        finish(qtbot, correction)
        assert correction.saved
    finally:
        dispose_dialog(qtbot, correction)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        snapshot = store.account_closure_snapshot("occu-checking")
        assert snapshot.current.effective_date == date(2026, 2, 6) and len(snapshot.history) == 2
    assert protected(workspace.profile_path) == before


def test_unknown_target_mixed_sign_links_keep_same_net_total_through_review(qtbot, tmp_path):
    from types import SimpleNamespace

    from .test_source_overlap import account, source

    profile = tmp_path / "mixed-links.db"
    with ProfileStore.create(profile) as store:
        account(store, "old")
        account(store, "bank")
        source(store, "Final proceeds", account_id="bank", amount="$195.00", source_date="02/05/2026")
        source(store, "Related outflow", account_id="bank", amount="-$95.00", source_date="02/06/2026")
    workspace = SimpleNamespace(profile_path=profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    view = dialog_for(qtbot, workspace, "old")
    try:
        view.start.setDate(QDate(2026, 2, 1))
        view.end.setDate(QDate(2026, 2, 28))
        finish(qtbot, view)
        assert len(view.candidates) == 2
        view.table.selectAll()
        qtbot.mouseClick(view.add, Qt.LeftButton)
        assert "Total $100.00" in view.totals.text()
        details(qtbot, view, balance="unknown")
        assert view.preview.linked_total_minor == 10000 and view.preview.gap_minor is None
    finally:
        dispose_dialog(qtbot, view)


def test_conflicting_saved_balance_explains_recovery_without_erasing_evidence(qtbot, tmp_path):
    from .test_account_anchors import value

    workspace = closure_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        value(store, account="occu-checking", amount=19500, day=date(2026, 2, 5))
    before = protected(workspace.profile_path)
    view = dialog_for(qtbot, workspace)
    try:
        choose_receipt(qtbot, view)
        qtbot.mouseClick(view.next, Qt.LeftButton)
        view.remaining.setCurrentIndex(view.remaining.findData("zero"))
        view.reason.setText("Closure date is inferred from final proceeds")
        qtbot.mouseClick(view.next, Qt.LeftButton)
        finish(qtbot, view)
        assert view.preview is None and not view.confirm.isEnabled()
        assert "saved nonzero balance already exists" in view.status.text()
        assert view.selected and view.reason.text()
        qtbot.mouseClick(view.back, Qt.LeftButton)
        view.remaining.setCurrentIndex(view.remaining.findData("unknown"))
        qtbot.mouseClick(view.next, Qt.LeftButton)
        finish(qtbot, view)
        assert view.preview is not None and view.preview.request.balance_choice == "unknown"
    finally:
        dispose_dialog(qtbot, view)
    assert protected(workspace.profile_path) == before


def test_no_matching_evidence_unknown_and_required_choices(qtbot, tmp_path):
    from types import SimpleNamespace

    profile = tmp_path / "empty.db"
    with ProfileStore.create(profile) as store:
        add_test_financial_account(
            store,
            FinancialAccount("loan", "Historical loan", "liability", "synthetic", tracking_scope="principal_component"),
        )
    workspace = SimpleNamespace(profile_path=profile, preferences_paths=isolated_preferences(tmp_path / "prefs.json"))
    view = dialog_for(qtbot, workspace, "loan")
    try:
        qtbot.mouseClick(view.without_match, Qt.LeftButton)
        assert view.tabs.currentIndex() == view.DETAILS
        assert view.remaining.currentData() is None and not view.next.isEnabled()
        assert view.remaining_label.text() == "Remaining principal"
        view.date_basis.setCurrentIndex(view.date_basis.findData("approximate"))
        view.remaining.setCurrentIndex(view.remaining.findData("unknown"))
        view.reason.setText("Account closed years ago; no final statement retained")
        qtbot.mouseClick(view.next, Qt.LeftButton)
        finish(qtbot, view)
        assert view.preview is not None and not view.preview.selected_evidence
        qtbot.mouseClick(view.confirm, Qt.LeftButton)
        finish(qtbot, view)
        assert view.saved
    finally:
        dispose_dialog(qtbot, view)
    with ProfileStore.open(profile, read_only=True) as store:
        snapshot = store.account_closure_snapshot("loan")
        assert snapshot.current.balance_choice == "unknown"
        assert not store.connection.execute("SELECT 1 FROM AccountDatedValues").fetchall()


def test_failed_save_preserves_explicit_draft_and_invalid_search_clears_candidates(qtbot, tmp_path, monkeypatch):
    workspace = closure_workspace(tmp_path)
    view = dialog_for(qtbot, workspace)
    try:
        choose_receipt(qtbot, view)
        selected = tuple(view.selected)
        view._completed(
            "search",
            replace(
                view.search_result,
                rows=(),
                total_count=20001,
                complete=False,
                limit_note="More than 20,000 matching source rows; narrow the search.",
            ),
        )
        assert view.results_note.text().startswith("More than 20,000")
        assert "20001" not in view.results_note.text() and not view.next_page.isEnabled()
        assert tuple(view.selected) == selected
        view.start.setDate(QDate(2026, 5, 1))
        assert not view.candidates and view.table.rowCount() == 0 and not view.add.isEnabled()
        assert tuple(view.selected) == selected
        view.start.setDate(QDate(2026, 1, 1))
        finish(qtbot, view)
        details(qtbot, view)

        def refused(*_args, **_kwargs):
            raise ProfileFormatError("account_closure_changed_since_preview")

        monkeypatch.setattr(ProfileStore, "confirm_account_closure", refused)
        qtbot.mouseClick(view.confirm, Qt.LeftButton)
        finish(qtbot, view)
        assert not view.saved and view.preview is None and not view.confirm.isEnabled()
        assert tuple(view.selected) == selected and view.reason.text()
        assert "draft is retained" in view.status.text()
    finally:
        dispose_dialog(qtbot, view)


def test_accounts_entry_saved_summary_and_reopen(qtbot, tmp_path):
    workspace = closure_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        select_account(window, "occu-checking")
        settled(qtbot, window.account_workspace, "overview", "history")
        steps = ModalSteps(qtbot)

        def close_account(dialog):
            assert isinstance(dialog, AccountClosure)
            finish(qtbot, dialog)
            choose_receipt(qtbot, dialog)
            details(qtbot, dialog)
            qtbot.mouseClick(dialog.confirm, Qt.LeftButton)

        steps.arm((AccountClosure, close_account))
        window.close_account_action.trigger()
        steps.finish()
        qtbot.waitUntil(lambda: window.account_workspace.overview.closure_row.isVisible(), timeout=15000)
        summary = window.account_workspace.overview.closure_summary.text()
        assert "Closed" in summary and "Remaining balance: zero inferred" in summary
        view = dialog_for(qtbot, workspace)
        try:

            def reopen(dialog):
                field = dialog.findChild(QLineEdit, "closureReopenReason")
                field.setText("Account became active again")
                buttons = dialog.findChild(QDialogButtonBox)
                button = next(button for button in buttons.buttons() if button.text() == "Confirm reopen")
                qtbot.mouseClick(button, Qt.LeftButton)

            steps.arm((QDialog, reopen))
            qtbot.mouseClick(view.reopen_button, Qt.LeftButton)
            steps.finish()
            finish(qtbot, view)
            assert view.saved
        finally:
            dispose_dialog(qtbot, view)
    finally:
        qtbot.waitUntil(lambda: window._inventory_worker is None and not window._write_in_progress(), timeout=15000)
        dispose(qtbot, window)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        snapshot = store.account_closure_snapshot("occu-checking")
        assert snapshot.current is None and snapshot.lifecycle.state == "open" and snapshot.history

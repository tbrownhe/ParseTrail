"""Refined linking journeys exercise admitted snapshots and exact service previews."""

import pytest
from parsetrail.core.loan_payments import CLEARING
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.loan_activity_resolution import LoanActivityResolution, _LinkBankDialog, _SelectionDialog
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .test_guided_loan_resolution import total
from .test_loan_activity_resolution import prepared, select_candidate
from .test_loan_activity_resolution import profile_host as profile_host
from .test_mohela_accounting import expense_preview


def opened(qtbot, workspace, loan, host, size=(900, 672)):
    view = LoanActivityResolution(workspace, loan, host(workspace))
    qtbot.addWidget(view)
    view.setWindowFlag(Qt.Window)
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    view.steps.setCurrentIndex(1)
    return view


def link(monkeypatch, view, *, amount=None, note=None, evidence=False, loan=None, consent=False, inspect=None):
    def accept(dialog):
        if loan:
            dialog.loan.setCurrentIndex(dialog.loan.findData(loan))
        (dialog.evidence_mode if evidence else dialog.allocate_mode).setChecked(True)
        if amount is not None:
            dialog.amount.setText(amount)
        if note is not None:
            dialog.note.setText(note)
        if consent:
            dialog.correct.setChecked(True)
        if inspect:
            inspect(dialog)
        dialog._accept()
        assert dialog.result() == QDialog.Accepted, dialog.error.text()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", accept)
    view._add_allocation()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_suggested_amount_live_remainders_notes_modes_and_automatic_review(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts, size
):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    view = opened(qtbot, workspace, loan, profile_host, size)
    select_candidate(view, bank)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)

    def initial(dialog):
        assert dialog.amount.text() == "500.00"
        assert "$150.00" in dialog.context.text() and "Gross source amount difference $150.00" in dialog.context.text()
        dialog.amount.setText("500.01")
        assert "exceeds" in dialog._blocker and dialog.amount.text() == "500.01"
        dialog._accept()
        assert dialog.result() != QDialog.Accepted
        dialog.show()
        qapp.processEvents()
        artifacts.capture("link-invalid-amount-current", dialog)
        dialog.amount.setText("500.00")
        assert not dialog.error.text()
        dialog.show()
        qapp.processEvents()
        artifacts.capture("link-live-larger-bank", dialog)

    link(monkeypatch, view, note="Printed lender evidence inspected", inspect=initial)
    artifacts.capture("roomy-inspector-with-paired-draft", view)
    assert view.draft_table.rowCount() == 1
    assert len(view._selection().associations) == len(view._selection().allocations) == 1
    view.draft_table.selectRow(0)

    def evidence(dialog):
        assert dialog.note.text() == "Printed lender evidence inspected"
        dialog.evidence_mode.setChecked(True)
        assert "after this choice $500.00" in dialog.context.text()
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", evidence)
    view._edit_draft()
    assert not view._selection().allocations and view.draft_table.rowCount() == 1
    assert view._selection().associations[0].reason == "Printed lender evidence inspected"
    view.steps.setCurrentIndex(2)
    assert "Related evidence only" in view.review_view.changes.item(0, 2).text()
    view._automatic_preflight()
    assert "Needs review reason" in view.review_view.status.text()
    artifacts.capture("review-draft-missing-reason", view)
    view.reason.setText("Evidence-only relationship, all money remains unexplained")
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    wait_for_jobs(view)
    assert not view.preview.entries
    assert all(effect.kind == "associate" for effect in view.preview.effects)
    artifacts.capture("automatic-review-related-only", view)
    view.steps.setCurrentIndex(1)
    view.draft_table.selectRow(0)

    def allocation(dialog):
        assert dialog.note.text() == "Printed lender evidence inspected"
        dialog.allocate_mode.setChecked(True)
        dialog.amount.setText("500.00")
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", allocation)
    view._edit_draft()
    assert len(view._selection().associations) == len(view._selection().allocations) == 1
    view.steps.setCurrentIndex(2)
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    assert view.preview.residuals[-1].remaining_minor == 15000
    artifacts.capture("automatic-review-exact-payment", view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    view.close()


def test_edit_pair_to_another_loan_releases_original_bank_capacity(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, loans, (bank,) = prepared(
        tmp_path, loans=(("01/15/2026", -42000, -8000, -50000), ("01/16/2026", -42000, -8000, -50000))
    )
    view = opened(qtbot, workspace, loans[0], profile_host)
    view._loan_ids.append(loans[1])
    select_candidate(view, bank)
    link(monkeypatch, view, amount="500.00", note="Original pair note")
    view.draft_table.selectRow(1)

    def edit(dialog):
        dialog.loan.setCurrentIndex(dialog.loan.findData(loans[1]))
        assert "Bank available $650.00" in dialog.context.text()
        assert "Loan available $500.00" in dialog.context.text()
        assert not dialog._blocker
        assert dialog.note.text() == "Original pair note"
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", edit)
    view._edit_draft()
    assert [(item.loan_row_id, item.amount_minor) for item in view._selection().allocations] == [(loans[1], 50000)]
    assert view._selection().associations[0].loan_row_id == loans[1]
    view.close()


def test_multi_drafts_school_live_capacity_and_cancel_do_not_clamp(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), banks = prepared(
        tmp_path, kind="disbursement", banks=(("01/14/2026", 700000), ("01/15/2026", 600000))
    )
    view = opened(qtbot, workspace, loan, profile_host)
    select_candidate(view, banks[0])
    link(monkeypatch, view, amount="7000.00")

    def school(dialog):
        dialog.amount.setText("2000.00")
        dialog.category.setCurrentIndex(dialog.category.findData("expense:education"))
        dialog.reference.setText("Inspected school account")
        dialog.note.setText("Exact supported school amount")
        assert "available after all other draft uses $5,000.00" in dialog.context.text()
        assert "after this school use $3,000.00" in dialog.context.text()
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_SelectionDialog, "exec", school)
    view._add_school()
    select_candidate(view, banks[1])

    def cancel(dialog):
        assert dialog.amount.text() == "3000.00"
        dialog.amount.setText("4000.00")
        assert "exceeds" in dialog._blocker and "-$1,000.00" in dialog.context.text()
        assert dialog.amount.text() == "4000.00"
        return QDialog.Rejected

    monkeypatch.setattr(_LinkBankDialog, "exec", cancel)
    before = view._selection()
    view._add_allocation()
    assert view._selection() == before
    link(monkeypatch, view, amount="3000.00")
    assert view._capacity(loan) == 0
    assert view._capacity(banks[1], bank=True) == 300000
    view.steps.setCurrentIndex(2)
    view.reason.setText("Two exact receipts and separately supported school use")
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    assert any(item.remaining_minor == 300000 for item in view.preview.residuals)
    view.close()


def test_full_school_correction_capacity_requires_explicit_consent(
    qtbot, qapp, tmp_path, monkeypatch, profile_host, journey_artifacts
):
    workspace, (loan,), (bank,) = prepared(tmp_path, kind="disbursement")
    with ProfileStore.open(workspace.profile_path) as store:
        store.post_loan_origination(expense_preview(store, loan))
    view = opened(qtbot, workspace, loan, profile_host)
    assert view.snapshot.focus.remaining_minor == 0
    assert view.snapshot.focus.correction_capacity_minor == 1200000
    select_candidate(view, bank)

    def correction(dialog):
        artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
        assert "Loan available $0.00" in dialog.context.text()
        dialog.amount.setText("11650.00")
        dialog._accept()
        assert dialog.result() != QDialog.Accepted
        dialog.show()
        qapp.processEvents()
        artifacts.capture("full-school-correction-before-consent", dialog)
        dialog.correct.setChecked(True)
        assert "Loan available $12,000.00" in dialog.context.text()
        assert "after this choice $350.00" in dialog.context.text()
        assert "provisional" in dialog.context.text()
        assert not dialog.error.text()
        artifacts.capture("full-school-correction-explicit-consent", dialog)
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", correction)
    view._add_allocation()
    assert set(view._selection().correct_entry_keys) == set(view.snapshot.focus.correction_entry_keys)
    view.steps.setCurrentIndex(2)
    view.reason.setText("Replace full school interpretation with inspected bank receipt")
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    assert any(effect.kind == "retire_full_school_expense" for effect in view.preview.effects)
    assert any(item.remaining_minor == 35000 for item in view.preview.residuals)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert total(store, "expense:education") == 1200000 and total(store, CLEARING) == 0
    view.draft_table.selectRow(0)
    view.steps.setCurrentIndex(1)

    def related(dialog):
        dialog.evidence_mode.setChecked(True)
        dialog.note.setText("Related only, preserve original financial interpretation")
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", related)
    view._edit_draft()
    assert not view._selection().correct_entry_keys and not view._selection().allocations
    view.close()


def test_order_is_service_global_and_search_preserves_pair(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), banks = prepared(tmp_path, banks=(("01/20/2026", -50000), ("01/15/2026", -90000)))
    view = opened(qtbot, workspace, loan, profile_host)
    assert not view.candidates.isSortingEnabled()
    select_candidate(view, banks[0])
    link(monkeypatch, view, amount="400.00", note="Retained explicit source")
    for order in ("closest_date", "closest_amount", "suggested"):
        view.sort_order.setCurrentIndex(view.sort_order.findData(order))
        wait_for_jobs(view)
        assert view.snapshot.sort_order == order
        assert view._selection().allocations[0].bank_row_id == banks[0]
        assert view._candidate() is None
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            expected = store.loan_resolution_snapshot(workspace.preferences(), focus_row_id=loan, sort_order=order)
        assert tuple(view.candidates.item(i, 0).data(Qt.UserRole) for i in range(view.candidates.rowCount())) == tuple(
            row.row_id for row in expected.candidates
        )
    view.close()


def test_income_correction_consent_is_removed_in_related_only_mode(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), (bank,) = prepared(tmp_path, kind="disbursement")
    with ProfileStore.open(workspace.profile_path) as store:
        old = store.post_reviewed_cash_category(bank, "income:other", purpose="income", reason="Prior reviewed income")
    view = opened(qtbot, workspace, loan, profile_host)
    select_candidate(view, bank)
    link(monkeypatch, view, amount="11650.00", note="Inspected supporting evidence", consent=True)
    assert old in view._selection().correct_entry_keys
    view.draft_table.selectRow(0)

    def evidence(dialog):
        dialog.evidence_mode.setChecked(True)
        assert dialog.note.text() == "Inspected supporting evidence"
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", evidence)
    view._edit_draft()
    assert not view._selection().allocations and not view._selection().correct_entry_keys
    view.steps.setCurrentIndex(2)
    view.reason.setText("Evidence only; saved income remains intact")
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    assert not view.preview.entries
    from parsetrail.gui.loan_activity_resolution import _ConfirmChanges

    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    view._confirm()
    wait_for_jobs(view)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert total(store, "income:other") == -1165000
        assert old in {entry.key for entry in store._active_journal_entries()}
    view.close()


def test_saved_posting_reuse_automatic_review_does_not_require_new_date_permission(
    qtbot, tmp_path, monkeypatch, profile_host
):
    from parsetrail.core.loan_resolution_types import LoanClearingSelection, LoanResolutionSelection
    from parsetrail.core.preferences import Preferences, save_preferences

    workspace, (loan,), (bank,) = prepared(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        snapshot = store.loan_resolution_snapshot(workspace.preferences(), focus_row_id=loan)
        preview = store.preview_loan_resolution(
            LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 50000),)),
            scope=snapshot.scope,
            preferences=workspace.preferences(),
            expected_basis_sha256=snapshot.basis_sha256,
            reason="Initial reviewed posting",
        )
        result = store.post_loan_resolution(preview)
        current = store.loan_resolution_snapshot(workspace.preferences(), focus_row_id=loan)
        store.post_loan_resolution(
            store.preview_withdraw_loan_resolution(
                result.review_id,
                expected_version=result.version,
                expected_basis_sha256=current.basis_sha256,
                preferences=workspace.preferences(),
                reason="Withdraw relationship, retain posted sources",
            )
        )
    save_preferences(workspace.preferences_paths, Preferences())
    view = opened(qtbot, workspace, loan, profile_host)
    select_candidate(view, bank)
    link(monkeypatch, view, amount="500.00")
    view.steps.setCurrentIndex(2)
    view.reason.setText("Reallocate already-posted lender and observed bank; no new accounting dates")
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    assert not view.preview.entries
    assert not workspace.preferences().allow_assumed_posting_dates
    view.close()


def test_change_saved_pair_reclaims_only_its_own_capacity(qtbot, tmp_path, monkeypatch, profile_host):
    from parsetrail.gui.loan_activity_resolution import _ConfirmChanges

    workspace, (loan,), (bank,) = prepared(tmp_path)
    view = opened(qtbot, workspace, loan, profile_host)
    select_candidate(view, bank)
    link(monkeypatch, view, amount="400.00", note="Original explanation note")
    view.steps.setCurrentIndex(2)
    view.reason.setText("Initial partial relationship")
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    view._confirm()
    wait_for_jobs(view)
    assert view.snapshot.focus.remaining_minor == 10000
    view._change()
    assert view._capacity(loan) == 10000
    assert view._capacity(loan, excluded_pair=(loan, bank)) == 50000
    view.draft_table.selectRow(0)

    def edit(dialog):
        assert "Loan available $500.00" in dialog.context.text()
        assert "Bank available $650.00" in dialog.context.text()
        assert dialog.note.text() == "Original explanation note"
        dialog.amount.setText("500.00")
        dialog._accept()
        return dialog.result()

    monkeypatch.setattr(_LinkBankDialog, "exec", edit)
    view._edit_draft()
    assert view._capacity(loan) == 0 and view._capacity(bank, bank=True) == 15000
    view.close()


@pytest.mark.parametrize("mutation", ["withdraw", "replace"])
def test_external_saved_review_change_does_not_release_stale_capacity(
    qtbot, tmp_path, monkeypatch, profile_host, mutation
):
    from parsetrail.core.loan_resolution_types import LoanClearingSelection, LoanResolutionSelection
    from parsetrail.gui.loan_activity_resolution import _ConfirmChanges

    workspace, (loan,), (bank,) = prepared(tmp_path)
    view = opened(qtbot, workspace, loan, profile_host)
    select_candidate(view, bank)
    link(monkeypatch, view, amount="500.00", note="Keep this explicit evidence note")
    view.steps.setCurrentIndex(2)
    view.reason.setText("Initial exact reviewed relationship")
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    monkeypatch.setattr(_ConfirmChanges, "exec", lambda _dialog: QDialog.Accepted)
    view._confirm()
    wait_for_jobs(view)
    view._change()
    before = view._selection()
    with ProfileStore.open(workspace.profile_path) as store:
        snapshot = store.loan_resolution_snapshot(workspace.preferences(), focus_row_id=loan)
        review = snapshot.current_review
        if mutation == "withdraw":
            preview = store.preview_withdraw_loan_resolution(
                review.review_id,
                expected_version=review.version,
                expected_basis_sha256=snapshot.basis_sha256,
                preferences=workspace.preferences(),
                reason="External withdrawal",
            )
        else:
            selection = LoanResolutionSelection(
                (loan,),
                allocations=(LoanClearingSelection(loan, bank, 40000),),
                replace_review_id=review.review_id,
                expected_review_version=review.version,
            )
            preview = store.preview_loan_resolution(
                selection,
                scope=snapshot.scope,
                preferences=workspace.preferences(),
                expected_basis_sha256=snapshot.basis_sha256,
                reason="External replacement",
            )
        store.post_loan_resolution(preview)
    view.refresh_preserving_draft()
    wait_for_jobs(view)
    assert view._editing_stale() and view._selection() == before
    assert not view.allocate.isEnabled() and not view.school.isEnabled() and not view.preview_button.isEnabled()
    assert "changed elsewhere" in view.status.text()
    assert view._capacity(loan, excluded_pair=(loan, bank)) == (50000 if mutation == "withdraw" else 10000)
    assert view._capacity(bank, bank=True, excluded_pair=(loan, bank)) == (65000 if mutation == "withdraw" else 25000)
    view._preflight()
    assert view.preview is None
    view.close()


def test_automatic_review_reason_debounce_has_one_current_confirmation(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    view = opened(qtbot, workspace, loan, profile_host)
    select_candidate(view, bank)
    link(monkeypatch, view, amount="500.00")
    view.steps.setCurrentIndex(2)
    assert view.review_view.changes.rowCount() == 1 and view.preview is None
    for value in ("One", "Second", "Final complete reviewed explanation"):
        view.reason.setText(value)
    qtbot.waitUntil(lambda: view.preview is not None, timeout=10000)
    assert view.preview.reason == "Final complete reviewed explanation"
    assert view.preview.selection == view._selection()
    assert view.confirm.isEnabled()
    view.reason.clear()
    assert view.preview is None and not view.confirm.isEnabled()
    qtbot.wait(400)
    assert not view.jobs.pending
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store._active_journal_entries()
    view.close()


def test_include_loan_with_date_permission_off_keeps_soft_prerequisite(qtbot, tmp_path, monkeypatch, profile_host):
    from parsetrail.core.preferences import Preferences, save_preferences
    from parsetrail.gui.loan_activity_resolution import _LoanPicker

    workspace, loans, _ = prepared(
        tmp_path, loans=(("01/15/2026", -30000, -2000, -32000), ("01/16/2026", -20000, -1000, -21000))
    )
    save_preferences(workspace.preferences_paths, Preferences())
    view = opened(qtbot, workspace, loans[0], profile_host)

    def pick(dialog):
        dialog.list.setCurrentRow(0)
        row = dialog.rows[loans[1]]
        assert row.blocker and not row.financial_blocker
        assert dialog.ok.isEnabled()
        assert "permission" in dialog.details.text()
        return QDialog.Accepted

    monkeypatch.setattr(_LoanPicker, "exec", pick)
    view._add_loan()
    assert view._selection().loan_row_ids == loans
    assert not workspace.preferences().allow_assumed_posting_dates
    view.close()


def test_leaving_review_stops_debounced_read_without_dropping_draft(qtbot, tmp_path, monkeypatch, profile_host):
    workspace, (loan,), (bank,) = prepared(tmp_path)
    view = opened(qtbot, workspace, loan, profile_host)
    select_candidate(view, bank)
    link(monkeypatch, view, amount="500.00")
    view.steps.setCurrentIndex(2)
    view.reason.setText("Retain this explicit draft on return to source")
    before = view._selection()
    view._back()
    view.hide()
    qtbot.wait(400)
    assert not view.jobs.pending and view.preview is None
    assert view._selection() == before
    view.close()


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_seventeen_account_scope_allows_multiple_toggles_before_search(
    qtbot, qapp, tmp_path, profile_host, journey_artifacts, size
):
    from parsetrail.core.profile_store import FinancialAccount

    from .institution_helpers import add_test_financial_account

    workspace, (loan,), _ = prepared(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        for index in range(16):
            add_test_financial_account(
                store,
                FinancialAccount(
                    f"historical:{index:02d}",
                    f"Historical education checking account {index:02d}",
                    "asset",
                    "synthetic",
                ),
            )
    view = opened(qtbot, workspace, loan, profile_host, size)
    view.steps.setCurrentIndex(0)
    table = view.coverage_panel.table
    assert table.rowCount() == 17
    first, second = table.item(0, 0).data(Qt.UserRole), table.item(1, 0).data(Qt.UserRole)
    table.item(0, 0).setCheckState(Qt.Unchecked)
    assert table.isEnabled()
    table.item(1, 0).setCheckState(Qt.Unchecked)
    assert first not in view.scope.account_ids and second not in view.scope.account_ids
    assert "15 selected accounts" in view.scope_summary.text()
    assert "Coverage pending" in view.scope_summary.text()
    assert "Scope changed" in view.status.text()
    table.item(0, 0).setCheckState(Qt.Checked)
    assert first in view.scope.account_ids and second not in view.scope.account_ids
    assert "16 selected accounts" in view.scope_summary.text()
    assert str(view.scope.start) in view.scope_summary.text() and str(view.scope.end) in view.scope_summary.text()
    assert "Coverage pending" in view.scope_summary.text()
    assert "Coverage is pending" in view.status.text()
    assert table.rowCount() == 17
    assert "changed" in view.coverage_panel.summary.text().lower()
    JourneyArtifacts(journey_artifacts, qapp, size).capture("seventeen-accounts-dirty-multiple-selection", view)
    view._search_available()
    wait_for_jobs(view)
    assert len(view.scope.account_ids) == 16 and not view.scope.all_accounts
    assert table.rowCount() == 17 and table.item(1, 0).checkState() == Qt.Unchecked
    view.steps.setCurrentIndex(0)
    JourneyArtifacts(journey_artifacts, qapp, size).capture("seventeen-accounts-current-coverage", view)
    assert not view._selection().allocations
    view.close()

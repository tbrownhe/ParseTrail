"""Loan activity is discoverable without granting ordinary-review authority."""

from datetime import date

import pytest
from openpyxl import load_workbook
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_commands import CompoundCommand, StoreCommand, command_operation, profile_operations
from parsetrail.core.profile_service import ProfileService
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore

from .scoped_preferences_helpers import isolated_preferences
from .test_loan_payments import PREFERENCES
from .test_mohela_accounting import mohela_profile


@pytest.mark.parametrize("family", ["Disbursement", "Payment", "Capitalized Interest"])
def test_loan_families_have_owning_review_and_never_generic_zero_completion(tmp_path, family):
    path = tmp_path / "loan.db"
    values = (
        {"principal": "-$80.00", "interest": "-$20.01", "total": "-$100.01"}
        if family == "Payment"
        else {"principal": "$0.00", "total": "$0.00"}
        if family == "Capitalized Interest"
        else {}
    )
    _bank, row, evidence = mohela_profile(path, description=family, **values)
    with ProfileStore.open(path) as store:
        frame = store.ordinary_change_snapshot(preferences=Preferences())
        item = next(item for item in frame.rows if item.row_id == row)
        cap = next(cap for cap in frame.capabilities if cap.row_id == row)
        assert cap.owning_workflow == "loan_activity" and not cap.can_classify
        assert item.pending and item.row.allowed_purposes == ()
        assert "Unreviewed" in item.status
        landing = store.loan_document_snapshot(Preferences(), source_sha256=evidence.source_sha256)
        assert (
            dict(landing.activity_kinds)[row]
            == {"Disbursement": "disbursement", "Payment": "payment", "Capitalized Interest": "capitalization"}[family]
        )
        assert landing.activity_range_provenance == "derived"
        if family == "Capitalized Interest":
            with pytest.raises(ProfileFormatError, match="zero_review_source_unavailable"):
                store.review_zero_amount(
                    row,
                    purpose="expense",
                    category_id="expense:education",
                    reason="No invented movement",
                    expected_basis_sha256=store._source_overlap_basis(),
                )


def test_expense_actor_preview_and_saved_category_scope_keep_specialist_authority(tmp_path):
    path = tmp_path / "actor.db"
    _bank, row, evidence = mohela_profile(path)
    paths = isolated_preferences(tmp_path / "settings")
    from parsetrail.core.preferences import save_preferences

    save_preferences(paths, PREFERENCES)
    service = ProfileService(path, profile_operations(), preferences_paths=paths)
    try:
        service.ready.result(timeout=15)
        command = CompoundCommand("loan_disbursement_workspace", (evidence.source_sha256, PREFERENCES))
        scope = service.submit(command_operation(command), command).result(timeout=15)
        origins, accounts, categories, states = scope.value
        assert origins.rows[0].row_id == row and not origins.bank_movements
        assert accounts and categories and states == {}
        command = StoreCommand(
            "preview_loan_disbursement_expense",
            (row, "expense:education", "Inspected school record"),
            {
                "preferences": PREFERENCES,
                "expected_basis_sha256": origins.basis_sha256,
                "reason": "Verified tuition use",
            },
        )
        prepared = service.submit(command_operation(command), command, expected=scope.token).result(timeout=15)
        command = StoreCommand("post_loan_origination", (prepared.value,))
        saved = service.submit(command_operation(command, write=True), command, expected=prepared.token).result(
            timeout=15
        )
        assert saved.committed
    finally:
        assert service.close(timeout=15)
    with ProfileStore.open(path, read_only=True) as store:
        snapshot = store.ordinary_change_snapshot(preferences=PREFERENCES)
        item = next(item for item in snapshot.rows if item.row_id == row)
        cap = next(cap for cap in snapshot.capabilities if cap.row_id == row)
        assert not item.pending and item.owner.owner_kind == "origination"
        assert cap.purpose == "expense" and cap.category_id == "expense:education"
        assert not cap.can_classify and not cap.can_return_to_review


def test_school_expense_export_retains_inspected_reference_and_withdrawal_history(tmp_path):
    from parsetrail.core.report_export import write_reviewed_journal_workbook

    from .test_mohela_accounting import expense_preview

    path = tmp_path / "export.db"
    _bank, row, _evidence = mohela_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_origination(expense_preview(store, row))
        store.withdraw_loan_origination(
            event.event_id, expected_version=event.version, reason="School statement corrected"
        )
        report = store.reviewed_journal_export(start=date(2026, 1, 1), end=date(2026, 2, 1))
        assert len(report.origination_events) == 1
        assert report.origination_events[0].withdrawal_reason == "School statement corrected"
        assert report.origination_events[0].destination_reference
    output = write_reviewed_journal_workbook(report, tmp_path / "school.xlsx")
    workbook = load_workbook(output, read_only=True)
    try:
        headers, saved = list(workbook["Loan Originations"].values)
        values = dict(zip(headers, saved, strict=True))
        assert values["Inspected destination reference"] == event.destination_reference
        assert values["Withdrawal reason"] == "School statement corrected"
        assert values["Mode"] == "expense" and values["Status"] == "withdrawn"
        assert "Resolution Legs" not in workbook.sheetnames
    finally:
        workbook.close()

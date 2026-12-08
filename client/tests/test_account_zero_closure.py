"""Observed zero, actual closure date and reported status remain independent facts."""

from dataclasses import replace
from datetime import date, timedelta

import pytest
from parsetrail.core.account_closure_types import ClosureRequest
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore

from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page

from .test_account_anchors import value
from .test_occu_batch_import import choose_occu, occu_workspace
from .test_source_overlap import account, source


def zero_workspace(tmp_path):
    workspace, paths = occu_workspace(tmp_path, inactive_savings=True, count=1)
    paths[0].write_bytes(
        pdf_document(
            (
                text_page(
                    "Oregon Community Credit Union MemberNumber",
                    "FROM 01/01/26",
                    "TO 01/31/26",
                    "XXXXXX1234 - PRIMARY SAVINGS .",
                    "Previous Balance.................... $100.00",
                    "Ending Balance...................... $100.00",
                    "XXXXXX5678 - REMARKABLE CHECKING .",
                    "Previous Balance.................... $200.00",
                    "Ending Balance...................... $0.00",
                    "01/10 # Final payment ($200.00) $0.00",
                ),
            )
        )
    )
    imported = workspace.import_files(paths, review_import=choose_occu)
    assert imported.files[0].status == "imported", imported.files[0].error_code
    return workspace


def financial_rows(store):
    return tuple(
        tuple(store.connection.execute(f"SELECT * FROM {name} ORDER BY 1"))
        for name in (
            "Sources",
            "SourceOriginals",
            "SourceObservations",
            "SourceSections",
            "AccountDatedValues",
            "JournalEntries",
            "JournalPostings",
            "JournalAllocations",
        )
    )


def request(account_id="occu-checking", *, day=None, basis="unknown"):
    return ClosureRequest(account_id, day, basis, "observed_zero", "Closed; original zero statement retained")


def test_reuses_exact_statement_zero_with_unknown_actual_date_and_no_new_money(tmp_path):
    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        before = financial_rows(store)
        state = store.account_closure_snapshot("occu-checking")
        assert state.zero_reference.date == date(2026, 1, 31)
        assert state.zero_reference.origin == "statement"
        assert store.account_closure_snapshot("occu-savings").zero_reference is None
        preview = store.preview_account_closure(request())
        assert preview.status_as_of == date.today() and preview.request.effective_date is None
        record = store.confirm_account_closure(preview)
        assert record.effective_date is None and record.status_as_of == date.today()
        assert record.balance_choice == "observed_zero" and record.terminal_value_id is None
        assert record.zero_reference == state.zero_reference and record.terminal_value_active
        assert store.confirm_account_closure(preview) == record
        assert financial_rows(store) == before
        historic = store.account_overview_snapshot("occu-checking", as_of=date(2026, 2, 1))
        assert historic.lifecycle_state == "unknown" and historic.closure is None
        assert "Actual closure date is unknown" in " ".join(historic.closure_attention)
        assert historic.reconstruction.debit_minor == 0
        current = store.account_overview_snapshot("occu-checking", as_of=date.today())
        assert current.closure == record and current.lifecycle_state == "closed"
        anchors = store.account_anchor_snapshot("occu-checking")
        assert (record.revision_id, "unknown", None, date.today()) in anchors.closure_dates
        activity = store.account_activity_page("occu-checking", kinds=("lifecycle",))
        assert activity.unknown_date_count == 1 and activity.rows[0].date is None
        assert "date unknown; status reported" in activity.rows[0].description
        assert activity.rows[0].recorded_at is not None
        assert activity.rows[0].references[0].route == "account_closure"
        store.audit_profile()


def test_known_closure_date_does_not_move_or_duplicate_earlier_zero(tmp_path):
    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        before = financial_rows(store)
        record = store.confirm_account_closure(
            store.preview_account_closure(request(day=date(2026, 3, 10), basis="known"))
        )
        assert record.effective_date == date(2026, 3, 10)
        assert record.zero_reference.date == date(2026, 1, 31)
        assert financial_rows(store) == before
        store.audit_profile()


def test_actual_reopening_does_not_create_historical_closure_date_knowledge(tmp_path):
    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        store.confirm_account_closure(store.preview_account_closure(request()))
        before = store.account_overview_snapshot("occu-checking", as_of=date(2026, 2, 1))
        assert before.lifecycle_state == "unknown"
        frame = store.account_closure_snapshot("occu-checking")
        store.reopen_account_closure(
            "occu-checking",
            effective_date=date.today(),
            reason="Actually reopened now",
            expected_basis_sha256=frame.basis_sha256,
        )
        after = store.account_overview_snapshot("occu-checking", as_of=date(2026, 2, 1))
        assert after.lifecycle_state == "unknown" and after.closure_attention == before.closure_attention
        current = store.account_overview_snapshot("occu-checking", as_of=date.today())
        assert current.lifecycle_state == "open" and current.closure is None
        assert not current.closure_attention
        store.audit_profile()


def test_zero_observation_does_not_erase_earlier_values_when_closure_predates_it(tmp_path):
    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        store.confirm_account_closure(store.preview_account_closure(request(day=date(2026, 1, 15), basis="known")))
        frame = store.account_overview_snapshot("occu-checking", as_of=date(2026, 1, 16))
        assert any("later than this inspection" in note for note in frame.closure_attention)
        worth = store.estimated_net_worth_snapshot(as_of=date(2026, 1, 16), account_ids=("occu-checking",))
        assert worth.rows[0].amount_minor is None
        assert frame.reconstruction.anchor_points[0].date != date(2026, 1, 15)


def test_rebound_statement_zero_stays_in_history_without_current_authority(tmp_path):
    from parsetrail.core.profile_store import BindingCorrectionTarget, FinancialAccount

    from .institution_helpers import add_test_financial_account

    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        record = store.confirm_account_closure(store.preview_account_closure(request()))
        add_test_financial_account(
            store, FinancialAccount("other", "Other checking", "asset", "occu", product_type="checking")
        )
        source_hash = record.zero_reference.reference.source_sha256
        target = BindingCorrectionTarget(source_hash, "source", "5678", "last_four")
        binding = store.binding_correction_snapshot(target, destination_account_id="other")
        store.correct_reviewed_binding(
            target,
            destination_account_id="other",
            expected_basis_sha256=binding.basis_sha256,
            reason="Correct source-account assignment",
        )
        frame = store.account_closure_snapshot("occu-checking")
        assert not frame.current.terminal_value_active and frame.current.zero_reference == record.zero_reference
        assert frame.zero_reference is None and any("rebound" in note for note in frame.attention)
        store.audit_profile()


def test_later_activity_invalidates_saved_zero_and_fast_path_without_rewriting_history(tmp_path):
    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        record = store.confirm_account_closure(store.preview_account_closure(request()))
        source(store, "Later charge", account_id="occu-checking", amount="-$5.00", source_date="02/05/2026")
        state = store.account_closure_snapshot("occu-checking")
        assert state.current.revision_id == record.revision_id and state.zero_reference is None
        assert any("Later source evidence" in note for note in state.attention)
        with pytest.raises(ProfileFormatError, match="zero_unavailable"):
            store.preview_account_closure(request())
        worth = store.estimated_net_worth_snapshot(as_of=date.today(), account_ids=("occu-checking",))
        assert worth.rows[0].amount_minor is None
        store.audit_profile()


def test_independent_reviewed_zero_withdrawal_keeps_history_but_removes_authority(tmp_path):
    with ProfileStore.create(tmp_path / "manual.db") as store:
        account(store)
        point = value(store, amount=0, day=date(2026, 1, 31))
        before = financial_rows(store)
        record = store.confirm_account_closure(store.preview_account_closure(request("cash")))
        assert record.zero_reference.origin == "reviewed" and record.zero_reference.value_id == point.value_id
        assert financial_rows(store) == before
        frame = store.account_anchor_snapshot("cash")
        store.withdraw_reviewed_dated_value(
            "cash",
            point.value_id,
            reason="Observation withdrawn",
            expected_value_version=point.version,
            expected_basis_sha256=frame.basis_sha256,
        )
        state = store.account_closure_snapshot("cash")
        assert state.current.zero_reference == record.zero_reference and not state.current.terminal_value_active
        assert state.zero_reference is None and any("withdrawn" in note for note in state.attention)
        store.audit_profile()


def test_unknown_date_is_bounded_to_valid_zero_and_stale_or_cross_day_previews_refuse(tmp_path, monkeypatch):
    from parsetrail.core import account_closure

    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        before = financial_rows(store)
        prepared = store.preview_account_closure(request())
        monkeypatch.setattr(account_closure, "_status_day", lambda: date.today() + timedelta(days=1))
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_account_closure(prepared)
        assert financial_rows(store) == before
        for invalid in (
            replace(request(), balance_choice="zero"),
            replace(request(), effective_date=date(2026, 1, 31)),
            replace(request(), date_basis="known"),
            replace(request(), evidence_row_ids=("unavailable",)),
        ):
            with pytest.raises(ProfileFormatError, match="request_invalid"):
                store.preview_account_closure(invalid)


def test_failed_final_zero_read_rolls_back_status_review_reference_and_revision(tmp_path, monkeypatch):
    from parsetrail.core import account_closure_zero
    from parsetrail.core.schema_migrations import _protected_rows

    workspace = zero_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        prepared = store.preview_account_closure(request())
        before, revision = _protected_rows(store.connection), store.profile_revision()
        original = account_closure_zero.read
        monkeypatch.setattr(
            account_closure_zero,
            "read",
            lambda *_args: (_ for _ in ()).throw(RuntimeError("Synthetic final proof refusal")),
        )
        with pytest.raises(RuntimeError, match="Synthetic final proof refusal"):
            store.confirm_account_closure(prepared)
        monkeypatch.setattr(account_closure_zero, "read", original)
        assert _protected_rows(store.connection) == before and store.profile_revision() == revision
        assert store.account_closure_snapshot("occu-checking").current is None
        store.audit_profile()

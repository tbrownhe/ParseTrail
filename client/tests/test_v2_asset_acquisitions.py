"""Exact asset cost review is distinct from expenses, debt and market value."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core import v2_ordinary_changes as changes
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore

from .test_v2_card_purchase_review import _chase_profile
from .test_v2_liability_register import _profile as register_profile
from .test_v2_ordinary_batch import _profile


def preview(store, selections, reason="Explicit asset review"):
    frame = store.ordinary_change_snapshot(preferences=V2Preferences())
    return store.preview_ordinary_changes(
        tuple(selections),
        reason=reason,
        expected_basis_sha256=frame.basis_sha256,
        expected_profile_sha256=frame.profile_sha256,
        preferences=V2Preferences(),
    )


def select(row, *, asset="tangible:watch", name="Watch", key=None):
    return changes.OrdinaryChangeSelection(
        row, "classify", "asset_purchase", expected_entry_key=key, asset_account_id=asset, new_asset_name=name
    )


def test_exact_cash_purchase_has_no_expense_or_value_and_retry_is_idempotent(tmp_path):
    path = tmp_path / "purchase.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        before = store.connection.total_changes
        draft = preview(store, [select(row)])
        assert store.connection.total_changes == before
        assert not any(account.id == "tangible:watch" for account in store.financial_accounts())
        assert draft.effects[0].budget_effect_minor == 401
        posted = store.post_ordinary_changes(draft)
        assert not posted.already_saved
        assert store.post_ordinary_changes(draft).already_saved
        cost = store.acquisition_snapshot()
        assert len(cost.acquisitions) == 1 and cost.totals[0].recorded_cost_minor == 401
        assert cost.acquisitions[0].source_row_id == row and cost.acquisitions[0].remaining_minor == 401
        assert store.tangible_asset_values() == ()
        expense = store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1))
        assert expense.total_minor == 0
        budget = store.monthly_budget_summary(date(2026, 10, 1))
        assert budget.total_reviewed_spending_minor == 401
        assert next(item for item in budget.categories if item.is_planning_group).reviewed_spending_minor == 401
        store.audit_profile()
    with V2ProfileStore.open(path) as store:
        frame = store.ordinary_change_snapshot(preferences=V2Preferences())
        saved = next(value for value in frame.capabilities if value.row_id == row)
        assert saved.purpose == "asset_purchase" and saved.asset_account_id == "tangible:watch"
        assert saved.can_classify and saved.can_return_to_review


def test_posted_expense_reclassifies_atomically_without_changing_source_effect(tmp_path):
    path = tmp_path / "correct.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        ordinary = changes.OrdinaryChangeSelection(row, "classify", "expense", "expense:food")
        first = store.post_ordinary_changes(preview(store, [ordinary]))
        draft = preview(store, [select(row, key=first.entry_keys[-1])])
        assert draft.reversal_count == draft.new_entry_count == 1
        store.post_ordinary_changes(draft)
        assert (
            sum(
                p.amount_minor
                for entry in store._active_journal_entries()
                for p in entry.postings
                if p.account_id == "cash"
            )
            == -401
        )
        assert store._active_consumed() == {row: -401}
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 401
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
        store.audit_profile()


def test_full_return_offsets_cost_and_budget_and_blocks_withdrawing_its_purchase(tmp_path):
    path = tmp_path / "return.db"
    evidence = _profile(path)
    row, refund = tuple(source_observation_reference(evidence, value.row_id) for value in evidence.payload.rows[:2])
    with V2ProfileStore.open(path) as store:
        first = store.post_ordinary_changes(preview(store, [select(row)]))
        purchase = store.acquisition_snapshot().acquisitions[0]
        return_selection = changes.OrdinaryChangeSelection(
            refund,
            "classify",
            "asset_purchase_return",
            asset_account_id="tangible:watch",
            return_acquisition_id=purchase.acquisition_id,
        )
        returned = store.post_ordinary_changes(preview(store, [return_selection]))
        assert returned.entry_keys
        snapshot = store.acquisition_snapshot()
        assert snapshot.totals[0].recorded_cost_minor == 0
        assert snapshot.valuation_review_required == ("tangible:watch",)
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 0
        with pytest.raises(ProfileFormatError, match="asset_purchase_has_active_returns"):
            preview(
                store, [changes.OrdinaryChangeSelection(row, "needs_review", expected_entry_key=first.entry_keys[-1])]
            )
        store.audit_profile()


@pytest.mark.parametrize("kind", ["card", "register"])
def test_card_and_register_purchase_record_cost_and_debt_once(tmp_path, kind):
    from pathlib import Path

    from parsetrail.core.v2_source_pipeline import build_source_evidence

    from devtools.parser_engine_pilot.synthetic_family_sources import family_sources

    path = tmp_path / "liability.db"
    if kind == "card":
        evidence = _chase_profile(path)
        with V2ProfileStore.open(path) as store:
            section = evidence.payload.accounts[0]
            store.bind_source_account(
                evidence.source_sha256, section.source_identity, section.source_identity_form, "card"
            )
    else:
        case = next(value for value in family_sources() if value.definition_name == "yamaha-card-pilot-definition.json")
        definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / case.definition_name).read_bytes()
        evidence, _bank = register_profile(
            path, (case.source, definition, build_source_evidence(case.source, definition, suffix=".pdf"))
        )
    row = source_observation_reference(evidence, evidence.payload.accounts[0].rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        frame = store.ordinary_change_snapshot(preferences=V2Preferences())
        item = next(item for item in frame.rows if item.row_id == row)
        assert item.amount_minor < 0
        selection = select(row)
        if kind == "card":
            selection = replace(selection, accounting_date=date(2026, 3, 17))
        draft = preview(store, [selection])
        assert draft.effects[0].budget_effect_minor == -item.amount_minor
        result = store.post_ordinary_changes(draft)
        assert len(result.entry_keys) == 1
        entry = store._active_journal_entries()[0]
        assert [(posting.account_id, posting.amount_minor) for posting in entry.postings] == [
            ("card" if kind == "card" else "register", item.amount_minor),
            ("tangible:watch", -item.amount_minor),
        ]
        month = date(entry.posting_date.year, entry.posting_date.month, 1)
        assert store.monthly_budget_summary(month).total_reviewed_spending_minor == -item.amount_minor
        assert not store.origination_snapshot().events
        store.audit_profile()


def test_same_name_drafts_are_distinct_and_conflicting_draft_names_are_refused(tmp_path):
    path = tmp_path / "drafts.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        draft = preview(store, [select(row)])
        store.post_ordinary_changes(draft)
        key = draft.effects[0].entries[-1].key
        other = preview(store, [select(row, asset="tangible:second", name="Watch", key=key)])
        store.post_ordinary_changes(other)
        assert {item.id for item in store.financial_accounts() if item.product_type == "tangible_asset"} == {
            "tangible:watch",
            "tangible:second",
        }
        assert [item.status for item in store.acquisition_snapshot().acquisitions] == ["retired", "active"]
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 401
        store.audit_profile()


def test_failed_confirm_rolls_back_account_journals_and_metadata(tmp_path, monkeypatch):
    from parsetrail.core import v2_asset_acquisitions as acquisitions

    path = tmp_path / "rollback.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        draft = preview(store, [select(row)])
        revision = store.profile_revision()

        def fail(*_args):
            raise RuntimeError("synthetic acquisition failure")

        monkeypatch.setattr(acquisitions, "insert_ordinary_records", fail)
        with pytest.raises(RuntimeError, match="synthetic acquisition failure"):
            store.post_ordinary_changes(draft)
        assert store.profile_revision() == revision
        assert not store.acquisition_snapshot().acquisitions
        assert not store._active_journal_entries()
        assert not any(item.id == "tangible:watch" for item in store.financial_accounts())
        assert not store.connection.execute("SELECT 1 FROM PostingRequestReceipts").fetchone()


def test_retiring_return_then_purchase_preserves_exact_history_and_restores_source(tmp_path):
    path = tmp_path / "withdraw.db"
    evidence = _profile(path)
    row, refund = tuple(source_observation_reference(evidence, value.row_id) for value in evidence.payload.rows[:2])
    with V2ProfileStore.open(path) as store:
        store.post_ordinary_changes(preview(store, [select(row)]))
        purchase = store.acquisition_snapshot().acquisitions[0]
        returned = store.post_ordinary_changes(
            preview(
                store,
                [
                    changes.OrdinaryChangeSelection(
                        refund, "classify", "asset_purchase_return", return_acquisition_id=purchase.acquisition_id
                    )
                ],
            )
        )
        store.post_ordinary_changes(
            preview(
                store,
                [changes.OrdinaryChangeSelection(refund, "needs_review", expected_entry_key=returned.entry_keys[-1])],
            )
        )
        store.post_ordinary_changes(
            preview(
                store, [changes.OrdinaryChangeSelection(row, "needs_review", expected_entry_key=purchase.entry_key)]
            )
        )
        assert all(item.status == "retired" for item in store.acquisition_snapshot().acquisitions)
        assert store._active_consumed() == {}
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 0
        store.audit_profile()


def test_untyped_asset_journal_is_rejected_by_common_money_read(tmp_path):
    from parsetrail.core.ledger import Allocation, JournalEntry, Posting
    from parsetrail.core.v2_transactions import transaction_scope

    path = tmp_path / "missing.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        store.add_financial_account(
            FinancialAccount("tangible:watch", "Watch", "asset", None, product_type="tangible_asset")
        )
        with pytest.raises(ProfileFormatError, match="asset_acquisition_projection_missing"):
            with transaction_scope(store, write=True):
                entry = JournalEntry(
                    "review:cash:asset_purchase:" + row,
                    "source:" + row,
                    date(2026, 10, 1),
                    "Coffee",
                    (Posting("cash", -401, (Allocation(row, -401),)), Posting("tangible:watch", 401)),
                    reviewed=True,
                    reason="Missing typed decision",
                )
                store._insert_source_journal(entry)
                store.financial_journal_summary(start=date(2026, 10, 1), end=date(2026, 11, 1))
        assert store._active_journal_entries() == ()


def test_stale_preview_has_no_orphan_asset_and_cannot_change_source_date(tmp_path):
    path = tmp_path / "stale.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        draft = preview(store, [select(row)])
        store.add_category_account("expense:late", "Late", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.post_ordinary_changes(draft)
        assert not any(item.id == "tangible:watch" for item in store.financial_accounts())
        with pytest.raises(ProfileFormatError, match="source_date_required"):
            preview(store, [replace(select(row), accounting_date=date(2026, 10, 2))])


def test_planning_target_is_separate_from_expense_categories(tmp_path):
    path = tmp_path / "budget.db"
    _profile(path)
    with V2ProfileStore.open(path) as store:
        before = store.category_accounts()
        store.set_asset_purchase_budget_rate(date(2026, 10, 1), 500000)
        group = next(row for row in store.monthly_budget_summary(date(2026, 10, 1)).categories if row.is_planning_group)
        assert (group.target_minor, group.reviewed_spending_minor, group.remaining_minor) == (500000, 0, 500000)
        assert store.category_accounts() == before


def test_same_day_value_saved_after_return_clears_review_without_new_date(tmp_path):
    path = tmp_path / "same-day.db"
    evidence = _profile(path)
    row, refund = tuple(source_observation_reference(evidence, value.row_id) for value in evidence.payload.rows[:2])
    with V2ProfileStore.open(path) as store:
        store.post_ordinary_changes(preview(store, [select(row)]))
        purchase = store.acquisition_snapshot().acquisitions[0]
        # A point authored before the return cannot acknowledge later evidence,
        # even when both operations share the same calendar date/clock second.
        store.set_tangible_asset_value(
            "tangible:watch", value_date=date(2026, 10, 3), amount_minor=401, reason="Before return"
        )
        store.post_ordinary_changes(
            preview(
                store,
                [
                    changes.OrdinaryChangeSelection(
                        refund, "classify", "asset_purchase_return", return_acquisition_id=purchase.acquisition_id
                    )
                ],
            )
        )
        assert store.acquisition_snapshot().valuation_review_required == ("tangible:watch",)
        store.set_tangible_asset_value(
            "tangible:watch", value_date=date(2026, 10, 3), amount_minor=0, reason="Returned whole item"
        )
        assert store.acquisition_snapshot().valuation_review_required == ()
        assert store.connection.execute("SELECT count(*) FROM AssetValueAcknowledgements").fetchone() == (1,)
        store.audit_profile()
    with V2ProfileStore.open(path) as store:
        assert store.acquisition_snapshot().valuation_review_required == ()


def test_identical_value_reconfirmation_acknowledges_later_return_without_rewriting_value(tmp_path):
    path = tmp_path / "reconfirm.db"
    evidence = _profile(path)
    row, refund = tuple(source_observation_reference(evidence, value.row_id) for value in evidence.payload.rows[:2])
    with V2ProfileStore.open(path) as store:
        store.post_ordinary_changes(preview(store, [select(row)]))
        purchase = store.acquisition_snapshot().acquisitions[0]
        kwargs = {"value_date": date(2026, 10, 3), "amount_minor": 0, "reason": "Explicit current estimate"}
        store.set_tangible_asset_value("tangible:watch", **kwargs)
        before = store.connection.execute("SELECT * FROM TangibleAssetValues").fetchall()
        store.post_ordinary_changes(
            preview(
                store,
                [
                    changes.OrdinaryChangeSelection(
                        refund, "classify", "asset_purchase_return", return_acquisition_id=purchase.acquisition_id
                    )
                ],
            )
        )
        assert store.acquisition_snapshot().valuation_review_required
        store.set_tangible_asset_value("tangible:watch", **kwargs)
        assert store.connection.execute("SELECT * FROM TangibleAssetValues").fetchall() == before
        assert store.acquisition_snapshot().valuation_review_required == ()
        revision = store.profile_revision()
        store.set_tangible_asset_value("tangible:watch", **kwargs)
        assert store.profile_revision() == revision
        store.audit_profile()


def test_export_includes_exact_cost_and_provenance_without_making_it_expense(tmp_path):
    from openpyxl import load_workbook
    from parsetrail.core.v2_report_export import write_reviewed_journal_workbook

    path = tmp_path / "export.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with V2ProfileStore.open(path) as store:
        store.post_ordinary_changes(preview(store, [select(row)]))
        report = store.reviewed_journal_export(start=date(2026, 10, 1), end=date(2026, 11, 1))
        assert len(report.asset_acquisitions) == 1
        assert report.asset_acquisitions[0].cost_qualification == "recorded"
        destination = write_reviewed_journal_workbook(report, tmp_path / "acquisition.xlsx")
    workbook = load_workbook(destination)
    sheet = workbook["Asset Purchase History"]
    assert sheet.max_row == 2
    assert sheet.cell(2, 5).value == row
    assert sheet.cell(2, 8).value == "401"
    assert sheet.cell(2, 13).value == "recorded"


def test_retired_acquisitions_do_not_make_a_complete_expense_budget_unknown(tmp_path):
    path = tmp_path / "inactive-budget.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    month = date(2026, 10, 1)
    with V2ProfileStore.open(path) as store:
        for account in store.category_accounts():
            store.set_category_budget_rate(account.id, month, 10000)
        initial = store.monthly_budget_summary(month)
        saved = store.post_ordinary_changes(preview(store, [select(row)]))
        store.post_ordinary_changes(
            preview(
                store, [changes.OrdinaryChangeSelection(row, "needs_review", expected_entry_key=saved.entry_keys[-1])]
            )
        )
        after = store.monthly_budget_summary(month)
        assert after.total_target_minor == initial.total_target_minor
        assert all(not item.is_planning_group for item in after.categories)


def test_future_valuation_cannot_acknowledge_current_return_for_current_value(tmp_path):
    from datetime import timedelta

    path = tmp_path / "future-value.db"
    evidence = _profile(path)
    row, refund = tuple(source_observation_reference(evidence, value.row_id) for value in evidence.payload.rows[:2])
    with V2ProfileStore.open(path) as store:
        store.post_ordinary_changes(preview(store, [select(row)]))
        purchase = store.acquisition_snapshot().acquisitions[0]
        store.set_tangible_asset_value(
            "tangible:watch", value_date=date(2026, 10, 1), amount_minor=401, reason="Before return"
        )
        store.post_ordinary_changes(
            preview(
                store,
                [
                    changes.OrdinaryChangeSelection(
                        refund, "classify", "asset_purchase_return", return_acquisition_id=purchase.acquisition_id
                    )
                ],
            )
        )
        store.set_tangible_asset_value(
            "tangible:watch", value_date=date.today() + timedelta(days=1), amount_minor=0, reason="Future estimate"
        )
        assert store.acquisition_snapshot().valuation_review_required == ("tangible:watch",)


def test_financed_cost_retains_original_document_without_inventing_bank_source(tmp_path):
    from parsetrail.core.v2_evidence_reference import decode_source_allocation

    from .test_v2_origination import origination_profile
    from .test_v2_origination import preview as origination_preview

    path = tmp_path / "financed-source.db"
    _bank, row = origination_profile(path)
    with V2ProfileStore.open(path) as store:
        store.post_loan_origination(origination_preview(store, row))
        acquisition = store.acquisition_snapshot().acquisitions[0]
        assert acquisition.kind == "financed"
        assert acquisition.source_row_id is None and acquisition.source_account_id is None
        assert acquisition.source_sha256 == decode_source_allocation(row).source_sha256
        original = store.load_original(acquisition.source_sha256)
        assert original.source and original.source_sha256 == acquisition.source_sha256

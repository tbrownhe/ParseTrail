"""User's September loss / October receipt case through public asset services."""

from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSearchScope, AssetReceiptSelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .institution_helpers import add_test_financial_account

DEFINITION = (Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json").read_bytes()
LOSS_DATE, PAYOUT_DATE = date(2025, 9, 9), date(2025, 10, 7)


def test_dated_value_and_exact_delayed_receipt_survive_save_reopen_and_discovery(tmp_path):
    raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        "09/09/2025,Checking A,Near date wrong amount,$1234.55,Unavailable\n"
        "10/07/2025,Checking A,Home Site Claim Payment,$1234.56,Unavailable\n"
        + "".join(f"11/15/2025,Checking A,Newer receipt {i},${i + 200}.00,Unavailable\n" for i in range(700))
    ).encode()
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    path = tmp_path / "context.db"
    scope = AssetReceiptSearchScope(LOSS_DATE, date(2025, 6, 11), date(2025, 12, 8), 123_456)
    with ProfileStore.create(path) as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("bank", "Checking", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "bank")
        gift = AssetEventRequest(
            "gift",
            "Independent asset value",
            date(2024, 9, 9),
            "Gift ownership and independent estimate",
            new_asset=FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"),
            gift_value_minor=200_000,
            gift_annual_rate_basis_points=-1000,
        )
        store.confirm_asset_event(store.preview_asset_event(gift))
        value = store.asset_disposition_values((("watch", LOSS_DATE),))[0]
        assert value.value_date == date(2024, 9, 9)
        assert value.entered_minor == 200_000 and value.estimated_minor == 180_013
        found = store.search_asset_receipts(scope, page_size=10)
        assert found.complete and found.total_count == 702
        exact = found.rows[0]
        assert exact.candidate.identity == receipt and exact.exact_amount
        assert exact.days_difference == 28 and exact.amount_gap_minor == 0 and exact.can_link
        request = AssetEventRequest(
            "theft",
            "Insured theft",
            LOSS_DATE,
            "Explicit claim review",
            asset_account_ids=("watch",),
            has_claim=True,
            claim_status="open",
            expected_compensation_minor=123_456,
            receipts=(AssetReceiptSelection("bank", exact.candidate.identity),),
        )
        saved = store.confirm_asset_event(store.preview_asset_event(request))
        saved_value = store.asset_disposition_values((("watch", LOSS_DATE),))[0]
        assert saved_value.estimated_minor == value.estimated_minor
        assert store.estimated_net_worth_snapshot(as_of=LOSS_DATE, account_ids=("watch",)).known_total_minor == 0
        event = next(event for event in store.asset_events_snapshot().events if event.event_id == saved.event_id)
        assert event.has_claim is True and event.proceeds_minor == 123_456
        # No cannot silently remove the existing insurance money or metadata.
        before = tuple(entry.key for entry in store._active_journal_entries())
        with pytest.raises(ProfileFormatError):
            store.preview_asset_event(
                replace(
                    request,
                    event_id=event.event_id,
                    expected_version=event.version,
                    has_claim=False,
                    claim_status=None,
                    expected_compensation_minor=None,
                )
            )
        assert tuple(entry.key for entry in store._active_journal_entries()) == before
        owned = store.search_asset_receipts(scope, page_size=10).rows[0]
        assert owned.candidate.identity == receipt and not owned.can_link and owned.availability
        assert store.search_asset_receipts(replace(scope, start=date(2023, 1, 1), end=date(2023, 2, 1))).rows == ()
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert store.asset_disposition_values((("watch", LOSS_DATE),))[0].estimated_minor == 180_013
        assert next(e for e in store.asset_events_snapshot().events if e.event_id == saved.event_id).has_claim is True
        assert store._active_consumed()[receipt] == 123_456
        store.audit_profile()

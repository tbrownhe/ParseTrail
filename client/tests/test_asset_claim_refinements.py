"""Explicit claim answers and contextual discovery never create financial facts."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSearchScope, AssetReceiptSelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.origination import project_tangible_value
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .institution_helpers import add_test_financial_account
from .test_ordinary_batch import DEFINITION, _profile


def save(store, request):
    return store.confirm_asset_event(store.preview_asset_event(request))


def gift(store, *, rate=0):
    return save(
        store,
        AssetEventRequest(
            "gift",
            "Watch gift",
            date(2024, 1, 1),
            "Received gift",
            new_asset=FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"),
            gift_value_minor=200000,
            gift_annual_rate_basis_points=rate,
        ),
    )


@pytest.mark.parametrize("answer", [None, 0, 1, "no"])
def test_loss_requires_a_real_explicit_boolean_answer(tmp_path, answer):
    with ProfileStore.create(tmp_path / "choice.db") as store:
        gift(store)
        changes = store.connection.total_changes
        with pytest.raises(ProfileFormatError, match="claim_choice"):
            store.preview_asset_event(
                AssetEventRequest("theft", "Loss", date(2025, 9, 9), "Review", ("watch",), has_claim=answer)
            )
        assert store.connection.total_changes == changes
        assert not store._active_journal_entries()


@pytest.mark.parametrize("answer", [False, True])
def test_explicit_answer_is_durable_and_metadata_changes_create_no_money(tmp_path, answer):
    path = tmp_path / "claim.db"
    with ProfileStore.create(path) as store:
        gift(store)
        request = AssetEventRequest(
            "theft",
            "Loss",
            date(2025, 9, 9),
            "Review",
            ("watch",),
            has_claim=answer,
            claim_status="open" if answer else None,
        )
        preview = store.preview_asset_event(request)
        choice = [effect for effect in preview.effects if effect.action == "claim_choice"]
        assert len(choice) == 1
        assert choice[0].description == "Insurance claim: " + ("Yes" if answer else "No")
        assert choice[0].account_id is None and choice[0].amount_minor is None
        result = store.confirm_asset_event(preview)
        assert not store._active_journal_entries()
        event = store.asset_events_snapshot(event_id=result.event_id).events[0]
        assert event.has_claim is answer
        proposed = AssetEventRequest(
            event.kind,
            "New label",
            event.event_date,
            "Correct label",
            ("watch",),
            event_id=event.event_id,
            expected_version=event.version,
            has_claim=answer,
            claim_status=event.claim_status,
        )
        saved = save(store, proposed)
        assert not saved.entry_keys
        assert store.asset_events_snapshot(event_id=result.event_id).events[0].has_claim is answer
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert store.asset_events_snapshot(event_id=result.event_id).events[0].has_claim is answer


def test_no_answer_cannot_silently_drop_claim_metadata_or_receipts(tmp_path):
    path = tmp_path / "conflict.db"
    evidence = _profile(path)
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        for changes in (
            {"claim_status": "open"},
            {"insurer": "Insurer"},
            {"expected_compensation_minor": 0},
            {"receipts": (AssetReceiptSelection("bank", receipt),)},
        ):
            with pytest.raises(ProfileFormatError, match="no_claim_conflicts"):
                store.preview_asset_event(
                    AssetEventRequest("theft", "Loss", date(2026, 10, 2), "Review", has_claim=False, **changes)
                )
        assert not store._active_journal_entries()


@pytest.mark.parametrize("rate", [-1000, 0, 1000, None])
def test_value_is_projected_at_the_exact_loss_date_even_after_saved_loss(tmp_path, rate):
    with ProfileStore.create(tmp_path / "value.db") as store:
        gift(store, rate=rate)
        target = date(2025, 9, 9)
        before = store.asset_disposition_values((("watch", target),))[0]
        expected = project_tangible_value(200000, rate, date(2024, 1, 1), target)
        assert before.estimated_minor == expected
        assert before.entered_minor == 200000 and before.value_date == date(2024, 1, 1)
        save(store, AssetEventRequest("theft", "Loss", target, "Uninsured loss", ("watch",), has_claim=False))
        after = store.asset_disposition_values((("watch", target),))[0]
        assert after.estimated_minor == expected
        assert store.tangible_asset_values(as_of=target) == ()
        assert store.estimated_net_worth_snapshot(as_of=target, account_ids=("watch",)).known_total_minor == 0
        assert store.asset_disposition_values((("watch", date(2023, 12, 31)),))[0].estimated_minor is None
        assert not store._active_journal_entries()


def search_profile(path, *, newer=700):
    raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        "10/07/2025,Checking A,Exact insurer payout,$2468.00,Unavailable\n"
        "09/10/2025,Checking A,Close wrong amount,$2467.00,Unavailable\n"
        + "".join(f"11/20/2025,Checking A,Later receipt {number},$100.00,Unavailable\n" for number in range(newer))
    ).encode()
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    return evidence


SCOPE = AssetReceiptSearchScope(date(2025, 9, 9), date(2025, 6, 11), date(2025, 12, 8), 246800)


def test_complete_scope_ranking_finds_28_day_exact_payout_beyond_600_newer_rows(tmp_path):
    path = tmp_path / "search.db"
    evidence = search_profile(path)
    exact = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        broad = store.search_asset_receipts(SCOPE, page_size=10)
        assert broad.complete and broad.total_count == 702
        assert broad.rows[0].candidate.identity == exact
        assert broad.rows[0].days_difference == 28 and broad.rows[0].amount_gap_minor == 0
        narrowed = store.search_asset_receipts(replace(SCOPE, description="Exact insurer"))
        assert len(narrowed.rows) == 1 and narrowed.rows[0].candidate.identity == exact
        by_date = store.search_asset_receipts(replace(SCOPE, sort_order="closest_date"))
        assert by_date.rows[0].candidate.description == "Close wrong amount"
        no_amount = store.search_asset_receipts(replace(SCOPE, target_amount_minor=None))
        assert no_amount.rows[0].candidate.description == "Close wrong amount"
        empty = store.search_asset_receipts(replace(SCOPE, start=date(2000, 1, 1), end=date(2000, 1, 2)))
        assert empty.total_count == 0 and empty.rows == () and empty.complete
        assert store.search_asset_receipts(SCOPE, page=1, page_size=10).rows != broad.rows


def test_owned_exact_match_stays_discoverable_but_cannot_be_linked_again(tmp_path):
    path = tmp_path / "owned.db"
    evidence = search_profile(path, newer=2)
    exact = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        save(
            store,
            AssetEventRequest(
                "theft",
                "Other saved claim",
                date(2025, 9, 9),
                "Reviewed payer",
                has_claim=True,
                claim_status="open",
                receipts=(AssetReceiptSelection("bank", exact),),
            ),
        )
        result = store.search_asset_receipts(SCOPE)
        assert result.rows[0].candidate.identity == exact
        assert result.rows[0].can_link is False and result.rows[0].owner_kind == "asset_event"
        assert "Other saved claim" in result.rows[0].availability
        with pytest.raises(ProfileFormatError, match="already_owned"):
            store.preview_asset_event(
                AssetEventRequest(
                    "theft",
                    "Duplicate",
                    date(2025, 9, 9),
                    "Review",
                    has_claim=True,
                    receipts=(AssetReceiptSelection("bank", exact),),
                )
            )


def test_search_limit_and_cancellation_are_explicit(tmp_path, monkeypatch):
    from parsetrail.core import asset_receipt_search

    path = tmp_path / "limit.db"
    search_profile(path, newer=2)
    with ProfileStore.open(path) as store:
        monkeypatch.setattr(asset_receipt_search, "MAX_SEARCH_ROWS", 3)
        result = store.search_asset_receipts(SCOPE)
        assert not result.complete and result.total_count == 4 and result.rows == ()
        assert "Narrow" in result.limit_note and result.accounts
        with pytest.raises(ProfileFormatError, match="cancelled"):
            store.search_asset_receipts(SCOPE, cancelled=lambda: True)


def test_known_liability_rows_do_not_consume_bank_search_limit(tmp_path, monkeypatch):
    from parsetrail.core import asset_receipt_search

    raw = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        "10/07/2025,Checking,Insurer Straße,$2468.00,Unavailable\n"
        + "".join(f"09/09/2025,Card,Card credit {number},$2468.00,Unavailable\n" for number in range(10))
    ).encode()
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    with ProfileStore.create(tmp_path / "liability.db") as store:
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        for key, source, kind in (("cash", "Checking", "asset"), ("card", "Card", "liability")):
            add_test_financial_account(store, FinancialAccount(key, source, kind, "synthetic"))
            store.bind_source_account(evidence.source_sha256, source, "opaque", key)
        monkeypatch.setattr(asset_receipt_search, "MAX_SEARCH_ROWS", 2)
        result = store.search_asset_receipts(SCOPE)
        assert result.complete and result.total_count == 1
        assert result.rows[0].candidate.description == "Insurer Straße"
        folded = store.search_asset_receipts(replace(SCOPE, description="STRASSE"))
        assert folded.rows == result.rows


def test_search_is_presentation_only_and_write_selection_rechecks_current_owner(tmp_path):
    path = tmp_path / "authority.db"
    evidence = search_profile(path, newer=2)
    exact = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        available = store.search_asset_receipts(SCOPE).rows[0]
        assert available.can_link and available.candidate.identity == exact
        # A narrower presentation window cannot forbid an independently confirmed
        # exact source; conversely a previously displayed suggestion is no authority.
        assert (
            store.search_asset_receipts(replace(SCOPE, start=date(2025, 9, 9), end=date(2025, 9, 10))).total_count == 1
        )
        save(
            store,
            AssetEventRequest(
                "theft",
                "First",
                date(2025, 9, 9),
                "Confirmed actual source",
                has_claim=True,
                receipts=(AssetReceiptSelection("bank", exact),),
            ),
        )
        with pytest.raises(ProfileFormatError, match="already_owned"):
            store.preview_asset_event(
                AssetEventRequest(
                    "theft",
                    "Stale suggestion",
                    date(2025, 9, 9),
                    "Review",
                    has_claim=True,
                    receipts=(AssetReceiptSelection("bank", available.candidate.identity),),
                )
            )


def test_bulk_value_inspection_skips_withdrawn_gift_points_and_never_reads_originals(tmp_path):
    with ProfileStore.create(tmp_path / "points.db") as store:
        result = gift(store, rate=0)
        event = store.asset_events_snapshot(event_id=result.event_id).events[0]
        save(
            store,
            AssetEventRequest(
                "gift",
                event.name,
                event.event_date,
                "Remove mistaken value",
                ("watch",),
                event_id=event.event_id,
                expected_version=event.version,
            ),
        )
        reads = []
        store.connection.set_trace_callback(reads.append)
        try:
            value = store.asset_disposition_values((("watch", date(2025, 9, 9)),))[0]
        finally:
            store.connection.set_trace_callback(None)
        assert value.estimated_minor is None and value.value_revision_id is None
        assert not any("sourceoriginals" in sql.casefold() for sql in reads)


def test_search_query_count_stays_bounded_and_does_not_read_source_blobs(tmp_path):
    counts = []
    for count in (1, 700):
        path = tmp_path / f"search-{count}.db"
        search_profile(path, newer=count)
        with ProfileStore.open(path) as store:
            reads = []
            store.connection.set_trace_callback(reads.append)
            try:
                result = store.search_asset_receipts(SCOPE)
            finally:
                store.connection.set_trace_callback(None)
            assert result.complete and result.total_count == count + 2
            assert not any("sourceoriginals" in sql.casefold() for sql in reads)
            counts.append(sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in reads))
    assert counts[1] <= counts[0] + 5, counts

"""Whole-scope resolution saves links and only missing financial sides atomically."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_ordinary_batch import OrdinaryBatchCancelled
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_resolution_batch import pair_key, preview_digest
from parsetrail.core.v2_transfer_batch import TransferBatchCancelled

from .test_v2_pending_transfers import designate
from .test_v2_review_read_performance import _tamper
from .test_v2_transfer_batch import _profile

PREFS = V2Preferences()


def prepared(path, *, designated=True, competing=False):
    evidence = _profile(path, competing=competing)
    rows = evidence.payload.rows
    with V2ProfileStore.open(path) as store:
        if designated:
            designate(store, source_observation_reference(evidence, rows[3].row_id))
        for row in rows[:3]:
            frame = store.resolution_snapshot(preferences=PREFS)
            store.post_unresolved_transfer(
                source_observation_reference(evidence, row.row_id),
                preferences=PREFS,
                expected_basis_sha256=frame.basis_sha256,
                reason="Initial Review",
            )
    return evidence


def proposal(store):
    plan = store.prepare_transfer_resolutions(preferences=PREFS)
    return store.preview_transfer_resolutions(
        plan, tuple(pair_key(pair) for pair in plan.ready_pairs), reason="Initial Review"
    )


def counts(store):
    return tuple(
        store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in (
            "JournalEntries",
            "JournalAllocations",
            "UnresolvedTransferLegs",
            "TransferResolutionLinks",
            "TransferResolutionActions",
        )
    )


def test_mixed_link_only_and_missing_side_preview_save_retry_and_unlink(tmp_path):
    path = tmp_path / "resolution.db"
    prepared(path)
    before = path.read_bytes()
    with V2ProfileStore.open(path, read_only=True) as store:
        preview = proposal(store)
        assert preview.new_entry_count == preview.link_only_count == 1
        assert len(preview.plan.ready_pairs) == 2 and preview.plan.conflicts == ()
        assert counts(store) == (3, 3, 3, 0, 0)
    assert path.read_bytes() == before
    with V2ProfileStore.open(path) as store:
        result = store.post_transfer_resolutions(preview)
        assert len(result.links) == 2 and len(result.added_entry_keys) == 1 and not result.already_saved
        assert counts(store) == (4, 4, 4, 2, 0)
        retry = store.post_transfer_resolutions(preview)
        assert retry.already_saved and retry.links == result.links and retry.added_entry_keys == result.added_entry_keys
        assert counts(store) == (4, 4, 4, 2, 0)
        assert store.account_positions(as_of=date(2026, 1, 4)).transfer_clearing_debit_minor == 1000
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 1, 1), end=date(2026, 2, 1)).total_minor
            == 0
        )
        link = result.links[0]
        store.withdraw_transfer_resolution(link.link_id, expected_version=link.version, reason="Wrong relationship")
        assert counts(store) == (4, 4, 4, 2, 1)
        with pytest.raises(ProfileFormatError, match="retired"):
            store.post_transfer_resolutions(preview)
        assert counts(store) == (4, 4, 4, 2, 1)
        assert not hasattr(store, "_transfer_verified_sources") and not getattr(store, "_source_read_evidence", None)


@pytest.mark.parametrize("failure", ["link", "cancel"])
def test_missing_side_and_first_link_roll_back_with_the_whole_set(tmp_path, failure):
    path = tmp_path / "resolution.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        preview = proposal(store)
        if failure == "link":
            store.connection.execute(
                "CREATE TEMP TRIGGER fail_second BEFORE INSERT ON TransferResolutionLinks "
                "WHEN (SELECT count(*) FROM TransferResolutionLinks)=1 BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        with pytest.raises(sqlite3.IntegrityError if failure == "link" else OrdinaryBatchCancelled):
            store.post_transfer_resolutions(
                preview, cancelled=(lambda: counts(store)[3] > 0) if failure == "cancel" else None
            )
        assert counts(store) == (3, 3, 3, 0, 0)
        assert not store.connection.in_transaction and not hasattr(store, "_transfer_verified_sources")


def test_undesigned_and_ambiguous_competitors_are_not_automatically_ready(tmp_path):
    path = tmp_path / "resolution.db"
    prepared(path, designated=False, competing=True)
    with V2ProfileStore.open(path) as store:
        plan = store.prepare_transfer_resolutions(preferences=PREFS)
        assert plan.ready_pairs == () and len(plan.conflicts) == 3
        chosen = tuple(
            pair_key(pair)
            for pair in plan.snapshot.candidates
            if not pair.incoming_id.startswith("row:") or pair.day_gap == 0
        )
        assert len(chosen) == 2
        with pytest.raises(ProfileFormatError, match="requires_manual_review"):
            store.preview_transfer_resolutions(plan, chosen, reason="Initial Review")
        preview = store.preview_transfer_resolutions(
            plan, chosen, manual_pairs=chosen, reason="Owned sources individually reviewed"
        )
        assert store.post_transfer_resolutions(preview).links
        assert counts(store) == (4, 4, 4, 2, 0)


def test_tampered_effects_and_truncated_saved_selection_cannot_claim_a_retry(tmp_path):
    path = tmp_path / "resolution.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        preview = proposal(store)
        altered = replace(preview, added_movements=())
        altered = replace(altered, preview_sha256=preview_digest(altered))
        with pytest.raises(ProfileFormatError, match="effects_changed"):
            store.post_transfer_resolutions(altered)
        assert counts(store) == (3, 3, 3, 0, 0)
        store.post_transfer_resolutions(preview)
        truncated = replace(preview, pairs=preview.pairs[:1], added_movements=())
        truncated = replace(truncated, preview_sha256=preview_digest(truncated))
        with pytest.raises(ProfileFormatError, match="plan_changed"):
            store.post_transfer_resolutions(truncated)
        assert counts(store) == (4, 4, 4, 2, 0)


def test_cloned_profile_and_changed_scope_are_refused_before_writes(tmp_path):
    path = tmp_path / "resolution.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        preview = proposal(store)
        store.add_category_account("expense:new", "New", "expense")
        with pytest.raises(ProfileFormatError, match="plan_changed"):
            store.post_transfer_resolutions(preview)
        assert counts(store) == (3, 3, 3, 0, 0)
        plan = store.prepare_transfer_resolutions(preferences=PREFS)
    clone = V2ProfileStore.snapshot_to(path, tmp_path / "clone.db")
    with V2ProfileStore.open(clone) as store:
        with pytest.raises(ProfileFormatError, match="plan_changed"):
            store.preview_transfer_resolutions(
                plan, tuple(pair_key(pair) for pair in plan.ready_pairs), reason="Initial Review"
            )
        with pytest.raises(ProfileFormatError, match="profile_changed"):
            store.post_transfer_resolutions(preview)


def test_cancel_and_corruption_do_not_leave_operation_trust(tmp_path):
    path = tmp_path / "resolution.db"
    evidence = prepared(path)
    with V2ProfileStore.open(path, read_only=True) as store:
        with pytest.raises((OrdinaryBatchCancelled, TransferBatchCancelled)):
            store.prepare_transfer_resolutions(preferences=PREFS, cancelled=lambda: True)
        assert not hasattr(store, "_transfer_verified_sources") and not store.connection.in_transaction
    _tamper(
        path,
        evidence.source_sha256,
        "SourceOriginals",
        "UPDATE SourceOriginals SET content=? WHERE source_id=(SELECT id FROM Sources WHERE sha256=?)",
        lambda source: (b"changed", bytes.fromhex(source)),
    )
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
        V2ProfileStore.open(path, read_only=True)
    assert path.read_bytes() == before


def test_withdrawn_intent_stays_manual_and_reclassification_stays_consumed(tmp_path):
    path = tmp_path / "resolution.db"
    evidence = prepared(path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[3].row_id)
    with V2ProfileStore.open(path) as store:
        frame = store.pending_transfer_snapshot()
        prior = next(item for item in frame.rows if item.row_id == row_id)
        store.withdraw_pending_transfer(
            row_id,
            expected_basis_sha256=frame.basis_sha256,
            expected_revision_id=prior.revision_id,
            reason="Receipt needs ordinary review",
        )
        plan = store.prepare_transfer_resolutions(preferences=PREFS)
        assert len(plan.ready_pairs) == 1
        candidate = next(pair for pair in plan.conflicts if pair.incoming_id == "row:" + row_id)
        assert not candidate.automatic
        store.add_category_account("income:other", "Other income", "income")
        store.post_reviewed_cash_category(row_id, "income:other", purpose="income", reason="Ordinary income reviewed")
        plan = store.prepare_transfer_resolutions(preferences=PREFS)
        assert all(pair.incoming_id != "row:" + row_id for pair in plan.snapshot.candidates)


def test_stale_designation_context_requires_new_explicit_review(tmp_path):
    path = tmp_path / "resolution.db"
    evidence = prepared(path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[3].row_id)
    with V2ProfileStore.open(path) as store:
        store.update_financial_account(FinancialAccount("b", "Renamed savings", "asset", "synthetic"))
        state = next(item for item in store.pending_transfer_snapshot().rows if item.row_id == row_id)
        assert state.status == "stale"
        plan = store.prepare_transfer_resolutions(preferences=PREFS)
        assert len(plan.ready_pairs) == 1
        assert not next(pair for pair in plan.conflicts if pair.incoming_id == "row:" + row_id).automatic
        designate(store, row_id, reason="Confirm renamed account intent")
        assert len(store.prepare_transfer_resolutions(preferences=PREFS).ready_pairs) == 2


def test_frozen_plan_and_preview_hashes_preserve_the_complete_canonical_graph(tmp_path):
    import hashlib
    import json
    from dataclasses import asdict

    from parsetrail.core.v2_resolution_batch import _plan_digest

    path = tmp_path / "canonical-scope.db"
    prepared(path, competing=True)
    with V2ProfileStore.open(path) as store:
        plan = store.prepare_transfer_resolutions(preferences=PREFS)
        # Keep manual competitors and every raw alternative in the same hashed
        # scope; direct encoding must produce exactly the former canonical bytes.
        pair = next(pair for pair in plan.snapshot.candidates if pair.posting_allowed)
        requested = store.preview_transfer_resolutions(
            plan, (pair_key(pair),), manual_pairs=(pair_key(pair),), reason="Exact complete scope"
        )
    for model, field, tag, digest in (
        (plan, "plan_sha256", "resolution-plan-1", _plan_digest),
        (requested, "preview_sha256", "resolution-set-1", preview_digest),
    ):
        copied = asdict(model)
        copied.pop(field)
        original = hashlib.sha256(
            json.dumps([tag, copied], sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()
        assert digest(model) == original == getattr(model, field)


def test_isolated_source_is_omitted_but_still_invalidates_the_complete_plan(tmp_path):
    from parsetrail.core.v2_source_pipeline import build_source_evidence

    from .test_v2_transfers import BANK_DEFINITION

    path = tmp_path / "isolated-scope.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        old = proposal(store)
        source = (
            b"Date,Account,Description,Amount,ReportedBalance\n"
            b"01/06/2026,Checking A,Independent outlay,-$37.00,$933.00\n"
        )
        evidence = build_source_evidence(source, BANK_DEFINITION, suffix=".csv")
        store.import_source(source, BANK_DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "a")
        current = store.prepare_transfer_resolutions(preferences=PREFS)
        assert current.snapshot.items == old.plan.snapshot.items
        assert current.snapshot.candidates == old.plan.snapshot.candidates
        assert current.snapshot.basis_sha256 != old.plan.snapshot.basis_sha256
        before = counts(store)
        with pytest.raises(ProfileFormatError, match="plan_changed"):
            store.post_transfer_resolutions(old)
        assert counts(store) == before
        result = store.post_transfer_resolutions(proposal(store))
        assert len(result.links) == 2
        row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        frame = store.resolution_snapshot(preferences=PREFS)
        posted = store.post_unresolved_transfer(
            row, preferences=PREFS, expected_basis_sha256=frame.basis_sha256, reason="Reviewed isolated owned outflow"
        )
        plan = store.prepare_transfer_resolutions(preferences=PREFS)
        assert posted.id in plan.missing_item_ids
    with V2ProfileStore.open(path, read_only=True) as store:
        assert len(store.resolution_snapshot(preferences=PREFS).links) == 2

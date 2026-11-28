"""One single-source confirmation shares preflight and validates the whole append."""

import json
import sqlite3
from dataclasses import asdict
from types import SimpleNamespace

import pytest
from parsetrail.core import v2_resolution
from parsetrail.core.v2_ordinary_batch import (
    OrdinaryBatchCancelled,
    OrdinaryCategorySelection,
    OrdinarySourceContext,
    OrdinaryTransferSelection,
)
from parsetrail.core.v2_pending_transfers import _context, _digest
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_settlements import TransferMovement
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_ordinary_batch import DEFINITION
from .v2_institution_helpers import add_test_financial_account


def setup(store, count, kind):
    raw = b"Date,Account,Description,Amount,ReportedBalance\n"
    for index in range(count):
        amount = "$0.00" if kind == "zero" else f"-${10 + index}.01"
        raw += f"10/01/2026,Checking A,Synthetic {index},{amount},Unavailable\n".encode()
    evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
    store.import_source(raw, DEFINITION, evidence, suffix=".csv")
    add_test_financial_account(store, FinancialAccount("cash", "Cash", "asset", "synthetic"))
    store.add_category_account("food", "Food", "expense")
    store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    return evidence


def preview(store, evidence, kind, *, frame=None):
    from parsetrail.core.v2_evidence_reference import ExtractionNodeRef, encode_source_allocation
    from parsetrail.core.v2_extraction_canonical import extraction_fingerprint

    frame = frame or store.source_interpretation_snapshot(evidence.source_sha256, kind="cash")
    fingerprint = extraction_fingerprint(evidence).hex()
    references = tuple(
        encode_source_allocation(ExtractionNodeRef(evidence.source_sha256, fingerprint, row.row_id))
        for row in evidence.payload.rows
    )
    return store.preview_reviewed_ordinary_batch(
        evidence.source_sha256,
        kind="cash",
        selections=tuple(
            OrdinaryTransferSelection(reference)
            if kind == "transfer"
            else OrdinaryCategorySelection(reference, "food", "expense")
            for reference in references
        ),
        reason="Explicit complete synthetic selection",
        expected_basis_sha256=frame.basis_sha256,
    )


@pytest.mark.parametrize("kind", ["category", "transfer", "zero"])
@pytest.mark.parametrize("count", [1, 40, 400])
def test_single_source_inventory_reads_are_per_phase_not_per_selected_row(tmp_path, kind, count):
    with V2ProfileStore.create(tmp_path / "batch.db") as store:
        evidence = setup(store, count, kind)
        frame = store.source_interpretation_snapshot(evidence.source_sha256, kind="cash")
        sql = []
        store.connection.set_trace_callback(sql.append)
        proposed = preview(store, evidence, kind, frame=frame)
        preview_sql, sql[:] = tuple(sql), []
        saved = store.post_reviewed_ordinary_batch(proposed)
        post_sql = tuple(sql)
        store.connection.set_trace_callback(None)
        for statements in (preview_sql, post_sql):
            # A second ledger catalog is the independent post-write leg check.
            assert sum(query == "SELECT key,name,kind,currency,role,purpose FROM Accounts" for query in statements) <= 2
            assert sum("FROM CurrentSourceConsumption c JOIN SourceObservations" in query for query in statements) <= 5
            assert sum("FROM ZeroAmountReviews v LEFT JOIN SourceFactNodes" in query for query in statements) <= 1
            assert not any(
                query.startswith("SELECT kind,currency,tracking_scope FROM Accounts WHERE") for query in statements
            )
            assert sum("WHERE p.revision_id IN" in query for query in statements) <= 1
            assert sum("WHERE z.revision_id IN" in query for query in statements) <= 1
        assert not saved.already_posted
        retry = store.post_reviewed_ordinary_batch(proposed)
        assert retry.already_posted and retry.entry_keys == saved.entry_keys
        if kind == "zero":
            assert store._active_consumed() == {} and saved.entry_keys == ()
            assert len(saved.zero_review_revision_ids) == count
        else:
            assert store._active_consumed() == {
                selection.row_id: row.amount.minor
                for selection, row in zip(proposed.selections, evidence.payload.rows, strict=True)
            }
            assert len(saved.entry_keys) == count
            assert all(
                sum(posting.amount_minor for posting in entry.postings) == 0
                for entry in store._active_journal_entries()
            )


@pytest.mark.parametrize("failure", ["refuse", "cancel"])
def test_complete_post_append_validation_failure_rolls_back_every_effect(tmp_path, monkeypatch, failure):
    with V2ProfileStore.create(tmp_path / "rollback.db") as store:
        evidence = setup(store, 8, "transfer")
        proposed = preview(store, evidence, "transfer")
        original = v2_resolution.transfer_legs
        checked = []

        def validate_after_complete_append(owner):
            size = owner.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone()[0]
            assert size == 8
            result = original(owner)
            checked.append(size)
            if failure == "refuse":
                raise ProfileFormatError("injected_post_append_refusal")
            return result

        monkeypatch.setattr(v2_resolution, "transfer_legs", validate_after_complete_append)
        with pytest.raises(ProfileFormatError if failure == "refuse" else OrdinaryBatchCancelled):
            store.post_reviewed_ordinary_batch(
                proposed, cancelled=lambda: bool(checked) if failure == "cancel" else False
            )
        assert checked == [8]
        for table in (
            "JournalEntries",
            "JournalAllocations",
            "PendingTransferReviews",
            "UnresolvedTransferLegs",
            "PostingRequestReceipts",
        ):
            assert store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        assert not store.connection.in_transaction
        monkeypatch.setattr(v2_resolution, "transfer_legs", original)
        assert len(store.post_reviewed_ordinary_batch(proposed).entry_keys) == 8


def test_single_source_discards_preflight_context_before_first_write(tmp_path, monkeypatch):
    captured = []
    original = OrdinarySourceContext.__init__

    def track(context, store, **kwargs):
        original(context, store, **kwargs)
        captured.append(context)

    monkeypatch.setattr(OrdinarySourceContext, "__init__", track)
    with V2ProfileStore.create(tmp_path / "lifetime.db") as store:
        evidence = setup(store, 2, "category")
        proposed = preview(store, evidence, "category")
        apply = store._apply_ordinary_batch

        def after_release(*args, **kwargs):
            assert captured and all(not context.active and context.connection is None for context in captured)
            return apply(*args, **kwargs)

        monkeypatch.setattr(store, "_apply_ordinary_batch", after_release)
        store.post_reviewed_ordinary_batch(proposed)


def test_batched_pending_context_matches_independent_logical_facts_digest():
    from parsetrail.core.v2_evidence_reference import ExtractionNodeRef, encode_source_allocation

    source, unrelated, fingerprint = "a" * 64, "b" * 64, "c" * 64
    row = encode_source_allocation(ExtractionNodeRef(source, fingerprint, "1" * 64))
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(
            "CREATE TABLE Accounts(id INTEGER,key TEXT,kind TEXT,currency TEXT,tracking_scope TEXT);"
            "CREATE TABLE Sources(id INTEGER,sha256 BLOB);"
            "CREATE TABLE SourceExtractions(id INTEGER,source_id INTEGER,canonical_sha256 BLOB);"
            "CREATE TABLE SourceFactNodes(node_id INTEGER,extraction_id INTEGER,logical_id BLOB);"
            "CREATE TABLE SourceObservations(row_id INTEGER,extraction_id INTEGER);"
            "CREATE TABLE JournalEntries(entry_id INTEGER,key TEXT);"
            "CREATE TABLE JournalAllocations(row_id INTEGER,entry_id INTEGER,amount_minor INTEGER);"
            "CREATE TABLE SourceOverlapReviews(left_row_id INTEGER,right_row_id INTEGER,revision_id INTEGER,decision TEXT,retained_row_id INTEGER);"
            "CREATE TABLE BindingCorrections(extraction_id INTEGER,correction_id INTEGER);"
            "INSERT INTO Accounts VALUES (1,'cash','asset','USD','account_total');"
            "INSERT INTO SourceObservations VALUES (1,1),(2,2),(3,2);"
            "INSERT INTO JournalEntries VALUES (1,'z'),(2,'unrelated'),(3,'a');"
            "INSERT INTO JournalAllocations VALUES (1,1,-100),(2,2,-7),(1,3,-100);"
            "INSERT INTO SourceOverlapReviews VALUES (2,1,4,'repeat',1),(1,3,2,'distinct',NULL);"
            "INSERT INTO BindingCorrections VALUES (1,7),(2,3),(1,2);"
        )
        connection.executemany(
            "INSERT INTO Sources VALUES (?,?)", ((1, bytes.fromhex(source)), (2, bytes.fromhex(unrelated)))
        )
        connection.executemany(
            "INSERT INTO SourceExtractions VALUES (?,?,?)",
            ((1, 1, bytes.fromhex(fingerprint)), (2, 2, bytes.fromhex("d" * 64))),
        )
        connection.executemany(
            "INSERT INTO SourceFactNodes VALUES (?,?,?)",
            ((1, 1, bytes.fromhex("1" * 64)), (2, 2, bytes.fromhex("2" * 64)), (3, 2, bytes.fromhex("3" * 64))),
        )
        store = SimpleNamespace(connection=connection, _read_snapshot_cached=lambda _name, build: build())
        movement = TransferMovement(
            row, source, "cash", "Cash", "asset", "2026-10-01", "observed", True, -100, "Synthetic"
        )
        for releasing in ((), ("a",)):
            # Explicit portable facts independently establish membership, order,
            # released-entry exclusion and source-scoped correction history.
            expected = _digest(
                [
                    asdict(movement),
                    ("asset", "USD", "account_total"),
                    [(key, -100) for key in ("a", "z") if key not in releasing],
                    [(2, "distinct", None), (4, "repeat", row)],
                    [(2,), (7,)],
                ]
            )
            assert _context(store, movement, releasing) == expected


@pytest.mark.parametrize("kind", ["transfer", "zero"])
def test_retry_requires_its_original_receipt_even_when_effects_exist(tmp_path, kind):
    with V2ProfileStore.create(tmp_path / "receipt.db") as store:
        evidence = setup(store, 2, kind)
        proposed = preview(store, evidence, kind)
        original = store.post_reviewed_ordinary_batch(proposed)
        trigger = store.connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='immutable_PostingRequestReceipts_delete'"
        ).fetchone()[0]
        store.connection.execute("DROP TRIGGER immutable_PostingRequestReceipts_delete")
        store.connection.execute("DELETE FROM PostingRequestReceipts")
        store.connection.execute(trigger)
        with pytest.raises(ProfileFormatError, match="ordinary_review_receipt_missing"):
            store.post_reviewed_ordinary_batch(proposed)
        assert len(original.resolution_event_ids or original.zero_review_revision_ids) == 2
        assert store.connection.execute("SELECT count(*) FROM PostingRequestReceipts").fetchone() == (0,)


@pytest.mark.parametrize("kind,table", [("transfer", "PendingTransferReviews"), ("zero", "ZeroAmountReviews")])
@pytest.mark.parametrize("change", ["alter", "missing"])
def test_receipt_independently_refuses_tampered_or_missing_selected_saved_rows(tmp_path, kind, table, change):
    from parsetrail.core.v2_profile_store import _decode_journal
    from parsetrail.core.v2_transaction_posting import _receipt_effects

    with V2ProfileStore.create(tmp_path / "effects.db") as store:
        evidence = setup(store, 2, kind)
        proposed = preview(store, evidence, kind)
        store.post_reviewed_ordinary_batch(proposed)
        payload, result = store.connection.execute(
            "SELECT request_payload,result_payload FROM PostingRequestReceipts"
        ).fetchone()
        payload, result = json.loads(payload), json.loads(result)
        with pytest.raises(RuntimeError, match="rollback probe"):
            with store._atomic_write("receipt_effect_probe"):
                action = "update" if change == "alter" else "delete"
                trigger = store.connection.execute(
                    "SELECT sql FROM sqlite_master WHERE name=?", (f"immutable_{table}_{action}",)
                ).fetchone()[0]
                store.connection.execute(f"DROP TRIGGER immutable_{table}_{action}")
                if change == "alter":
                    store.connection.execute(f"UPDATE {table} SET reason='Not the confirmed request'")
                else:
                    store.connection.execute(
                        f"DELETE FROM {table} WHERE revision_id=(SELECT max(revision_id) FROM {table})"
                    )
                store.connection.execute(trigger)
                with pytest.raises(ProfileFormatError, match="posting_receipt_effects_integrity"):
                    _receipt_effects(store.connection, "ordinary_review", payload, result, _decode_journal)
                # Retry owns an additional fresh history/basis check. Its
                # refusal may occur before receipt creation is reached.
                with pytest.raises(ProfileFormatError):
                    store.post_reviewed_ordinary_batch(proposed)
                raise RuntimeError("rollback probe")
        assert store.post_reviewed_ordinary_batch(proposed).already_posted


@pytest.mark.parametrize(
    "kind,field", [("transfer", "pending_transfer_revision_ids"), ("zero", "zero_review_revision_ids")]
)
def test_batched_receipt_lookup_preserves_confirmed_row_order(tmp_path, kind, field):
    from parsetrail.core.v2_profile_store import _decode_journal
    from parsetrail.core.v2_transaction_posting import _receipt_effects

    with V2ProfileStore.create(tmp_path / "order.db") as store:
        evidence = setup(store, 2, kind)
        proposed = preview(store, evidence, kind)
        store.post_reviewed_ordinary_batch(proposed)
        payload, result = store.connection.execute(
            "SELECT request_payload,result_payload FROM PostingRequestReceipts"
        ).fetchone()
        payload, result = json.loads(payload), json.loads(result)
        with transaction_scope(store):
            _receipt_effects(store.connection, "ordinary_review", payload, result, _decode_journal)
            result[field].reverse()
            with pytest.raises(ProfileFormatError, match="posting_receipt_effects_integrity"):
                _receipt_effects(store.connection, "ordinary_review", payload, result, _decode_journal)

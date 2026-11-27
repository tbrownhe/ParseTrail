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
    frame = frame or store.source_interpretation_snapshot(evidence.source_sha256, kind="cash")
    return store.preview_reviewed_ordinary_batch(
        evidence.source_sha256,
        kind="cash",
        selections=tuple(
            OrdinaryTransferSelection(row.row_id)
            if kind == "transfer"
            else OrdinaryCategorySelection(row.row_id, "food", "expense")
            for row in evidence.payload.rows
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
            assert sum(query == "SELECT id,name,kind,currency,role,purpose FROM Accounts" for query in statements) <= 2
            assert sum(query == "SELECT row_id,amount_minor FROM CurrentSourceConsumption" for query in statements) <= 5
            assert sum(query == "SELECT * FROM ZeroAmountReviews ORDER BY revision_id" for query in statements) <= 1
            assert not any(
                query.startswith("SELECT kind,currency,tracking_scope FROM Accounts WHERE") for query in statements
            )
            assert sum("FROM PendingTransferReviews WHERE revision_id IN" in query for query in statements) <= 1
            assert sum("FROM ZeroAmountReviews WHERE revision_id IN" in query for query in statements) <= 1
        assert not saved.already_posted
        retry = store.post_reviewed_ordinary_batch(proposed)
        assert retry.already_posted and retry.entry_keys == saved.entry_keys
        if kind == "zero":
            assert store._active_consumed() == {} and saved.entry_keys == ()
            assert len(saved.zero_review_revision_ids) == count
        else:
            assert store._active_consumed() == {row.row_id: row.amount.minor for row in evidence.payload.rows}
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


def test_batched_pending_context_matches_independent_original_query_digest():
    with sqlite3.connect(":memory:") as connection:
        connection.executescript(
            "CREATE TABLE Accounts(id TEXT,kind TEXT,currency TEXT,tracking_scope TEXT);"
            "CREATE TABLE JournalAllocations(row_id TEXT,entry_key TEXT,amount_minor INTEGER);"
            "CREATE TABLE SourceOverlapReviews(left_row_id TEXT,right_row_id TEXT,revision_id INTEGER,decision TEXT,retained_row_id TEXT);"
            "CREATE TABLE BindingCorrections(source_sha256 TEXT,correction_id INTEGER);"
            "INSERT INTO Accounts VALUES ('cash','asset','USD','account_total');"
            "INSERT INTO JournalAllocations VALUES ('row','z',-100),('other','unrelated',-7),('row','a',-100);"
            "INSERT INTO SourceOverlapReviews VALUES ('other','row',4,'repeat','row'),('row','other2',2,'distinct',NULL);"
            "INSERT INTO BindingCorrections VALUES ('source',7),('unrelated',3),('source',2);"
        )
        store = SimpleNamespace(connection=connection, _read_snapshot_cached=lambda _name, build: build())
        movement = TransferMovement(
            "row", "source", "cash", "Cash", "asset", "2026-10-01", "observed", True, -100, "Synthetic"
        )
        for releasing in ((), ("a",)):
            expected = _digest(
                [
                    asdict(movement),
                    connection.execute(
                        "SELECT kind,currency,tracking_scope FROM Accounts WHERE id=?", (movement.account_id,)
                    ).fetchone(),
                    [
                        row
                        for row in connection.execute(
                            "SELECT entry_key,amount_minor FROM JournalAllocations WHERE row_id=? ORDER BY entry_key",
                            (movement.row_id,),
                        )
                        if row[0] not in releasing
                    ],
                    connection.execute(
                        "SELECT revision_id,decision,retained_row_id FROM SourceOverlapReviews WHERE left_row_id=? OR right_row_id=? ORDER BY revision_id",
                        (movement.row_id, movement.row_id),
                    ).fetchall(),
                    connection.execute(
                        "SELECT correction_id FROM BindingCorrections WHERE source_sha256=? ORDER BY correction_id",
                        (movement.source_sha256,),
                    ).fetchall(),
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
        _receipt_effects(store.connection, "ordinary_review", payload, result, _decode_journal)
        result[field].reverse()
        with pytest.raises(ProfileFormatError, match="posting_receipt_effects_integrity"):
            _receipt_effects(store.connection, "ordinary_review", payload, result, _decode_journal)

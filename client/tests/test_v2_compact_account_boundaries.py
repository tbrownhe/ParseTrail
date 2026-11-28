"""Compact account/import boundaries preserve portable identity and read scope."""

from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace

from parsetrail.core import v2_batch_account_assignment, v2_import_accounts, v2_source_overlap_batch
from parsetrail.core.v2_evidence_reference import ExtractionNodeRef, encode_source_allocation
from parsetrail.core.v2_transactions import command_transaction

from .test_v2_storage_ids import db, source  # noqa: F401


def test_import_account_basis_uses_owned_revision_without_serializing_tables():
    class Store:
        revision = 4
        identity = "profile-one"

        def profile_identity(self):
            return self.identity

        def profile_revision(self):
            return self.revision

    store = Store()
    first = v2_import_accounts._uncached_basis(store)
    assert v2_import_accounts._uncached_basis(store) == first
    store.revision += 1
    assert v2_import_accounts._uncached_basis(store) != first
    store.revision -= 1
    store.identity = "profile-two"
    assert v2_import_accounts._uncached_basis(store) != first


def test_overlap_decision_orders_physical_keys_but_retains_portable_selection(db):  # noqa: F811
    _, _, physical_first = source(db, "b" * 64, "2" * 64, "a" * 64)
    _, _, physical_second = source(db, "a" * 64, "3" * 64, "b" * 64)
    lexical_first = encode_source_allocation(ExtractionNodeRef("a" * 64, "3" * 64, "b" * 64))
    lexical_second = encode_source_allocation(ExtractionNodeRef("b" * 64, "2" * 64, "a" * 64))
    db.execute("CREATE TABLE Changed(value INTEGER)")
    db.execute("INSERT INTO Changed VALUES(0)")
    db.execute(
        "CREATE TEMP TRIGGER revise_overlap AFTER INSERT ON SourceOverlapReviews "
        "BEGIN UPDATE Changed SET value=value+1; END"
    )
    rows = {lexical_first: "first", lexical_second: "second"}

    class Store:
        connection = db

        def _source_overlap_index(self):
            return rows, (), {}, {}

        def _source_overlap_basis(self):
            return "e" * 64

        def _source_overlap_candidate(self, *_args):
            return "updated candidate"

    selection = v2_source_overlap_batch.SourceOverlapSelection(lexical_first, lexical_second, "repeat", lexical_first)
    preview = SimpleNamespace(
        selections=(selection,),
        revision_ids=(1,),
        reason="Confirmed same occurrence",
        request_sha256="d" * 64,
        basis_sha256="f" * 64,
    )
    result = v2_source_overlap_batch._apply(Store(), preview, None)
    assert result.candidates == ("updated candidate",)
    assert db.execute(
        "SELECT left_row_id,right_row_id,retained_row_id,basis_sha256 FROM SourceOverlapReviews"
    ).fetchone() == (physical_first, physical_second, physical_second, bytes.fromhex("f" * 64))
    assert selection.left_row_id == lexical_first


def test_assignment_guards_join_integer_history_back_to_portable_keys_in_two_reads(db):  # noqa: F811
    _, extraction, row = source(db, "a" * 64, "b" * 64, "c" * 64)
    account = db.execute(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) "
        "VALUES('checking','Checking','asset','USD','financial','normal') RETURNING id"
    ).fetchone()[0]
    entry = db.execute("INSERT INTO JournalEntries(key,payload) VALUES('entry','{}') RETURNING entry_id").fetchone()[0]
    db.execute("INSERT INTO JournalAllocations VALUES(?,?,?)", (entry, row, -100))
    db.execute(
        "INSERT INTO StatementSourceReviews(account_id,extraction_id,opening_origin,closing_origin,"
        "timing_confirmed,posting_dates,source_reference,note,source_identity,source_identity_form) "
        "VALUES(?,?,'reported','reported',1,'reported','period','','1234','last_four')",
        (account, extraction),
    )

    class Store:
        connection = db

        def _read_binding_corrections(self):
            return ()

        def _read_dated_values(self):
            return ()

    statements = []
    db.set_trace_callback(statements.append)
    _, blocked, reviews, openings, values = v2_batch_account_assignment._binding_guards(Store(), ())
    db.set_trace_callback(None)
    assert blocked == {encode_source_allocation(ExtractionNodeRef("a" * 64, "b" * 64, "c" * 64))}
    assert reviews == {"a" * 64: {"checking"}}
    assert openings == set() and values == set()
    assert len(statements) == 2


def test_overlap_exact_retry_accepts_binary_saved_digest_without_repeating_write(db, monkeypatch):  # noqa: F811
    _, _, left = source(db, "a" * 64, "2" * 64, "c" * 64)
    _, _, right = source(db, "b" * 64, "3" * 64, "d" * 64)
    left_key = encode_source_allocation(ExtractionNodeRef("a" * 64, "2" * 64, "c" * 64))
    right_key = encode_source_allocation(ExtractionNodeRef("b" * 64, "3" * 64, "d" * 64))
    selection = v2_source_overlap_batch.SourceOverlapSelection(left_key, right_key, "distinct")
    preview = v2_source_overlap_batch.SourceOverlapBatchPreview(
        (selection,),
        (),
        (),
        "Confirmed distinct",
        "f" * 64,
        "a" * 64,
        v2_source_overlap_batch.OVERLAP_RULE,
        (None,),
        (1,),
        "",
        "",
    )
    preview = replace(preview, request_sha256=v2_source_overlap_batch._request(preview))
    preview = replace(preview, preview_sha256=v2_source_overlap_batch.preview_digest(preview))
    db.execute(
        "INSERT INTO SourceOverlapReviews(revision_id,left_row_id,right_row_id,decision,basis_sha256,reason) "
        "VALUES(1,?,?,'distinct',?,?)",
        (left, right, bytes.fromhex(preview.basis_sha256), v2_source_overlap_batch._saved_reason(preview)),
    )

    class Store:
        connection = db

        def _require_writable(self):
            pass

        def _verified_transfer_operation(self, _cancelled):
            return nullcontext()

        def _verified_source_operation(self, _cancelled, **_kwargs):
            return nullcontext()

        def _source_overlap_index(self):
            return {left_key: "left", right_key: "right"}, (), {(left_key, right_key): (1, "distinct", None)}, {}

        def _source_overlap_basis(self):
            return "e" * 64  # Saving already changed the current basis.

        def _source_overlap_candidate(self, *_args):
            return "saved distinct pair"

    monkeypatch.setattr(v2_source_overlap_batch, "profile_identity", lambda _store: preview.profile_sha256)
    changes = db.total_changes
    with command_transaction(db, write=True):
        result = v2_source_overlap_batch.post(Store(), preview)
    assert result.already_saved and result.revision_ids == (1,)
    assert db.total_changes == changes

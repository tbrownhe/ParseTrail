"""Fresh transaction records, atomic import and independent admission checks."""

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core import transaction_drafts
from parsetrail.core.extraction_canonical import extraction_fingerprint, source_observation_reference
from parsetrail.core.ledger import Allocation, JournalEntry, Posting
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.transaction_drafts import read_draft_candidates
from parsetrail.core.transaction_posting import (
    expected_journal_insert_changes,
    expected_source_allocation_insert_changes,
    request_digest,
)
from parsetrail.core.transactions import (
    authorization_generation,
    command_transaction,
    snapshot_generation,
    transaction_scope,
)

from .institution_helpers import add_test_financial_account

DEFINITION = (Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json").read_bytes()
SOURCE = (
    b"Date,Account,Description,Amount,ReportedBalance\n"
    b"10/01/2026,Checking A,Coffee,-$5.01,Unavailable\n"
    b"10/01/2026,Checking A,Coffee,-$5.01,Unavailable\n"
    b"10/02/2026,Checking A,Zero,$0.00,Unavailable\n"
)


def _import(store):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
    return evidence


def _setup(store):
    evidence = _import(store)
    add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
    store.add_category_account("expense:food", "Food", "expense")
    store.add_category_account("expense:travel", "Travel", "expense")
    store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    return evidence


def _tamper(connection, table, sql, args=()):
    triggers = connection.execute(
        "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,)
    ).fetchall()
    for name, _ in triggers:
        connection.execute(f"DROP TRIGGER {name}")
    connection.execute(sql, args)
    for _, body in triggers:
        connection.execute(body)


def _candidates(store):
    with transaction_scope(store):
        return read_draft_candidates(store.connection)


def _stored_row(connection, evidence, logical_id):
    return connection.execute(
        "SELECT o.row_id FROM SourceObservations o JOIN SourceFactNodes n ON n.node_id=o.row_id "
        "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
        "WHERE s.sha256=? AND x.canonical_sha256=? AND n.logical_id=?",
        (bytes.fromhex(evidence.source_sha256), extraction_fingerprint(evidence), bytes.fromhex(logical_id)),
    ).fetchone()[0]


def _historical_receipts(path):
    """Build explicit immutable format-1 fixtures, never a runtime writer path."""
    from parsetrail.core import compact_receipts as compact

    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        receipts = connection.execute(
            "SELECT " + ",".join(compact._HEADER_FIELDS) + " FROM CompactPostingReceipts"
        ).fetchall()
        for row in receipts:
            header, logical, result = compact._checked(connection, row)
            request = json.dumps(logical["request"], sort_keys=True, separators=(",", ":"))
            result_json = json.dumps(result, sort_keys=True, separators=(",", ":"))
            values = [
                header["request_id"],
                header["request_kind"],
                request_digest(logical["request"]),
                request,
                header["expected_revision"],
                header["committed_revision"],
                header["authorization_generation"],
                result_json,
                request_digest(result),
                header["created_at"],
            ]
            old = (*values[:-1], request_digest(values), values[-1])
            for table in compact._FIELDS:
                _tamper(connection, table, f"DELETE FROM {table} WHERE receipt_id=?", (header["id"],))
            _tamper(
                connection, "CompactPostingReceipts", "DELETE FROM CompactPostingReceipts WHERE id=?", (header["id"],)
            )
            connection.execute(
                "INSERT INTO PostingRequestReceipts(request_id,request_kind,request_sha256,request_payload,expected_revision,committed_revision,authorization_generation,result_payload,result_sha256,record_sha256,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                tuple(bytes.fromhex(value) if index in {2, 8, 9} else value for index, value in enumerate(old)),
            )


def test_current_review_and_confirmation_use_claims_without_printed_fact_graphs(tmp_path):
    from parsetrail.core.ordinary_batch import OrdinaryCategorySelection
    from parsetrail.core.profile_review import ProfileReviewGroup

    with ProfileStore.create(tmp_path / "scalar-review.db") as store:
        evidence = _setup(store)

        def scalar_reads(action, table, _column, _database, _trigger):
            if action == sqlite3.SQLITE_READ and table in {
                "SourceFactLocations",
                "SourceFactRawFields",
                "SourceObservationFragments",
            }:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        store.connection.set_authorizer(scalar_reads)
        try:
            frame = store.profile_review_snapshot(preferences=Preferences())
            preview = store.preview_profile_review_batch(
                (
                    ProfileReviewGroup(
                        evidence.source_sha256,
                        "cash",
                        (
                            OrdinaryCategorySelection(
                                source_observation_reference(evidence, evidence.payload.rows[0].row_id),
                                "expense:food",
                                "expense",
                            ),
                            OrdinaryCategorySelection(
                                source_observation_reference(evidence, evidence.payload.rows[2].row_id),
                                "expense:food",
                                "expense",
                            ),
                        ),
                    ),
                ),
                reason="Reviewed one exact expense and one nonfinancial zero",
                expected_basis_sha256=frame.basis_sha256,
                expected_profile_sha256=frame.profile_sha256,
                preferences=Preferences(),
            )
            result = store.post_profile_review_batch(preview)
            assert len(result.entry_keys) == 1 and len(result.zero_review_revision_ids) == 1
            assert store._active_consumed() == {
                source_observation_reference(evidence, evidence.payload.rows[0].row_id): -501
            }
        finally:
            store.connection.set_authorizer(None)
        store.audit_profile()


def test_global_preview_builds_complete_occurrence_groups_once_for_all_children(tmp_path, monkeypatch):
    from parsetrail.core.ordinary_batch import OrdinaryCategorySelection
    from parsetrail.core.profile_review import ProfileReviewGroup

    with ProfileStore.create(tmp_path / "group-work.db") as store:
        first = _setup(store)
        raw = SOURCE.replace(b"Coffee,-$5.01", b"Travel,-$7.03")
        second = build_source_evidence(raw, DEFINITION, suffix=".csv")
        store.import_source(raw, DEFINITION, second, suffix=".csv")
        store.bind_source_account(second.source_sha256, "Checking A", "opaque", "cash")
        unrelated_raw = SOURCE.replace(b"Coffee,-$5.01", b"Unselected,-$11.17")
        unrelated = build_source_evidence(unrelated_raw, DEFINITION, suffix=".csv")
        store.import_source(unrelated_raw, DEFINITION, unrelated, suffix=".csv")
        store.bind_source_account(unrelated.source_sha256, "Checking A", "opaque", "cash")
        frame = store.profile_review_snapshot(preferences=Preferences())
        calls = []
        materialized = []
        original = store._source_overlap_groups
        original_claim = store._transaction_source_claim

        def counted(rows, aliases):
            calls.append(len(rows))
            return original(rows, aliases)

        monkeypatch.setattr(store, "_source_overlap_groups", counted)

        def claim(record):
            materialized.append(record[0][0])
            return original_claim(record)

        monkeypatch.setattr(store, "_transaction_source_claim", claim)
        preview = store.preview_profile_review_batch(
            tuple(
                ProfileReviewGroup(
                    evidence.source_sha256,
                    "cash",
                    (
                        OrdinaryCategorySelection(
                            source_observation_reference(evidence, evidence.payload.rows[0].row_id),
                            "expense:food",
                            "expense",
                        ),
                    ),
                )
                for evidence in (first, second)
            ),
            reason="Reviewed both independent exact source movements",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=Preferences(),
        )
        assert len(preview.entries) == 2
        assert calls == [0]  # No possible cross-source cohort; compute once for both children.
        assert set(materialized) == {
            source_observation_reference(evidence, row.row_id)
            for evidence in (first, second)
            for row in evidence.payload.rows
        }


def test_posting_overlap_projection_preserves_complete_graph_and_supporters(tmp_path):
    with ProfileStore.create(tmp_path / "projection-edges.db") as store:
        first = _setup(store)
        sources = [first]
        for label, amount in ((b"Other coffee", b"-$5.01"), (b"Unique travel", b"-$7.03")):
            raw = SOURCE.replace(b"Coffee", label).replace(b"-$5.01", amount)
            evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
            store.import_source(raw, DEFINITION, evidence, suffix=".csv")
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
            sources.append(evidence)
        row_ids = tuple(
            source_observation_reference(evidence, row.row_id) for evidence in sources for row in evidence.payload.rows
        )

        def compare():
            with store._atomic_write("compare_overlap_projection"), store._verified_source_operation():
                complete = store._source_overlap_index()
                projected = store._source_overlap_index(_posting_only=True)
                assert complete[1].count_pairs() == projected[1].count_pairs()
                assert set(complete[1].pairs()) == set(projected[1].pairs())
                assert store._source_overlap_posting_blocks(row_ids, _verified_index=complete) == (
                    store._source_overlap_posting_blocks(row_ids, _verified_index=projected)
                )
                assert source_observation_reference(sources[2], sources[2].payload.rows[0].row_id) in complete[0]
                assert source_observation_reference(sources[2], sources[2].payload.rows[0].row_id) not in projected[0]

        compare()
        store.record_source_overlap_review(
            source_observation_reference(first, first.payload.rows[0].row_id),
            source_observation_reference(sources[1], sources[1].payload.rows[0].row_id),
            decision="repeat",
            retained_row_id=source_observation_reference(first, first.payload.rows[0].row_id),
            reason="Reviewed these two printed occurrences as one movement",
            expected_basis_sha256=store.source_interpretation_snapshot(first.source_sha256, kind="cash").basis_sha256,
        )
        compare()  # Supporting rows must still contribute every unresolved outsider edge.
        store.audit_profile()


def test_bulk_bindings_reuse_only_the_unchanged_owned_snapshot(tmp_path):
    with ProfileStore.create(tmp_path / "binding-epoch.db") as store:
        evidence = _setup(store)
        statements = []
        store.connection.set_trace_callback(statements.append)
        with store._atomic_write("binding_snapshot"):
            first = store.current_account_bindings()
            assert store.current_account_bindings() is first
            assert (
                len(
                    [
                        sql
                        for sql in statements
                        if "FROM SourceObservations o" in sql and "LEFT JOIN RowAccountAssignments r" in sql
                    ]
                )
                == 1
            )
            store.clear_source_account_binding(evidence.source_sha256, "Checking A", "opaque")
            after_write = store.current_account_bindings()
            assert all(binding.ledger_account_id is None for binding in after_write)
            assert after_write is not first
            assert store.current_account_bindings() is after_write
        # A separate ownership generation must reread even without another DML.
        with store._atomic_write("another_binding_snapshot"):
            assert store.current_account_bindings() is not after_write
        unowned_first = store.current_account_bindings()
        assert store.current_account_bindings() is not unowned_first
        store.connection.set_trace_callback(None)


def test_canonical_receipt_entry_encoder_preserves_all_journal_bytes():
    from parsetrail.core.profile_store import _journal_payload
    from parsetrail.core.transaction_posting import _canonical_entry

    entry = JournalEntry(
        "synthetic:entry",
        "synthetic:event",
        date(2024, 2, 29),
        'RÃ©staurant "A" \\ cafÃ©',
        (
            Posting("cash", -501, (Allocation("row:first", -300), Allocation("row:second", -201))),
            Posting("expense:food", 501),
        ),
        reviewed=True,
        reason="Exact reviewed amount\nA second line with Ã¼nicode",
    )
    expected = json.dumps(entry.payload(), sort_keys=True, separators=(",", ":"), allow_nan=False)
    assert _canonical_entry(entry) == expected
    assert _journal_payload(entry) == expected


def test_selected_journal_reader_keeps_complete_entries_order_and_active_semantics(tmp_path):
    from parsetrail.core.journal_reads import read_journal_entries

    with ProfileStore.create(tmp_path / "selected-reader.db") as store:
        evidence = _setup(store)
        first = store.post_reviewed_cash_category(
            source_observation_reference(evidence, evidence.payload.rows[0].row_id), "expense:food", reason="First"
        )
        second = store.post_reviewed_cash_category(
            source_observation_reference(evidence, evidence.payload.rows[1].row_id), "expense:food", reason="Second"
        )
        replacement = store.correct_reviewed_cash_category(first, "expense:travel", reason="Corrected first")
        with transaction_scope(store):
            complete = read_journal_entries(store.connection)
            statements = []
            store.connection.set_trace_callback(statements.append)
            selected = read_journal_entries(store.connection, entry_keys=[replacement, second, first])
            store.connection.set_trace_callback(None)
            assert selected == tuple(entry for entry in complete if entry.key in {first, second, replacement})
            assert len(statements) == 3 and all("json_each(" in query for query in statements)
            assert read_journal_entries(store.connection, entry_keys=[]) == ()
            assert read_journal_entries(store.connection, entry_keys=["missing:journal"]) == ()
            active = read_journal_entries(store.connection, active_only=True, entry_keys=[first, replacement])
            assert tuple(entry.key for entry in active) == (replacement,)
        store.audit_profile()


@pytest.mark.parametrize(
    "tamper", ["extra_posting", "missing_posting", "extra_allocation", "orphan_allocation", "missing_allocation"]
)
def test_selected_receipt_verification_refuses_projection_tampering(tmp_path, tamper):
    from parsetrail.core import compact_receipts
    from parsetrail.core.profile_store import _decode_journal
    from parsetrail.core.transaction_posting import _receipt_effects

    with ProfileStore.create(tmp_path / "selected-tamper.db") as store:
        evidence = _setup(store)
        row_id = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        key = store.post_reviewed_cash_category(row_id, "expense:food", reason="Verified selected entry")
        with transaction_scope(store):
            _, logical, result = compact_receipts._checked(
                store.connection,
                store.connection.execute(
                    "SELECT " + ",".join(compact_receipts._HEADER_FIELDS) + " FROM CompactPostingReceipts"
                ).fetchone(),
            )
        payload = logical["request"]
        entry_id = store.connection.execute("SELECT entry_id FROM JournalEntries WHERE key=?", (key,)).fetchone()[0]
        observation_id = _stored_row(store.connection, evidence, evidence.payload.rows[0].row_id)
        # Admission independently rejects externally damaged projections, including
        # orphan rows that the normal physical foreign keys already prevent.
        store.connection.execute("PRAGMA foreign_keys=OFF")
        if tamper == "extra_posting":
            _tamper(
                store.connection,
                "JournalPostings",
                "INSERT INTO JournalPostings VALUES (?,?,?,?)",
                (
                    entry_id,
                    2,
                    store.connection.execute("SELECT id FROM Accounts WHERE key='expense:travel'").fetchone()[0],
                    1,
                ),
            )
        elif tamper == "missing_posting":
            _tamper(
                store.connection,
                "JournalPostings",
                "DELETE FROM JournalPostings WHERE entry_id=? AND posting_ordinal=1",
                (entry_id,),
            )
        elif tamper == "missing_allocation":
            _tamper(
                store.connection,
                "JournalPostingAllocations",
                "DELETE FROM JournalPostingAllocations WHERE entry_id=?",
                (entry_id,),
            )
        else:
            _tamper(
                store.connection,
                "JournalPostingAllocations",
                "INSERT INTO JournalPostingAllocations VALUES (?,?,?,?,?,?)",
                (
                    entry_id,
                    0 if tamper == "extra_allocation" else 7,
                    1 if tamper == "extra_allocation" else 0,
                    observation_id,
                    None,
                    -1,
                ),
            )
        store.connection.execute("PRAGMA foreign_keys=ON")
        before = store.connection.execute("SELECT count(*) FROM CompactPostingReceipts").fetchone()
        with pytest.raises(ProfileFormatError, match="posting_receipt_effects_integrity"):
            with store._atomic_write("selected_projection_refusal"):
                _receipt_effects(store.connection, "category_post", payload, result, _decode_journal)
        assert store.connection.execute("SELECT count(*) FROM CompactPostingReceipts").fetchone() == before
        with pytest.raises(
            ProfileFormatError,
            match="profile_integrity" if tamper == "orphan_allocation" else "journal_entry_integrity",
        ):
            store.audit_profile()


def test_fresh_durable_occurrences_unknowns_zero_and_exact_retry(tmp_path):
    with ProfileStore.create(tmp_path / "new.db") as store:
        evidence = _import(store)
        candidates = _candidates(store)
        assert len(candidates) == 3 and len({row.draft_id for row in candidates}) == 3
        assert sorted(row.candidate_kind for row in candidates) == ["activity", "activity", "zero"]
        assert all(row.action == "candidate" and row.active_consumed_minor == 0 for row in candidates)
        monetary = [row for row in candidates if row.candidate_kind == "activity"]
        assert all("account_unknown" in row.blockers and "interpretation_required" in row.blockers for row in monetary)
        assert store.connection.execute("SELECT count(*) FROM DraftVersionBlockers").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT amount_minor,currency,account_id FROM DraftEffects").fetchall() == [
            (-501, None, None),
            (-501, None, None),
        ]
        revision = store.profile_revision()
        assert not store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        assert store.profile_revision() == revision
        assert _candidates(store) == candidates
        store.audit_profile()


@pytest.mark.parametrize("stage", range(1, 6))
def test_cancel_each_import_boundary_rolls_back_complete_slice(tmp_path, stage):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    with ProfileStore.create(tmp_path / "cancel.db") as store:
        revision = store.profile_revision()
        calls = 0

        def cancelled():
            nonlocal calls
            calls += 1
            return calls == stage

        with pytest.raises(ProfileFormatError, match="(import|source_fact_audit)_cancelled"):
            store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv", cancelled=cancelled)
        for table in (
            "Sources",
            "Definitions",
            "SourceOriginals",
            "SourceExtractions",
            "CurrentExtractions",
            "ExtractionActivations",
            "SourceFacts",
            "SourceSections",
            "SourceObservations",
            "DraftTransactions",
            "DraftVersions",
            "DraftEffects",
        ):
            assert store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        assert store.profile_revision() == revision
        store.audit_profile()


def test_failure_after_fact_and_candidate_insert_is_atomic(tmp_path, monkeypatch):
    with ProfileStore.create(tmp_path / "failed.db") as store:
        revision = store.profile_revision()
        original = transaction_drafts.insert_import_candidates

        def failed(connection, evidence):
            original(connection, evidence)
            raise RuntimeError("synthetic failure after candidates")

        monkeypatch.setattr(transaction_drafts, "insert_import_candidates", failed)
        with pytest.raises(RuntimeError, match="synthetic failure"):
            _import(store)
        assert store.source_ids() == ()
        assert store.connection.execute("SELECT count(*) FROM DraftTransactions").fetchone() == (0,)
        assert store.profile_revision() == revision


def test_summary_keeps_reason_without_spending_candidate(tmp_path):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    raw = evidence.model_dump(mode="json")
    raw["payload"]["rows"][0].update(row_role="period_summary", date_role="statement_period_end")
    revised = SourceEvidence.model_validate_json(json.dumps(raw))
    with ProfileStore.create(tmp_path / "summary.db") as store:
        store.import_source(SOURCE, DEFINITION, revised, suffix=".csv")
        assert len(_candidates(store)) == 2
        assert store.connection.execute(
            "SELECT noncandidate_reason FROM SourceCandidateMembership WHERE row_id=?",
            (_stored_row(store.connection, revised, revised.payload.rows[0].row_id),),
        ).fetchone() == ("nonactivity:period_summary",)
        store.audit_profile()


def test_changed_same_source_retry_is_conflict(tmp_path):
    with ProfileStore.create(tmp_path / "retry.db") as store:
        evidence = _import(store)
        raw = evidence.model_dump(mode="json")
        raw["extractor_version"] += "-changed"
        revision = store.profile_revision()
        with pytest.raises(ProfileFormatError, match="source_import_conflict"):
            store.import_source(SOURCE, DEFINITION, SourceEvidence.model_validate_json(json.dumps(raw)), suffix=".csv")
        assert store.profile_revision() == revision


def test_supported_post_and_correction_materialize_exact_history(tmp_path):
    path = tmp_path / "post.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        row = evidence.payload.rows[0]
        # Explicit actor ownership is shared, with no nested BEGIN/COMMIT.
        store.connection.execute("BEGIN IMMEDIATE")
        before_changes = store.connection.total_changes
        with command_transaction(store.connection, write=True):
            source_row, financial_id, _accounts, description = store._cash_category_source(
                source_observation_reference(evidence, row.row_id)
            )

            entry = JournalEntry(
                "review:cash:expense:" + source_observation_reference(evidence, row.row_id),
                "source:" + source_observation_reference(evidence, row.row_id),
                date.fromisoformat(source_row.date.iso),
                description,
                (
                    Posting(
                        financial_id, -501, (Allocation(source_observation_reference(evidence, row.row_id), -501),)
                    ),
                    Posting("expense:food", 501),
                ),
                reviewed=True,
                reason="Reviewed coffee",
            )
            expected_changes = (
                expected_journal_insert_changes(store.connection, entry)
                + expected_source_allocation_insert_changes(
                    store.connection, entry, source_observation_reference(evidence, row.row_id)
                )
                + 6
            )  # The command's immutable receipt and its revision.
            original = store.post_reviewed_cash_category(
                source_observation_reference(evidence, row.row_id), "expense:food", reason="Reviewed coffee"
            )
            assert store.connection.in_transaction
            assert store.connection.total_changes - before_changes == expected_changes
        store.connection.execute("COMMIT")
        assert store.connection.execute(
            "SELECT amount_minor FROM JournalPostings ORDER BY posting_ordinal"
        ).fetchall() == [(-501,), (501,)]
        assert store._active_consumed() == {source_observation_reference(evidence, row.row_id): -501}
        revision = store.profile_revision()
        assert (
            store.post_reviewed_cash_category(
                source_observation_reference(evidence, row.row_id), "expense:food", reason="Reviewed coffee"
            )
            == original
        )
        assert store.profile_revision() == revision
        replacement = store.correct_reviewed_cash_category(original, "expense:travel", reason="Corrected category")
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (3,)
        assert store.connection.execute(
            "SELECT j.key FROM CurrentJournalEntries c JOIN JournalEntries j ON j.entry_id=c.entry_id WHERE c.active=1"
        ).fetchall() == [(replacement,)]
        assert store._active_consumed() == {source_observation_reference(evidence, row.row_id): -501}
        candidate = next(
            item for item in _candidates(store) if item.row_id == source_observation_reference(evidence, row.row_id)
        )
        assert candidate.action == "posted" and candidate.active_consumed_minor == -501
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as reopened:
        assert reopened._active_consumed() == {source_observation_reference(evidence, row.row_id): -501}


@pytest.mark.parametrize(
    "table,sql",
    [
        ("SourceObservations", "UPDATE SourceObservations SET description_text='changed'"),
        ("DraftEffects", "UPDATE DraftEffects SET amount_minor=-502"),
        ("SourceCandidateMembership", "DELETE FROM SourceCandidateMembership"),
        ("JournalPostings", "UPDATE JournalPostings SET amount_minor=-502 WHERE posting_ordinal=0"),
        ("CurrentJournalEntries", "UPDATE CurrentJournalEntries SET active=0"),
    ],
)
def test_admission_rejects_changed_facts_candidates_and_current_books(tmp_path, table, sql):
    path = tmp_path / "damaged.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, evidence.payload.rows[0].row_id), "expense:food", reason="Reviewed"
        )
    with sqlite3.connect(path) as connection:
        _tamper(connection, table, sql)
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError):
        ProfileStore.open(path)
    assert path.read_bytes() == before


def test_revision_rolls_back_and_required_trigger_body_is_checked(tmp_path):
    path = tmp_path / "trigger.db"
    with ProfileStore.create(path) as store:
        before = store.profile_revision()
        store.connection.execute("BEGIN IMMEDIATE")
        with command_transaction(store.connection, write=True):
            store.add_category_account("expense:synthetic", "Synthetic", "expense")
        assert store.profile_revision() > before
        store.connection.execute("ROLLBACK")
        assert store.profile_revision() == before
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER finalize_journal_entry")
        connection.execute(
            "CREATE TRIGGER finalize_journal_entry AFTER INSERT ON JournalFinalizations BEGIN SELECT 1; END"
        )
    with pytest.raises(ProfileFormatError, match="profile_schema_mismatch"):
        ProfileStore.open(path)


@pytest.mark.parametrize("damage", ["invented_zero", "rewound_head", "extra_claim", "changed_claim", "changed_blocker"])
def test_audit_derives_authored_versions_claims_and_current_heads(tmp_path, damage):
    path = tmp_path / "authored.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        row = evidence.payload.rows[0]
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, row.row_id), "expense:food", reason="Explicit review"
        )
        draft_id, initial = store.connection.execute(
            "SELECT d.draft_id,v.version_id FROM DraftTransactions d JOIN DraftVersions v ON v.draft_id=d.draft_id AND v.version_ordinal=0 WHERE d.row_id=?",
            (_stored_row(store.connection, evidence, row.row_id),),
        ).fetchone()
        posted = store.connection.execute("SELECT version_id FROM DraftHeads WHERE draft_id=?", (draft_id,)).fetchone()[
            0
        ]
        other_row = _stored_row(store.connection, evidence, evidence.payload.rows[1].row_id)
    with sqlite3.connect(path) as connection:
        if damage == "invented_zero":
            _tamper(
                connection,
                "DraftVersions",
                "INSERT INTO DraftVersions(key,draft_id,version_ordinal,prior_version_id,action,reason) VALUES (?,?,2,?,'zero_reviewed','forged')",
                ("forged-zero", draft_id, posted),
            )
            forged = connection.execute("SELECT version_id FROM DraftVersions WHERE key='forged-zero'").fetchone()[0]
            connection.execute("UPDATE DraftHeads SET version_id=? WHERE draft_id=?", (forged, draft_id))
        elif damage == "rewound_head":
            connection.execute("UPDATE DraftHeads SET version_id=? WHERE draft_id=?", (initial, draft_id))
        elif damage == "extra_claim":
            _tamper(
                connection,
                "DraftSourceClaims",
                "INSERT INTO DraftSourceClaims VALUES (?,?,'supporting',NULL)",
                (posted, other_row),
            )
        elif damage == "changed_claim":
            _tamper(
                connection,
                "DraftSourceClaims",
                "UPDATE DraftSourceClaims SET amount_minor=-500 WHERE version_id=?",
                (posted,),
            )
        else:
            connection.execute("INSERT INTO DraftVersionBlockers VALUES (?,'fabricated')", (posted,))
    with pytest.raises(ProfileFormatError, match="draft_(history|head)_integrity"):
        ProfileStore.open(path)


def test_receipt_audit_checks_real_effects_even_when_hashes_are_recomputed(tmp_path):
    path = tmp_path / "receipt.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, evidence.payload.rows[0].row_id),
            "expense:food",
            reason="Reviewed coffee",
        )
        store.audit_profile()
    _historical_receipts(path)
    with sqlite3.connect(path) as connection:
        row = list(
            connection.execute(
                "SELECT request_id,request_kind,request_sha256,request_payload,expected_revision,committed_revision,authorization_generation,result_payload,result_sha256,record_sha256,created_at FROM PostingRequestReceipts"
            ).fetchone()
        )
        for index in (2, 8, 9):
            row[index] = row[index].hex()
        (
            request_id,
            kind,
            digest,
            request,
            expected,
            committed,
            generation,
            _result,
            _result_digest,
            _record_digest,
            created,
        ) = row
        result = json.dumps({"entry_keys": []}, sort_keys=True, separators=(",", ":"))
        result_digest = request_digest(json.loads(result))
        record_digest = request_digest(
            [request_id, kind, digest, request, expected, committed, generation, result, result_digest, created]
        )
        _tamper(
            connection,
            "PostingRequestReceipts",
            "UPDATE PostingRequestReceipts SET result_payload=?,result_sha256=?,record_sha256=?",
            (result, bytes.fromhex(result_digest), bytes.fromhex(record_digest)),
        )
    with pytest.raises(ProfileFormatError, match="posting_receipt_effects_integrity"):
        ProfileStore.open(path)


def test_normal_reports_and_preflight_access_no_evidence_envelopes_or_archive_content(tmp_path, monkeypatch):
    path = tmp_path / "normal.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, evidence.payload.rows[0].row_id),
            "expense:food",
            reason="Reviewed coffee",
        )
    with ProfileStore.open(path) as store:

        def forbidden(*_args, **_kwargs):
            raise AssertionError("ordinary operation accessed full evidence")

        monkeypatch.setattr(store, "load_import", forbidden)
        monkeypatch.setattr(SourceEvidence, "model_validate_json", forbidden)

        def authorize(action, table, column, _database, _trigger):
            if action == sqlite3.SQLITE_READ and table in {"SourceOriginals", "Definitions"} and column == "content":
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and table == "JournalEntries" and column == "payload":
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        store.connection.set_authorizer(authorize)
        assert len(store.document_summaries()) == 1
        assert store.statement_coverage() == ()
        assert store.statement_journal_comparisons() == ()
        assert store.earliest_source_openings()[0].printed_opening_minor is None
        assert store.account_positions(as_of=date(2026, 10, 31)).accounts[0].opening_status == "missing"
        assert len(store.source_interpretation_snapshot(evidence.source_sha256, kind="cash").rows) == 3
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 501
        )
        assert store.account_anchor_snapshot("cash").account.id == "cash"
        with transaction_scope(store):
            assert store._transfer_movements(Preferences())
        assert store.reviewed_journal_export(start=date(2026, 10, 1), end=date(2026, 11, 1)).entries
        store.connection.set_authorizer(None)


def test_selected_source_contexts_share_one_bulk_snapshot_without_more_queries(tmp_path):
    with ProfileStore.create(tmp_path / "contexts.db") as store:
        for number in range(12):
            source = SOURCE.replace(b"Coffee", f"Synthetic cafe {number}".encode())
            evidence = build_source_evidence(source, DEFINITION, suffix=".csv")
            store.import_source(source, DEFINITION, evidence, suffix=".csv")
        sources = store.source_ids()
        store.connection.execute("BEGIN")
        with command_transaction(store.connection, write=False), store._verified_source_operation():
            first = store.source_fact_context(sources[0])
            assert first[0].source_sha256 == sources[0]

            def deny_queries(action, _table, _column, _database, _trigger):
                return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_READ else sqlite3.SQLITE_OK

            store.connection.set_authorizer(deny_queries)
            try:
                for source in sources[1:]:
                    header, rows, _bindings, cash, _card, _register = store.source_fact_context(source)
                    assert header.source_sha256 == source and len(rows) == 3 and len(cash) == 3
            finally:
                store.connection.set_authorizer(None)
        store.connection.execute("ROLLBACK")


@pytest.mark.parametrize("damage", ["truncate_full_set", "delete_full_set_receipt"])
def test_global_receipt_audit_recomputes_domain_identity_and_requires_inventory(tmp_path, damage):
    from .test_profile_review import prepared, preview

    path = tmp_path / "global-receipt.db"
    card, cash = prepared(path)
    with ProfileStore.open(path) as store:
        store.post_profile_review_batch(preview(store, card, cash))
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (2,)
        assert store.connection.execute("SELECT count(*) FROM ZeroAmountReviews").fetchone() == (1,)
    from parsetrail.core import compact_receipts as compact

    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        header = dict(
            zip(
                compact._HEADER_FIELDS,
                connection.execute(
                    "SELECT "
                    + ",".join(compact._HEADER_FIELDS)
                    + " FROM CompactPostingReceipts WHERE request_kind='profile_review'"
                ).fetchone(),
                strict=True,
            )
        )
        if damage == "delete_full_set_receipt":
            for table in compact._FIELDS:
                _tamper(connection, table, f"DELETE FROM {table}")
            _tamper(connection, "CompactPostingReceipts", "DELETE FROM CompactPostingReceipts")
        else:
            # Remove one whole child and forge all compact envelope checksums.
            # The independently reconstructed profile request must still fail its
            # original complete-set domain identity and result inventory checks.
            for table in (
                "CompactReceiptSelections",
                "CompactReceiptJournals",
                "CompactReceiptRevisions",
                "CompactReceiptPreferences",
                "CompactReceiptIntroductions",
            ):
                _tamper(
                    connection, table, f"DELETE FROM {table} WHERE receipt_id=? AND group_ordinal>=1", (header["id"],)
                )
            _tamper(
                connection,
                "CompactReceiptGroups",
                "DELETE FROM CompactReceiptGroups WHERE receipt_id=? AND ordinal>=1",
                (header["id"],),
            )
            # Keep remaining result positions contiguous, independently of the
            # original selected receipt's domain commitment.
            members = connection.execute(
                "SELECT group_ordinal,member_kind,effect_ordinal,ordinal FROM CompactReceiptJournals ORDER BY result_ordinal"
            ).fetchall()
            for index, member in enumerate(members):
                _tamper(
                    connection,
                    "CompactReceiptJournals",
                    "UPDATE CompactReceiptJournals SET result_ordinal=? WHERE group_ordinal=? AND member_kind=? AND effect_ordinal=? AND ordinal=?",
                    (index, *member),
                )
            rows = compact._load_rows(connection, header["id"])
            logical, result = compact._expand(connection, header["request_kind"], rows, header["result_fields"])
            header.update(
                request_sha256=compact._hash(logical),
                result_sha256=compact._hash(result),
                members_sha256=compact._members_digest(rows),
            )
            header["record_sha256"] = compact._header_digest(header)
            _tamper(
                connection,
                "CompactPostingReceipts",
                "UPDATE CompactPostingReceipts SET request_sha256=?,result_sha256=?,members_sha256=?,record_sha256=? WHERE id=?",
                (
                    header["request_sha256"],
                    header["result_sha256"],
                    header["members_sha256"],
                    header["record_sha256"],
                    header["id"],
                ),
            )
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="posting_receipt_(integrity|inventory_mismatch)"):
        ProfileStore.open(path, read_only=True)
    assert path.read_bytes() == before


def test_zero_only_ordinary_set_requires_its_complete_receipt(tmp_path):
    from parsetrail.core.ordinary_batch import OrdinaryCategorySelection

    path = tmp_path / "ordinary-zero.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        zero = evidence.payload.rows[2]
        frame = store.source_interpretation_snapshot(evidence.source_sha256, kind="cash")
        preview = store.preview_reviewed_ordinary_batch(
            evidence.source_sha256,
            kind="cash",
            selections=(
                OrdinaryCategorySelection(
                    source_observation_reference(evidence, zero.row_id), "expense:food", "expense"
                ),
            ),
            reason="Explicit zero review",
            expected_basis_sha256=frame.basis_sha256,
            preferences=Preferences(),
        )
        result = store.post_reviewed_ordinary_batch(preview)
        assert len(result.zero_review_revision_ids) == 1 and result.entry_keys == ()
        assert store.post_reviewed_ordinary_batch(preview).already_posted
        store.audit_profile()
    with sqlite3.connect(path) as connection:
        from parsetrail.core import compact_receipts as compact

        for table in compact._FIELDS:
            _tamper(connection, table, f"DELETE FROM {table}")
        _tamper(
            connection,
            "CompactPostingReceipts",
            "DELETE FROM CompactPostingReceipts WHERE request_kind='ordinary_review'",
        )
    with pytest.raises(ProfileFormatError, match="posting_receipt_inventory_mismatch"):
        ProfileStore.open(path, read_only=True)


def test_explicit_audit_inside_existing_snapshot_revalidates_current_caches(tmp_path, monkeypatch):
    with ProfileStore.create(tmp_path / "audit-snapshot.db") as store:
        _setup(store)
        store.connection.execute("BEGIN")
        with command_transaction(store.connection, write=False), store._verified_source_operation():
            store._read_dated_values()
            assert store._source_read_dated_values is not None
            original = store._read_dated_values_uncached
            calls = 0

            def verify_values():
                nonlocal calls
                calls += 1
                return original()

            monkeypatch.setattr(store, "_read_dated_values_uncached", verify_values)
            store.audit_profile()
            assert calls > 0 and store.connection.in_transaction
            assert store._source_read_evidence is None
        store.connection.execute("ROLLBACK")


def test_savepoint_rollback_expires_caches_built_after_writes_inside_same_owner(tmp_path):
    from parsetrail.core.account_consolidation import identity_map
    from parsetrail.core.journal_reads import journal_index
    from parsetrail.core.ordinary_batch import OrdinarySourceContext

    path = tmp_path / "rollback-cache.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        original_revision = store.profile_revision()
        extra = SOURCE.replace(b"Coffee", b"A different synthetic cafe")
        extra_evidence = build_source_evidence(extra, DEFINITION, suffix=".csv")
        store.connection.execute("BEGIN IMMEDIATE")
        context = None
        with (
            command_transaction(store.connection, write=True, authorization_generation="synthetic-authorization"),
            store._verified_source_operation(),
        ):
            try:
                with pytest.raises(RuntimeError, match="rollback after cache construction"):
                    with store._atomic_write("postwrite_cache"):
                        store.add_financial_account(
                            FinancialAccount("transient", "Temporary account", "asset", "synthetic")
                        )
                        store.import_source(extra, DEFINITION, extra_evidence, suffix=".csv")
                        store.bind_source_account(extra_evidence.source_sha256, "Checking A", "opaque", "transient")
                        key = store.post_reviewed_cash_category(
                            source_observation_reference(evidence, evidence.payload.rows[0].row_id),
                            "expense:food",
                            reason="Temporary posting",
                        )
                        # Every cache is built AFTER the final DML, the hole that
                        # total_changes alone cannot distinguish after rollback.
                        assert extra_evidence.source_sha256 in store._financial_source_facts()[0]
                        assert identity_map(store)["transient"] == "transient"
                        assert journal_index(store).consumption == {
                            source_observation_reference(evidence, evidence.payload.rows[0].row_id): -501
                        }
                        assert key in journal_index(store).entries
                        assert any(
                            binding.ledger_account_id == "transient" for binding in store.current_account_bindings()
                        )
                        context = OrdinarySourceContext(store)
                        context.source(store, evidence.source_sha256)
                        postwrite_generation = snapshot_generation(store.connection)
                        postwrite_changes = store.connection.total_changes
                        raise RuntimeError("rollback after cache construction")
                assert store.connection.in_transaction
                assert store.connection.total_changes == postwrite_changes
                assert snapshot_generation(store.connection) is not postwrite_generation
                assert authorization_generation(store.connection) == "synthetic-authorization"
                assert store.profile_revision() == original_revision
                assert set(store._financial_source_facts()[0]) == {evidence.source_sha256}
                assert "transient" not in identity_map(store)
                assert journal_index(store).entries == {} and journal_index(store).consumption == {}
                assert store._active_consumed() == {}
                assert all(binding.ledger_account_id == "cash" for binding in store.current_account_bindings())
                with pytest.raises(ProfileFormatError, match="ordinary_source_context_changed"):
                    context.check(store)
            finally:
                if context is not None:
                    context.__exit__(RuntimeError, None, None)
        store.connection.execute("COMMIT")
    with ProfileStore.open(path, read_only=True) as reopened:
        assert reopened.source_ids() == (evidence.source_sha256,)
        assert reopened._active_consumed() == {}

"""Portable candidate identity and bounded independent immutable inventories."""

import hashlib
import sqlite3

import pytest
from parsetrail.core import v2_source_facts as facts
from parsetrail.core.v2_storage_candidates import (
    CandidateStorageError,
    _InitialCandidateAuditSnapshot,
    audit_import_candidates,
    candidate_records,
    insert_import_candidates,
    read_draft_candidates,
)
from parsetrail.core.v2_storage_schema import SQL
from parsetrail.core.v2_transactions import command_transaction, invalidate_snapshot

from .test_v2_source_facts import add_parent, envelope


def profile():
    db = sqlite3.connect(":memory:")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SQL + facts.SQL)
    return db


def insert(db, evidence):
    add_parent(db, evidence)
    facts.insert_source_facts(db, evidence, ".pdf")
    insert_import_candidates(db, evidence)


def test_joint_audit_fingerprints_each_reconstructed_extraction_once(monkeypatch):
    from parsetrail.core import v2_extraction_storage as extraction
    from parsetrail.core import v2_storage_candidates as candidates

    with profile() as db:
        originals = [envelope("loan"), envelope("activity").model_copy(update={"source_sha256": "b" * 64})]
        for evidence in originals:
            insert(db, evidence)
        db.commit()
        db.execute("BEGIN")
        calls = []
        original_fingerprint = extraction.extraction_fingerprint

        def fingerprint(evidence):
            calls.append(evidence.source_sha256)
            return original_fingerprint(evidence)

        def redundant(*_args, **_kwargs):
            raise AssertionError("A verified snapshot must not revalidate or refingerprint its frozen model")

        monkeypatch.setattr(extraction, "extraction_fingerprint", fingerprint)
        monkeypatch.setattr(candidates, "extraction_fingerprint", redundant)
        monkeypatch.setattr(candidates, "_validated", redundant)
        with command_transaction(db, write=False):
            source_snapshot = facts._SourceFactAuditSnapshot(db)
            candidate_snapshot = _InitialCandidateAuditSnapshot(
                db, source_snapshot.source_ids, verified_sources=source_snapshot
            )
            for original in originals:
                saved = source_snapshot.evidence_for(original.source_sha256)
                source_snapshot.audit_verified(saved)
                candidate_snapshot.audit_verified(saved)
            source_snapshot.finish()
            candidate_snapshot.finish()
            assert sorted(calls) == sorted(item.source_sha256 for item in originals)
            source_snapshot.close()
            with pytest.raises(facts.SourceFactError, match="snapshot_changed"):
                source_snapshot._verified_fingerprint(saved)
            candidate_snapshot.close()


def test_joint_audit_refuses_foreign_models_and_expired_source_snapshot():
    with profile() as db:
        evidence = envelope("loan")
        insert(db, evidence)
        db.commit()
        db.execute("BEGIN")
        with command_transaction(db, write=False):
            source_snapshot = facts._SourceFactAuditSnapshot(db)
            candidate_snapshot = _InitialCandidateAuditSnapshot(
                db, source_snapshot.source_ids, verified_sources=source_snapshot
            )
            # Equal content is not the exact object independently verified by
            # this snapshot; callers cannot supply their own fast-path proof.
            with pytest.raises(facts.SourceFactError, match="source_inventory"):
                candidate_snapshot.audit_verified(evidence)
            saved = source_snapshot.evidence_for(evidence.source_sha256)
            invalidate_snapshot(db)
            with pytest.raises((facts.SourceFactError, CandidateStorageError), match="snapshot_changed"):
                candidate_snapshot.audit_verified(saved)
            candidate_snapshot.close()
            source_snapshot.close()


@pytest.mark.parametrize("family", ("activity", "statement", "loan", "summary", "header_charge"))
@pytest.mark.parametrize("empty", (False, True))
def test_complete_candidates_include_nonactivity_and_empty_sources_without_default_blockers(family, empty):
    evidence = envelope(family, empty=empty)
    with profile() as db:
        insert(db, evidence)
        audit_import_candidates(db, evidence)
        expected = candidate_records(evidence)
        assert db.execute("SELECT COUNT(*) FROM DraftTransactions").fetchone() == (len(expected["DraftTransactions"]),)
        assert db.execute("SELECT COUNT(*) FROM SourceCandidateMembership").fetchone() == (
            len(expected["SourceCandidateMembership"]),
        )
        assert db.execute("SELECT COUNT(*) FROM DraftVersionBlockers").fetchone() == (0,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_zero_candidate_is_supporting_and_has_no_monetary_effect():
    evidence = envelope()
    row = evidence.payload.rows[0]
    row = row.model_copy(update={"amount": row.amount.model_copy(update={"raw": "0", "minor": 0})})
    evidence = evidence.model_copy(update={"payload": evidence.payload.model_copy(update={"rows": (row,)})})
    with profile() as db:
        insert(db, evidence)
        assert db.execute("SELECT candidate_kind FROM DraftTransactions").fetchone() == ("zero",)
        assert db.execute("SELECT claim_role,amount_minor FROM DraftSourceClaims").fetchone() == ("supporting", None)
        assert db.execute("SELECT COUNT(*) FROM DraftEffects").fetchone() == (0,)


def test_different_import_orders_change_local_ids_without_changing_semantic_inventory():
    first = envelope()
    second = first.model_copy(update={"source_sha256": hashlib.sha256(b"other synthetic source").hexdigest()})
    first_local = []
    for order in ((first, second), (second, first)):
        with profile() as db:
            for evidence in order:
                insert(db, evidence)
            for evidence in (first, second):
                audit_import_candidates(db, evidence)
            first_local.append(
                db.execute(
                    "SELECT d.draft_id FROM DraftTransactions d JOIN SourceExtractions x ON x.id=d.extraction_id JOIN Sources s ON s.id=x.source_id WHERE s.sha256=? ORDER BY d.draft_id",
                    (bytes.fromhex(first.source_sha256),),
                ).fetchall()
            )
    assert first_local[0] != first_local[1]


def test_import_audit_detects_changed_actual_claim_owner_even_if_insert_guard_removed():
    evidence = envelope()
    with profile() as db:
        insert(db, evidence)
        db.execute("DROP TRIGGER draft_claim_owner")
        rows = db.execute("SELECT row_id FROM SourceObservations ORDER BY row_id").fetchall()
        db.execute("UPDATE DraftSourceClaims SET row_id=? WHERE version_id=1", (rows[1][0],))
        with pytest.raises(CandidateStorageError, match="draft_candidate_inventory_mismatch"):
            audit_import_candidates(db, evidence)


def test_failed_candidate_import_rolls_back_with_owning_import_savepoint():
    evidence = envelope()
    with profile() as db:
        add_parent(db, evidence)
        facts.insert_source_facts(db, evidence, ".pdf")
        db.execute(
            "CREATE TRIGGER fail_candidate BEFORE INSERT ON DraftSourceClaims BEGIN SELECT RAISE(ABORT,'injected failure'); END"
        )
        db.execute("SAVEPOINT import_candidates")
        with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
            insert_import_candidates(db, evidence)
        db.execute("ROLLBACK TO import_candidates")
        db.execute("RELEASE import_candidates")
        for table in (
            "DraftTransactions",
            "DraftVersions",
            "DraftHeads",
            "DraftEffects",
            "DraftSourceClaims",
            "SourceCandidateMembership",
        ):
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)


def test_full_initial_candidate_audit_is_bounded_and_generation_guarded():
    counts = []
    for number in (1, 20):
        with profile() as db:
            evidences = []
            for index in range(number):
                evidence = envelope().model_copy(
                    update={"source_sha256": hashlib.sha256(f"synthetic:{index}".encode()).hexdigest()}
                )
                insert(db, evidence)
                evidences.append(evidence)
            statements = []
            with command_transaction(db, write=False):
                db.set_trace_callback(statements.append)
                snapshot = _InitialCandidateAuditSnapshot(db, [e.source_sha256 for e in evidences])
                for evidence in evidences:
                    snapshot.audit_verified(evidence)
                snapshot.finish()
                db.set_trace_callback(None)
                counts.append(len(statements))
                invalidate_snapshot(db)
                with pytest.raises(CandidateStorageError, match="draft_audit_snapshot_changed"):
                    snapshot.check()
                snapshot.close()
    assert counts == [7, 7]


def test_full_initial_candidate_audit_cancellation_does_not_publish_inventory():
    evidence = envelope()
    with profile() as db:
        insert(db, evidence)
        with command_transaction(db, write=False):
            with pytest.raises(CandidateStorageError, match="profile_audit_cancelled"):
                _InitialCandidateAuditSnapshot(db, [evidence.source_sha256], cancelled=lambda: True)


def test_current_candidate_requirements_follow_binding_without_fake_currency_blockers():
    evidence = envelope()
    with profile() as db:
        insert(db, evidence)
        statements = []
        db.set_trace_callback(statements.append)
        candidates = read_draft_candidates(db, evidence.source_sha256)
        db.set_trace_callback(None)
        assert len(statements) == 2
        assert all(candidate.blockers == ("account_unknown", "interpretation_required") for candidate in candidates)
        db.execute(
            "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES ('bank','Bank','asset','USD','financial','normal')"
        )
        extraction = db.execute("SELECT extraction_id FROM CurrentExtractions").fetchone()[0]
        db.execute("INSERT INTO FileAccountAssertions VALUES (?,1)", (extraction,))
        assert all(candidate.blockers == ("interpretation_required",) for candidate in read_draft_candidates(db))
        assert db.execute("SELECT COUNT(*) FROM DraftVersionBlockers").fetchone() == (0,)

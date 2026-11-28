"""Current store import transaction over real compact DDL and SQL extraction."""

import hashlib
import sqlite3
import uuid

import pytest
from parsetrail.core import v2_source_facts as source_facts
from parsetrail.core.v2_builtin_categories import BUILTIN_CATEGORIES
from parsetrail.core.v2_institutions import BUILTIN_INSTITUTIONS
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore, current_profile_sql

from .test_v2_source_facts import envelope


@pytest.fixture
def compact():
    connection = sqlite3.connect(":memory:", isolation_level=None)
    connection.execute("PRAGMA foreign_keys=ON")
    connection.executescript(current_profile_sql())
    connection.execute(
        "INSERT INTO ProfileState(singleton,profile_id,commit_revision) VALUES (1,?,0)", (str(uuid.uuid4()),)
    )
    connection.executemany(
        "INSERT INTO Institutions(key,name) VALUES (?,?)", ((item.id, item.name) for item in BUILTIN_INSTITUTIONS)
    )
    connection.executemany(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES (?,?,?,'USD','category','normal')",
        ((item.account_id, item.name, item.kind) for item in BUILTIN_CATEGORIES),
    )
    store = V2ProfileStore(connection, read_only=False)
    source, definition = b"synthetic statement bytes", b"synthetic signed declaration bytes"
    evidence = envelope().model_copy(
        update={
            "source_sha256": hashlib.sha256(source).hexdigest(),
            "definition_sha256": hashlib.sha256(definition).hexdigest(),
        }
    )
    try:
        yield store, source, definition, evidence
    finally:
        connection.close()


def test_import_and_exact_retry_retain_sql_only_extraction_and_original(compact):
    store, source, definition, evidence = compact
    assert store.import_source(source, definition, evidence, suffix=".pdf") is True
    revision = store.profile_revision()
    assert store.import_source(source, definition, evidence, suffix=".pdf") is False
    assert store.profile_revision() == revision
    assert store.load_original(evidence.source_sha256).source == source
    saved = store.load_import(evidence.source_sha256)
    assert (saved.source, saved.definition, saved.evidence) == (source, definition, evidence)
    assert store.connection.execute("SELECT COUNT(*) FROM SourceExtractions").fetchone() == (1,)
    assert store.connection.execute("SELECT 1 FROM sqlite_master WHERE name='EvidenceSnapshots'").fetchone() is None
    assert store.connection.execute("SELECT COUNT(*) FROM DraftVersionBlockers").fetchone() == (0,)


def test_changed_extraction_same_original_refuses_supersession(compact):
    store, source, definition, evidence = compact
    store.import_source(source, definition, evidence, suffix=".pdf")
    changed = evidence.model_copy(update={"engine_version": "new-engine"})
    with pytest.raises(ProfileFormatError, match="source_import_conflict"):
        store.import_source(source, definition, changed, suffix=".pdf")
    assert store.load_import(evidence.source_sha256).evidence == evidence
    assert store.connection.execute("SELECT COUNT(*) FROM ExtractionActivations").fetchone() == (1,)


def test_candidate_failure_rolls_back_original_facts_candidates_and_revision(compact):
    store, source, definition, evidence = compact
    store.connection.execute(
        "CREATE TRIGGER fail_claim BEFORE INSERT ON DraftSourceClaims BEGIN SELECT RAISE(ABORT,'injected'); END"
    )
    before = store.profile_revision()
    with pytest.raises(sqlite3.IntegrityError, match="injected"):
        store.import_source(source, definition, evidence, suffix=".pdf")
    for table in (
        "Sources",
        "SourceOriginals",
        "Definitions",
        "SourceExtractions",
        "SourceObservations",
        "DraftTransactions",
        "DraftVersions",
        "DraftHeads",
    ):
        assert store.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone() == (0,)
    assert store.profile_revision() == before


def test_full_sqlite_rollback_preserves_original_import_failure_and_invalidates_caches(compact, monkeypatch):
    store, source, definition, evidence = compact
    store.connection.execute(
        "CREATE TRIGGER fail_claim BEFORE INSERT ON DraftSourceClaims BEGIN SELECT RAISE(ROLLBACK,'injected full rollback'); END"
    )
    before = store.profile_revision()
    invalidated = []
    original = store._invalidate_rollback_caches

    def invalidate():
        invalidated.append(True)
        original()

    monkeypatch.setattr(store, "_invalidate_rollback_caches", invalidate)
    with pytest.raises(sqlite3.IntegrityError, match="injected full rollback"):
        store.import_source(source, definition, evidence, suffix=".pdf")
    assert invalidated and not store.connection.in_transaction
    assert store.profile_revision() == before
    assert store.source_ids() == ()
    store.connection.execute("DROP TRIGGER fail_claim")
    assert store.import_source(source, definition, evidence, suffix=".pdf") is True
    assert store.load_import(evidence.source_sha256).evidence == evidence


def test_lost_connection_during_atomic_write_does_not_mask_failure_or_retain_caches(compact):
    store, _source, _definition, _evidence = compact
    store._source_scope_active = True
    store._normal_transaction_inventory = object()
    failure = ValueError("original write failure")
    with pytest.raises(ValueError) as caught:
        with store._atomic_write("lost_connection"):
            store.connection.close()
            raise failure
    assert caught.value is failure
    assert store._normal_transaction_inventory is None
    assert store._snapshot_read_cache is None


def test_cancel_after_fact_insertion_preserves_preexisting_import(compact):
    store, source, definition, evidence = compact
    store.import_source(source, definition, evidence, suffix=".pdf")
    other_source = b"another original"
    other = evidence.model_copy(update={"source_sha256": hashlib.sha256(other_source).hexdigest()})

    def cancelled():
        return store.connection.execute("SELECT COUNT(*) FROM Sources").fetchone()[0] > 1

    with pytest.raises(ProfileFormatError, match="cancel"):
        store.import_source(other_source, definition, other, suffix=".pdf", cancelled=cancelled)
    assert store.connection.execute("SELECT COUNT(*) FROM Sources").fetchone() == (1,)
    assert store.load_import(evidence.source_sha256).evidence == evidence


def test_intact_original_remains_recoverable_when_extraction_is_damaged(compact):
    store, source, definition, evidence = compact
    store.import_source(source, definition, evidence, suffix=".pdf")
    store.connection.execute("DROP TRIGGER immutable_SourceObservations_update")
    store.connection.execute("UPDATE SourceObservations SET amount_minor=-999")
    assert store.load_original(evidence.source_sha256).source == source
    with pytest.raises(ProfileFormatError, match="source_fact_canonical_mismatch"):
        store.load_import(evidence.source_sha256)


def test_file_and_row_bindings_use_integer_relationships_and_qualified_public_rows(compact):
    store, source, definition, evidence = compact
    store.import_source(source, definition, evidence, suffix=".pdf")
    store.add_financial_account(FinancialAccount("bank", "Bank", "asset", None))
    store.assert_file_account(evidence.source_sha256, "bank")
    with store.connection:
        header = source_facts.read_source_facts(store.connection, evidence.source_sha256)
        bound = store.current_account_bindings(evidence.source_sha256)
    assert all(
        binding.row_id.startswith("source:v1:") and binding.ledger_account_id == "bank" and binding.basis == "file"
        for binding in bound
    )
    assert store.connection.execute(
        "SELECT typeof(extraction_id),typeof(ledger_account_id) FROM FileAccountAssertions"
    ).fetchone() == ("integer", "integer")
    store.clear_file_account_assertion(evidence.source_sha256)
    selected = (bound[0].row_id,)
    store.assign_rows_account(evidence.source_sha256, selected, "bank")
    assert store.connection.execute(
        "SELECT typeof(row_id),typeof(ledger_account_id) FROM RowAccountAssignments"
    ).fetchone() == ("integer", "integer")
    store.clear_row_account_assignment(selected[0])
    assert store.connection.execute("SELECT COUNT(*) FROM RowAccountAssignments").fetchone() == (0,)
    assert store.connection.execute("SELECT extraction_id FROM CurrentExtractions").fetchone() == (
        header.extraction_id,
    )


def test_printed_source_binding_preserves_portable_account_identity(compact):
    store, source, definition, evidence = compact
    statement = envelope("statement").model_copy(
        update={"source_sha256": evidence.source_sha256, "definition_sha256": evidence.definition_sha256}
    )
    store.import_source(source, definition, statement, suffix=".pdf")
    store.add_financial_account(FinancialAccount("bank", "Bank", "asset", None))
    store.bind_source_account(statement.source_sha256, "1234", "last_four", "bank")
    assert store.source_account_bindings(statement.source_sha256)[0].ledger_account_id == "bank"
    assert store.connection.execute(
        "SELECT typeof(extraction_id),typeof(ledger_account_id) FROM SourceAccountBindings"
    ).fetchone() == ("integer", "integer")
    store.clear_source_account_binding(statement.source_sha256, "1234", "last_four")
    assert store.source_account_bindings(statement.source_sha256)[0].ledger_account_id is None

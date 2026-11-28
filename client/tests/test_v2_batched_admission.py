"""Bulk audit inputs retain complete independent original/effect parity."""

import sqlite3
from threading import Event

import pytest
from parsetrail.core import v2_source_facts as facts
from parsetrail.core import v2_transaction_drafts as drafts
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_transactions import command_transaction, transaction_scope

from .test_v2_ordinary_batch import DEFINITION, SOURCE
from .test_v2_source_facts import add_parent, database, envelope
from .test_v2_statement_summary_review import prepared
from .test_v2_transaction_store import _tamper


@pytest.mark.parametrize("family", ["activity", "statement", "loan", "summary", "cash", "header_charge"])
@pytest.mark.parametrize("empty", [False, True])
def test_batch_fact_parity_retains_every_family_location_and_empty_section(family, empty):
    evidence = envelope(family, empty=empty)
    connection = database(evidence)
    try:
        facts.insert_source_facts(connection, evidence, ".pdf")
        with command_transaction(connection, write=False):
            snapshot = facts._SourceFactAuditSnapshot(connection)
            try:
                snapshot.audit_verified(evidence)
                snapshot.finish()
                assert not snapshot.remaining
            finally:
                snapshot.close()
            assert not snapshot.evidence and not snapshot.fingerprints and snapshot.connection is None
        facts.audit_source_facts(connection, evidence)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "table,column",
    [
        ("SourceExtractions", "parser_id"),
        ("SourceFactNodes", "kind"),
        ("SourceSections", "source_identity"),
        ("SourceObservations", "description_text"),
        ("SourceObservationComponents", "amount_raw"),
        ("SourceObservationFragments", "channel"),
        ("SourceDispositions", "code"),
        ("SourceFactRawFields", "raw_value"),
        ("SourceFactQualifications", "code"),
        ("SourceFactLocations", "fingerprint_version"),
    ],
)
def test_batch_fact_parity_rejects_corruption_in_every_table(table, column):
    evidence = envelope("loan")
    connection = database(evidence)
    try:
        facts.insert_source_facts(connection, evidence, ".pdf")
        connection.execute(f"UPDATE {table} SET {column}=?", ("section" if table == "SourceFactNodes" else "corrupt",))
        with command_transaction(connection, write=False):
            with pytest.raises(facts.SourceFactError):
                snapshot = facts._SourceFactAuditSnapshot(connection)
                try:
                    snapshot.audit_verified(evidence)
                finally:
                    snapshot.close()
        with pytest.raises(facts.SourceFactError):
            facts.audit_source_facts(connection, evidence)
    finally:
        connection.close()


@pytest.mark.parametrize("audit_other_source", [False, True])
def test_fact_grouping_rejects_forged_declared_source_without_parent_join_hiding_it(audit_other_source):
    original = envelope("loan")
    other = envelope("loan", empty=True).model_copy(update={"source_sha256": "b" * 64})
    connection = database(original)
    try:
        facts.insert_source_facts(connection, original, ".pdf")
        add_parent(connection, other)
        facts.insert_source_facts(connection, other, ".pdf")
        other_extraction = connection.execute(
            "SELECT x.id FROM SourceExtractions x JOIN Sources s ON s.id=x.source_id WHERE s.sha256=?",
            (bytes.fromhex(other.source_sha256),),
        ).fetchone()[0]
        connection.commit()
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("UPDATE SourceObservationFragments SET extraction_id=?", (other_extraction,))
        with command_transaction(connection, write=False):
            with pytest.raises(facts.SourceFactError):
                snapshot = facts._SourceFactAuditSnapshot(connection)
                try:
                    snapshot.audit_verified(other if audit_other_source else original)
                finally:
                    snapshot.close()
    finally:
        connection.close()


def test_public_fact_audit_still_revalidates_external_models():
    original = envelope("activity")
    connection = database(original)
    try:
        facts.insert_source_facts(connection, original, ".pdf")
        invalid = original.model_copy(update={"schema_version": 2})
        with pytest.raises(facts.SourceFactError, match="invalid_source_evidence"):
            facts.audit_source_facts(connection, invalid)
    finally:
        connection.close()


@pytest.mark.parametrize(
    "table,statement",
    [
        ("DraftTransactions", "UPDATE DraftTransactions SET recipe_version='forged'"),
        ("DraftVersions", "UPDATE DraftVersions SET reason='forged' WHERE action='candidate'"),
        ("DraftEffects", "UPDATE DraftEffects SET amount_minor=amount_minor+1"),
        ("DraftSourceClaims", "UPDATE DraftSourceClaims SET amount_minor=amount_minor+1 WHERE claim_role='monetary'"),
        (
            "DraftVersionBlockers",
            "INSERT INTO DraftVersionBlockers SELECT version_id,'forged' FROM DraftVersions WHERE version_ordinal=0 LIMIT 1",
        ),
        (
            "SourceCandidateMembership",
            "UPDATE SourceCandidateMembership SET noncandidate_reason='forged' WHERE draft_id IS NULL",
        ),
    ],
)
def test_complete_admission_rejects_each_initial_candidate_corruption(tmp_path, table, statement):
    path = tmp_path / "candidate.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        _tamper(store.connection, table, statement)
        with pytest.raises(ProfileFormatError, match="draft_candidate_inventory_mismatch"):
            store.audit_profile()
        assert store._source_fact_audit_snapshot is store._initial_candidate_audit_snapshot is None
    with pytest.raises(ProfileFormatError, match="draft_candidate_inventory_mismatch"):
        V2ProfileStore.open(path, read_only=True)


def test_candidate_heads_and_later_authored_history_are_still_independently_validated(tmp_path):
    path = tmp_path / "heads.db"
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    with V2ProfileStore.create(path) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        versions = store.connection.execute(
            "SELECT draft_id,version_id FROM DraftVersions WHERE version_ordinal=0"
        ).fetchall()
        store.connection.execute("PRAGMA foreign_keys=OFF")
        _tamper(
            store.connection,
            "DraftHeads",
            "UPDATE DraftHeads SET version_id=? WHERE draft_id=?",
            (versions[1][1], versions[0][0]),
        )
        with pytest.raises(ProfileFormatError, match="profile_integrity"):
            store.audit_profile()


def test_audit_snapshots_reject_local_dml_and_rollback_epoch_and_never_cross_owned_snapshots(tmp_path):
    path = tmp_path / "epochs.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        snapshots = []
        try:
            with transaction_scope(store, write=True):
                original = facts._SourceFactAuditSnapshot(store.connection)
                initial = drafts._InitialCandidateAuditSnapshot(store.connection, original.source_ids)
                snapshots.extend((original, initial))
                store.add_category_account("expense:new", "New local input", "expense")
                for snapshot in snapshots:
                    with pytest.raises(
                        (facts.SourceFactError, drafts.CandidateStorageError, ProfileFormatError),
                        match="audit_snapshot_changed",
                    ):
                        snapshot.check()
                with pytest.raises(RuntimeError, match="rollback transient snapshot"):
                    with store._atomic_write("transient_audit_inputs"):
                        store.add_category_account("expense:transient", "Transient", "expense")
                        transient = facts._SourceFactAuditSnapshot(store.connection)
                        transient_drafts = drafts._InitialCandidateAuditSnapshot(store.connection, transient.source_ids)
                        snapshots.extend((transient, transient_drafts))
                        raise RuntimeError("rollback transient snapshot")
                for snapshot in snapshots[-2:]:
                    with pytest.raises(
                        (facts.SourceFactError, drafts.CandidateStorageError, ProfileFormatError),
                        match="audit_snapshot_changed",
                    ):
                        snapshot.check()
            with transaction_scope(store):
                for snapshot in snapshots:
                    with pytest.raises(
                        (facts.SourceFactError, drafts.CandidateStorageError, ProfileFormatError),
                        match="audit_snapshot_changed",
                    ):
                        snapshot.check()
        finally:
            for snapshot in snapshots:
                snapshot.close()


def test_cancelled_original_stream_releases_all_batch_inputs_and_can_be_reaudited(tmp_path, monkeypatch):
    path = tmp_path / "cancel.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        original = store._verified_saved_import
        stop = Event()

        def decode_then_cancel(*args, **kwargs):
            value = original(*args, **kwargs)
            stop.set()
            return value

        monkeypatch.setattr(store, "_verified_saved_import", decode_then_cancel)
        with pytest.raises(ProfileFormatError, match="source_fact_audit_cancelled"):
            store.audit_profile(cancelled=stop.is_set)
        assert store._source_fact_audit_snapshot is store._initial_candidate_audit_snapshot is None
        assert not store.connection.in_transaction
        monkeypatch.setattr(store, "_verified_saved_import", original)
        store.audit_profile()


def test_raw_parity_inputs_are_released_before_financial_history_checks(tmp_path, monkeypatch):
    path = tmp_path / "released.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        original = store._validate_common_journal_read
        checked = []

        def history():
            assert store._source_fact_audit_snapshot is store._initial_candidate_audit_snapshot is None
            checked.append(True)
            return original()

        monkeypatch.setattr(store, "_validate_common_journal_read", history)
        store.audit_profile()
        assert checked


def test_cancel_between_large_bulk_fetch_batches_closes_partial_fact_snapshot(monkeypatch):
    evidence = envelope("activity")
    row = evidence.payload.rows[0]
    evidence = evidence.model_copy(
        update={
            "payload": evidence.payload.model_copy(
                update={
                    "rows": tuple(
                        row.model_copy(update={"row_id": f"{index:064x}", "occurrence": index}) for index in range(100)
                    )
                }
            )
        }
    )
    original_connect = sqlite3.connect
    stop, armed, fetched = Event(), [False], []

    class Cursor(sqlite3.Cursor):
        def fetchmany(self, count=2048):
            values = super().fetchmany(count)
            if armed[0] and self.location_query and values:
                fetched.append(len(values))
                stop.set()
            return values

    class Connection(sqlite3.Connection):
        def execute(self, sql, *args, **kwargs):
            cursor = self.cursor(factory=Cursor)
            cursor.location_query = "FROM SourceFactLocations t JOIN SourceFactNodes" in sql
            return cursor.execute(sql, *args, **kwargs)

    def connect(*args, **kwargs):
        kwargs["factory"] = Connection
        return original_connect(*args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", connect)
    connection = database(evidence)
    try:
        facts.insert_source_facts(connection, evidence, ".pdf")
        with command_transaction(connection, write=False):
            armed[0] = True
            with pytest.raises(facts.SourceFactError, match="source_fact_audit_cancelled"):
                facts._SourceFactAuditSnapshot(connection, cancelled=stop.is_set)
            assert fetched == [2048]
        facts.audit_source_facts(connection, evidence)
    finally:
        connection.close()

"""Summary validation reuses one unchanged snapshot without trusting later epochs."""

import hashlib
from datetime import date

import pytest
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_statement_summary_review import prepared, record, summary_source
from .v2_institution_helpers import add_test_financial_account


def add_unprinted_observation(store, source, identity="f" * 64):
    """Corrupt current-format facts coherently enough to reach semantic checks.

    The row has no counterpart in retained evidence and must never be admitted.
    Copy the full current scalar shape; this is not an earlier-format adapter.
    """
    columns = tuple(row[1] for row in store.connection.execute("PRAGMA table_info(SourceObservations)"))
    original = store.connection.execute(
        "SELECT o.* FROM SourceObservations o JOIN SourceExtractions x ON x.id=o.extraction_id "
        "JOIN Sources s ON s.id=x.source_id WHERE s.sha256=? ORDER BY o.ordinal LIMIT 1",
        (bytes.fromhex(source),),
    ).fetchone()
    values = dict(zip(columns, original, strict=True))
    original_id = values["row_id"]
    node_id = store.connection.execute(
        "INSERT INTO SourceFactNodes(extraction_id,logical_id,kind) VALUES (?,?,?)",
        (values["extraction_id"], bytes.fromhex(identity), "observation"),
    ).lastrowid
    values.update(
        row_id=node_id,
        row_role="activity",
        date_role="posting_date",
        observed_date="2026-01-01",
        date_raw="2026-01-01",
        date_provenance="observed",
        amount_minor=1,
        amount_raw="$0.01",
        amount_provenance="observed",
        ordinal=values["ordinal"] + 100,
    )
    store.connection.execute(
        "INSERT INTO SourceObservations (" + ",".join(columns) + ") VALUES (" + ",".join("?" for _ in columns) + ")",
        tuple(values[column] for column in columns),
    )

    def copy_proof_nodes(original_node, new_node):
        for table in ("SourceFactLocations", "SourceFactRawFields"):
            proof_columns = tuple(row[1] for row in store.connection.execute(f"PRAGMA table_info({table})"))
            for row in store.connection.execute(f"SELECT * FROM {table} WHERE node_id=?", (original_node,)).fetchall():
                proof = dict(zip(proof_columns, row, strict=True))
                proof["node_id"] = new_node
                store.connection.execute(
                    f"INSERT INTO {table} ("
                    + ",".join(proof_columns)
                    + ") VALUES ("
                    + ",".join("?" for _ in proof_columns)
                    + ")",
                    tuple(proof[column] for column in proof_columns),
                )

    copy_proof_nodes(original_id, node_id)
    # Supply the required typed fragment graph so admission reaches the
    # independent statement-balance check, rather than a missing-child shape error.
    for fragment_id, ordinal, channel in store.connection.execute(
        "SELECT fragment_id,ordinal,channel FROM SourceObservationFragments WHERE row_id=? ORDER BY ordinal",
        (original_id,),
    ).fetchall():
        logical = hashlib.sha256(bytes.fromhex(identity) + f":fragment:{ordinal}".encode()).digest()
        new_fragment = store.connection.execute(
            "INSERT INTO SourceFactNodes(extraction_id,logical_id,kind) VALUES (?,?,'fragment')",
            (values["extraction_id"], logical),
        ).lastrowid
        store.connection.execute(
            "INSERT INTO SourceObservationFragments(fragment_id,extraction_id,row_id,ordinal,channel) VALUES (?,?,?,?,?)",
            (new_fragment, values["extraction_id"], node_id, ordinal, channel),
        )
        copy_proof_nodes(fragment_id, new_fragment)


def corrupt_referenced_closing(store, source):
    trigger = store.connection.execute(
        "SELECT sql FROM sqlite_master WHERE name='immutable_SourceSections_update'"
    ).fetchone()[0]
    store.connection.execute("DROP TRIGGER immutable_SourceSections_update")
    store.connection.execute(
        "UPDATE SourceSections SET closing_minor=closing_minor+1 WHERE extraction_id IN "
        "(SELECT x.id FROM SourceExtractions x JOIN Sources s ON s.id=x.source_id WHERE s.sha256=?)",
        (bytes.fromhex(source),),
    )
    store.connection.execute(trigger)


def test_source_filtered_candidates_and_unwritten_history_reuse(tmp_path, monkeypatch):
    path = tmp_path / "scoped.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        second = summary_source(store, number=1)
        value = record(store, first.source_sha256)
        validations = []
        original = store._validate_dated_source_proof_evidence

        def checked(account, proof, *args):
            validations.append(proof.source_sha256)
            return original(account, proof, *args)

        monkeypatch.setattr(store, "_validate_dated_source_proof_evidence", checked)
        with transaction_scope(store):
            with store._verified_source_operation(retained_sources=frozenset({second.source_sha256})):
                assert store._read_dated_values("plan") == (value,)
                assert store._read_dated_values() == (value,)
                assert validations == [first.source_sha256]
                candidates = store._source_value_candidates("plan", source_sha256=second.source_sha256)
                assert len(candidates) == 1 and candidates[0].source_sha256 == second.source_sha256
                assert store._source_read_evidence is None
            assert store._source_read_dated_values is None and store._source_scope_token is None


def test_write_then_rollback_never_reuses_uncommitted_history_or_inventory(tmp_path):
    path = tmp_path / "rollback.db"
    evidence = prepared(path)
    with V2ProfileStore.open(path) as store:
        value = record(store, evidence.source_sha256)
        with transaction_scope(store, write=True):
            with store._verified_source_operation(retained_sources=frozenset()):
                assert store._read_dated_values() == (value,)
                with pytest.raises(RuntimeError, match="Rollback closing corruption"):
                    with store._atomic_write("changed"):
                        corrupt_referenced_closing(store, evidence.source_sha256)
                        with pytest.raises(ProfileFormatError, match="dated_value_history_integrity"):
                            store._read_dated_values()
                        raise RuntimeError("Rollback closing corruption")
                assert store._read_dated_values() == (value,)
                assert store._source_value_candidates("plan")[0].amount_minor == value.amount_minor


def test_failed_deferred_context_cannot_supply_unverified_history_to_next_context(tmp_path, monkeypatch):
    path = tmp_path / "deferred.db"
    evidence = prepared(path)
    with V2ProfileStore.open(path) as store:
        value = record(store, evidence.source_sha256)
        original = store._validate_dated_source_proof_evidence
        calls = []

        def checked(*args):
            calls.append(1)
            if len(calls) == 1:
                raise ProfileFormatError("account_dated_value_source_proof_invalid")
            return original(*args)

        monkeypatch.setattr(store, "_validate_dated_source_proof_evidence", checked)
        with transaction_scope(store):
            with store._verified_source_operation(retained_sources=frozenset()):
                with pytest.raises(ProfileFormatError, match="dated_value_history_integrity"):
                    with store._deferred_dated_proof_validation():
                        store._read_dated_values()
                        store._finish_deferred_dated_proofs()
                with store._deferred_dated_proof_validation():
                    assert store._read_dated_values() == (value,)
                    store._finish_deferred_dated_proofs()
                assert len(calls) == 2


def test_source_scope_keeps_other_account_staleness_and_withdrawal_checks(tmp_path):
    path = tmp_path / "other-account.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        value = record(store, first.source_sha256)
        add_test_financial_account(
            store, FinancialAccount("other", "Other retirement", "asset", "fidelity", product_type="investment")
        )
        second = summary_source(store, number=1, bound=False)
        section = second.payload.accounts[0]
        store.bind_source_account(second.source_sha256, section.source_identity, section.source_identity_form, "other")
        view = store.statement_summary_snapshot(second.source_sha256)
        store.withdraw_reviewed_dated_value(
            "plan",
            value.value_id,
            expected_value_version=value.version,
            expected_basis_sha256=store.account_anchor_snapshot("plan").basis_sha256,
            reason="Withdraw prior source value",
        )
        choice = view.sections[0]
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.record_reviewed_source_value(
                "other",
                choice.candidate.candidate_id,
                expected_candidate_sha256=choice.candidate.version,
                expected_basis_sha256=choice.basis_sha256,
                source_sha256=second.source_sha256,
                reference="Second account",
                reason="Review second account",
            )
        assert store.statement_summary_snapshot(second.source_sha256).sections[0].status == "pending"
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()


def test_scoped_reader_revalidates_concurrent_wal_commit_in_next_snapshot(tmp_path):
    path = tmp_path / "wal.db"
    evidence = prepared(path)
    with V2ProfileStore.open(path) as store:
        original = record(store, evidence.source_sha256)
        store.connection.execute("PRAGMA journal_mode=WAL")
        with transaction_scope(store), store._verified_source_operation(retained_sources=frozenset()):
            assert store._read_dated_values() == (original,)
            with V2ProfileStore.open(path) as other:
                frame = other.account_anchor_snapshot("plan")
                other.record_reviewed_dated_value(
                    "plan",
                    amount_minor=14000,
                    value_date=date(2026, 2, 28),
                    tracking_scope="account_total",
                    reference="Later value",
                    reason="Separate later value",
                    expected_basis_sha256=frame.basis_sha256,
                )
            assert store._read_dated_values() == (original,)
        with transaction_scope(store), store._verified_source_operation(retained_sources=frozenset()):
            assert len(store._read_dated_values()) == 2


def test_filtered_target_never_ignores_corrupt_other_account_proof(tmp_path):
    path = tmp_path / "corrupt-other.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        record(store, first.source_sha256)
        add_test_financial_account(
            store, FinancialAccount("other", "Other plan", "asset", "fidelity", product_type="investment")
        )
        second = summary_source(store, number=1, bound=False)
        section = second.payload.accounts[0]
        store.bind_source_account(second.source_sha256, section.source_identity, section.source_identity_form, "other")
        view = store.statement_summary_snapshot(second.source_sha256).sections[0]
        corrupt_referenced_closing(store, first.source_sha256)
        with pytest.raises(ProfileFormatError, match="dated_value_history_integrity"):
            store.record_reviewed_source_value(
                "other",
                view.candidate.candidate_id,
                expected_candidate_sha256=view.candidate.version,
                expected_basis_sha256=view.basis_sha256,
                source_sha256=second.source_sha256,
                reference="Other plan",
                reason="Review other plan",
            )
        assert store.connection.execute("SELECT COUNT(*) FROM AccountDatedValues").fetchone() == (1,)
        assert store._source_read_dated_values is None and store._source_scope_token is None


def test_retry_source_hint_cannot_claim_another_source(tmp_path):
    path = tmp_path / "retry-source.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        second = summary_source(store, number=1)
        view = store.statement_summary_snapshot(first.source_sha256)
        record(store, first.source_sha256, snapshot=view)
        section = view.sections[0]
        with pytest.raises(ProfileFormatError, match="candidate_unavailable"):
            store.record_reviewed_source_value(
                "plan",
                section.candidate.candidate_id,
                expected_candidate_sha256=section.candidate.version,
                expected_basis_sha256=section.basis_sha256,
                source_sha256=second.source_sha256,
                reference=f"Retirement statement {first.source_sha256}",
                reason="Initial Review",
            )


def test_corrupt_unrecorded_bound_facts_refuse_source_value_admission(tmp_path):
    path = tmp_path / "unrecorded-other.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        other = summary_source(store, number=1)
        add_unprinted_observation(store, other.source_sha256)
        assert store.connection.execute("SELECT COUNT(*) FROM AccountDatedValues").fetchone() == (0,)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    before = path.read_bytes()
    for read_only in (True, False):
        with pytest.raises(ProfileFormatError, match="invalid_source_facts"):
            V2ProfileStore.open(path, read_only=read_only)
        assert path.read_bytes() == before
    with pytest.raises(ProfileFormatError, match="invalid_source_facts"):
        V2ProfileStore.snapshot_to(path, tmp_path / "refused.db")
    assert not (tmp_path / "refused.db").exists() and path.read_bytes() == before


def test_summary_automation_cannot_admit_corrupt_unrecorded_bound_facts(tmp_path):
    path = tmp_path / "automation-other.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        other = summary_source(store, number=1)
        add_unprinted_observation(store, other.source_sha256)
        assert store.connection.execute("SELECT COUNT(*) FROM AccountDatedValues").fetchone() == (0,)
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="invalid_source_facts"):
        V2ProfileStore.open(path)
    assert path.read_bytes() == before


def test_new_binding_keeps_global_recorded_history_corruption_refusal(tmp_path):
    path = tmp_path / "binding-other.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        record(store, first.source_sha256)
        new_source = summary_source(store, number=1, bound=False)
        corrupt_referenced_closing(store, first.source_sha256)
        section = new_source.payload.accounts[0]
        with pytest.raises(ProfileFormatError, match="account_dated_value_history_integrity"):
            store.bind_source_account(
                new_source.source_sha256, section.source_identity, section.source_identity_form, "plan"
            )
        assert (
            store.connection.execute(
                "SELECT 1 FROM SourceAccountBindings b JOIN SourceExtractions x ON x.id=b.extraction_id "
                "JOIN Sources s ON s.id=x.source_id WHERE s.sha256=?",
                (bytes.fromhex(new_source.source_sha256),),
            ).fetchone()
            is None
        )
        assert store.connection.execute("SELECT COUNT(*) FROM AccountDatedValues").fetchone() == (1,)


@pytest.mark.parametrize("hint", [False, True])
def test_target_hint_keeps_other_bound_section_existence_checks(tmp_path, hint):
    path = tmp_path / "wrong-section.db"
    target = prepared(path)
    with V2ProfileStore.open(path) as store:
        other = summary_source(store, number=1)
        store.connection.execute(
            "INSERT INTO SourceAccountBindings(extraction_id,source_identity,source_identity_form,ledger_account_id) "
            "SELECT c.extraction_id,?,?,a.id FROM CurrentExtractions c JOIN Sources s ON s.id=c.source_id "
            "JOIN Accounts a ON a.key=? WHERE s.sha256=?",
            ("not printed", "opaque", "plan", bytes.fromhex(other.source_sha256)),
        )
        choice = store.statement_summary_snapshot(target.source_sha256).sections[0]
        with pytest.raises(ProfileFormatError, match="source_value_bound_section_unavailable"):
            store.record_reviewed_source_value(
                "plan",
                choice.candidate.candidate_id,
                expected_candidate_sha256=choice.candidate.version,
                expected_basis_sha256=choice.basis_sha256,
                reference="Synthetic",
                reason="Synthetic",
                **({"source_sha256": target.source_sha256} if hint else {}),
            )
        assert store.connection.execute("SELECT COUNT(*) FROM AccountDatedValues").fetchone() == (0,)

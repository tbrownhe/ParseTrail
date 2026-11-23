"""Summary validation reuses one unchanged snapshot without trusting later epochs."""

from datetime import date

import pytest
from parsetrail.core.v2_import_accounts import _profile_identity
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_statement_value_automation import record_imported_statement_value

from .test_v2_statement_summary_review import prepared, record, summary_source
from .v2_institution_helpers import add_test_financial_account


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
        store.connection.execute("BEGIN")
        try:
            with store._verified_source_operation(retained_sources=frozenset({second.source_sha256})):
                assert store._read_dated_values("plan") == (value,)
                assert store._read_dated_values() == (value,)
                assert validations == [first.source_sha256]
                candidates = store._source_value_candidates("plan", source_sha256=second.source_sha256)
                assert len(candidates) == 1 and candidates[0].source_sha256 == second.source_sha256
                assert set(store._source_read_evidence) <= {second.source_sha256}
            assert store._source_read_dated_values is None and store._source_read_dated_inventory is None
        finally:
            store.connection.execute("ROLLBACK")


def test_write_then_rollback_never_reuses_uncommitted_history_or_inventory(tmp_path):
    path = tmp_path / "rollback.db"
    evidence = prepared(path)
    with V2ProfileStore.open(path) as store:
        value = record(store, evidence.source_sha256)
        store.connection.execute("BEGIN IMMEDIATE")
        try:
            with store._verified_source_operation(retained_sources=frozenset()):
                assert store._read_dated_values() == (value,)
                store.connection.execute("SAVEPOINT changed")
                store.connection.execute(
                    "INSERT INTO SourceObservations VALUES (?,?,NULL,NULL,'activity','posting_date','2026-01-01',1)",
                    ("f" * 64, evidence.source_sha256),
                )
                with pytest.raises(ProfileFormatError, match="dated_value_history_integrity"):
                    store._read_dated_values()
                store.connection.execute("ROLLBACK TO changed")
                store.connection.execute("RELEASE changed")
                assert store._read_dated_values() == (value,)
                assert store._dated_value_read_key() is None
        finally:
            store.connection.execute("ROLLBACK")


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
        store.connection.execute("BEGIN")
        try:
            with store._verified_source_operation(retained_sources=frozenset()):
                with pytest.raises(ProfileFormatError, match="dated_value_history_integrity"):
                    with store._deferred_dated_proof_validation():
                        store._read_dated_values()
                        store._finish_deferred_dated_proofs()
                with store._deferred_dated_proof_validation():
                    assert store._read_dated_values() == (value,)
                    store._finish_deferred_dated_proofs()
                assert len(calls) == 2
        finally:
            store.connection.execute("ROLLBACK")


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
        store.connection.execute("BEGIN")
        with store._verified_source_operation(retained_sources=frozenset()):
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
        store.connection.execute("ROLLBACK")
        store.connection.execute("BEGIN")
        with store._verified_source_operation(retained_sources=frozenset()):
            assert len(store._read_dated_values()) == 2
        store.connection.execute("ROLLBACK")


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
        store.connection.execute(
            "INSERT INTO SourceObservations VALUES (?,?,NULL,NULL,'activity','posting_date','2026-01-01',1)",
            ("e" * 64, first.source_sha256),
        )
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
        assert store._source_read_dated_values is None and store._source_read_dated_inventory is None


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


@pytest.mark.parametrize("hint", [False, True])
def test_unrecorded_bound_source_inventory_corruption_is_admitted_even_with_target_hint(tmp_path, hint):
    path = tmp_path / "unrecorded-other.db"
    target = prepared(path)
    with V2ProfileStore.open(path) as store:
        other = summary_source(store, number=1)
        store.connection.execute(
            "INSERT INTO SourceObservations VALUES (?,?,NULL,NULL,'activity','posting_date','2026-01-01',1)",
            ("f" * 64, other.source_sha256),
        )
        choice = store.statement_summary_snapshot(target.source_sha256).sections[0]
        with pytest.raises(ProfileFormatError, match="observation_inventory_mismatch"):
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
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()
        assert store._source_read_dated_inventory is None and not store.connection.in_transaction


def test_real_summary_automation_refuses_corrupt_unrecorded_bound_source(tmp_path):
    path = tmp_path / "automation-other.db"
    target = prepared(path)
    with V2ProfileStore.open(path) as store:
        other = summary_source(store, number=1)
        store.connection.execute(
            "INSERT INTO SourceObservations VALUES (?,?,NULL,NULL,'activity','posting_date','2026-01-01',1)",
            ("f" * 64, other.source_sha256),
        )
        with pytest.raises(ProfileFormatError, match="observation_inventory_mismatch"):
            record_imported_statement_value(
                store,
                target.source_sha256,
                preferences=V2Preferences(auto_record_statement_values=True),
                expected_profile=_profile_identity(store),
                authorize=lambda: None,
            )
        assert store.connection.execute("SELECT COUNT(*) FROM AccountDatedValues").fetchone() == (0,)
        assert not store.connection.execute("SELECT * FROM JournalEntries").fetchall()


def test_new_binding_keeps_global_recorded_history_corruption_refusal(tmp_path):
    path = tmp_path / "binding-other.db"
    first = prepared(path)
    with V2ProfileStore.open(path) as store:
        record(store, first.source_sha256)
        new_source = summary_source(store, number=1, bound=False)
        store.connection.execute(
            "INSERT INTO SourceObservations VALUES (?,?,NULL,NULL,'activity','posting_date','2026-01-01',1)",
            ("f" * 64, first.source_sha256),
        )
        section = new_source.payload.accounts[0]
        with pytest.raises(ProfileFormatError, match="account_dated_value_history_integrity"):
            store.bind_source_account(
                new_source.source_sha256, section.source_identity, section.source_identity_form, "plan"
            )
        assert (
            store.connection.execute(
                "SELECT 1 FROM SourceAccountBindings WHERE source_sha256=?", (new_source.source_sha256,)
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
            "INSERT INTO SourceAccountBindings VALUES (?,?,?,?)", (other.source_sha256, "not printed", "opaque", "plan")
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

"""Real current-profile actor commands cannot fall back to archive evidence."""

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_service import ProfileOperation, ProfileService
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.source_facts import read_source_facts

from .scoped_preferences_helpers import isolated_preferences
from .test_profile_review import prepared


def snapshot(store, _arguments, cancelled):
    return store.profile_review_snapshot(preferences=Preferences(), cancelled=cancelled)


def header(store, source, _cancelled):
    return read_source_facts(store.connection, source)


def test_real_owned_sql_snapshot_and_fact_values_need_no_evidence(tmp_path, monkeypatch):
    path = tmp_path / "fresh.db"
    card, cash = prepared(path)
    service = ProfileService(path, {"review": ProfileOperation(snapshot), "header": ProfileOperation(header)})
    try:
        admitted = service.ready.result(10)

        def forbidden(*_args, **_kwargs):
            raise AssertionError("ordinary command accessed full evidence")

        monkeypatch.setattr(ProfileStore, "load_import", forbidden)
        monkeypatch.setattr(SourceEvidence, "model_validate_json", forbidden)
        result = service.submit("review", expected=admitted).result(10)
        assert {row.source_sha256 for row in result.value.rows} == {
            card.source_sha256,
            *(e.source_sha256 for e in cash),
        }
        again = service.submit("review", expected=result.token).result(10)
        assert again.value == result.value and again.token == result.token
        facts = service.submit("header", cash[0].source_sha256).result(10).value
        assert facts.kind == "activity_export" and facts.start.iso
    finally:
        assert service.close(10)


def test_actor_refuses_full_evidence_return_type():
    from parsetrail.core.profile_service import _data
    from parsetrail.core.source_pipeline import build_source_evidence

    from .test_ordinary_batch import DEFINITION

    evidence = build_source_evidence(
        b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,A,Public,-$4.00,Unavailable\n",
        DEFINITION,
        suffix=".csv",
    )
    with pytest.raises(TypeError, match="data"):
        _data(evidence)


def test_outside_financial_proof_change_forces_independent_audit_before_read(tmp_path):
    from parsetrail.core.profile_store import ProfileFormatError

    from .test_loan_payments import _post, _profile, _tamper

    path = tmp_path / "financial-proof.db"
    bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        _post(store, bank, rows)
    service = ProfileService(path, {"read": ProfileOperation(snapshot)})
    try:
        service.ready.result(10)
        service.submit("read").result(10)
        with ProfileStore.open(path) as external:
            _tamper(external, "LoanEvents", "UPDATE LoanEvents SET reference='changed externally'")
        with pytest.raises(ProfileFormatError, match="loan_history_integrity"):
            service.submit("read").result(10)
    finally:
        assert service.close(10)


def test_bank_side_loan_owns_whole_event_without_evidence_access(tmp_path, monkeypatch):
    from .test_loan_payments import _post, _profile

    path = tmp_path / "loan-owner.db"
    bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        event = _post(store, bank, rows)
    service = ProfileService(path, {"read": ProfileOperation(snapshot)})
    try:
        service.ready.result(10)

        def forbidden(*_args, **_kwargs):
            raise AssertionError("owner query accessed full evidence")

        monkeypatch.setattr(ProfileStore, "load_import", forbidden)
        monkeypatch.setattr(SourceEvidence, "model_validate_json", forbidden)
        frame = service.submit("read").result(10).value
        owner = next(row.owner for row in frame.rows if row.row_id == bank)
        assert (owner.owner_kind, owner.event_id) == ("loan", event.event_id)
    finally:
        assert service.close(10)


@pytest.mark.parametrize("committed", [True, False])
@pytest.mark.parametrize("startup_audit", [True, False])
def test_lost_commit_acknowledgment_uses_audited_receipt_without_reposting(
    tmp_path, monkeypatch, committed, startup_audit
):
    import sqlite3

    from parsetrail.core.preferences import save_preferences
    from parsetrail.core.profile_commands import StoreCommand, profile_operations
    from parsetrail.core.profile_service import ProfileCommitUncertain

    from . import test_profile_review as review

    path = tmp_path / "commit-ack.db"
    card, cash = prepared(path)
    preferences_paths = tmp_path / "preferences.json"
    preferences = Preferences(full_startup_audit=startup_audit)
    save_preferences(isolated_preferences(preferences_paths), preferences)
    monkeypatch.setattr(review, "Preferences", lambda: preferences)
    with ProfileStore.open(path) as store:
        proposal = review.preview(store, card, cash)
    fired, armed = [], [False]
    audits = []
    original_audit = ProfileStore.audit_profile

    def tracked_audit(store, **kwargs):
        audits.append(True)
        return original_audit(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile", tracked_audit)

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT" if committed else "ROLLBACK")
                raise sqlite3.OperationalError("synthetic lost acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(profile):
        store = ProfileStore.open(profile, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(
        path, profile_operations(), store_factory=factory, preferences_paths=isolated_preferences(preferences_paths)
    )
    try:
        token = service.ready.result(10)
        armed[0] = True
        future = service.submit("store.write", StoreCommand("post_profile_review_batch", (proposal,)), expected=token)
        if committed:
            result = future.result(10)
            assert result.committed and result.current and len(result.value.entry_keys) == 2
            assert not result.value.already_posted  # Returned original outcome; no retry was executed.
        else:
            with pytest.raises(ProfileCommitUncertain):
                future.result(10)
        # Recovery always independently audits, including when the startup
        # choice skipped that audit and COMMIT's acknowledgment was lost.
        assert len(audits) == (2 if startup_audit else 1)
    finally:
        assert service.close(10)
    with ProfileStore.open(path) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (
            (2,) if committed else (0,)
        )
        assert store.connection.execute("SELECT count(*) FROM PostingRequestReceipts").fetchone() == (
            (1,) if committed else (0,)
        )


def test_competing_same_key_receipt_cannot_acknowledge_a_different_choice(tmp_path):
    import hashlib
    import json
    import sqlite3
    from dataclasses import asdict

    from parsetrail.core.profile_commands import StoreCommand, profile_operations
    from parsetrail.core.profile_service import ProfileCommitUncertain
    from parsetrail.core.transactions import command_transaction

    from .test_transaction_store import _setup

    path = tmp_path / "competing-ack.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    generation = hashlib.sha256(
        json.dumps(asdict(Preferences()), sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    fired, armed = [], [False]

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("ROLLBACK")
                with ProfileStore.open(path) as other:
                    other.connection.execute("BEGIN IMMEDIATE")
                    with command_transaction(other.connection, write=True, authorization_generation=generation):
                        other.post_reviewed_cash_category(row, "expense:travel", reason="Concurrent travel choice")
                    other.connection.execute("COMMIT")
                raise sqlite3.OperationalError("synthetic competing acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(profile):
        store = ProfileStore.open(profile, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(path, profile_operations(), store_factory=factory)
    try:
        token = service.ready.result(10)
        armed[0] = True
        command = StoreCommand("post_reviewed_cash_category", (row, "expense:food"), {"reason": "Original food choice"})
        with pytest.raises(ProfileCommitUncertain):
            service.submit("store.write", command, expected=token).result(10)
    finally:
        assert service.close(10)
    with ProfileStore.open(path) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (1,)
        assert store.connection.execute(
            "SELECT a.key FROM JournalPostings p JOIN Accounts a ON a.id=p.account_id WHERE posting_ordinal=1"
        ).fetchall() == [("expense:travel",)]


def test_reconciled_save_superseded_by_withdrawal_is_historical_and_not_published(tmp_path):
    import sqlite3

    from parsetrail.core.profile_commands import StoreCommand, profile_operations

    from .test_transaction_store import _setup

    path = tmp_path / "historical-ack.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    fired, armed, published = [], [False], []

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT")
                with ProfileStore.open(path) as other:
                    entry = other.connection.execute("SELECT key FROM JournalEntries").fetchone()[0]
                    frame = other.source_interpretation_snapshot(evidence.source_sha256, kind="cash")
                    other.withdraw_reviewed_interpretation(
                        entry, expected_basis_sha256=frame.basis_sha256, reason="Concurrent withdrawal"
                    )
                raise sqlite3.OperationalError("synthetic superseded acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(profile):
        store = ProfileStore.open(profile, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(
        path, profile_operations(), store_factory=factory, publish=lambda token, value: published.append((token, value))
    )
    try:
        token = service.ready.result(10)
        armed[0] = True
        command = StoreCommand("post_reviewed_cash_category", (row, "expense:food"), {"reason": "Original food choice"})
        outcome = service.submit("store.write", command, expected=token).result(10)
        assert outcome.committed and not outcome.current and not published
    finally:
        assert service.close(10)
    with ProfileStore.open(path) as store:
        assert store._active_journal_entries() == ()
        assert store.profile_revision() > outcome.token.revision
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (2,)

"""Real actor adapters preserve admitted consent and exact saved outcomes."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_changes import OrdinaryChangeSelection, SourceOrdinaryChangeFrame
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_commands import (
    CompoundCommand,
    StoreCommand,
    command_operation,
    profile_operations,
    read_compound,
)
from parsetrail.core.profile_service import ProfileCommitUncertain, ProfileService, ProfileServiceError
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.transactions import (
    TransactionOwnershipError,
    command_preferences,
    command_transaction,
    transaction_scope,
)

from .scoped_preferences_helpers import isolated_preferences, seed_preferences
from .test_ordinary_batch import _profile


def invoke(service, command, *, write=False, expected=None):
    return service.submit(command_operation(command, write=write), command, expected=expected).result(10)


def proposal(service, preferences, row, *, source=None):
    frame = invoke(
        service, StoreCommand("ordinary_change_snapshot", kwargs={"preferences": preferences, "source_sha256": source})
    )
    selection = OrdinaryChangeSelection(row, "classify", "expense", "expense:food")
    preview = invoke(
        service,
        StoreCommand(
            "preview_ordinary_changes",
            ((selection,),),
            {
                "reason": "Explicit actor classification",
                "expected_basis_sha256": frame.value.basis_sha256,
                "expected_profile_sha256": frame.value.profile_sha256,
                "preferences": preferences,
            },
        ),
        expected=frame.token,
    )
    return preview


def test_source_compound_uses_identical_nondefault_admitted_preferences(tmp_path, monkeypatch):
    path = tmp_path / "profile.db"
    evidence = _profile(path)
    preferences = Preferences(
        allow_assumed_posting_dates=True,
        auto_post_loan_payments=False,
        auto_record_statement_values=False,
        import_preview_mode="always",
        full_startup_audit=False,
    )
    settings = tmp_path / "preferences.json"
    seed_preferences(isolated_preferences(settings), preferences)
    observed = []
    original = ProfileStore.source_interpretation_snapshot

    def source_frame(store, *args, **kwargs):
        observed.append((kwargs["preferences"], command_preferences(store.connection)))
        return original(store, *args, **kwargs)

    monkeypatch.setattr(ProfileStore, "source_interpretation_snapshot", source_frame)
    service = ProfileService(path, profile_operations(), preferences_paths=isolated_preferences(settings))
    try:
        service.ready.result(10)
        result = invoke(service, CompoundCommand("source_ordinary_changes", (evidence.source_sha256, "cash")))
        assert type(result.value) is SourceOrdinaryChangeFrame
        assert result.value.source_review.preferences == result.value.changes.preferences == preferences
        assert observed == [(preferences, preferences)]
        assert {item.source_sha256 for item in result.value.changes.rows} == {evidence.source_sha256}
        with pytest.raises(ProfileServiceError, match="compound_command_invalid"):
            invoke(service, CompoundCommand("source_ordinary_changes", (evidence.source_sha256, "loan")))
    finally:
        assert service.close(10)


def test_command_preferences_require_matching_live_owner_and_reset_after_scope(tmp_path):
    path = tmp_path / "profile.db"
    _profile(path)
    preferences = Preferences(allow_assumed_posting_dates=True)
    with ProfileStore.open(path) as store:
        command = CompoundCommand("source_ordinary_changes", ("0" * 64, "cash"))
        with pytest.raises(TransactionOwnershipError, match="preferences_context_required"):
            read_compound(store, command, lambda: False)
        with transaction_scope(store):
            with pytest.raises(TransactionOwnershipError, match="preferences_context_required"):
                command_preferences(store.connection)
        store.connection.execute("BEGIN")
        try:
            with command_transaction(store.connection, write=False, preferences=preferences):
                assert command_preferences(store.connection) is preferences
                other = sqlite3.connect(":memory:")
                try:
                    with pytest.raises(TransactionOwnershipError):
                        command_preferences(other)
                finally:
                    other.close()
            with pytest.raises(TransactionOwnershipError):
                command_preferences(store.connection)
        finally:
            store.connection.execute("ROLLBACK")


def test_stale_preview_preferences_refuse_even_with_fresh_actor_token(tmp_path):
    path = tmp_path / "profile.db"
    evidence = _profile(path)
    preferences = Preferences()
    settings = tmp_path / "preferences.json"
    save_preferences(isolated_preferences(settings), preferences)
    service = ProfileService(path, profile_operations(), preferences_paths=isolated_preferences(settings))
    try:
        service.ready.result(10)
        before = proposal(service, preferences, source_observation_reference(evidence, evidence.payload.rows[0].row_id))
        save_preferences(isolated_preferences(settings), replace(preferences, allow_assumed_posting_dates=True))
        current = invoke(service, StoreCommand("category_accounts"))
        with pytest.raises(ProfileServiceError, match="authorization_preferences_stale"):
            invoke(service, StoreCommand("post_ordinary_changes", (before.value,)), write=True, expected=current.token)
    finally:
        assert service.close(10)
    with ProfileStore.open(path) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_real_actor_mixed_saved_and_pending_exact_effects_and_retry(tmp_path):
    path = tmp_path / "profile.db"
    evidence = _profile(path)
    first, refund, income = (
        row.model_copy(update={"row_id": source_observation_reference(evidence, row.row_id)})
        for row in evidence.payload.rows
    )
    with ProfileStore.open(path) as store:
        original = store.post_reviewed_cash_category(first.row_id, "expense:food", reason="Earlier explicit review")
    preferences = Preferences()
    service = ProfileService(path, profile_operations())
    try:
        service.ready.result(10)
        frame = invoke(service, StoreCommand("ordinary_change_snapshot", kwargs={"preferences": preferences}))
        selections = (
            OrdinaryChangeSelection(first.row_id, "classify", "income_adjustment", "income:pay", original),
            OrdinaryChangeSelection(refund.row_id, "classify", "expense_refund", "expense:food"),
            OrdinaryChangeSelection(income.row_id, "classify", "income", "income:pay"),
        )
        preview = invoke(
            service,
            StoreCommand(
                "preview_ordinary_changes",
                (selections,),
                {
                    "reason": "New authored aggregate correction",
                    "expected_basis_sha256": frame.value.basis_sha256,
                    "expected_profile_sha256": frame.value.profile_sha256,
                    "preferences": preferences,
                },
            ),
            expected=frame.token,
        )
        assert preview.value.reversal_count == 1 and preview.value.new_entry_count == 3
        saved = invoke(
            service, StoreCommand("post_ordinary_changes", (preview.value,)), write=True, expected=preview.token
        )
        assert saved.committed and saved.value.row_ids == tuple(
            source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows
        )
        assert len(saved.value.entry_keys) == 4 and len(saved.value.source_interpretation_action_ids) == 1
        retried = invoke(
            service, StoreCommand("post_ordinary_changes", (preview.value,)), write=True, expected=saved.token
        )
        assert retried.value.already_saved and retried.value.entry_keys == saved.value.entry_keys
        positions = invoke(service, StoreCommand("account_positions", kwargs={"as_of": date(2026, 10, 31)}))
        cash = next(item for item in positions.value.accounts if item.account_id == "cash")
        assert cash.recorded_debit_minor == 999 and cash.position_debit_minor is None
    finally:
        assert service.close(10)
    with ProfileStore.open(path) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (5,)
        assert store._active_consumed() == {
            source_observation_reference(evidence, row.row_id): row.amount.minor for row in evidence.payload.rows
        }


def test_source_compound_does_not_construct_unselected_background_journals(tmp_path, monkeypatch):
    from parsetrail.core import storage_journals as journal_reads
    from parsetrail.core.source_pipeline import build_source_evidence

    from .test_ordinary_batch import DEFINITION, SOURCE
    from .test_single_source_preflight import preview as scale_preview
    from .test_single_source_preflight import setup as scale_setup

    path = tmp_path / "profile.db"
    with ProfileStore.create(path) as store:
        background = scale_setup(store, 20, "category")
        store.post_reviewed_ordinary_batch(scale_preview(store, background, "category"))
        selected = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
        store.import_source(SOURCE, DEFINITION, selected, suffix=".csv")
        store.bind_source_account(selected.source_sha256, "Checking A", "opaque", "cash")
        key = store.post_reviewed_cash_category(
            source_observation_reference(selected, selected.payload.rows[0].row_id),
            "food",
            reason="Selected source review",
        )
    constructed = []
    constructor = journal_reads.JournalEntry

    def counted(*args, **kwargs):
        result = constructor(*args, **kwargs)
        constructed.append(result.key)
        return result

    service = ProfileService(path, profile_operations())
    try:
        service.ready.result(10)
        monkeypatch.setattr(journal_reads, "JournalEntry", counted)
        result = invoke(service, CompoundCommand("source_ordinary_changes", (selected.source_sha256, "cash")))
        assert len(result.value.changes.rows) == 3
        assert {entry.key for entry in result.value.source_review.entries} == {key}
        assert constructed and set(constructed) == {key}
    finally:
        assert service.close(10)


@pytest.mark.parametrize("committed", (False, True))
def test_ordinary_change_lost_commit_ack_uses_independent_receipt_without_repost(tmp_path, committed):
    path = tmp_path / "profile.db"
    evidence = _profile(path)
    preferences = Preferences(full_startup_audit=False)
    settings = tmp_path / "preferences.json"
    save_preferences(isolated_preferences(settings), preferences)
    fired, armed = [], [False]

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(None)
                self.connection.execute("COMMIT" if committed else "ROLLBACK")
                raise sqlite3.OperationalError("synthetic lost ordinary-change acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(selected):
        store = ProfileStore.open(selected, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(
        path, profile_operations(), preferences_paths=isolated_preferences(settings), store_factory=factory
    )
    try:
        service.ready.result(10)
        selected_ref = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        preview = proposal(service, preferences, selected_ref)
        armed[0] = True
        command = StoreCommand("post_ordinary_changes", (preview.value,))
        if committed:
            result = invoke(service, command, write=True, expected=preview.token)
            assert result.committed and result.current and not result.value.already_saved
            assert result.value.row_ids == (selected_ref,)
            retry = invoke(service, command, write=True, expected=result.token)
            assert retry.value.already_saved and retry.value.entry_keys == result.value.entry_keys
        else:
            with pytest.raises(ProfileCommitUncertain):
                invoke(service, command, write=True, expected=preview.token)
    finally:
        assert service.close(10)
    with ProfileStore.open(path) as store:
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (int(committed),)
        assert store.connection.execute("SELECT count(*) FROM CompactPostingReceipts").fetchone() == (int(committed),)

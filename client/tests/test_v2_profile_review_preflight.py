"""Batch preflight indexes retain full validation only in one unchanged read epoch."""

import sqlite3

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_ordinary_batch import (
    OrdinaryBatchCancelled,
    OrdinaryCategorySelection,
    OrdinarySourceContext,
    OrdinaryTransferSelection,
)
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_review import ProfileReviewGroup
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_ordinary_batch import DEFINITION
from .v2_institution_helpers import add_test_financial_account


def prepared(path, *, sources=6, per_source=20):
    evidence = []
    with V2ProfileStore.create(path) as store:
        add_test_financial_account(store, FinancialAccount("cash", "Cash", "asset", "synthetic"))
        store.add_category_account("expense:food", "Food", "expense")
        for source_index in range(sources):
            raw = b"Date,Account,Description,Amount,ReportedBalance\n"
            for index in range(per_source):
                amount = 1000 + source_index * per_source + index
                raw += f"10/01/2026,Checking A,Source {source_index} row {index},-${amount // 100}.{amount % 100:02d},Unavailable\n".encode()
            item = build_source_evidence(raw, DEFINITION, suffix=".csv")
            store.import_source(raw, DEFINITION, item, suffix=".csv")
            store.bind_source_account(item.source_sha256, "Checking A", "opaque", "cash")
            evidence.append(item)
    return tuple(evidence)


def request(store, evidence, *, transfer=False):
    frame = store.profile_review_snapshot(preferences=V2Preferences())
    groups = tuple(
        ProfileReviewGroup(
            item.source_sha256,
            "cash",
            tuple(
                OrdinaryTransferSelection(source_observation_reference(item, row.row_id))
                if transfer
                else OrdinaryCategorySelection(
                    source_observation_reference(item, row.row_id), "expense:food", "expense"
                )
                for row in item.payload.rows
            ),
        )
        for item in evidence
    )
    return frame, groups


def test_many_sources_share_bulk_binding_contexts_and_one_basis_per_phase(tmp_path, monkeypatch):
    path = tmp_path / "scale.db"
    evidence = prepared(path)
    with V2ProfileStore.open(path) as store:
        frame, groups = request(store, evidence)
        counts = {"bindings": 0, "basis": 0, "consumed": 0}
        for name, method in (
            ("bindings", "current_account_bindings"),
            ("basis", "_source_overlap_basis"),
            ("consumed", "_active_consumed"),
        ):
            original = getattr(V2ProfileStore, method)

            def counted(self, *args, _name=name, _original=original, **kwargs):
                counts[_name] += 1
                return _original(self, *args, **kwargs)

            monkeypatch.setattr(V2ProfileStore, method, counted)
        preview = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        assert len(preview.entries) == 120
        assert counts == {"bindings": 2, "basis": 1, "consumed": 2}
        counts.update(bindings=0, basis=0, consumed=0)
        store.post_profile_review_batch(preview)
        assert counts == {"bindings": 2, "basis": 1, "consumed": 2}


def test_bulk_transfer_preparation_shares_graph_per_date_policy_not_per_row(tmp_path, monkeypatch):
    path = tmp_path / "transfer-scale.db"
    evidence = prepared(path, sources=4, per_source=5)
    with V2ProfileStore.open(path) as store:
        frame, groups = request(store, evidence, transfer=True)
        original = V2ProfileStore._transfer_movements
        calls = []

        def counted(self, preferences, *args, **kwargs):
            calls.append(preferences.allow_assumed_posting_dates)
            return original(self, preferences, *args, **kwargs)

        monkeypatch.setattr(V2ProfileStore, "_transfer_movements", counted)
        preview = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        assert len(preview.transfer_entries) == 20 and calls == [True, False]
        calls.clear()
        result = store.post_profile_review_batch(preview)
        assert len(result.resolution_event_ids) == 20 and calls == [True, False]
        assert store.post_profile_review_batch(preview).already_posted


@pytest.mark.parametrize("savepoint", [False, True])
def test_context_refuses_after_any_dml_even_rolled_back_savepoint_and_releases(tmp_path, savepoint):
    path = tmp_path / "epoch.db"
    evidence = prepared(path, sources=1, per_source=1)
    with V2ProfileStore.open(path) as store:
        with transaction_scope(store):
            with store._verified_transfer_operation(), store._verified_source_operation(retained_sources=frozenset()):
                context = OrdinarySourceContext(store)
                with pytest.raises(ProfileFormatError, match="context_changed"):
                    with context:
                        row = (
                            evidence[0]
                            .payload.rows[0]
                            .model_copy(
                                update={
                                    "row_id": source_observation_reference(
                                        evidence[0], evidence[0].payload.rows[0].row_id
                                    )
                                }
                            )
                        )
                        assert store._cash_category_source(
                            row.row_id, _source_context=context
                        ) == store._cash_category_source(row.row_id)
                        if savepoint:
                            store.connection.execute("SAVEPOINT edited")
                        store.connection.execute("UPDATE Accounts SET name=name WHERE key='cash'")
                        if savepoint:
                            store.connection.execute("ROLLBACK TO edited")
                            store.connection.execute("RELEASE edited")
                        context.source(store, evidence[0].source_sha256)
                assert not context.active and context.sources == {} and context.connection is None
        assert not getattr(store, "_source_read_evidence", None) and not hasattr(store, "_transfer_verified_sources")


def test_failed_source_preflight_releases_and_next_operation_validates_again(tmp_path, monkeypatch):
    path = tmp_path / "failure.db"
    evidence = prepared(path, sources=1, per_source=1)
    with V2ProfileStore.open(path) as store:
        original = V2ProfileStore.transaction_source_context

        def fail(*_args, **_kwargs):
            raise ProfileFormatError("injected")

        with transaction_scope(store):
            with store._verified_transfer_operation(), store._verified_source_operation(retained_sources=frozenset()):
                context = OrdinarySourceContext(store)
                monkeypatch.setattr(V2ProfileStore, "transaction_source_context", fail)
                with pytest.raises(ProfileFormatError, match="injected"):
                    with context:
                        context.source(store, evidence[0].source_sha256)
                assert context.sources == {} and not context.active
        monkeypatch.setattr(V2ProfileStore, "transaction_source_context", original)
        assert len(store.profile_review_snapshot(preferences=V2Preferences()).rows) == 1


def test_cancel_releases_source_indexes_and_success_releases_before_first_write(tmp_path, monkeypatch):
    path = tmp_path / "cancelled.db"
    evidence = prepared(path, sources=2, per_source=2)
    contexts = []
    captured_scopes = []
    constructor = OrdinarySourceContext.__init__

    def capture(self, store, *, pending_row_ids=None):
        constructor(self, store, pending_row_ids=pending_row_ids)
        contexts.append(self)
        captured_scopes.append(pending_row_ids)

    monkeypatch.setattr(OrdinarySourceContext, "__init__", capture)
    with V2ProfileStore.open(path) as store:
        frame, groups = request(store, evidence)
        kwargs = {
            "reason": "Initial Review",
            "expected_basis_sha256": frame.basis_sha256,
            "expected_profile_sha256": frame.profile_sha256,
            "preferences": V2Preferences(),
        }
        with pytest.raises(OrdinaryBatchCancelled):
            store.preview_profile_review_batch(
                groups, cancelled=lambda: bool(contexts and contexts[-1].sources), **kwargs
            )
        assert contexts and all(not context.active and context.sources == {} for context in contexts)
        assert captured_scopes == [frozenset(item.row_id for group in groups for item in group.selections)]
        proposed = store.preview_profile_review_batch(groups, **kwargs)
        apply = V2ProfileStore._apply_ordinary_batch

        def after_disposal(self, *args, **kwargs):
            assert not contexts[-1].active and contexts[-1].connection is None
            return apply(self, *args, **kwargs)

        monkeypatch.setattr(V2ProfileStore, "_apply_ordinary_batch", after_disposal)
        assert len(store.post_profile_review_batch(proposed).entry_keys) == 4


def test_mutation_flag_refuses_cached_source_before_any_write(tmp_path):
    path = tmp_path / "flagged.db"
    evidence = prepared(path, sources=1, per_source=1)
    with V2ProfileStore.open(path) as store:
        with transaction_scope(store):
            with (
                store._verified_transfer_operation(),
                store._verified_source_operation(retained_sources=frozenset()),
                OrdinarySourceContext(store) as context,
            ):
                context.source(store, evidence[0].source_sha256)
                store._source_interpretation_mutating = True
                try:
                    with pytest.raises(ProfileFormatError, match="context_changed"):
                        context.source(store, evidence[0].source_sha256)
                finally:
                    store._source_interpretation_mutating = False


@pytest.mark.parametrize("failure", ["insert", "cancel", "unexpected_dml"])
def test_prepared_transfer_append_failure_rolls_back_every_effect_and_clearing(tmp_path, failure):
    path = tmp_path / "append-failure.db"
    evidence = prepared(path, sources=2, per_source=3)
    with V2ProfileStore.open(path) as store:
        frame, groups = request(store, evidence, transfer=True)
        proposed = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        if failure == "insert":
            store.connection.execute(
                "CREATE TEMP TRIGGER fail_leg BEFORE INSERT ON UnresolvedTransferLegs WHEN (SELECT count(*) FROM UnresolvedTransferLegs)=1 BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        injected = False

        def cancelled():
            nonlocal injected
            saved = store.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone()[0]
            if saved and failure == "unexpected_dml" and not injected:
                injected = True
                store.connection.execute("UPDATE Accounts SET name=name WHERE key='cash'")
            return bool(saved and failure == "cancel")

        expected = (
            sqlite3.IntegrityError
            if failure == "insert"
            else OrdinaryBatchCancelled
            if failure == "cancel"
            else ProfileFormatError
        )
        with pytest.raises(expected):
            store.post_profile_review_batch(proposed, cancelled=cancelled)
        assert all(
            store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
            for table in ("JournalEntries", "JournalAllocations", "PendingTransferReviews", "UnresolvedTransferLegs")
        )
        assert (
            store.connection.execute("SELECT 1 FROM Accounts WHERE key='internal:transfer-clearing:USD'").fetchone()
            is None
        )
        assert not store.connection.in_transaction and store._source_read_evidence is None


def test_large_transfer_set_validates_complete_growing_history_once_after_append(tmp_path, monkeypatch):
    path = tmp_path / "linear-append.db"
    evidence = prepared(path, sources=4, per_source=25)
    with V2ProfileStore.open(path) as store:
        frame, groups = request(store, evidence, transfer=True)
        proposed = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        original = V2ProfileStore._active_consumed
        after_append = []

        def counted(self, *args, **kwargs):
            size = self.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone()[0]
            if size:
                after_append.append(size)
            return original(self, *args, **kwargs)

        monkeypatch.setattr(V2ProfileStore, "_active_consumed", counted)
        result = store.post_profile_review_batch(proposed)
        assert len(result.resolution_event_ids) == 100 and after_append == [100]
        assert store.connection.execute("SELECT count(*) FROM JournalAllocations").fetchone() == (100,)


def test_prepared_append_matches_original_validating_insert_financial_effects(tmp_path, monkeypatch):
    import parsetrail.core.v2_profile_review as review_module
    from parsetrail.core.v2_resolution import insert_leg

    original_append = review_module._append_transfer_leg_set
    effects = []
    for reference in (False, True):
        path = tmp_path / f"parity-{reference}.db"
        evidence = prepared(path, sources=2, per_source=3)
        with V2ProfileStore.open(path) as store:
            frame, groups = request(store, evidence, transfer=True)
            proposed = store.preview_profile_review_batch(
                groups,
                reason="Initial Review",
                expected_basis_sha256=frame.basis_sha256,
                expected_profile_sha256=frame.profile_sha256,
                preferences=V2Preferences(),
            )

            def slow_append(self, legs, *, cancelled):
                for movement, _entry, reason, basis in legs:
                    assert cancelled is None
                    insert_leg(self, movement, reason=reason, basis=basis)

            monkeypatch.setattr(
                review_module, "_append_transfer_leg_set", slow_append if reference else original_append
            )
            store.post_profile_review_batch(proposed)
            entries = store._active_journal_entries()
            effects.append(
                tuple(
                    (
                        entry.posting_date,
                        entry.description,
                        tuple(
                            (posting.account_id, posting.amount_minor, posting.allocations)
                            for posting in entry.postings
                        ),
                    )
                    for entry in entries
                )
            )
            assert len(store.resolution_snapshot(preferences=V2Preferences()).items) == 6
    assert effects[0] == effects[1]

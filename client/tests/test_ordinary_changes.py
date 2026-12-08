"""Ordinary corrections share an exact atomic kernel at both review scopes."""

import sqlite3
from dataclasses import replace
from datetime import date
from time import perf_counter

import pytest
from parsetrail.core import ordinary_changes as changes
from parsetrail.core import storage_journals as journal_reads
from parsetrail.core.command_serialization import command_payload
from parsetrail.core.evidence_reference import ExtractionNodeRef, encode_source_allocation
from parsetrail.core.extraction_canonical import extraction_fingerprint, source_observation_reference
from parsetrail.core.ordinary_batch import OrdinaryBatchCancelled
from parsetrail.core.ordinary_change_receipts import validate_receipt_effects
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore, _decode_journal
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.transactions import transaction_scope

from devtools.parser_engine_pilot.synthetic_family_sources import family_sources

from .test_liability_register import _profile as register_profile
from .test_ordinary_batch import DEFINITION, _counts, _profile
from .test_profile_review import prepared as mixed_profile
from .test_single_source_preflight import preview as original_preview
from .test_single_source_preflight import setup as scale_profile
from .test_transaction_store import _stored_row
from .test_transfers import _profile as transfer_profile


def _deny_routine_blobs(store):
    accesses = []

    def authorize(action, table, column, _database, trigger):
        if action == sqlite3.SQLITE_READ and (
            table in {"SourceOriginals", "Definitions"}
            and column == "content"
            or table == "JournalEntries"
            and column == "payload"
            and trigger != "materialize_journal_entry"
        ):
            accesses.append((table, column, trigger))
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    store.connection.set_authorizer(authorize)
    return accesses


def _preview(store, selections, reason="Reviewed this exact edit", frame=None, preferences=None):
    preferences = preferences or Preferences()
    frame = frame or changes.snapshot(store, preferences=preferences)
    return changes.preview(
        store,
        tuple(selections),
        reason=reason,
        expected_basis_sha256=frame.basis_sha256,
        expected_profile_sha256=frame.profile_sha256,
        preferences=preferences,
    )


def _selection(row_id, *, purpose="expense", category="expense:food", key=None, action="classify", day=None):
    return changes.OrdinaryChangeSelection(row_id, action, purpose, category, key, day)


def _scale_references(evidence):
    fingerprint = extraction_fingerprint(evidence).hex()
    return {
        row.row_id: encode_source_allocation(ExtractionNodeRef(evidence.source_sha256, fingerprint, row.row_id))
        for row in evidence.payload.rows
    }


def test_pending_snapshot_and_preview_are_read_only_and_source_scoped(tmp_path, monkeypatch):
    path = tmp_path / "ordinary.db"
    card, cash = mixed_profile(path)
    before = path.read_bytes()
    with ProfileStore.open(path, read_only=True) as store:
        accesses = _deny_routine_blobs(store)
        # Routine editing consumes admitted SQL claims, never archived PDF/JSON.
        monkeypatch.setattr(store, "load_import", lambda *_args: pytest.fail("archive read"))
        frame = changes.snapshot(store, preferences=Preferences(), source_sha256=cash[0].source_sha256)
        assert len(frame.rows) == len(frame.capabilities) == 1
        cap = frame.capabilities[0]
        assert cap.state == "pending" and cap.can_classify and not cap.can_return_to_review
        assert cap.allowed_purposes == ("expense", "income_adjustment", "transfer", "asset_purchase")
        preview = _preview(store, [_selection(frame.rows[0].row_id)], frame=frame)
        assert preview.new_entry_count == 1 and preview.reversal_count == 0
        assert [p.amount_minor for p in preview.entries[0].postings] == [-401, 401]
        assert preview.entries[0].posting_date == date(2026, 10, 1)
        assert _counts(store) == (0, 0, 0, 0)
        assert all(row.source_sha256 != card.source_sha256 for row in frame.rows)
        assert not accesses
    assert path.read_bytes() == before


def test_all_pending_initial_review_default_is_accepted_and_exactly_retriable(tmp_path):
    path = tmp_path / "initial.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        proposed = _preview(
            store,
            [_selection(source_observation_reference(evidence, evidence.payload.rows[0].row_id))],
            reason="Initial Review",
        )
        assert proposed.reason == "Initial Review"
        result = changes.post(store, proposed)
        assert result.row_ids == (source_observation_reference(evidence, evidence.payload.rows[0].row_id),)
        assert changes.post(store, proposed).already_saved
        with pytest.raises(ProfileFormatError, match="new_reason_required"):
            _preview(
                store,
                [
                    _selection(
                        source_observation_reference(evidence, evidence.payload.rows[0].row_id),
                        purpose="income_adjustment",
                        category="income:pay",
                        key=result.entry_keys[0],
                    )
                ],
                reason="Initial Review",
            )


def test_pending_and_reviewed_mixed_set_corrects_and_retypes_atomically(tmp_path):
    path = tmp_path / "mixed.db"
    evidence = _profile(path)
    first, refund, income = evidence.payload.rows
    with ProfileStore.open(path) as store:
        old = store.post_reviewed_cash_category(
            source_observation_reference(evidence, first.row_id), "expense:food", reason="Original authored note"
        )
        proposed = _preview(
            store,
            (
                _selection(
                    source_observation_reference(evidence, first.row_id),
                    purpose="income_adjustment",
                    category="income:pay",
                    key=old,
                ),
                _selection(source_observation_reference(evidence, refund.row_id), purpose="expense_refund"),
                _selection(
                    source_observation_reference(evidence, income.row_id), purpose="income", category="income:pay"
                ),
            ),
        )
        assert proposed.new_entry_count == 3 and proposed.reversal_count == 1
        assert proposed.effects[0].before_entry_key == old
        assert [p.amount_minor for p in proposed.effects[0].entries[0].postings] == [401, -401]
        assert [p.amount_minor for p in proposed.effects[0].entries[1].postings] == [-401, 401]
        result = changes.post(store, proposed)
        assert result.row_ids == (
            source_observation_reference(evidence, first.row_id),
            source_observation_reference(evidence, refund.row_id),
            source_observation_reference(evidence, income.row_id),
        )
        assert result.entry_keys == tuple(entry.key for entry in proposed.entries)
        assert len(result.source_interpretation_action_ids) == 1
        assert _counts(store) == (5, 4, 0, 1)
        retried = changes.post(store, proposed)
        assert retried.already_saved and retried.entry_keys == result.entry_keys
        assert _counts(store) == (5, 4, 0, 1)
        assert store._active_consumed() == {
            source_observation_reference(evidence, row.row_id): row.amount.minor for row in evidence.payload.rows
        }
        position = next(
            row for row in store.account_positions(as_of=date(2026, 10, 31)).accounts if row.account_id == "cash"
        )
        assert position.position_debit_minor is None and position.opening_status == "missing"
        assert position.recorded_debit_minor == 999
    with ProfileStore.open(path, read_only=True) as store:
        assert len(changes.snapshot(store, preferences=Preferences()).rows) == 3


def test_saved_card_date_is_never_recomputed_and_keep_saved_type_is_supported(tmp_path):
    path = tmp_path / "dates.db"
    card, cash = mixed_profile(path)
    row = card.payload.accounts[0].rows[0]
    with ProfileStore.open(path) as store:
        original = store.post_reviewed_card_purchase(
            source_observation_reference(card, row.row_id),
            "expense:food",
            reason="First reviewed date",
            preferences=Preferences(),
            accounting_date=date(2026, 3, 17),
        )
        first_correction = store.correct_reviewed_card_purchase(
            original, "expense:travel", reason="Prior correction", accounting_date=date(2026, 3, 18)
        )
        proposed = _preview(
            store,
            [_selection(source_observation_reference(card, row.row_id), purpose=None, key=first_correction)],
            reason="Prior correction",
        )  # Same text is allowed; the user authored it again.
        assert proposed.effects[0].accounting_date == date(2026, 3, 18)
        assert all(entry.posting_date == date(2026, 3, 18) for entry in proposed.entries)
        result = changes.post(store, proposed)
        assert len(result.entry_keys) == 2 and not result.source_interpretation_action_ids
        cap = next(
            cap
            for cap in changes.snapshot(store, preferences=Preferences()).capabilities
            if cap.row_id == source_observation_reference(card, row.row_id)
        )
        assert cap.allowed_purposes == ("expense", "income_adjustment", "transfer", "asset_purchase")
        with pytest.raises(ProfileFormatError, match="saved_date_required"):
            _preview(
                store,
                [
                    _selection(
                        source_observation_reference(card, row.row_id),
                        category="expense:travel",
                        key=cap.entry_key,
                        day=date(2026, 3, 16),
                    )
                ],
            )
        assert not any(effect.source_sha256 == cash[0].source_sha256 for effect in proposed.effects)
    with ProfileStore.open(path, read_only=True):
        pass  # Full admission verifies the preserved original/correction chain.


def test_transfer_is_nonposting_intent_then_withdrawal_and_classification(tmp_path):
    path = tmp_path / "intent.db"
    evidence = _profile(path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        original = store.post_reviewed_cash_category(row_id, "expense:food", reason="Earlier choice")
        preview = _preview(store, [_selection(row_id, purpose="transfer", category=None, key=original)])
        effect = preview.effects[0]
        assert effect.transfer_date == effect.accounting_date == date(2026, 10, 1)
        assert preview.new_entry_count == 0 and preview.reversal_count == 1
        result = changes.post(store, preview)
        assert len(result.pending_transfer_revision_ids) == 1 and len(result.entry_keys) == 1
        assert not store._active_consumed().get(row_id, 0)
        assert store.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone() == (0,)
        cap = next(
            cap for cap in changes.snapshot(store, preferences=Preferences()).capabilities if cap.row_id == row_id
        )
        assert cap.state == "pending_transfer" and cap.purpose == "transfer"
        with pytest.raises(ProfileFormatError, match="explicit_purpose_required"):
            _preview(store, [_selection(row_id, purpose=None)])
        reviewed = changes.post(store, _preview(store, [_selection(row_id)]))
        assert len(reviewed.pending_transfer_revision_ids) == 1 and len(reviewed.entry_keys) == 1
        assert changes.post(
            store,
            _preview(
                store,
                [_selection(row_id, action="needs_review", purpose=None, category=None, key=reviewed.entry_keys[0])],
            ),
        ).source_interpretation_action_ids
        assert not store._active_consumed().get(row_id, 0)
    with ProfileStore.open(path, read_only=True):
        pass


def test_zero_review_reclassify_keep_type_and_return_to_review_without_journals(tmp_path):
    path = tmp_path / "zero.db"
    _card, cash = mixed_profile(path)
    row_id = source_observation_reference(cash[1], cash[1].payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        first = changes.post(store, _preview(store, [_selection(row_id)]))
        assert len(first.zero_review_revision_ids) == 1 and not first.entry_keys
        second = changes.post(store, _preview(store, [_selection(row_id, purpose=None, category="expense:travel")]))
        assert len(second.zero_review_revision_ids) == 1 and not second.entry_keys
        third = changes.post(
            store, _preview(store, [_selection(row_id, action="needs_review", purpose=None, category=None)])
        )
        assert len(third.zero_review_revision_ids) == 1 and not third.entry_keys
        cap = next(
            cap for cap in changes.snapshot(store, preferences=Preferences()).capabilities if cap.row_id == row_id
        )
        assert cap.state == "pending" and not cap.can_return_to_review
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    with ProfileStore.open(path, read_only=True):
        pass


def test_specialized_linked_transfer_blocks_entire_selection_and_names_workflow(tmp_path):
    path = tmp_path / "owned.db"
    outgoing, incoming = transfer_profile(path, bank_date="01/03/2026")
    with ProfileStore.open(path) as store:
        store.post_reviewed_transfer(outgoing, incoming, preferences=Preferences(), reason="Confirmed repayment")
        frame = changes.snapshot(store, preferences=Preferences())
        selected = next(cap for cap in frame.capabilities if cap.row_id == outgoing)
        assert selected.state == "blocked" and selected.owning_workflow in {"transfer", "resolution"}
        assert not selected.can_classify and not selected.can_return_to_review
        raw = b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,Checking A,Unselected ordinary,-$4.01,Unavailable\n"
        evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
        store.import_source(raw, DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "checking")
        frame = changes.snapshot(store, preferences=Preferences())
        before = _counts(store)
        with pytest.raises(ProfileFormatError, match="ordinary_change_blocked.*(transfer|resolution)"):
            _preview(
                store,
                [
                    _selection(source_observation_reference(evidence, evidence.payload.rows[0].row_id)),
                    _selection(outgoing),
                ],
                frame=frame,
            )
        assert _counts(store) == before


def test_pending_intent_return_to_needs_review_has_no_journal_and_retry_is_exact(tmp_path):
    path = tmp_path / "withdraw-intent.db"
    evidence = _profile(path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        intent = changes.post(store, _preview(store, [_selection(row_id, purpose="transfer", category=None)]))
        assert not intent.entry_keys
        proposed = _preview(store, [_selection(row_id, action="needs_review", purpose=None, category=None)])
        assert not proposed.entries
        result = changes.post(store, proposed)
        assert not result.entry_keys and len(result.pending_transfer_revision_ids) == 1
        assert changes.post(store, proposed).already_saved
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        changes.post(store, _preview(store, [_selection(row_id, purpose="transfer", category=None)]))
        with pytest.raises(ProfileFormatError, match="retry_changed"):
            changes.post(store, proposed)


def test_register_expense_refund_income_and_adjustment_preserve_signed_source_dates(tmp_path):
    from pathlib import Path

    case = next(case for case in family_sources() if case.definition_name == "yamaha-card-pilot-definition.json")
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / case.definition_name).read_bytes()
    evidence = build_source_evidence(case.source, definition, suffix=".pdf")
    path = tmp_path / "register.db"
    evidence, _bank = register_profile(path, (case.source, definition, evidence))
    with ProfileStore.open(path) as store:
        frame = changes.snapshot(store, preferences=Preferences(), source_sha256=evidence.source_sha256)
        assert len(frame.rows) == 2 and all(item.kind == "register" for item in frame.rows)
        selected = tuple(
            _selection(
                item.row_id, purpose="expense" if item.amount_minor < 0 else "expense_refund", category="expense:first"
            )
            for item in frame.rows
        )
        first = changes.post(store, _preview(store, selected, frame=frame))
        changed = tuple(
            _selection(
                item.row_id,
                purpose="income_adjustment" if item.amount_minor < 0 else "income",
                category="income:first",
                key=key,
            )
            for item, key in zip(frame.rows, first.entry_keys, strict=True)
        )
        proposed = _preview(store, changed)
        assert proposed.new_entry_count == proposed.reversal_count == 2
        for item, effect in zip(frame.rows, proposed.effects, strict=True):
            assert all(entry.posting_date.isoformat() == item.posting_date for entry in effect.entries)
            assert effect.entries[-1].postings[0].amount_minor == item.amount_minor
        second = changes.post(store, proposed)
        assert len(second.source_interpretation_action_ids) == 2
        assert changes.post(store, proposed).already_saved
    with ProfileStore.open(path, read_only=True):
        pass


@pytest.mark.parametrize("failure", ["stale", "insert", "cancel", "trigger_write"])
def test_failed_whole_set_preserves_original_and_all_pending_rows(tmp_path, failure):
    path = tmp_path / "rollback.db"
    evidence = _profile(path)
    first, second, _third = evidence.payload.rows
    with ProfileStore.open(path) as store:
        original = store.post_reviewed_cash_category(
            source_observation_reference(evidence, first.row_id), "expense:food", reason="Saved"
        )
        proposed = _preview(
            store,
            [
                _selection(
                    source_observation_reference(evidence, first.row_id),
                    purpose="income_adjustment",
                    category="income:pay",
                    key=original,
                ),
                _selection(source_observation_reference(evidence, second.row_id), purpose="expense_refund"),
            ],
        )
        before = _counts(store)
        revision = store.profile_revision()
        if failure == "stale":
            store.rename_category_account("expense:food", "Changed name")
        elif failure == "insert":
            observation_id = _stored_row(store.connection, evidence, second.row_id)
            store.connection.execute(
                "CREATE TEMP TRIGGER injected BEFORE INSERT ON JournalAllocations "
                f"WHEN NEW.row_id={observation_id} BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        elif failure == "trigger_write":
            store.connection.execute(
                "CREATE TEMP TRIGGER injected AFTER INSERT ON JournalAllocations "
                "BEGIN UPDATE Accounts SET name='unexpected' WHERE key='expense:food'; END"
            )
        expected = (
            sqlite3.IntegrityError
            if failure == "insert"
            else OrdinaryBatchCancelled
            if failure == "cancel"
            else ProfileFormatError
        )
        with pytest.raises(expected):
            changes.post(
                store, proposed, cancelled=(lambda: _counts(store)[0] > before[0]) if failure == "cancel" else None
            )
        assert _counts(store) == before
        assert store._active_consumed() == {source_observation_reference(evidence, first.row_id): -401}
        assert not store.connection.in_transaction
        if failure != "stale":
            assert store.profile_revision() == revision


@pytest.mark.parametrize(
    "bad",
    ["missing_key", "wrong_key", "missing_purpose", "wrong_purpose", "initial_reason", "blank_reason", "duplicate"],
)
def test_whole_selection_preflight_rejects_invalid_members_without_dml(tmp_path, bad):
    path = tmp_path / "refused.db"
    evidence = _profile(path)
    first, second, _third = evidence.payload.rows
    with ProfileStore.open(path) as store:
        original = store.post_reviewed_cash_category(
            source_observation_reference(evidence, first.row_id), "expense:food", reason="Saved"
        )
        selection = _selection(
            source_observation_reference(evidence, first.row_id),
            purpose="income_adjustment",
            category="income:pay",
            key=original,
        )
        reason = "Reviewed new selection"
        if bad in {"missing_key", "wrong_key"}:
            selection = replace(selection, expected_entry_key=None if bad == "missing_key" else "unrelated")
        elif bad == "missing_purpose":
            selection = _selection(source_observation_reference(evidence, second.row_id), purpose=None)
        elif bad == "wrong_purpose":
            selection = _selection(source_observation_reference(evidence, second.row_id), purpose="expense")
        elif bad == "initial_reason":
            reason = "Initial Review"
        elif bad == "blank_reason":
            reason = "  "
        selections = [selection, selection] if bad == "duplicate" else [selection]
        before = _counts(store)
        with pytest.raises(ProfileFormatError):
            _preview(store, selections, reason=reason)
        assert _counts(store) == before


def test_withdrawal_retry_refuses_a_later_complete_review_and_withdrawal_cycle(tmp_path):
    path = tmp_path / "withdrawal-cycle.db"
    evidence = _profile(path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        original = store.post_reviewed_cash_category(row_id, "expense:food", reason="Saved initial review")
        first_preview = _preview(
            store, [_selection(row_id, action="needs_review", purpose=None, category=None, key=original)]
        )
        first = changes.post(store, first_preview)
        assert changes.post(store, first_preview).already_saved
        repost = changes.post(store, _preview(store, [_selection(row_id)]))
        second = changes.post(
            store,
            _preview(
                store,
                [_selection(row_id, action="needs_review", purpose=None, category=None, key=repost.entry_keys[0])],
            ),
        )
        assert first.source_interpretation_action_ids != second.source_interpretation_action_ids
        assert store._active_consumed() == {}
        revision, epoch = store.profile_revision(), store.connection.total_changes
        with pytest.raises(ProfileFormatError, match="ordinary_change_retry_changed"):
            changes.post(store, first_preview)
        assert (store.profile_revision(), store.connection.total_changes) == (revision, epoch)
        # Historical evidence of the first action remains valid; it cannot
        # authorize a retry over the newer current interpretation head.
        result = command_payload(first)
        result.pop("already_saved")
        with transaction_scope(store):
            validate_receipt_effects(store.connection, command_payload(first_preview), result, _decode_journal)
    with ProfileStore.open(path, read_only=True) as reopened:
        assert reopened._active_consumed() == {}


def test_exact_retry_refuses_later_correction_and_independent_receipt_reader_refuses_corruption(tmp_path):
    path = tmp_path / "retry.db"
    evidence = _profile(path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        proposed = _preview(store, [_selection(row_id)])
        result = changes.post(store, proposed)
        stored_result = command_payload(result)
        stored_result.pop("already_saved")
        with transaction_scope(store):
            validate_receipt_effects(store.connection, command_payload(proposed), stored_result, _decode_journal)
        broken = dict(stored_result, entry_keys=[])
        with pytest.raises(ProfileFormatError, match="receipt_effects_changed"):
            with transaction_scope(store):
                validate_receipt_effects(store.connection, command_payload(proposed), broken, _decode_journal)
        store.add_category_account("expense:other", "Other", "expense")
        changes.post(
            store,
            _preview(store, [_selection(row_id, purpose=None, category="expense:other", key=result.entry_keys[0])]),
        )
        # Immutable receipt audit remains valid; a retry cannot clear a newer edit.
        with transaction_scope(store):
            validate_receipt_effects(store.connection, command_payload(proposed), stored_result, _decode_journal)
        with pytest.raises(ProfileFormatError, match="retry_changed"):
            changes.post(store, proposed)


@pytest.mark.parametrize("count", [1, 40, 400])
def test_one_source_preflight_scales_by_phase_not_rows(tmp_path, count):
    path = tmp_path / "scale.db"
    with ProfileStore.create(path) as store:
        evidence = scale_profile(store, count, "category")
        references = _scale_references(evidence)
        store.add_category_account("other", "Other", "expense")
        selections = tuple(_selection(references[row.row_id], category="food") for row in evidence.payload.rows)
        queries = []
        store.connection.set_trace_callback(queries.append)
        started = perf_counter()
        frame = changes.snapshot(store, preferences=Preferences(), source_sha256=evidence.source_sha256)
        proposed = _preview(store, selections, frame=frame)
        elapsed = perf_counter() - started
        store.connection.set_trace_callback(None)
        assert len(proposed.effects) == count
        assert not any("SourceOriginals" in query or "Definitions" in query and "content" in query for query in queries)
        selects = [query for query in queries if query.startswith("SELECT")]
        assert len(selects) < 250, (count, len(selects))
        print(f"ordinary_changes pending {count}: snapshot+preview {elapsed:.4f}s, SELECTs={len(selects)}")
        saved = changes.post(store, proposed)
        selected = tuple(
            _selection(references[row.row_id], purpose=None, category="other", key=key)
            for row, key in zip(evidence.payload.rows, saved.entry_keys, strict=True)
        )
        queries = []
        store.connection.set_trace_callback(queries.append)
        started = perf_counter()
        correction = _preview(store, selected)
        corrected = changes.post(store, correction)
        elapsed = perf_counter() - started
        store.connection.set_trace_callback(None)
        selects = [query for query in queries if query.startswith("SELECT")]
        # Schema-49 continuity identity reads raised the fixed baseline to
        # 301 (302 with the 400-row IN chunk). Authority adds no extra reads.
        assert len(selects) <= 302, (count, len(selects))
        assert len(corrected.entry_keys) == 2 * count
        assert len(store._active_consumed()) == count
        print(f"ordinary_changes reviewed {count}: snapshot+preview+save {elapsed:.4f}s, SELECTs={len(selects)}")


@pytest.mark.parametrize("count", [1, 40, 400])
def test_selected_edit_does_not_construct_unselected_populated_background(tmp_path, count, monkeypatch):
    path = tmp_path / "background.db"
    with ProfileStore.create(path) as store:
        evidence = scale_profile(store, 1200, "category")
        references = _scale_references(evidence)
        store.add_category_account("other", "Other", "expense")
        saved = store.post_reviewed_ordinary_batch(original_preview(store, evidence, "category"))
        accesses = _deny_routine_blobs(store)
        frame = changes.snapshot(store, preferences=Preferences())
        selected = tuple(
            _selection(references[row.row_id], purpose=None, category="other", key=key)
            for row, key in zip(evidence.payload.rows[:count], saved.entry_keys[:count], strict=True)
        )
        selected_ids = {item.row_id for item in selected}
        claims, journals = [], []
        original_claim, original_entry = store._transaction_source_claim, journal_reads.JournalEntry

        def construct_claim(record):
            claims.append(record[0][0])
            return original_claim(record)

        def construct_entry(*args, **kwargs):
            value = original_entry(*args, **kwargs)
            journals.append(value.event_id)
            return value

        monkeypatch.setattr(store, "_transaction_source_claim", construct_claim)
        monkeypatch.setattr(journal_reads, "JournalEntry", construct_entry)
        select_count = 0

        def trace(query):
            nonlocal select_count
            if query.startswith("SELECT"):
                select_count += 1

        store.connection.set_trace_callback(trace)
        started = perf_counter()
        proposed = _preview(store, selected, frame=frame)
        cold = perf_counter() - started
        started = perf_counter()
        assert _preview(store, selected, frame=frame) == proposed
        warm = perf_counter() - started
        started = perf_counter()
        result = changes.post(store, proposed)
        elapsed = perf_counter() - started
        store.connection.set_trace_callback(None)
        assert len(result.row_ids) == count and len(result.entry_keys) == 2 * count
        assert set(claims) == selected_ids and len(claims) == 3 * count
        assert {event.removeprefix("source:") for event in journals} == selected_ids
        assert len(journals) <= 20 * count
        assert select_count < 400, (count, select_count)
        assert not accesses
        print(
            f"ordinary_changes background1200 selected{count}: coldpreview={cold:.4f}s warm={warm:.4f}s "
            f"save={elapsed:.4f}s SELECTs={select_count} claims={len(claims)} journals={len(journals)}"
        )

"""Exact ordinary SQL effects, trigger counts and historical receipt verification."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core import ordinary_changes as changes
from parsetrail.core.command_serialization import command_payload
from parsetrail.core.ledger import Allocation, JournalEntry, Posting
from parsetrail.core.ordinary_batch import OrdinaryBatchCancelled
from parsetrail.core.ordinary_change_receipts import validate_receipt_effects
from parsetrail.core.ordinary_change_sources import SelectedOrdinarySourceContext
from parsetrail.core.pending_transfers import PendingTransferDraft
from parsetrail.core.profile_store import REVISION_TABLES, ProfileFormatError, ProfileStore
from parsetrail.core.review_decisions import ZeroReviewDraft
from parsetrail.core.storage_candidates import insert_import_candidates, read_draft_candidates
from parsetrail.core.storage_draft_history import SQL as DRAFT_SQL
from parsetrail.core.storage_journals import decode_journal
from parsetrail.core.transaction_schema import revision_trigger_sql
from parsetrail.core.transactions import command_transaction

from .test_compact_resolution_storage import movement
from .test_compact_transaction_reads import ReadStore


class ChangeStore(ReadStore):
    _source_interpretation_mutating = _loan_mutating = _transfer_mutating = False
    _origination_mutating = _account_anchors_mutating = False
    _transaction_source_claim = staticmethod(ProfileStore._transaction_source_claim)

    def __init__(self, *, zero=False):
        super().__init__(zero=zero)
        self.connection.execute(
            "INSERT INTO ProfileState(singleton,profile_id,commit_revision) VALUES(1,'00000000-0000-0000-0000-000000000001',0)"
        )
        self.connection.executescript(
            DRAFT_SQL
            + "\n".join(
                revision_trigger_sql(table, action)
                for table in REVISION_TABLES
                for action in ("INSERT", "UPDATE", "DELETE")
            )
        )
        self.connection.execute("BEGIN")
        insert_import_candidates(self.connection, self.evidence)
        self.connection.execute(
            "INSERT INTO Accounts(key,name,kind,currency,role,purpose) VALUES('expense:other','Other expense','expense','USD','category','normal')"
        )
        for row in self.rows:
            account = self.connection.execute(
                "SELECT id FROM Accounts WHERE key=?", (self.bindings[row.row_id],)
            ).fetchone()[0]
            node = self.connection.execute(
                "SELECT node_id FROM SourceFactNodes WHERE extraction_id=? AND logical_id=?",
                (row.extraction_id, bytes.fromhex(row.logical_id)),
            ).fetchone()[0]
            self.connection.execute("INSERT INTO RowAccountAssignments VALUES (?,?)", (node, account))

    def _category_for_posting(self, key):
        assert self.connection.execute("SELECT role FROM Accounts WHERE key=?", (key,)).fetchone() == ("category",)


@pytest.fixture
def profile():
    store = ChangeStore()
    try:
        yield store
    finally:
        store.connection.close()


def classification(store, *, original=None, category="expense", reason="Reviewed"):
    row = store.rows[0]
    key = "review:cash:expense:" + row.row_id if original is None else "review:cash:correction:" + category
    entry = JournalEntry(
        key,
        "source:" + row.row_id,
        date.fromisoformat(row.date.iso),
        row.description.text,
        (
            Posting("bank", row.amount.minor, (Allocation(row.row_id, row.amount.minor),)),
            Posting(category, -row.amount.minor),
        ),
        reviewed=True,
        reason=reason,
    )
    selection = changes.OrdinaryChangeSelection(
        row.row_id, "classify", "expense", category, original.key if original else None
    )
    entries = (entry,) if original is None else (changes._inverse(original, correction=True, reason=reason), entry)
    effect = changes.OrdinaryChangeEffect(
        selection,
        row.source_sha256,
        "cash",
        "expense" if original else None,
        "expense" if original else None,
        original.key if original else None,
        entry.posting_date,
        "expense",
        category,
        entries,
    )
    return changes._PreparedEffect(effect, original, original is not None, None, None, None)


def receipt(prepared, result, *, reason="Reviewed", basis="a" * 64):
    effects = command_payload(result)
    effects.pop("already_saved")
    payload = {
        "effects": command_payload(tuple(item.effect for item in prepared)),
        "reason": reason,
        "basis_sha256": basis,
    }
    return payload, effects


def append_prepared(store, prepared, **kwargs):
    """Exercise the kernel with the same owned write scope as its real caller."""
    with command_transaction(store.connection, write=True):
        return changes._append_prepared(store, prepared, **kwargs)


def test_new_classification_exact_count_has_no_persisted_import_blockers(profile):
    prepared = classification(profile)
    epoch = profile.connection.total_changes
    result = append_prepared(profile, (prepared,), basis="a" * 64, reason="Reviewed", cancelled=None)
    # Sixteen journal/event/seal changes and fourteen selected draft changes.
    assert profile.connection.total_changes - epoch == 30
    payload, effects = receipt((prepared,), result)
    validate_receipt_effects(profile.connection, payload, effects, decode_journal)
    candidate = next(
        item for item in read_draft_candidates(profile.connection) if item.row_id == profile.rows[0].row_id
    )
    assert candidate.action == "posted" and candidate.active_consumed_minor == -105
    assert candidate.blockers == ()
    assert profile.connection.execute("SELECT count(*) FROM DraftVersionBlockers").fetchone() == (0,)
    changes._require_current_result(profile, type("Preview", (), {"effects": (prepared.effect,)})(), effects)


def test_correction_preserves_past_receipt_but_rejects_superseded_current_ack(profile):
    first = classification(profile)
    first_result = append_prepared(profile, (first,), basis="a" * 64, reason="Reviewed", cancelled=None)
    first_payload, first_effects = receipt((first,), first_result)
    corrected = classification(profile, original=first.effect.entries[0], category="expense:other", reason="Corrected")
    epoch = profile.connection.total_changes
    result = append_prepared(profile, (corrected,), basis="b" * 64, reason="Corrected", cancelled=None)
    assert profile.connection.total_changes - epoch == 50
    payload, effects = receipt((corrected,), result, reason="Corrected", basis="b" * 64)
    validate_receipt_effects(profile.connection, payload, effects, decode_journal)
    validate_receipt_effects(profile.connection, first_payload, first_effects, decode_journal)
    with pytest.raises(ProfileFormatError, match="ordinary_change_retry_changed"):
        changes._require_current_result(profile, type("Preview", (), {"effects": (first.effect,)})(), first_effects)
    assert profile.connection.execute("SELECT action FROM DraftVersions ORDER BY version_id").fetchall() == [
        ("candidate",),
        ("candidate",),
        ("posted",),
        ("posted",),
        ("withdrawn",),
    ]


def test_return_to_review_preserves_source_action_hashes_and_releases_consumption(profile):
    first = classification(profile)
    append_prepared(profile, (first,), basis="a" * 64, reason="Reviewed", cancelled=None)
    original = first.effect.entries[0]
    inverse = changes._inverse(original, correction=False, reason="Return to review")
    selection = changes.OrdinaryChangeSelection(profile.rows[0].row_id, "needs_review", expected_entry_key=original.key)
    effect = replace(
        first.effect,
        selection=selection,
        before_purpose="expense",
        before_category_id="expense",
        before_entry_key=original.key,
        after_purpose=None,
        after_category_id=None,
        entries=(inverse,),
    )
    prepared = changes._PreparedEffect(effect, original, False, 1, None, None)
    result = append_prepared(profile, (prepared,), basis="b" * 64, reason="Return to review", cancelled=None)
    payload, effects = receipt((prepared,), result, reason="Return to review", basis="b" * 64)
    validate_receipt_effects(profile.connection, payload, effects, decode_journal)
    assert profile.connection.execute("SELECT sum(amount_minor) FROM CurrentSourceConsumption").fetchone()[0] is None
    assert profile.connection.execute(
        "SELECT typeof(row_id),length(original_sha256),length(inverse_sha256),length(record_sha256) FROM SourceInterpretationActions"
    ).fetchone() == ("integer", 32, 32, 32)


def test_selected_source_context_uses_finite_claims_and_expires_on_write(profile):
    selected = frozenset({profile.rows[0].row_id})
    with command_transaction(profile.connection, write=True):
        with SelectedOrdinarySourceContext(profile, selected) as context:
            claim = context.claim(profile, profile.rows[0].row_id)
            assert claim.row_id == profile.rows[0].row_id and claim.section_id.startswith("source:v1:")
            assert not hasattr(claim.amount, "locations")
            assert context.pending_reviews(profile) == {}
            assert context.zero_reviews(profile) == {}
        with pytest.raises(ProfileFormatError, match="ordinary_source_context_changed"):
            context.claim(profile, profile.rows[0].row_id)
        context = SelectedOrdinarySourceContext(profile, selected)
        profile.connection.execute("UPDATE Accounts SET name='Changed' WHERE key='bank'")
        with pytest.raises(ProfileFormatError, match="ordinary_source_context_changed"):
            context.claim(profile, profile.rows[0].row_id)


def test_cancelled_or_unexpected_trigger_write_rolls_back_complete_set(profile):
    prepared = classification(profile)
    profile.connection.execute("SAVEPOINT exact_set")
    with pytest.raises(OrdinaryBatchCancelled):
        append_prepared(profile, (prepared,), basis="a" * 64, reason="Reviewed", cancelled=lambda: True)
    profile.connection.execute("ROLLBACK TO exact_set")
    profile.connection.execute(
        "CREATE TEMP TRIGGER extra_change AFTER INSERT ON JournalAllocations BEGIN UPDATE ProfileState SET commit_revision=commit_revision+1; END"
    )
    with pytest.raises(ProfileFormatError, match="ordinary_change_unexpected_write"):
        append_prepared(profile, (prepared,), basis="a" * 64, reason="Reviewed", cancelled=None)
    profile.connection.execute("ROLLBACK TO exact_set")
    profile.connection.execute("RELEASE exact_set")
    assert profile.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    assert profile.connection.execute("SELECT action FROM DraftVersions").fetchall() == [("candidate",), ("candidate",)]


def test_zero_review_and_withdrawal_have_equal_counts_and_historical_receipts():
    store = ChangeStore(zero=True)
    try:
        row = store.rows[0]
        selection = changes.OrdinaryChangeSelection(row.row_id, "classify", "expense", "expense")
        effect = changes.OrdinaryChangeEffect(
            selection, row.source_sha256, "cash", None, None, None, None, "expense", "expense", ()
        )
        draft = ZeroReviewDraft(row.row_id, row.source_sha256, "bank", "expense", "expense")
        prepared = changes._PreparedEffect(effect, None, False, None, None, draft)
        epoch = store.connection.total_changes
        first = append_prepared(store, (prepared,), basis="a" * 64, reason="Reviewed", cancelled=None)
        assert store.connection.total_changes - epoch == 8
        payload, result = receipt((prepared,), first)
        validate_receipt_effects(store.connection, payload, result, decode_journal)
        withdrawal = replace(draft, prior_revision_id=first.zero_review_revision_ids[0], action="withdrawn")
        withdrawn_effect = replace(
            effect,
            selection=changes.OrdinaryChangeSelection(row.row_id, "needs_review"),
            before_purpose="expense",
            before_category_id="expense",
            after_purpose=None,
            after_category_id=None,
        )
        prepared_withdrawal = changes._PreparedEffect(withdrawn_effect, None, False, None, None, withdrawal)
        epoch = store.connection.total_changes
        last = append_prepared(store, (prepared_withdrawal,), basis="b" * 64, reason="Withdrawn", cancelled=None)
        assert store.connection.total_changes - epoch == 8
        withdrawn_payload, withdrawn_result = receipt((prepared_withdrawal,), last, reason="Withdrawn", basis="b" * 64)
        validate_receipt_effects(store.connection, withdrawn_payload, withdrawn_result, decode_journal)
        validate_receipt_effects(store.connection, payload, result, decode_journal)
        with pytest.raises(ProfileFormatError, match="ordinary_change_retry_changed"):
            changes._require_current_result(store, type("Preview", (), {"effects": (effect,)})(), result)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM DraftVersionBlockers").fetchone() == (0,)
    finally:
        store.connection.close()


def test_pending_designation_receipt_and_selected_history_do_not_post_money(profile):
    row = profile.rows[0]
    source_movement = movement(profile)
    selection = changes.OrdinaryChangeSelection(row.row_id, "classify", "transfer")
    effect = changes.OrdinaryChangeEffect(
        selection,
        row.source_sha256,
        "cash",
        None,
        None,
        None,
        None,
        "transfer",
        None,
        (),
        date.fromisoformat(source_movement.posting_date),
        source_movement.date_provenance,
    )
    draft = PendingTransferDraft(row.row_id, source_movement, "a" * 64, None)
    prepared = changes._PreparedEffect(effect, None, False, None, draft, None)
    result = append_prepared(profile, (prepared,), basis="a" * 64, reason="Reviewed", cancelled=None)
    payload, saved = receipt((prepared,), result)
    validate_receipt_effects(profile.connection, payload, saved, decode_journal)
    with command_transaction(profile.connection, write=False):
        with SelectedOrdinarySourceContext(profile, frozenset({row.row_id})) as context:
            assert context.pending_reviews(profile)[row.row_id].movement == source_movement
    assert profile.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    assert profile.connection.execute("SELECT count(*) FROM DraftVersionBlockers").fetchone() == (0,)


@pytest.mark.parametrize("damage", ("result_set", "review_digest", "review_owner"))
def test_receipt_refuses_incomplete_result_corrupt_checksum_or_wrong_extraction(profile, damage):
    row = profile.rows[0]
    source_movement = movement(profile)
    effect = changes.OrdinaryChangeEffect(
        changes.OrdinaryChangeSelection(row.row_id, "classify", "transfer"),
        row.source_sha256,
        "cash",
        None,
        None,
        None,
        None,
        "transfer",
        None,
        (),
        date.fromisoformat(source_movement.posting_date),
        source_movement.date_provenance,
    )
    prepared = changes._PreparedEffect(
        effect, None, False, None, PendingTransferDraft(row.row_id, source_movement, "a" * 64, None), None
    )
    result = append_prepared(profile, (prepared,), basis="a" * 64, reason="Reviewed", cancelled=None)
    payload, saved = receipt((prepared,), result)
    if damage == "result_set":
        saved["pending_transfer_revision_ids"] = []
    elif damage == "review_digest":
        profile.connection.execute("UPDATE PendingTransferReviews SET record_sha256=?", (b"\0" * 32,))
    else:
        profile.connection.execute("PRAGMA defer_foreign_keys=ON")
        profile.connection.execute("UPDATE PendingTransferReviews SET extraction_id=999")
    with pytest.raises(ProfileFormatError, match="ordinary_change_receipt_effects_changed"):
        validate_receipt_effects(profile.connection, payload, saved, decode_journal)


@pytest.mark.parametrize("source_count", (1, 20))
def test_selected_claims_have_fixed_queries_and_never_decode_archive_or_proof_graph(profile, source_count):
    import hashlib
    import sqlite3

    from parsetrail.core import source_facts as facts

    from .test_source_facts import add_parent

    for index in range(1, source_count):
        evidence = profile.evidence.model_copy(
            update={"source_sha256": hashlib.sha256(str(index).encode()).hexdigest()}
        )
        add_parent(profile.connection, evidence)
        facts.insert_source_facts(profile.connection, evidence, ".pdf")
    rows = facts.read_source_observations(profile.connection)
    profile.connection.set_authorizer(
        lambda action, table, column, *_: (
            sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ
            and (
                table in {"SourceFactLocations", "SourceFactRawFields"}
                or table in {"SourceOriginals", "Definitions"}
                and column == "content"
            )
            else sqlite3.SQLITE_OK
        )
    )
    with command_transaction(profile.connection, write=False):
        queries = []
        profile.connection.set_trace_callback(queries.append)
        with SelectedOrdinarySourceContext(profile, frozenset(row.row_id for row in rows)) as context:
            claims = tuple(context.claim(profile, row.row_id) for row in rows)
            assert {claim.row_id for claim in claims} == {row.row_id for row in rows}
            assert len(queries) == 5
            assert all(not hasattr(claim.description, "locations") for claim in claims)


def test_full_store_classification_correction_and_exact_retry(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.preferences import Preferences

    from .test_ordinary_batch import _profile

    path = tmp_path / "ordinary-current.db"
    evidence = _profile(path)
    reference = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        frame = changes.snapshot(store, preferences=Preferences())
        selection = changes.OrdinaryChangeSelection(reference, "classify", "expense", "expense:food")
        preview = changes.preview(
            store,
            (selection,),
            reason="Reviewed current row",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=Preferences(),
        )
        result = changes.post(store, preview)
        assert result.row_ids == (reference,)
        assert changes.post(store, preview).already_saved
        frame = changes.snapshot(store, preferences=Preferences())
        selection = changes.OrdinaryChangeSelection(
            reference, "classify", "income_adjustment", "income:pay", expected_entry_key=result.entry_keys[0]
        )
        preview = changes.preview(
            store,
            (selection,),
            reason="Change purpose with explicit review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=Preferences(),
        )
        changed = changes.post(store, preview)
        assert changed.source_interpretation_action_ids
        assert changes.post(store, preview).already_saved


def test_full_store_correction_withdraw_repost_and_restart_receipt_audit(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.preferences import Preferences

    from .test_ordinary_batch import _profile

    path = tmp_path / "ordinary-history.db"
    evidence = _profile(path)
    reference = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        store.add_category_account("expense:other", "Other expense", "expense")

        def prepare(selection, reason):
            frame = changes.snapshot(store, preferences=Preferences())
            return changes.preview(
                store,
                (selection,),
                reason=reason,
                expected_basis_sha256=frame.basis_sha256,
                expected_profile_sha256=frame.profile_sha256,
                preferences=Preferences(),
            )

        initial = prepare(
            changes.OrdinaryChangeSelection(reference, "classify", "expense", "expense:food"), "First review"
        )
        first = changes.post(store, initial)
        corrected_preview = prepare(
            changes.OrdinaryChangeSelection(
                reference, "classify", "expense", "expense:other", expected_entry_key=first.entry_keys[-1]
            ),
            "Correct category",
        )
        corrected = changes.post(store, corrected_preview)
        assert not corrected.source_interpretation_action_ids
        with pytest.raises(ProfileFormatError, match="ordinary_change_retry_changed"):
            changes.post(store, initial)
        returned_preview = prepare(
            changes.OrdinaryChangeSelection(reference, "needs_review", expected_entry_key=corrected.entry_keys[-1]),
            "Return for review",
        )
        returned = changes.post(store, returned_preview)
        assert returned.source_interpretation_action_ids
        assert changes.post(store, returned_preview).already_saved
        repost_preview = prepare(
            changes.OrdinaryChangeSelection(reference, "classify", "expense", "expense:food"), "Reviewed again"
        )
        repost = changes.post(store, repost_preview)
        assert ":repost:" in repost.entry_keys[0]
    with ProfileStore.open(path, read_only=True) as store:
        frame = changes.snapshot(store, preferences=Preferences())
        current = next(item for item in frame.rows if item.row_id == reference)
        assert current.row.entry_key == repost.entry_keys[0]
        assert current.row.category_id == "expense:food"

"""Selected ordinary reviews retain exact pending chains and global guards."""

import json
from dataclasses import asdict
from datetime import date

import pytest
from parsetrail.core import pending_transfers as pending
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_batch import OrdinaryCategorySelection, OrdinaryTransferSelection
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_review import ProfileReviewGroup
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.transactions import transaction_scope

from .test_ordinary_batch import DEFINITION, _profile
from .test_pending_transfers import designate
from .test_profile_review import prepared
from .test_transaction_store import _tamper


def _history(store, *, row_ids=None):
    with transaction_scope(store, write=False):
        return pending.read_history(store, row_ids=row_ids)


def _preview(store, groups):
    frame = store.profile_review_snapshot(preferences=Preferences())
    return store.preview_profile_review_batch(
        groups,
        reason="Explicit selected review",
        expected_basis_sha256=frame.basis_sha256,
        expected_profile_sha256=frame.profile_sha256,
        preferences=Preferences(),
    )


def test_selected_history_reads_every_version_and_default_remains_complete(tmp_path):
    path = tmp_path / "chains.db"
    evidence = _profile(path)
    selected, unrelated = (source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(path) as store:
        first = designate(store, selected)
        store.withdraw_pending_transfer(
            selected,
            expected_revision_id=first.revision_id,
            expected_basis_sha256=store.pending_transfer_snapshot().basis_sha256,
            reason="Classify as an ordinary purchase",
        )
        designate(store, unrelated)
        complete = _history(store)
        statements = []
        store.connection.set_trace_callback(statements.append)
        try:
            selected_history = _history(store, row_ids=frozenset((selected,)))
        finally:
            store.connection.set_trace_callback(None)
        assert selected_history == tuple(item for item in complete if item.row_id == selected)
        assert [item.action for item in selected_history] == ["pending", "withdrawn"]
        queries = [sql for sql in statements if "FROM PendingTransferReviews p" in sql]
        assert len(queries) == 1 and "json_each(" in queries[0]
        assert len(complete) == 3
        assert _history(store, row_ids=frozenset()) == ()
        store.audit_profile()


@pytest.mark.parametrize("corrupted_selected", [True, False])
@pytest.mark.parametrize("change", ["prior", "source_description"])
def test_scoped_chain_checks_selected_corruption_and_admission_checks_unrelated(tmp_path, corrupted_selected, change):
    path = tmp_path / "corrupt.db"
    evidence = _profile(path)
    selected, unrelated = (source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(path) as store:
        first = designate(store, selected)
        other = designate(store, unrelated)
        target = first if corrupted_selected else other
        if change == "prior":
            _tamper(
                store.connection,
                "PendingTransferReviews",
                "UPDATE PendingTransferReviews SET prior_revision_id=revision_id WHERE revision_id=?",
                (target.revision_id,),
            )
        else:
            # A recomputed manifest checksum cannot authorize a different
            # printed description for either the selected or global audit set.
            movement = asdict(target.movement)
            movement["description"] = "Forged source description"
            payload = json.dumps(movement, sort_keys=True, separators=(",", ":"))
            logical_fields = (
                target.revision_id,
                target.row_id,
                target.source_sha256,
                target.account_id,
                payload,
                target.context_sha256,
                target.prior_revision_id,
                target.action,
                target.request_basis,
                target.reason,
            )
            version = bytes.fromhex(pending._digest(["pending-transfer-1", *logical_fields, target.created_at]))
            _tamper(
                store.connection,
                "PendingTransferFacts",
                "UPDATE PendingTransferFacts SET description=? WHERE revision_id=?",
                (movement["description"], target.revision_id),
            )
            _tamper(
                store.connection,
                "PendingTransferReviews",
                "UPDATE PendingTransferReviews SET record_sha256=? WHERE revision_id=?",
                (version, target.revision_id),
            )
        if corrupted_selected:
            with pytest.raises(ProfileFormatError, match="pending_transfer_history_integrity"):
                _history(store, row_ids=frozenset((selected,)))
        else:
            assert _history(store, row_ids=frozenset((selected,))) == (first,)
        with pytest.raises(ProfileFormatError, match="pending_transfer_history_integrity"):
            _history(store)
        with pytest.raises(ProfileFormatError, match="pending_transfer_history_integrity"):
            store.audit_profile()
    with pytest.raises(ProfileFormatError, match="pending_transfer_history_integrity"):
        ProfileStore.open(path, read_only=True)


def test_global_scope_includes_transfer_zero_withdrawal_and_exact_retry(tmp_path, monkeypatch):
    path = tmp_path / "mixed.db"
    card, cash = prepared(path)
    cash_row = source_observation_reference(cash[0], cash[0].payload.rows[0].row_id)
    zero_row = source_observation_reference(cash[1], cash[1].payload.rows[0].row_id)
    card_row, unrelated = (source_observation_reference(card, row.row_id) for row in card.payload.accounts[0].rows)
    with ProfileStore.open(path) as store:
        cash_prior = designate(store, cash_row)
        card_prior = designate(store, card_row)
        designate(store, unrelated)
        # Designations are nonfinancial intent. The later exact batch preview
        # explicitly includes an unresolved leg, a category posting and a zero.
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0
        assert store.connection.execute("SELECT count(*) FROM JournalAllocations").fetchone()[0] == 0
        assert store.connection.execute("SELECT count(*) FROM UnresolvedTransferLegs").fetchone()[0] == 0
        groups = (
            ProfileReviewGroup(
                cash[0].source_sha256, "cash", (OrdinaryTransferSelection(cash_row, cash_prior.revision_id),)
            ),
            ProfileReviewGroup(
                card.source_sha256,
                "card",
                (
                    OrdinaryCategorySelection(
                        card_row, "expense:food", "expense", date(2026, 3, 17), card_prior.revision_id
                    ),
                ),
            ),
            ProfileReviewGroup(
                cash[1].source_sha256, "cash", (OrdinaryCategorySelection(zero_row, "expense:food", "expense"),)
            ),
        )
        captured = []
        original = pending.read_history

        def read_history(current, *, row_ids=None):
            if row_ids is not None:
                captured.append(row_ids)
            return original(current, row_ids=row_ids)

        monkeypatch.setattr(pending, "read_history", read_history)
        preview = _preview(store, groups)
        assert len(preview.children[0].transfer_entries) == 1
        result = store.post_profile_review_batch(preview)
        retry = store.post_profile_review_batch(preview)
        assert retry.already_posted and retry.entry_keys == result.entry_keys
        assert len(result.entry_keys) == 2 and len(result.zero_review_revision_ids) == 1
        assert len(result.pending_transfer_revision_ids) == 2 and len(result.resolution_event_ids) == 1
        assert len(captured) == 3
        assert all(scope == frozenset((cash_row, card_row, zero_row)) for scope in captured)
        assert all(unrelated not in scope for scope in captured)
        monkeypatch.setattr(pending, "read_history", original)
        assert len(original(store)) == 5
        store.audit_profile()


def test_selected_pending_cannot_be_omitted_for_category_classification(tmp_path):
    path = tmp_path / "designation.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        designate(store, row)
        groups = (
            ProfileReviewGroup(
                evidence.source_sha256, "cash", (OrdinaryCategorySelection(row, "expense:food", "expense"),)
            ),
        )
        with pytest.raises(ProfileFormatError, match="pending_transfer_withdrawal_required"):
            _preview(store, groups)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0


def test_unselected_pending_overlap_counterpart_remains_a_global_blocker(tmp_path):
    path = tmp_path / "overlap.db"
    evidence = _profile(path)
    source = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"10/01/2026,Checking A,Coffee,-$4.01,Unavailable\n"
        b"10/09/2026,Checking A,Other,-$8.02,Unavailable\n"
    )
    duplicate = build_source_evidence(source, DEFINITION, suffix=".csv")
    with ProfileStore.open(path) as store:
        # Designate before the new competing source makes the overlap unresolved.
        designate(store, source_observation_reference(evidence, evidence.payload.rows[0].row_id))
        store.import_source(source, DEFINITION, duplicate, suffix=".csv")
        store.bind_source_account(duplicate.source_sha256, "Checking A", "opaque", "cash")
        groups = (
            ProfileReviewGroup(
                duplicate.source_sha256,
                "cash",
                (
                    OrdinaryCategorySelection(
                        source_observation_reference(duplicate, duplicate.payload.rows[0].row_id),
                        "expense:food",
                        "expense",
                    ),
                ),
            ),
        )
        with pytest.raises(ProfileFormatError, match="source_overlap_review_required"):
            _preview(store, groups)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == 0

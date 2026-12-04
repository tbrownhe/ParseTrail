"""Reported-zero specialist acknowledgment is history, never a zero journal."""

import sqlite3
from dataclasses import replace

import pytest
from parsetrail.core.loan_notice_reviews import (
    current_review_map,
    eligible_zero_notice,
    history,
    qualifying_rows,
    write,
)
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.source_facts import read_source_facts, read_source_observations
from parsetrail.core.storage_candidates import read_draft_candidates
from parsetrail.core.transactions import TransactionOwnershipError, transaction_scope

from .test_guided_loan_resolution import guided_profile
from .test_transaction_store import _tamper


def profile(tmp_path, *, loans=None, kind="capitalized interest"):
    path = tmp_path / "notices.db"
    rows, banks = guided_profile(
        path,
        kind=kind,
        loans=loans or (("01/15/2026", 0, 0, 0), ("01/16/2026", 0, 0, 0)),
    )
    return path, rows, banks


def save(
    store,
    rows,
    *,
    action="reviewed",
    reason="Reviewed reported zeros; historical values remain disputed",
    basis=None,
    revisions=None,
    cancelled=None,
):
    return write(
        store,
        rows,
        action=action,
        reason=reason,
        expected_basis_sha256=basis or store._source_overlap_basis(),
        expected_revisions=revisions or tuple((row, None) for row in rows),
        cancelled=cancelled,
    )


def test_atomic_zero_acknowledgment_retry_reopen_and_queryable_pending(tmp_path):
    path, rows, _banks = profile(tmp_path)
    with ProfileStore.open(path) as store:
        sources = qualifying_rows(store)
        assert set(sources) == set(rows)
        source = sources[rows[0]].source_sha256
        before_entries = store._active_journal_entries()
        before_use = store._active_consumed()
        invariant_tables = (
            "JournalEntries",
            "LoanEvents",
            "LoanSourceUses",
            "SourceObservations",
            "SourceObservationComponents",
        )
        before_counts = {
            table: store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in invariant_tables
        }
        before_drafts = store.connection.execute("SELECT * FROM DraftVersions ORDER BY version_id").fetchall()
        assert next(doc for doc in store.document_summaries() if doc.source_sha256 == source).pending_activity_rows == 2
        basis = store._source_overlap_basis()
        saved = save(store, rows, basis=basis)
        assert all(review.action == "reviewed" for review in saved)
        assert set(current_review_map(store)) == set(rows)
        revision = store.profile_revision()
        store.add_category_account("expense:new", "Unrelated category", "expense")
        revision_after_category = store.profile_revision()
        assert save(store, rows, basis=basis) == saved
        assert store.profile_revision() == revision_after_category > revision
        assert store._active_journal_entries() == before_entries
        assert store._active_consumed() == before_use
        assert {
            table: store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0] for table in invariant_tables
        } == before_counts
        assert store.connection.execute("SELECT * FROM DraftVersions ORDER BY version_id").fetchall() == before_drafts
        assert next(doc for doc in store.document_summaries() if doc.source_sha256 == source).pending_activity_rows == 0
        frame = store.profile_review_snapshot(preferences=Preferences())
        assert all(not item.pending for item in frame.rows if item.row_id in rows)
        with transaction_scope(store):
            candidates = {candidate.row_id: candidate for candidate in read_draft_candidates(store.connection)}
        assert all("interpretation_required" not in candidates[row].blockers for row in rows)
        reopened = save(
            store,
            (rows[0],),
            action="reopened",
            reason="Inspect prior-servicer statements later",
            revisions=((rows[0], saved[0].revision_id),),
        )
        assert reopened[0].prior_revision_id == saved[0].revision_id
        assert set(current_review_map(store)) == {rows[1]}
        assert next(doc for doc in store.document_summaries() if doc.source_sha256 == source).pending_activity_rows == 1
        assert len(history(store)) == 3
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as reopened_store:
        assert len(history(reopened_store)) == 3
        assert set(current_review_map(reopened_store)) == {rows[1]}
        reopened_store.audit_profile()


@pytest.mark.parametrize(
    "kind,loans",
    [
        ("capitalized interest", (("01/15/2026", 1000, 0, 1000),)),
        ("capitalized interest", (("01/15/2026", 1000, -1000, 0),)),
        ("payment", (("01/15/2026", 0, 0, 0),)),
        ("disbursement", (("01/15/2026", 0, 0, 0),)),
    ],
)
def test_nonzero_components_and_other_activity_are_not_acknowledgeable(tmp_path, kind, loans):
    path, rows, _banks = profile(tmp_path, kind=kind, loans=loans)
    with ProfileStore.open(path) as store:
        assert not qualifying_rows(store, rows)
        before = store.profile_revision()
        with pytest.raises(ProfileFormatError, match="loan_notice_source_unsupported"):
            save(store, rows)
        assert not history(store) and store.profile_revision() == before
        store.audit_profile()


def test_source_hint_requires_all_explicit_components_without_inventing_currency(tmp_path):
    path, rows, _banks = profile(tmp_path)
    with ProfileStore.open(path) as store:
        source = qualifying_rows(store)[rows[0]].source_sha256
        header = read_source_facts(store.connection, source)
        row = read_source_observations(store.connection, source)[0]
        assert eligible_zero_notice(header.parser_id, row)
        assert row.currency is None
        assert not eligible_zero_notice("unsupported", row)
        assert not eligible_zero_notice(header.parser_id, replace(row, components=row.components[:2]))
        unknown = replace(
            row.components[0],
            amount=row.components[0].amount.model_copy(update={"minor": None, "provenance": "unknown"}),
        )
        derived = replace(
            row.components[0], amount=row.components[0].amount.model_copy(update={"provenance": "derived"})
        )
        assert not eligible_zero_notice(header.parser_id, replace(row, components=(unknown, *row.components[1:])))
        assert not eligible_zero_notice(header.parser_id, replace(row, components=(derived, *row.components[1:])))
        assert not eligible_zero_notice(
            header.parser_id, replace(row, amount=row.amount.model_copy(update={"provenance": "derived"}))
        )


def test_wrong_account_and_ordinary_zero_boundary_stay_refused(tmp_path):
    path, rows, _banks = profile(tmp_path)
    with ProfileStore.open(path) as store:
        source = qualifying_rows(store)[rows[0]].source_sha256
        with pytest.raises(ProfileFormatError, match="zero_review_source_unavailable"):
            store.review_zero_amount(
                rows[0],
                "expense:education",
                "expense",
                reason="Not ordinary cash",
                expected_basis_sha256=store._source_overlap_basis(),
            )
        store.assert_file_account(source, "bank")
        assert not qualifying_rows(store, rows)
        with pytest.raises(ProfileFormatError, match="loan_notice_source_unsupported"):
            save(store, rows)
        assert not history(store)


def test_mixed_unsupported_selection_and_cancellation_are_atomic(tmp_path):
    path, rows, _banks = profile(tmp_path, loans=(("01/15/2026", 0, 0, 0), ("01/16/2026", 100, 0, 100)))
    with ProfileStore.open(path) as store:
        before = store.profile_revision()
        with pytest.raises(ProfileFormatError, match="loan_notice_source_unsupported"):
            save(store, rows)
        assert not history(store) and store.profile_revision() == before
    second = tmp_path / "second"
    second.mkdir()
    path, rows, _banks = profile(second)
    with ProfileStore.open(path) as store:
        before = store.profile_revision()
        calls = 0

        def cancel_after_first_insert():
            nonlocal calls
            calls += 1
            return calls >= 3

        with pytest.raises(ProfileFormatError, match="loan_notice_cancelled"):
            save(store, rows, cancelled=cancel_after_first_insert)
        assert not history(store) and store.profile_revision() == before
        store.audit_profile()


def test_stale_basis_head_and_reopen_without_review_are_refused(tmp_path):
    path, rows, _banks = profile(tmp_path)
    with ProfileStore.open(path) as store:
        old_basis = store._source_overlap_basis()
        store.add_category_account("expense:new", "Unrelated category", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since"):
            save(store, rows, basis=old_basis)
        with pytest.raises(ProfileFormatError, match="loan_notice_changed_since_selection"):
            save(store, rows, action="reopened")
        saved = save(store, rows)
        with pytest.raises(ProfileFormatError, match="loan_notice_changed_since_selection"):
            save(store, rows, reason="Changed note with stale heads")
        changed = save(
            store,
            rows,
            reason="New review note, original history retained",
            revisions=tuple((r.row_id, r.revision_id) for r in saved),
        )
        assert len(history(store)) == 4 and changed[0].prior_revision_id == saved[0].revision_id


def test_immutable_history_and_tampered_source_link_are_detected(tmp_path):
    path, rows, _banks = profile(tmp_path)
    with ProfileStore.open(path) as store:
        save(store, rows)
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.connection.execute("UPDATE LoanNoticeReviews SET reason='Changed' WHERE revision_id=1")
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            store.connection.execute("DELETE FROM LoanNoticeReviews WHERE revision_id=1")
        store.connection.rollback()
        _tamper(
            store.connection, "LoanNoticeReviews", "UPDATE LoanNoticeReviews SET reason='Changed' WHERE revision_id=1"
        )
        store.connection.commit()
        with pytest.raises(ProfileFormatError, match="loan_notice_history_integrity"):
            history(store)


def test_unowned_transaction_cannot_append_notice_history(tmp_path):
    path, rows, _banks = profile(tmp_path)
    with ProfileStore.open(path) as store:
        basis = store._source_overlap_basis()
        store.connection.execute("BEGIN")
        try:
            with pytest.raises(TransactionOwnershipError, match="loan_notice_requires_committed_snapshot"):
                save(store, rows, basis=basis)
        finally:
            store.connection.rollback()
        assert not history(store)

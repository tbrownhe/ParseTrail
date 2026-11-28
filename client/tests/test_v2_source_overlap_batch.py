"""Atomic occurrence sets preserve immutable evidence, old groups and explicit roots."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_overlap_batch import SourceOverlapSelection, _request, preview_digest

from .test_v2_review_read_performance import _tamper
from .test_v2_source_overlap import setup, source


def pair(_store, first, second, decision="distinct", retained=None):
    return SourceOverlapSelection(
        source_observation_reference(first, first.payload.rows[0].row_id),
        source_observation_reference(second, second.payload.rows[0].row_id),
        decision,
        retained,
    )


def proposed(store, selections, reason="Compared these source occurrences"):
    inventory = store.source_overlap_inventory()
    return store.preview_source_overlap_batch(
        tuple(selections),
        reason=reason,
        expected_basis_sha256=inventory.basis_sha256,
        expected_profile_sha256=inventory.profile_sha256,
    )


def prepared(path):
    with V2ProfileStore.create(path) as store:
        setup(store)
        return tuple(
            source(store, label, amount=amount)
            for label, amount in (("A", "-$4.00"), ("B", "-$4.00"), ("C", "-$5.00"), ("D", "-$5.00"))
        )


def test_same_day_default_does_not_flag_daily_occurrences_or_change_source_dates(tmp_path):
    with V2ProfileStore.create(tmp_path / "daily.db") as store:
        setup(store)
        first = source(store, "Daily purchase A")
        second = source(store, "Daily purchase B", source_date="10/02/2026")
        ids = (
            source_observation_reference(first, first.payload.rows[0].row_id),
            source_observation_reference(second, second.payload.rows[0].row_id),
        )
        inventory = store.source_overlap_inventory()
        assert inventory.total_pairs == 0 and inventory.candidates == ()
        assert inventory.basis_sha256 and inventory.profile_sha256 and inventory.rule == "v2-source-overlap-3"
        assert store.source_overlap_posting_blocks(ids) == {}
        with pytest.raises(ProfileFormatError, match="pair_unavailable"):
            proposed(store, (pair(store, first, second),))
        assert store.load_import(first.source_sha256).evidence == first
        assert store.load_import(second.source_sha256).evidence == second
        store.post_reviewed_cash_category(ids[0], "expense:food", reason="First daily purchase")
        store.post_reviewed_cash_category(ids[1], "expense:food", reason="Second daily purchase")
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 800
        )


def test_atomic_distinct_set_preview_retry_and_full_request_identity(tmp_path):
    path = tmp_path / "batch.db"
    first, second, third, fourth = prepared(path)
    before = path.read_bytes()
    with V2ProfileStore.open(path, read_only=True) as store:
        preview = proposed(store, (pair(store, first, second), pair(store, third, fourth)))
        assert preview.changed_pair_count == 2 and all(item.state == "distinct" for item in preview.results)
    assert path.read_bytes() == before
    with V2ProfileStore.open(path) as store:
        saved = store.post_source_overlap_batch(preview)
        assert not saved.already_saved and len(saved.revision_ids) == 2
        assert store.post_source_overlap_batch(preview).already_saved
        altered = replace(
            preview,
            selections=preview.selections[:1],
            candidates=preview.candidates[:1],
            results=preview.results[:1],
            prior_revision_ids=preview.prior_revision_ids[:1],
            revision_ids=preview.revision_ids[:1],
        )
        altered = replace(altered, request_sha256=_request(altered))
        altered = replace(altered, preview_sha256=preview_digest(altered))
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.post_source_overlap_batch(altered)
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone() == (2,)
        # Storage orders compact integer owners; public pair identities remain
        # portable and canonical even when their lexical order differs.
        assert all(
            type(left) is type(right) is int and left < right
            for left, right in store.connection.execute("SELECT left_row_id,right_row_id FROM SourceOverlapReviews")
        )
        for selection in preview.selections:
            candidate = store.source_overlap_pair(selection.right_row_id, selection.left_row_id)
            assert candidate.state == "distinct"
            assert (candidate.left.row_id, candidate.right.row_id) == tuple(
                sorted((selection.left_row_id, selection.right_row_id))
            )
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        correction = proposed(
            store,
            tuple(replace(item, decision="pending") for item in preview.selections),
            reason="Recheck these occurrences",
        )
        store.post_source_overlap_batch(correction)
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.post_source_overlap_batch(preview)


def test_compatible_repeat_star_and_atomic_pending_clear_are_order_independent(tmp_path):
    with V2ProfileStore.create(tmp_path / "star.db") as store:
        setup(store)
        first, second, third = (source(store, label) for label in ("A", "B", "C"))
        a, b, c = (source_observation_reference(item, item.payload.rows[0].row_id) for item in (first, second, third))
        preview = proposed(
            store, (SourceOverlapSelection(a, c, "repeat", a), SourceOverlapSelection(a, b, "repeat", a))
        )
        store.post_source_overlap_batch(preview)
        assert store.source_overlap_posting_blocks((a, b, c)) == {
            b: "Repeated supporting evidence; post the retained row",
            c: "Repeated supporting evidence; post the retained row",
        }
        with pytest.raises(ProfileFormatError, match="clear_repeat_first"):
            proposed(store, (SourceOverlapSelection(b, c, "pending"),))
        clear = proposed(
            store,
            (
                SourceOverlapSelection(b, c, "pending"),
                SourceOverlapSelection(a, b, "pending"),
                SourceOverlapSelection(a, c, "pending"),
            ),
            reason="Review every supporting edge again",
        )
        result = store.post_source_overlap_batch(clear)
        assert all(item.state == "pending" for item in result.candidates)
        assert len(store.source_overlap_posting_blocks((a, b, c))) == 3


def test_repeat_clique_conflicts_and_two_occurrences_from_one_source_refuse_whole_preview(tmp_path):
    with V2ProfileStore.create(tmp_path / "conflict.db") as store:
        setup(store)
        first, second, third = (source(store, label) for label in ("A", "B", "C"))
        a, b, c = (source_observation_reference(item, item.payload.rows[0].row_id) for item in (first, second, third))
        with pytest.raises(ProfileFormatError, match="chain_or_conflict"):
            proposed(
                store,
                (
                    SourceOverlapSelection(a, b, "repeat", a),
                    SourceOverlapSelection(a, c, "repeat", a),
                    SourceOverlapSelection(b, c, "repeat", b),
                ),
            )
        two = source(store, "Two occurrences", count=2)
        x, y = (source_observation_reference(two, row.row_id) for row in two.payload.rows)
        with pytest.raises(ProfileFormatError, match="occurrence_multiplicity"):
            proposed(store, (SourceOverlapSelection(a, x, "repeat", a), SourceOverlapSelection(a, y, "repeat", a)))
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone() == (0,)


@pytest.mark.parametrize("failure", ["insert", "cancel", "unexpected"])
def test_failure_cancel_and_unexpected_write_roll_back_every_review(tmp_path, failure):
    path = tmp_path / "failure.db"
    first, second, third, fourth = prepared(path)
    with V2ProfileStore.open(path) as store:
        preview = proposed(store, (pair(store, first, second), pair(store, third, fourth)))
        if failure == "insert":
            store.connection.execute(
                "CREATE TEMP TRIGGER fail_second BEFORE INSERT ON SourceOverlapReviews WHEN (SELECT count(*) FROM SourceOverlapReviews)=1 BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        edited = False

        def cancelled():
            nonlocal edited
            saved = store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone()[0]
            if saved and failure == "unexpected" and not edited:
                edited = True
                store.connection.execute("UPDATE Accounts SET name=name WHERE key='cash'")
            return bool(saved and failure == "cancel")

        with pytest.raises(sqlite3.IntegrityError if failure == "insert" else ProfileFormatError):
            store.post_source_overlap_batch(preview, cancelled=cancelled)
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert (
            not hasattr(store, "_transfer_verified_sources")
            and not getattr(store, "_source_read_evidence", None)
            and not store.connection.in_transaction
        )


def test_stale_basis_cloned_profile_and_unselected_corruption_refuse(tmp_path):
    path = tmp_path / "stale.db"
    first, second, third, _fourth = prepared(path)
    with V2ProfileStore.open(path) as store:
        preview = proposed(store, (pair(store, first, second),))
    clone = V2ProfileStore.snapshot_to(path, tmp_path / "clone.db")
    with V2ProfileStore.open(clone) as store:
        with pytest.raises(ProfileFormatError, match="profile_changed"):
            store.post_source_overlap_batch(preview)
    with V2ProfileStore.open(path) as store:
        store.add_category_account("expense:new", "New", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.post_source_overlap_batch(preview)
        preview = proposed(store, (pair(store, first, second),))
    _tamper(
        path,
        third.source_sha256,
        "SourceOriginals",
        "UPDATE SourceOriginals SET content=? WHERE source_id=(SELECT id FROM Sources WHERE sha256=?)",
        lambda source: (b"changed", bytes.fromhex(source)),
    )
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
        V2ProfileStore.open(path)
    assert path.read_bytes() == before


def test_current_repeat_and_supporting_only_outsider_guard_survive_restore(tmp_path):
    from parsetrail.core.v2_profile_store import SCHEMA_VERSION

    path = tmp_path / "current.db"
    with V2ProfileStore.create(path) as store:
        setup(store)
        first = source(store, "Two same-source occurrences", count=2)
        second = source(store, "Supporting occurrence")
        a, c = (source_observation_reference(first, row.row_id) for row in first.payload.rows)
        b = source_observation_reference(second, second.payload.rows[0].row_id)
        store.post_source_overlap_batch(proposed(store, (SourceOverlapSelection(a, b, "repeat", a),)))
        assert a in store.source_overlap_posting_blocks((a,))
        assert b in store.source_overlap_posting_blocks((b,))
        distinct = proposed(store, (SourceOverlapSelection(b, c, "distinct"),))
        store.post_source_overlap_batch(distinct)
        assert a not in store.source_overlap_posting_blocks((a,))
        store.post_reviewed_cash_category(a, "expense:food", reason="Reviewed retained purchase")
        assert store.source_overlap_pair(a, b).retained_row_id == a
        assert store._active_consumed() == {a: -400}
    backup = V2ProfileStore.snapshot_to(path, tmp_path / "restored.db")
    with V2ProfileStore.open(backup) as store:
        assert store.source_overlap_pair(a, b).state == "repeat"
        assert store.connection.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        clear = proposed(
            store, (SourceOverlapSelection(a, b, "pending"),), reason="Recheck current occurrence decision"
        )
        store.post_source_overlap_batch(clear)
        assert store._active_consumed() == {a: -400}
        assert store.load_import(first.source_sha256).evidence == first


@pytest.mark.parametrize("prior_format", [30, 31])
def test_previous_development_format_is_refused_without_decoding_or_mutating_or_restoring_it(
    tmp_path, monkeypatch, prior_format
):
    from parsetrail.core.v2_profile_store import SCHEMA_VERSION

    path = tmp_path / "earlier.db"
    prepared(path)
    with V2ProfileStore.open(path) as store:
        assert store.connection.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        store.connection.execute(f"PRAGMA user_version={prior_format}")
    before = path.read_bytes()

    def no_old_decoder(*_args, **_kwargs):
        raise AssertionError("Earlier profiles must be refused before evidence/history decoding")

    monkeypatch.setattr(V2ProfileStore, "load_import", no_old_decoder)
    for read_only in (True, False):
        with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
            V2ProfileStore.open(path, read_only=read_only)
        assert path.read_bytes() == before
    destination = tmp_path / "no-restored-old-profile.db"
    with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
        V2ProfileStore.snapshot_to(path, destination)
    assert not destination.exists() and path.read_bytes() == before


def test_posted_repeat_retirement_remains_individual_and_batch_never_reverses_money(tmp_path):
    with V2ProfileStore.create(tmp_path / "posted.db") as store:
        setup(store)
        first, second = source(store, "A"), source(store, "B")
        a, b = (
            source_observation_reference(first, first.payload.rows[0].row_id),
            source_observation_reference(second, second.payload.rows[0].row_id),
        )
        store.post_source_overlap_batch(proposed(store, (SourceOverlapSelection(a, b, "distinct"),)))
        store.post_reviewed_cash_category(a, "expense:food", reason="First reviewed movement")
        store.post_reviewed_cash_category(b, "expense:food", reason="Second reviewed movement")
        before = store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone()
        with pytest.raises(ProfileFormatError, match="excluded_has_journal_history"):
            proposed(store, (SourceOverlapSelection(a, b, "repeat", a),))
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone() == before
        assert len(store._active_journal_entries()) == 2 and store._active_consumed() == {a: -400, b: -400}


def test_each_batch_phase_and_single_save_use_admitted_facts_without_evidence_replay(tmp_path, monkeypatch):
    path = tmp_path / "scale.db"
    first, second, third, fourth = prepared(path)
    with V2ProfileStore.open(path) as store:
        preview = proposed(store, (pair(store, first, second), pair(store, third, fourth)))
        calls = []
        original = V2ProfileStore._verified_saved_import

        def checked(current, source_id, row, *args, **kwargs):
            calls.append(source_id)
            return original(current, source_id, row, *args, **kwargs)

        monkeypatch.setattr(V2ProfileStore, "_verified_saved_import", checked)
        store.post_source_overlap_batch(preview)
        assert calls == []
        calls.clear()
        inventory = store.source_overlap_inventory()
        assert calls == []
        calls.clear()
        item = preview.selections[0]
        result = store.record_source_overlap_review(
            item.left_row_id,
            item.right_row_id,
            decision="pending",
            reason="Individual correction",
            expected_basis_sha256=inventory.basis_sha256,
        )
        assert result.state == "pending" and calls == []


def test_canonical_selection_order_and_finite_unique_set_are_explicit(tmp_path):
    path = tmp_path / "selection.db"
    first, second, third, fourth = prepared(path)
    with V2ProfileStore.open(path) as store:
        items = (pair(store, first, second), pair(store, third, fourth))
        assert proposed(store, items) == proposed(store, tuple(reversed(items)))
        reversed_pairs = tuple(
            replace(item, left_row_id=item.right_row_id, right_row_id=item.left_row_id) for item in items
        )
        assert proposed(store, items) == proposed(store, reversed_pairs)
        for invalid in ((), (items[0], items[0]), (items[0],) * 2001):
            with pytest.raises(ProfileFormatError, match="selection_invalid|duplicate_pair"):
                proposed(store, invalid)
        with pytest.raises(ProfileFormatError, match="reason_required"):
            proposed(store, items, reason=" ")
        assert store.connection.execute("SELECT count(*) FROM SourceOverlapReviews").fetchone() == (0,)

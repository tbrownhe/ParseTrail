"""Integer bindings and immutable occurrence decisions retain portable proofs."""

from datetime import date

from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_profile_store import BindingCorrectionTarget, V2ProfileStore

from .test_v2_source_overlap import account, review, setup, source


def test_withdraw_change_binding_repost_preserves_history(tmp_path):
    path = tmp_path / "bindings.db"
    with V2ProfileStore.create(path) as store:
        setup(store)
        account(store, "other")
        evidence = source(store, "Coffee")
        ref = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        key = store.post_reviewed_cash_category(ref, "expense:food", reason="Reviewed expense")
        store.withdraw_reviewed_interpretation(
            key, expected_basis_sha256=store._source_overlap_basis(), reason="Withdraw before account correction"
        )
        target = BindingCorrectionTarget(evidence.source_sha256, "source", "Checking A", "opaque")
        frame = store.binding_correction_snapshot(target, destination_account_id="other")
        assert not frame.blockers
        saved = store.correct_reviewed_binding(
            target, destination_account_id="other", expected_basis_sha256=frame.basis_sha256, reason="Confirmed account"
        )
        assert saved.prior_account_ids == ("cash",) and saved.new_account_ids == ("other",)
        assert (
            store.correct_reviewed_binding(
                target,
                destination_account_id="other",
                expected_basis_sha256=frame.basis_sha256,
                reason="Confirmed account",
            )
            == saved
        )
        fresh = store.post_reviewed_cash_category(ref, "expense:food", reason="Reviewed correct account")
        assert fresh != key
        assert store.journal_history_row_ids(evidence.source_sha256) == {ref}
    with V2ProfileStore.open(path, read_only=True) as store:
        assert store.binding_correction_history() == (saved,)
        assert store.current_account_bindings()[0].ledger_account_id == "other"


def test_posted_repeat_repair_is_atomic_portable_and_survives_reopen(tmp_path):
    path = tmp_path / "repeat.db"
    with V2ProfileStore.create(path) as store:
        setup(store)
        first, second = source(store, "First"), source(store, "Second")
        left = source_observation_reference(first, first.payload.rows[0].row_id)
        right = source_observation_reference(second, second.payload.rows[0].row_id)
        review(store, left, right, decision="distinct")
        store.post_reviewed_cash_category(left, "expense:food", reason="Initial separate occurrence")
        store.post_reviewed_cash_category(right, "expense:other", reason="Initial separate occurrence")
        basis = store._source_overlap_basis()
        saved = store.repair_posted_repeat(left, right, expected_basis_sha256=basis, reason="Confirmed same occurrence")
        assert store._active_consumed() == {left: -400}
        assert (
            store.repair_posted_repeat(left, right, expected_basis_sha256=basis, reason="Confirmed same occurrence")
            == saved
        )
        assert store.source_overlap_history_row_ids(first.source_sha256) == {left}
    with V2ProfileStore.open(path, read_only=True) as store:
        assert store._active_consumed() == {left: -400}
        assert store.reviewed_journal_export(start=date(2026, 10, 1), end=date(2026, 11, 1)).repeat_repairs == (saved,)


def test_binding_change_reopens_occurrence_decision_with_portable_saved_edge(tmp_path):
    path = tmp_path / "reopen.db"
    with V2ProfileStore.create(path) as store:
        setup(store)
        account(store, "other")
        first, second = source(store, "One"), source(store, "Two")
        left = source_observation_reference(first, first.payload.rows[0].row_id)
        right = source_observation_reference(second, second.payload.rows[0].row_id)
        review(store, left, right, retained=left)
        target = BindingCorrectionTarget(second.source_sha256, "source", "Checking A", "opaque")
        frame = store.binding_correction_snapshot(target, destination_account_id="other")
        assert frame.affected_review_pairs == (tuple(sorted((left, right))),)
        saved = store.correct_reviewed_binding(
            target,
            destination_account_id="other",
            expected_basis_sha256=frame.basis_sha256,
            reason="Correct reviewed statement account",
        )
        assert len(saved.invalidated_review_ids) == 1
    with V2ProfileStore.open(path, read_only=True) as store:
        assert store.binding_correction_history() == (saved,)
        assert store._source_overlap_review_rows()[-1][3] == "pending"


def test_continuing_account_groups_integer_links_without_rewriting_journals(tmp_path):
    path = tmp_path / "continuing.db"
    with V2ProfileStore.create(path) as store:
        setup(store)
        account(store, "old")
        first = source(store, "Coffee")
        second = source(store, "Dinner", account_id="old", source_date="11/01/2026", amount="-$8.00")
        first_ref = source_observation_reference(first, first.payload.rows[0].row_id)
        second_ref = source_observation_reference(second, second.payload.rows[0].row_id)
        store.post_reviewed_cash_category(first_ref, "expense:food", reason="Reviewed coffee")
        store.post_reviewed_cash_category(second_ref, "expense:food", reason="Reviewed dinner")
        original_postings = store.connection.execute(
            "SELECT * FROM JournalPostings ORDER BY entry_id,posting_ordinal"
        ).fetchall()
        preview = store.account_consolidation_snapshot("cash", "old")
        assert not preview.blockers, preview.blockers
        kwargs = {
            "expected_basis_sha256": preview.basis_sha256,
            "expected_profile_sha256": preview.profile_sha256,
            "reason": "Same continuing account",
            "reference": "Confirmed institution identity",
        }
        saved = store.consolidate_accounts("cash", "old", **kwargs)
        assert store.consolidate_accounts("cash", "old", **kwargs) == saved
        assert (
            store.connection.execute("SELECT * FROM JournalPostings ORDER BY entry_id,posting_ordinal").fetchall()
            == original_postings
        )
        positions = store.account_positions(as_of=date(2026, 11, 30))
        assert len(positions.accounts) == 1 and positions.accounts[0].recorded_debit_minor == -1200
        assert positions.accounts[0].position_debit_minor is None
    with V2ProfileStore.open(path, read_only=True) as store:
        assert store.account_consolidation_history() == (saved,)
        assert store.canonical_account_id("old") == "cash"

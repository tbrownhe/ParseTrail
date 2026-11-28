"""Saved assessments keep a dependency generation distinct from their output."""

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore

from .test_v2_statement_journal_comparison import _profile
from .test_v2_statement_reconciliation import _review_and_post


def test_saved_check_does_not_stale_itself_and_input_change_does(tmp_path):
    path = tmp_path / "assessment.db"
    evidence = _profile(path)
    with V2ProfileStore.open(path) as store:
        store.record_statement_source_review(
            "cash",
            evidence.source_sha256,
            expected_revision_id=None,
            opening_origin="reported",
            closing_origin="reported",
            timing_confirmed=True,
            posting_dates="reported",
            source_reference="Verified printed endpoints",
        )
        store.post_reviewed_opening("cash")
        interest, withdrawal = evidence.payload.accounts[0].rows
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, interest.row_id), "income:interest", reason="Reviewed interest"
        )
        original = store.post_reviewed_cash_category(
            source_observation_reference(evidence, withdrawal.row_id), "expense:other", reason="Reviewed withdrawal"
        )
        check = store.statement_reconciliation_checks()[0]
        assert check.reconciled, check.exceptions
        initial_revision = store.profile_revision()
        saved = store.save_reconciliation_decision(
            "cash", evidence.source_sha256, expected_input_version=check.input_version, reason="Checked endpoints"
        )
        assert not saved.stale
        assert store.profile_revision() > initial_revision
        assert store.statement_reconciliation_checks()[0] == check
        assert (
            store.save_reconciliation_decision(
                "cash", evidence.source_sha256, expected_input_version=check.input_version, reason="Retry"
            )
            == saved
        )
    with V2ProfileStore.open(path) as store:
        assert store.reconciliation_history() == (saved,)
        assert store.statement_reconciliation_checks()[0] == check
        store.correct_reviewed_cash_category(original, "expense:travel", reason="Reclassified confirmed expense")
        live = store.statement_reconciliation_checks()[0]
        assert live.reconciled and live.input_version != check.input_version
        assert store.reconciliation_history()[0].stale
    with V2ProfileStore.open(path, read_only=True) as store:
        assert store.reconciliation_history()[0].stale


def test_saved_check_refuses_another_extraction_of_the_same_source(tmp_path):
    path = tmp_path / "extraction-pointer.db"
    evidence = _profile(path)
    with V2ProfileStore.open(path) as store:
        _review_and_post(store, evidence)
        check = store.statement_reconciliation_checks()[0]
        store.save_reconciliation_decision(
            "cash",
            evidence.source_sha256,
            expected_input_version=check.input_version,
            reason="Verified initial extraction",
        )
        fields = [row[1] for row in store.connection.execute("PRAGMA table_info(SourceExtractions)") if row[1] != "id"]
        expressions = ["?" if field == "canonical_sha256" else field for field in fields]
        alternative = store.connection.execute(
            "INSERT INTO SourceExtractions("
            + ",".join(fields)
            + ") SELECT "
            + ",".join(expressions)
            + " FROM SourceExtractions WHERE id=? RETURNING id",
            (b"x" * 32, store._current_extraction_id(evidence.source_sha256)),
        ).fetchone()[0]
        trigger = store.connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='immutable_ReconciliationDecisions_update'"
        ).fetchone()[0]
        store.connection.execute("DROP TRIGGER immutable_ReconciliationDecisions_update")
        store.connection.execute("UPDATE ReconciliationDecisions SET extraction_id=?", (alternative,))
        store.connection.execute(trigger)
        with pytest.raises(ProfileFormatError, match="saved_reconciliation_integrity"):
            store.reconciliation_history()

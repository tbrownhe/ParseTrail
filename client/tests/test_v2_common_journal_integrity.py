"""Admission refuses malformed money before common reports can obtain authority."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_storage_journals import audit_journal_projections
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_card_purchase_review import _chase_profile
from .test_v2_category_reports import DEFINITION, SOURCE
from .v2_institution_helpers import add_test_financial_account

START, END = date(2026, 10, 1), date(2026, 11, 1)


def _profile(path):
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    coffee, tea, deposit = evidence.payload.rows
    with V2ProfileStore.create(path) as store:
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
        for name in ("food", "travel"):
            store.add_category_account(f"expense:{name}", name.title(), "expense")
        store.add_category_account("income:pay", "Pay", "income")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        original = store.post_reviewed_cash_category(
            source_observation_reference(evidence, coffee.row_id), "expense:food", reason="Reviewed coffee"
        )
        corrected = store.correct_reviewed_cash_category(original, "expense:travel", reason="Correct coffee category")
        tea_key = store.post_reviewed_cash_category(
            source_observation_reference(evidence, tea.row_id), "expense:food", reason="Reviewed tea"
        )
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, deposit.row_id), "income:pay", reason="Reviewed income"
        )
    return evidence, corrected, tea_key


def _change_entry(path, key, edit, *, allocation=None, coherent_projection=False):
    """Simulate persisted damage; valid manifests may keep full SQL parity.

    The inverse/source-amount cases must reach semantic financial validation,
    rather than passing merely because a stale projection was detected first.
    """
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        entry_id, raw = connection.execute("SELECT entry_id,payload FROM JournalEntries WHERE key=?", (key,)).fetchone()
        payload = json.loads(raw)
        edit(payload)

        def update(table, sql, parameters):
            name = f"immutable_{table}_update"
            trigger = connection.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
            connection.execute(f"DROP TRIGGER {name}")
            changed = connection.execute(sql, parameters).rowcount
            assert changed == 1
            connection.execute(trigger)

        update(
            "JournalEntries",
            "UPDATE JournalEntries SET payload=? WHERE entry_id=?",
            (json.dumps(payload, sort_keys=True, separators=(",", ":")), entry_id),
        )
        if coherent_projection:
            for ordinal, posting in enumerate(payload["postings"]):
                update(
                    "JournalPostings",
                    "UPDATE JournalPostings SET amount_minor=? WHERE entry_id=? AND posting_ordinal=?",
                    (posting["amount_minor"], entry_id, ordinal),
                )
                for allocation_ordinal, claim in enumerate(posting["allocations"]):
                    update(
                        "JournalPostingAllocations",
                        "UPDATE JournalPostingAllocations SET amount_minor=? "
                        "WHERE entry_id=? AND posting_ordinal=? AND allocation_ordinal=?",
                        (claim["amount_minor"], entry_id, ordinal, allocation_ordinal),
                    )
        if allocation is not None:
            # Damage below the normal CHECK guard deliberately exercises
            # independent admission, retaining the original schema and guards.
            connection.execute("PRAGMA ignore_check_constraints=ON")
            try:
                update(
                    "JournalAllocations",
                    "UPDATE JournalAllocations SET amount_minor=? WHERE entry_id=?",
                    (allocation, entry_id),
                )
            finally:
                connection.execute("PRAGMA ignore_check_constraints=OFF")
        if coherent_projection:
            # This succeeds even though the semantic source/inverse proof is
            # wrong: rejection below therefore tests more than SQL parity.
            audit_journal_projections(connection)


@pytest.mark.parametrize(
    "corruption",
    [
        "unbalanced",
        "fractional",
        "balanced_fractional",
        "balanced_source_mismatch",
        "index_mismatch",
        "fractional_index",
        "single_posting",
        "zero_posting",
        "payload_blob",
    ],
)
def test_initial_ordinary_corruption_refuses_admission_and_backup(tmp_path: Path, corruption: str):
    profile = tmp_path / "initial.db"
    _evidence, _coffee, tea = _profile(profile)

    def edit(payload):
        if corruption == "unbalanced":
            payload["postings"][1]["amount_minor"] = 301
        elif corruption == "fractional":
            payload["postings"][1]["amount_minor"] = 300.5
        elif corruption == "balanced_fractional":
            payload["postings"][0]["amount_minor"] = -300.5
            payload["postings"][1]["amount_minor"] = 300.5
        elif corruption == "balanced_source_mismatch":
            payload["postings"][0]["amount_minor"] = -301
            payload["postings"][0]["allocations"][0]["amount_minor"] = -301
            payload["postings"][1]["amount_minor"] = 301
        elif corruption == "single_posting":
            payload["postings"] = payload["postings"][:1]
        elif corruption == "zero_posting":
            payload["postings"].append({"account_id": "expense:travel", "amount_minor": 0, "allocations": []})

    index_amount = {"index_mismatch": -299, "fractional_index": -300.5, "balanced_source_mismatch": -301}.get(
        corruption
    )
    _change_entry(
        profile, tea, edit, allocation=index_amount, coherent_projection=corruption == "balanced_source_mismatch"
    )
    if corruption == "payload_blob":
        with sqlite3.connect(profile) as connection:
            trigger = connection.execute(
                "SELECT sql FROM sqlite_master WHERE name='immutable_JournalEntries_update'"
            ).fetchone()[0]
            connection.execute("DROP TRIGGER immutable_JournalEntries_update")
            connection.execute("UPDATE JournalEntries SET payload=CAST(payload AS BLOB) WHERE key=?", (tea,))
            connection.execute(trigger)
    corrupted_bytes = profile.read_bytes()
    for read_only in (True, False):
        with pytest.raises(ProfileFormatError):
            V2ProfileStore.open(profile, read_only=read_only)
        assert profile.read_bytes() == corrupted_bytes
    with pytest.raises(ProfileFormatError):
        V2ProfileStore.snapshot_to(profile, tmp_path / "refused.db")
    assert profile.read_bytes() == corrupted_bytes
    assert not (tmp_path / "refused.db").exists() and not tuple(tmp_path.glob("*.partial"))


def test_balanced_corrupt_correction_inverse_cannot_change_common_totals(tmp_path: Path):
    profile = tmp_path / "inverse.db"
    _profile(profile)
    with V2ProfileStore.open(profile, read_only=True) as store:
        inverse = store.connection.execute(
            "SELECT j.key FROM JournalCorrections c JOIN JournalEntries j ON j.entry_id=c.reversal_id"
        ).fetchone()[0]

    def edit(payload):
        payload["postings"][0]["amount_minor"] = 401
        payload["postings"][1]["amount_minor"] = -401

    _change_entry(profile, inverse, edit, coherent_projection=True)
    before = profile.read_bytes()
    with pytest.raises(ProfileFormatError, match="ordinary_journal_integrity"):
        V2ProfileStore.open(profile, read_only=True)
    with pytest.raises(ProfileFormatError, match="ordinary_journal_integrity"):
        V2ProfileStore.snapshot_to(profile, tmp_path / "refused.db")
    assert profile.read_bytes() == before and not (tmp_path / "refused.db").exists()


def test_balanced_corrupt_historical_original_cannot_drift_original_inverse_math(tmp_path: Path):
    profile = tmp_path / "historical.db"
    _profile(profile)
    with V2ProfileStore.open(profile, read_only=True) as store:
        original = store.connection.execute(
            "SELECT j.key FROM JournalCorrections c JOIN JournalEntries j ON j.entry_id=c.original_id"
        ).fetchone()[0]

    def edit(payload):
        payload["postings"][0]["amount_minor"] = -401
        payload["postings"][0]["allocations"][0]["amount_minor"] = -401
        payload["postings"][1]["amount_minor"] = 401

    _change_entry(profile, original, edit, allocation=-401, coherent_projection=True)
    before = profile.read_bytes()
    with pytest.raises(ProfileFormatError):
        V2ProfileStore.open(profile, read_only=True)
    with pytest.raises(ProfileFormatError):
        V2ProfileStore.snapshot_to(profile, tmp_path / "refused.db")
    assert profile.read_bytes() == before and not (tmp_path / "refused.db").exists()


def test_recorded_card_override_history_remains_valid_without_current_assumption_opt_in(tmp_path: Path):
    profile = tmp_path / "card.db"
    evidence = _chase_profile(profile)
    with V2ProfileStore.open(profile) as store:
        source = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, source.source_identity, source.source_identity_form, "card")
        key = store.post_reviewed_card_purchase(
            source_observation_reference(evidence, source.rows[0].row_id),
            "expense:food",
            reason="Reviewed with opt in",
            preferences=V2Preferences(False, True),
        )
        replacement = store.correct_reviewed_card_purchase(
            key, "expense:travel", reason="Reviewed actual date", accounting_date=date(2026, 4, 1)
        )
        march = store.reviewed_journal_export(start=date(2026, 3, 1), end=date(2026, 4, 1))
        april = store.reviewed_journal_export(start=date(2026, 4, 1), end=date(2026, 5, 1))
        assert march.entries == () and april.entries[0].key == replacement
        with transaction_scope(store):
            store._validate_common_journal_read()
    V2ProfileStore.snapshot_to(profile, tmp_path / "backup.db")


def test_valid_unreviewed_manual_entries_keep_pending_scope_and_are_excluded(tmp_path: Path):
    profile = tmp_path / "pending.db"
    _profile(profile)
    with V2ProfileStore.open(profile) as store:
        payload = {
            "key": "pending:manual",
            "event_id": "pending:manual",
            "posting_date": START.isoformat(),
            "description": "Unreviewed manual scope",
            "origin": "manual",
            "reviewed": False,
            "reason": "",
            "postings": [
                {"account_id": "cash", "amount_minor": 123, "allocations": []},
                {"account_id": "income:pay", "amount_minor": -123, "allocations": []},
            ],
        }
        store.connection.execute(
            "INSERT INTO JournalEntries(key,payload) VALUES (?,?)",
            (payload["key"], json.dumps(payload, sort_keys=True, separators=(",", ":"))),
        )
        report = store.reviewed_journal_export(start=START, end=END)
        assert report.excluded_unreviewed_entries == 1 and len(report.entries) == 3
        assert store.reviewed_category_summary(kind="income", start=START, end=END).total_minor == 1_000
        positions = store.account_positions(as_of=date(2026, 10, 31)).accounts[0]
        assert positions.recorded_debit_minor == 300 and positions.excluded_unreviewed_entries == 1
    V2ProfileStore.snapshot_to(profile, tmp_path / "backup.db")

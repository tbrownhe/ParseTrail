"""Exact source-scoped continuity preserves physical journals and account history."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.account_continuity import AccountContinuityAlias
from parsetrail.core.card_lines import parse_card_lines
from parsetrail.core.card_source_output import from_card
from parsetrail.core.pdf_lines import page_lines
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.source_import import ImportCancelled

from devtools.parser_engine_pilot.test_card_lines import pages
from devtools.parser_engine_pilot.test_card_source_output import DEFINITION

from .test_account_consolidation import _account, _opening, _source
from .test_source_account_context import _catalog


def make(path, *, numbers=True, posted=True):
    with ProfileStore.create(path) as store:
        _account(store, "old", institution="chase", number="1234567890121234" if numbers else None)
        _account(store, "kept", institution="citi", number="9876543210125678" if numbers else None)
        store.add_category_account("expense:food", "Food", "expense")
        if posted:
            _source(store, "old")
            _source(store, "kept", 1, amount=2000)


def confirm(store, preview=None, **kwargs):
    preview = preview or store.account_continuity_snapshot("kept", "old")
    return store.approve_account_continuity(
        "kept",
        "old",
        expected_basis_sha256=preview.basis_sha256,
        expected_profile_sha256=preview.profile_sha256,
        reason="Reviewed the same underlying obligation",
        reference="Reviewed issuer transition",
        attest_same_underlying_account=kwargs.pop("attest_same_underlying_account", True),
        **kwargs,
    )


def test_cross_institution_continuity_keeps_original_claims_and_unknown_position(tmp_path):
    path = tmp_path / "continuity.db"
    make(path)
    with ProfileStore.open(path) as store:
        tables = (
            "Accounts",
            "SourceAccountBindings",
            "JournalEntries",
            "JournalPostings",
            "JournalAllocations",
            "AccountImportOrigins",
        )
        before = {table: store.connection.execute(f"SELECT * FROM {table}").fetchall() for table in tables}
        assert store.account_consolidation_snapshot("kept", "old").blockers
        preview = store.account_continuity_snapshot("kept", "old")
        assert not preview.blockers
        assert preview.warnings and len(preview.retained_aliases) == 2
        old = next(item for item in preview.boundaries if item.account_id == "old")
        assert old.first_source_date == date(2026, 3, 16)
        assert old.last_source_date == date(2026, 4, 15)
        assert old.first_sources[0].opening_minor == -2500
        decision = confirm(store, preview)
        assert confirm(store, preview) == decision
        assert store.account_continuity_history() == (decision,)
        assert store.canonical_account_id("old") == "kept"
        assert {a.institution_key for a in store.account_continuity_aliases()} == {"chase", "citi"}
        assert all(a.canonical_account_id == "kept" for a in store.account_continuity_aliases())
        for table in tables:
            assert store.connection.execute(f"SELECT * FROM {table}").fetchall() == before[table]
        position = store.account_positions(as_of=date(2026, 4, 30)).accounts[0]
        assert position.recorded_debit_minor == -3000 and position.position_debit_minor is None
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 3, 1), end=date(2026, 5, 1)).total_minor
            == 3000
        )
        store.audit_profile()
    backup = tmp_path / "recovered.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup, read_only=True) as store:
        assert store.account_continuity_history() == (decision,)
        assert len(store.account_continuity_aliases()) == 2
        store.audit_profile()


@pytest.mark.parametrize("phase", ["before", "before_write", "before_commit", "failure"])
def test_approval_cancellation_failure_is_atomic(tmp_path, phase):
    path = tmp_path / "cancel.db"
    make(path, posted=False)
    with ProfileStore.open(path) as store:
        cancelled = [phase == "before"]

        def cancel():
            cancelled[0] = True

        def fail():
            raise RuntimeError("synthetic failure")

        kwargs = {"cancelled": lambda: cancelled[0]}
        if phase == "failure":
            kwargs["before_commit"] = fail
        elif phase in {"before_write", "before_commit"}:
            kwargs[phase] = cancel
        with pytest.raises(RuntimeError if phase == "failure" else ImportCancelled):
            confirm(store, **kwargs)
        assert not store.account_continuity_history()
        assert not store.account_continuity_aliases()
        assert store.canonical_account_id("old") == "old"
        assert store.connection.execute("SELECT count(*) FROM AccountConsolidations").fetchone() == (0,)


def test_stale_review_explicit_attestation_and_conflicting_retry_refuse(tmp_path):
    path = tmp_path / "stale.db"
    make(path, posted=False)
    with ProfileStore.open(path) as store:
        preview = store.account_continuity_snapshot("kept", "old")
        with pytest.raises(ProfileFormatError, match="explicit_attestation"):
            confirm(store, preview, attest_same_underlying_account=False)
        store.add_category_account("expense:new", "New", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            confirm(store, preview)
        preview = store.account_continuity_snapshot("kept", "old")
        confirm(store, preview)
        with pytest.raises(ProfileFormatError, match="conflicts_with_prior"):
            confirm(store, replace(preview, basis_sha256="a" * 64))


def test_identity_admission_does_not_promote_suffix_or_unverified_source_context(tmp_path):
    path = tmp_path / "identity.db"
    make(path, numbers=False, posted=False)
    with ProfileStore.open(path) as store:
        _source(store, "old", post=False)
        # This synthetic chase source was deliberately bound to citi by the old
        # generic binding API. It cannot establish citi source context.
        _source(store, "kept", 1, post=False)
        catalog = _catalog(tmp_path / "catalog", (DEFINITION,), institution="chase", kind="liability")
        preview = store.account_continuity_snapshot("kept", "old", catalog=catalog)
        assert preview.blockers
        assert {alias.member_account_id for alias in preview.retained_aliases} == {"old"}
        assert preview.retained_aliases[0].source_identity_form == "last_four"


def test_configuration_aliases_are_exact_explicit_claims_not_copied_source_proof(tmp_path):
    path = tmp_path / "config.db"
    make(path, numbers=False, posted=False)
    with ProfileStore.open(path) as store:
        aliases = tuple(
            AccountContinuityAlias(
                0,
                member,
                "kept",
                institution,
                identity,
                form,
                "liability",
                "USD",
                "credit_card",
                "account_total",
                "imported_configuration",
            )
            for member, institution, identity, form in (
                ("old", "chase", "1234", "last_four"),
                ("kept", "citi", "citi-account", "opaque"),
            )
        )
        preview = store.account_continuity_snapshot("kept", "old", configured_aliases=aliases)
        assert not preview.blockers
        confirm(store, preview, configured_aliases=aliases)
        assert {alias.provenance_kind for alias in store.account_continuity_aliases()} == {"imported_configuration"}
        assert all(alias.source_sha256 is None for alias in store.account_continuity_aliases())
        with pytest.raises(ProfileFormatError, match="conflicts_with_prior"):
            confirm(store, preview)
    with ProfileStore.open(path, read_only=True) as store:
        store.audit_profile()


def test_cross_institution_history_requires_its_explicit_typed_approval_on_readmission(tmp_path):
    path = tmp_path / "tamper.db"
    make(path, posted=False)
    with ProfileStore.open(path) as store:
        confirm(store)
    with sqlite3.connect(path) as connection:
        # Simulate damage with trigger bodies restored: semantic admission must
        # reject it even when exact schema fingerprints still match.
        trigger = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='immutable_AccountContinuityApprovals_delete'"
        ).fetchone()[0]
        connection.execute("DROP TRIGGER immutable_AccountContinuityApprovals_delete")
        connection.execute("DELETE FROM AccountContinuityApprovals")
        connection.execute(trigger)
    with pytest.raises(ProfileFormatError, match="integrity"):
        ProfileStore.open(path, read_only=True)


def test_existing_opening_conflict_zero_and_later_correction_keep_original_owner(tmp_path):
    path = tmp_path / "openings.db"
    make(path)
    with ProfileStore.open(path) as store:
        old = _opening(store, "old", amount=0)
        duplicate = _opening(store, "kept", amount=0)
        assert any("Both accounts" in blocker for blocker in store.account_continuity_snapshot("kept", "old").blockers)
        store.withdraw_reviewed_opening(
            "kept", expected_decision_version=duplicate.version, reason="Remove duplicate opening"
        )
        confirm(store)
        position = store.account_positions(as_of=date(2026, 4, 30)).accounts[0]
        assert position.opening_status == "valid" and position.position_debit_minor == -3000
        corrected = _opening(store, "kept", amount=-1000)
        assert corrected.account_id == "old"
        assert store.account_positions(as_of=date(2026, 4, 30)).accounts[0].position_debit_minor == -4000
        assert old.version in {item.version for item in store.opening_decision_history("old")}
        store.audit_profile()


def test_new_source_authority_checks_exact_catalog_context_and_retains_owner_locks(tmp_path):
    path = tmp_path / "new-source.db"
    make(path, posted=False)
    catalog = _catalog(tmp_path / "catalog", (DEFINITION,), institution="chase", kind="liability")
    with ProfileStore.open(path) as store:
        old = _source(store, "old", post=False)
        store.lock_pdf_import_account("old", old.source_sha256)
        preview = store.account_continuity_snapshot("kept", "old", catalog=catalog)
        confirm(store, preview, catalog=catalog)
        authority = next(
            alias for alias in store.account_continuity_aliases() if alias.source_identity_form == "last_four"
        )
        raw = b"%PDF-new-public-continuity"
        lines = page_lines(raw, pages(), extraction_library="synthetic-pdf-1")
        evidence = from_card(parse_card_lines(DEFINITION, lines), lines)
        store.import_source(raw, DEFINITION, evidence, suffix=".pdf")
        with pytest.raises(ProfileFormatError, match="source_context_changed"):
            store.bind_source_account(
                evidence.source_sha256, "1234", "last_four", "kept", continuity_authority=authority
            )
        with pytest.raises(ProfileFormatError, match="source_authority_invalid"):
            store.bind_source_account(
                evidence.source_sha256,
                "1234",
                "last_four",
                "kept",
                continuity_authority=replace(authority, institution_key="citi"),
                catalog=catalog,
            )
        assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id is None
        store.bind_source_account(
            evidence.source_sha256, "1234", "last_four", "kept", continuity_authority=authority, catalog=catalog
        )
        assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id == "kept"
        assert store.source_account_bindings(old.source_sha256)[0].ledger_account_id == "old"
        assert store.account_identity_lock("old").institution_key == "chase"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        store.audit_profile()

"""A dated portfolio zero supports closure without claiming a rollover posting."""

from datetime import date

import pytest
from parsetrail.core.account_closure_types import ClosureRequest
from parsetrail.core.evidence_authority import EvidenceAuthoritySelection
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore

from .qfx_account_helpers import source
from .test_account_structured_activity import imported


def financial(store):
    return tuple(
        tuple(store.connection.execute(f"SELECT * FROM {name} ORDER BY 1"))
        for name in (
            "Sources",
            "SourceOriginals",
            "SourceStructuredFacts",
            "SourceStructuredFields",
            "SourceObservations",
            "DraftTransactions",
            "AccountDatedValues",
            "JournalEntries",
            "JournalPostings",
            "JournalAllocations",
        )
    )


def request():
    return ClosureRequest("retirement", None, "unknown", "observed_zero", "Closed; retained QFX zero")


def test_unknown_closure_date_uses_later_observed_zero_without_new_finance(tmp_path):
    path = tmp_path / "profile.db"
    with ProfileStore.create(path) as store:
        imported(store)
        before = financial(store)
        state = store.account_closure_snapshot("retirement")
        assert state.zero_reference.origin == "structured"
        assert state.zero_reference.date == date(2026, 12, 7)
        assert state.zero_reference.source_format == "QFX"
        assert state.zero_reference.reference.structured_node_reference
        prepared = store.preview_account_closure(request())
        record = store.confirm_account_closure(prepared)
        assert store.confirm_account_closure(prepared) == record
        assert record.effective_date is None and record.status_as_of == date.today()
        assert record.balance_date == date(2026, 12, 7)
        assert financial(store) == before
        assert store.connection.execute("SELECT count(*) FROM AccountClosureZeroReferences").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM AccountClosureStructuredZeroReferences").fetchone() == (
            1,
        )
        assert store.account_overview_snapshot("retirement", as_of=date(2026, 12, 6)).reconstruction.debit_minor is None
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert store.account_closure_snapshot("retirement").current == record
        store.audit_profile()


@pytest.mark.parametrize("change", ["rebind", "scope", "support"])
def test_changed_current_use_preserves_immutable_history_and_flags_inactive_proof(tmp_path, change):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        evidence = imported(store)
        record = store.confirm_account_closure(store.preview_account_closure(request()))
        proof = record.zero_reference
        if change == "rebind":
            store.add_financial_account(FinancialAccount("other", "Other", "asset", None, product_type="investment"))
            store.bind_source_account(evidence.source_sha256, "FAKE-RETIREMENT", "full", "other")
        elif change == "scope":
            # Profile-level metadata is mutable; original proof remains intact.
            with store._atomic_write("change_scope"):
                store.connection.execute("UPDATE Accounts SET tracking_scope='cash_component' WHERE key='retirement'")
        else:
            # Simulate a future authoritative supersession. Ordinary choice is
            # separately tested to refuse demoting this pinned zero fact.
            from parsetrail.core.storage_ids import digest_bytes

            with store._atomic_write("supersede_control"):
                local = proof.structured_fact_id
                account = store.connection.execute("SELECT id FROM Accounts WHERE key='retirement'").fetchone()[0]
                store.connection.execute(
                    "INSERT INTO EvidenceAuthoritySets(key,account_id,fact_kind,currency,tracking_scope) VALUES ('synthetic',?,'control_balance','USD','account_total')",
                    (account,),
                )
                sid = store.connection.execute(
                    "SELECT set_id FROM EvidenceAuthoritySets WHERE key='synthetic'"
                ).fetchone()[0]
                store.connection.execute(
                    "INSERT INTO EvidenceAuthorityRequests(request_id,intent_sha256,basis_sha256,reason,origin) VALUES ('synthetic',?,?, 'Synthetic supersession','manual')",
                    (digest_bytes("a" * 64), digest_bytes("b" * 64)),
                )
                revision = store.connection.execute(
                    "INSERT INTO EvidenceAuthorityRevisions(set_id,request_id,acknowledge_differences) VALUES (?,'synthetic',1)",
                    (sid,),
                ).lastrowid
                store.connection.execute(
                    "INSERT INTO EvidenceAuthorityMembers VALUES (?,?,'supporting',0)", (revision, local)
                )
                store.connection.execute(
                    "INSERT INTO CurrentEvidenceAuthorityRows VALUES (?,?,'supporting',0)", (local, revision)
                )
        current = store.account_closure_snapshot("retirement").current
        assert current.zero_reference == proof and not current.terminal_value_active
        assert any(
            "superseded, withdrawn or rebound" in line
            for line in store.account_closure_snapshot("retirement").attention
        )
        if change != "support":
            store.audit_profile()


def test_later_structured_activity_conflicts_but_never_rewrites_closure(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store)
        record = store.confirm_account_closure(store.preview_account_closure(request()))
        later = source().replace(b"20250728000000", b"20261208000000")
        imported(store, later)
        snapshot = store.account_closure_snapshot("retirement")
        assert snapshot.current == record
        assert any("Later source evidence conflicts" in line for line in snapshot.attention)
        store.audit_profile()


def test_stale_preview_and_fault_rollback_preserve_all_saved_work(tmp_path, monkeypatch):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store)
        prepared = store.preview_account_closure(request())
        store.add_financial_account(FinancialAccount("other", "Other", "asset", None, product_type="investment"))
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_account_closure(prepared)
        prepared = store.preview_account_closure(request())
        before = financial(store)
        from parsetrail.core import account_closure

        original = account_closure.records
        calls = [0]

        def fail_after_insert(*args, **kwargs):
            calls[0] += 1
            if store.connection.execute("SELECT count(*) FROM AccountClosureStructuredZeroReferences").fetchone()[0]:
                raise RuntimeError("Synthetic closure failure")
            return original(*args, **kwargs)

        monkeypatch.setattr(account_closure, "records", fail_after_insert)
        with pytest.raises(RuntimeError, match="Synthetic closure failure"):
            store.confirm_account_closure(prepared)
        assert financial(store) == before
        assert store.connection.execute("SELECT count(*) FROM AccountClosureReviews").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM AccountClosureStructuredZeroReferences").fetchone() == (
            0,
        )


def test_saved_control_is_pinned_against_ordinary_evidence_demotion(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store)
        record = store.confirm_account_closure(store.preview_account_closure(request()))
        imported(store, source() + b"\n")
        from parsetrail.core.evidence_authority_reads import records

        inventory = records(store)
        original = next(f for f in inventory.values() if f["local"] == record.zero_reference.structured_fact_id)
        assert original["fact"].pinned
        snapshot = store.evidence_authority_snapshot(account_id="retirement")
        group = next(g for g in snapshot.groups if original["fact"].fact_id in {f.fact_id for f in g.facts})
        old = (original["fact"].fact_id,)
        new = tuple(f.fact_id for f in group.facts if f.fact_id not in old)
        assert new
        preview = store.preview_evidence_authority(
            (EvidenceAuthoritySelection(group.group_id, new, old, new, True),),
            reason="Attempt to replace saved zero proof",
            expected_basis_sha256=snapshot.basis_sha256,
            expected_profile_sha256=snapshot.profile_sha256,
        )
        assert preview.blockers
        with pytest.raises(ProfileFormatError, match="impact_review_required"):
            store.apply_evidence_authority(preview, request_id="demote-saved-zero")
        assert store.account_closure_snapshot("retirement").current == record
        store.audit_profile()


def test_mixed_old_and_structured_zero_proofs_are_refused(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store)
        record = store.confirm_account_closure(store.preview_account_closure(request()))
        from .test_account_anchors import value

        observation = value(store, "retirement", amount=0, day=date(2026, 12, 7))
        with store._atomic_write("malformed_mixed_proof"):
            store.connection.execute(
                "INSERT INTO AccountClosureZeroReferences VALUES (?,NULL,?,?,'account_total','reviewed')",
                (record.revision_id, observation.value_id, "2026-12-07"),
            )
        with pytest.raises(ProfileFormatError, match="zero_history_integrity"):
            store.account_closure_snapshot("retirement")


def test_reopening_retains_historical_zero_and_unknown_date(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store)
        record = store.confirm_account_closure(store.preview_account_closure(request()))
        state = store.account_closure_snapshot("retirement")
        store.reopen_account_closure(
            "retirement",
            effective_date=date.today(),
            reason="Account reopened",
            expected_basis_sha256=state.basis_sha256,
        )
        state = store.account_closure_snapshot("retirement")
        assert state.current is None and state.history[0] == record
        store.audit_profile()

"""Synthetic set authority, saved-work protection and exact single capacity."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.evidence_authority import EvidenceAuthoritySelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .test_source_overlap import DEFINITION, account, setup
from .test_transaction_tags import assign, tag


def amount_source(store, label, entries, *, account_id="cash"):
    """Entries are exact (ISO day, signed integer cents), never real data."""
    lines = ["Date,Account,Description,Amount,ReportedBalance\n"]
    for ordinal, entry in enumerate(entries):
        day, minor, *description = entry
        amount = ("-" if minor < 0 else "") + f"${abs(minor) // 100}.{abs(minor) % 100:02d}"
        description = description[0] if description else f"{label} {ordinal}"
        lines.append(f"{date.fromisoformat(day):%m/%d/%Y},Checking A,{description},{amount},$1000.00\n")
    content = "".join(lines).encode()
    evidence = build_source_evidence(content, DEFINITION, suffix=".csv")
    store.import_source(content, DEFINITION, evidence, suffix=".csv")
    store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", account_id)
    return evidence, tuple(source_observation_reference(evidence, r.row_id) for r in evidence.payload.rows)


def aggregate_detail(store, *, protected=False):
    """Three -$1,000 total aggregates versus eleven exact detailed records."""
    original, old = amount_source(
        store, "Aggregate", (("2026-10-01", -60000), ("2026-10-02", -30000), ("2026-10-03", -10000))
    )
    keys = (
        tuple(store.post_reviewed_cash_category(i, "expense:food", reason="Reviewed aggregate") for i in old)
        if protected
        else ()
    )
    detail, new = amount_source(
        store,
        "Detailed",
        (*(("2026-10-01", -10000),) * 6, *(("2026-10-02", -10000),) * 3, *(("2026-10-03", -5000),) * 2),
    )
    return original, old, detail, new, keys


def choice(store, effective, supporting, *, acknowledge=True, protected=()):
    snapshot = store.evidence_authority_snapshot()
    assert len(snapshot.groups) == 1
    group = snapshot.groups[0]
    selection = EvidenceAuthoritySelection(
        group.group_id, tuple(effective), tuple(supporting), tuple(supporting), acknowledge
    )
    return store.preview_evidence_authority(
        (selection,),
        reason="Compared the selected original activity sets",
        expected_basis_sha256=snapshot.basis_sha256,
        expected_profile_sha256=snapshot.profile_sha256,
        ui_protected_fact_ids=tuple(protected),
    )


def test_unreviewed_three_to_eleven_has_one_capacity_and_all_immutable_sources(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        original, old, detailed, new, _keys = aggregate_detail(store)
        group = store.evidence_authority_snapshot().groups[0]
        assert set(group.current_fact_ids) == set(old)
        assert len(group.preferred_fact_ids) == 11
        assert store.source_overlap_posting_blocks(old + new)
        proposal = choice(store, new, old)
        assert not proposal.blockers
        impact = proposal.impacts[0]
        assert (impact.effective_count, impact.supporting_count) == (11, 3)
        assert (impact.effective_negative_minor, impact.supporting_negative_minor) == (-100000, -100000)
        receipt = store.apply_evidence_authority(proposal, request_id="three-to-eleven")
        assert store.apply_evidence_authority(proposal, request_id="three-to-eleven").already_applied
        assert len(receipt.revision_ids) == 1
        assert len(store.cash_activity_review_rows(None)) == 11
        assert store._unallocated_activity_counts() == (11, 1)
        assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone() == (14,)
        assert store.connection.execute(
            "SELECT count(*) FROM CurrentEffectiveOccurrences WHERE authority_role='effective'"
        ).fetchone() == (11,)
        assert not store.source_overlap_posting_blocks(new)
        with pytest.raises(ProfileFormatError, match="source_overlap_review_required"):
            store.post_reviewed_cash_category(old[0], "expense:food", reason="Cannot post supporting aggregate")
        for i in new:
            store.post_reviewed_cash_category(i, "expense:food", reason="Reviewed detail")
        assert sum(store._active_consumed().values()) == -100000
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 100000
        )
        assert store.load_import(original.source_sha256).evidence == original
        assert store.load_import(detailed.source_sha256).evidence == detailed
        store.audit_profile()


def test_posted_three_stay_pinned_with_categories_tags_and_correction_history(tmp_path):
    path = tmp_path / "profile.db"
    with ProfileStore.create(path) as store:
        setup(store)
        _original, old, _detail, new, keys = aggregate_detail(store, protected=True)
        trip = tag(store, "Synthetic project")
        draft = next(t.transaction_id for t in store.tag_snapshot().transactions if t.row_id == old[0])
        assign(store, (draft,), (trip,))
        before = store.connection.execute("SELECT * FROM JournalAllocations ORDER BY entry_id,row_id").fetchall()
        refused = choice(store, new, old)
        assert refused.blockers and refused.impacts[0].state == "protected_impact"
        with pytest.raises(ProfileFormatError, match="impact_review_required"):
            store.apply_evidence_authority(refused, request_id="unsafe")
        proposal = choice(store, old, new)
        assert not proposal.blockers
        store.apply_evidence_authority(proposal, request_id="supporting-detail")
        assert (
            store.connection.execute("SELECT * FROM JournalAllocations ORDER BY entry_id,row_id").fetchall() == before
        )
        assert store._unallocated_activity_counts() == (0, 0)
        assert sum(store._active_consumed().values()) == -100000
        store.correct_reviewed_cash_category(keys[0], "expense:other", reason="Correct category, same occurrence")
        assert next(t for t in store.tag_snapshot().transactions if t.transaction_id == draft).tag_ids == (trip,)
        assert len(store.evidence_authority_history()) == 1
        store.audit_profile()
    backup = ProfileStore.snapshot_to(path, tmp_path / "backup.db")
    with ProfileStore.open(backup, read_only=True) as store:
        assert len(store.evidence_authority_history()) == 1
        assert sum(store._active_consumed().values()) == -100000
        store.audit_profile()


def test_choice_stale_stage_guard_cancellation_failure_and_retry(tmp_path, monkeypatch):
    from parsetrail.core import evidence_authority as authority

    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _original, old, _detail, new, _keys = aggregate_detail(store)
        staged = choice(store, new, old, protected=old)
        assert "Unsaved review choices" in staged.blockers[0]
        with pytest.raises(ProfileFormatError, match="impact_review_required"):
            store.apply_evidence_authority(staged, request_id="staged")
        proposal = choice(store, new, old)
        with pytest.raises(ProfileFormatError, match="cancelled"):
            store.apply_evidence_authority(proposal, request_id="cancelled", cancelled=lambda: True)
        original_validate = authority.validate
        monkeypatch.setattr(
            authority, "validate", lambda _s: (_ for _ in ()).throw(RuntimeError("Synthetic final failure"))
        )
        with pytest.raises(RuntimeError, match="Synthetic final failure"):
            store.apply_evidence_authority(proposal, request_id="failed")
        monkeypatch.setattr(authority, "validate", original_validate)
        assert store.evidence_authority_history() == ()
        assert store.connection.execute("SELECT count(*) FROM EvidenceAuthorityRequests").fetchone() == (0,)
        store.add_category_account("expense:new", "New", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_selection"):
            store.apply_evidence_authority(proposal, request_id="stale")
        fresh = choice(store, new, old)
        store.apply_evidence_authority(fresh, request_id="saved")
        with pytest.raises(ProfileFormatError, match="request_invalid"):
            store.apply_evidence_authority(replace(fresh, reason="Changed request"), request_id="saved")
        assert store.apply_evidence_authority(fresh, request_id="saved").already_applied


def test_partial_overlap_retains_unique_old_activity_and_equal_coffee_is_not_automatic(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _first, old = amount_source(store, "First", (("2026-10-01", -400), ("2026-10-02", -1234)))
        _second, new = amount_source(store, "Second", (("2026-10-01", -400),))
        group = store.evidence_authority_snapshot().groups[0]
        assert {f.fact_id for f in group.facts} == {old[0], new[0]}
        assert group.state == "pending" and store.evidence_authority_history() == ()
        proposal = choice(store, (old[0],), new)
        store.apply_evidence_authority(proposal, request_id="one-repeat")
        assert {r.row_id for r in store.cash_activity_review_rows(None)} == set(old)
        assert not store.source_overlap_posting_blocks(old)


def test_choice_scope_cannot_be_rebound_or_consolidated_silently(tmp_path):
    from parsetrail.core.profile_store import BindingCorrectionTarget

    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        account(store, "other")
        original, old, _detail, new, _keys = aggregate_detail(store)
        store.apply_evidence_authority(choice(store, new, old), request_id="choice")
        with pytest.raises(ProfileFormatError, match="scope_change_requires_review"):
            store.bind_source_account(original.source_sha256, "Checking A", "opaque", "other")
        target = BindingCorrectionTarget(original.source_sha256, "source", "Checking A", "opaque")
        preview = store.binding_correction_snapshot(target, destination_account_id="other")
        assert "evidence_choice_requires_review" in preview.blockers
        consolidation = store.account_consolidation_snapshot("cash", "other")
        assert any("evidence choice" in b for b in consolidation.blockers)


def test_normal_choice_reads_and_preflight_do_not_load_originals_or_evidence(tmp_path, monkeypatch):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _original, old, _detail, new, _keys = aggregate_detail(store)

        def forbidden(*_args, **_kwargs):
            raise AssertionError("Normal reads must use admitted SQL facts")

        monkeypatch.setattr(store, "load_import", forbidden)
        monkeypatch.setattr(store, "load_original", forbidden)
        store.apply_evidence_authority(choice(store, new, old), request_id="sql-only")
        assert len(store.cash_activity_review_rows(None)) == 11
        assert store._unallocated_activity_counts() == (11, 1)
        assert not store.source_overlap_posting_blocks(new)


def structured_bank(store, content, *, suffix=".ofx"):
    from parsetrail.core.structured_import import parse_structured

    from devtools.parser_engine_pilot.structured_fixtures import definition

    declaration = definition(suffix)
    evidence = parse_structured(declaration, content, suffix=suffix)
    store.import_source(content, declaration, evidence, suffix=suffix)
    binding = store.source_account_bindings(evidence.source_sha256)[0]
    store.bind_source_account(evidence.source_sha256, binding.source_identity, binding.source_identity_form, "cash")
    return evidence


def test_only_unambiguous_provider_account_id_and_exact_signature_default_automatically(tmp_path):
    from devtools.parser_engine_pilot.structured_fixtures import bank_source

    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        first = structured_bank(store, bank_source())
        second = structured_bank(store, bank_source(xml=True))
        original = source_observation_reference(first, first.payload.rows[0].row_id)
        supporting = source_observation_reference(second, second.payload.rows[0].row_id)
        snapshot = store.evidence_authority_snapshot()
        group = next(g for g in snapshot.groups if g.fact_kind == "monetary_activity")
        assert group.state == "automatic"
        assert group.current_fact_ids == (original,)
        assert next(f for f in group.facts if f.fact_id == supporting).current_role == "supporting"
        assert len(store.evidence_authority_history()) == 1
        assert store._unallocated_activity_counts() == (1, 1)
        # Two independently dated control facts survive in their original scope.
        assert store.connection.execute(
            "SELECT count(*) FROM SourceStructuredFacts WHERE fact_kind='control_balance'"
        ).fetchone() == (2,)
        summary = next(s for s in snapshot.import_summaries if s.source_sha256 == second.source_sha256)
        assert (summary.new_activity_count, summary.represented_activity_count, summary.automatic_activity_count) == (
            0,
            1,
            1,
        )
        store.audit_profile()


@pytest.mark.parametrize("change", ["provider", "source_account", "amount", "date", "ambiguous", "correction"])
def test_ambiguous_namespace_or_changed_financial_signature_never_auto_coalesces(tmp_path, change):
    from devtools.parser_engine_pilot.structured_fixtures import bank_source

    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        structured_bank(store, bank_source())
        content = bank_source(xml=True)
        if change == "provider":
            content = content.replace(b"90001", b"90002")
        elif change == "source_account":
            content = content.replace(b"FAKE-ACCOUNT-A", b"FAKE-ACCOUNT-B")
        elif change == "amount":
            content = bank_source(xml=True, amount="-12.35")
        elif change == "date":
            content = content.replace(b"20261201120000", b"20261130120000")
        elif change == "ambiguous":
            content = bank_source(xml=True, records=2)
        else:
            content = bank_source(xml=True, correction=True)
        structured_bank(store, content)
        assert store.evidence_authority_history() == ()
        assert all(g.state != "automatic" for g in store.evidence_authority_snapshot().groups)


def test_pending_source_curve_is_unknown_then_selected_detail_counts_once(tmp_path):
    from .test_account_anchors import value
    from .test_account_daily_balances import curve

    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        value(store, amount=0, day=date(2026, 9, 30))
        _original, old, _detailed, new, _keys = aggregate_detail(store)

        def history():
            return store.account_history_snapshot(
                "cash", start=date(2026, 9, 30), end=date(2026, 10, 4), as_of=date(2026, 10, 3)
            )

        pending = history()
        assert pending.reconstruction.debit_minor is None
        store.apply_evidence_authority(choice(store, new, old), request_id="detail")
        selected = history()
        assert selected.reconstruction.debit_minor == -100000
        assert curve(selected).points[-1].debit_minor == -100000


def test_corrupt_current_projection_refuses_readmission_and_backup(tmp_path):
    import sqlite3

    path = tmp_path / "profile.db"
    with ProfileStore.create(path) as store:
        setup(store)
        _original, old, _detail, new, _keys = aggregate_detail(store)
        store.apply_evidence_authority(choice(store, new, old), request_id="choice")
    with sqlite3.connect(path) as connection:
        connection.execute(
            "DELETE FROM CurrentEvidenceAuthorityRows WHERE fact_id=(SELECT min(fact_id) FROM CurrentEvidenceAuthorityRows)"
        )
    with pytest.raises(ProfileFormatError, match="evidence_authority_projection_integrity"):
        ProfileStore.open(path, read_only=True)
    with pytest.raises(ProfileFormatError, match="evidence_authority_projection_integrity"):
        ProfileStore.snapshot_to(path, tmp_path / "must-not-exist.db")


def test_new_source_retains_connected_history_and_rejects_partial_restore(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _original, old, _detail, new, _keys = aggregate_detail(store)
        store.apply_evidence_authority(choice(store, new, old), request_id="first-choice")
        previous = store.evidence_authority_history()[0]
        amount_source(
            store, "Third aggregate", (("2026-10-01", -60000), ("2026-10-02", -30000), ("2026-10-03", -10000))
        )
        snapshot = store.evidence_authority_snapshot()
        group = snapshot.groups[0]
        assert group.group_id != previous.group_id
        assert store.evidence_authority_history(group.group_id) == (previous,)
        old_only = EvidenceAuthoritySelection(group.group_id, previous.effective_fact_ids, previous.supporting_fact_ids)
        with pytest.raises(ProfileFormatError, match="selection_invalid"):
            store.preview_evidence_authority(
                (old_only,),
                reason="Cannot silently omit later source members",
                expected_basis_sha256=snapshot.basis_sha256,
                expected_profile_sha256=snapshot.profile_sha256,
            )


def test_preview_is_bound_to_physical_profile_but_history_survives_backup(tmp_path):
    path = tmp_path / "original.db"
    with ProfileStore.create(path) as store:
        setup(store)
        _original, old, _detail, new, _keys = aggregate_detail(store)
        proposal = choice(store, new, old)
    clone = ProfileStore.snapshot_to(path, tmp_path / "clone.db")
    with ProfileStore.open(clone) as store:
        with pytest.raises(ProfileFormatError, match="request_invalid"):
            store.apply_evidence_authority(proposal, request_id="wrong-physical-profile")
        store.apply_evidence_authority(choice(store, new, old), request_id="fresh-clone-choice")
        store.audit_profile()
    recovered = ProfileStore.snapshot_to(clone, tmp_path / "recovered.db")
    with ProfileStore.open(recovered, read_only=True) as store:
        assert len(store.evidence_authority_history()) == 1
        store.audit_profile()


@pytest.mark.parametrize("protected", [False, True])
def test_same_date_description_changed_amount_cannot_post_twice(tmp_path, protected):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _first, old = amount_source(store, "Same merchant", (("2026-10-01", -10000),))
        key = (
            store.post_reviewed_cash_category(old[0], "expense:food", reason="Saved earlier work")
            if protected
            else None
        )
        _second, new = amount_source(store, "Same merchant", (("2026-10-01", -10100),))
        assert len(store.evidence_authority_snapshot().groups) == 1
        assert store.evidence_authority_history() == ()
        assert new[0] in store.source_overlap_posting_blocks(new)
        with pytest.raises(ProfileFormatError, match="source_overlap_review_required"):
            store.post_reviewed_cash_category(new[0], "expense:food", reason="Cannot duplicate changed evidence")
        if protected:
            store.correct_reviewed_cash_category(key, "expense:other", reason="Retained saved financial root")
            assert sum(store._active_consumed().values()) == -10000
            assert choice(store, new, old).blockers


def test_disjoint_adjacent_source_windows_do_not_match_recurring_merchant(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _first, old = amount_source(store, "Daily cafe", (("2026-10-31", -400),))
        _second, new = amount_source(store, "Daily cafe", (("2026-11-01", -400),))
        assert store.evidence_authority_snapshot().groups == ()
        assert not store.source_overlap_posting_blocks(old + new)
        for identifier in old + new:
            store.post_reviewed_cash_category(identifier, "expense:food", reason="Distinct adjacent source windows")
        assert sum(store._active_consumed().values()) == -800


def test_changed_date_inside_overlapping_source_windows_needs_review(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _first, old = amount_source(
            store, "First", (("2026-10-01", -10000, "Same merchant"), ("2026-10-10", -110, "Unique old"))
        )
        _second, new = amount_source(
            store,
            "Second",
            (
                ("2026-10-02", -10000, "Same merchant"),
                ("2026-10-01", -220, "Unique new start"),
                ("2026-10-10", -330, "Unique new end"),
            ),
        )
        groups = store.evidence_authority_snapshot().groups
        assert len(groups) == 1 and {f.fact_id for f in groups[0].facts} == {old[0], new[0]}
        assert store.source_overlap_posting_blocks((new[0],))
        assert not store.source_overlap_posting_blocks((old[1], *new[1:]))


def test_saved_root_correction_survives_new_same_amount_changed_description(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _first, old = amount_source(store, "Merchant", (("2026-10-01", -10000),))
        key = store.post_reviewed_cash_category(old[0], "expense:food", reason="Original review")
        _second, new = amount_source(store, "Expanded merchant detail", (("2026-10-01", -10000),))
        assert store.source_overlap_posting_blocks(new)
        store.correct_reviewed_cash_category(key, "expense:other", reason="Correct saved category")
        assert store._active_consumed() == {old[0]: -10000}


def test_structured_card_charge_posts_once_payment_creates_no_second_expense(tmp_path):
    from parsetrail.core.preferences import Preferences
    from parsetrail.core.profile_store import FinancialAccount
    from parsetrail.core.transactions import transaction_scope

    from devtools.parser_engine_pilot.structured_fixtures import bank_source

    content = (
        bank_source(xml=True)
        .replace(b"BANKACCTFROM", b"CCACCTFROM")
        .replace(b"<STMTRS>", b"<CCSTMTRS>")
        .replace(b"</STMTRS>", b"</CCSTMTRS>")
    )
    start, end = content.index(b"<STMTTRN>"), content.index(b"</STMTTRN>") + len(b"</STMTTRN>")
    payment = (
        content[start:end]
        .replace(b"-12.3400", b"12.3400")
        .replace(b">DEBIT<", b">PAYMENT<")
        .replace(b"fictional-event-1", b"fictional-payment-2")
    )
    content = content[:end] + payment + content[end:]
    with ProfileStore.create(tmp_path / "profile.db") as store:
        store.add_financial_account(
            FinancialAccount("cash", "Synthetic card", "liability", None, product_type="credit_card")
        )
        store.add_category_account("expense:food", "Food", "expense")
        evidence = structured_bank(store, content)
        rows = store.card_purchase_review_rows(evidence.source_sha256, preferences=Preferences())
        assert len(rows) == 2 and not store.cash_activity_review_rows(evidence.source_sha256)
        charge = next(r for r in rows if r.amount_minor < 0)
        repayment = next(r for r in rows if r.amount_minor > 0)
        store.post_reviewed_card_purchase(
            charge.row_id, "expense:food", reason="Explicit card charge", preferences=Preferences()
        )
        with pytest.raises(ProfileFormatError, match="purpose_invalid"):
            store.post_reviewed_card_purchase(
                repayment.row_id,
                "expense:food",
                reason="Repayment cannot be another expense",
                preferences=Preferences(),
            )
        with transaction_scope(store, write=False):
            movements = store._transfer_movements(Preferences())
        assert any(m.row_id == repayment.row_id for m in movements)
        assert len(store._active_consumed()) == 1


@pytest.mark.parametrize("change,expected_groups", [("same", 1), ("fund", 0), ("bucket", 0), ("date", 0)])
def test_generic_csv_manual_authority_keeps_security_bucket_and_date_scope(tmp_path, change, expected_groups):
    from parsetrail.core.profile_store import FinancialAccount
    from parsetrail.core.structured_import import FIDELITY_ACTIVITY, parse_structured

    from devtools.parser_engine_pilot.structured_fixtures import csv_source, definition

    with ProfileStore.create(tmp_path / "profile.db") as store:
        store.add_financial_account(
            FinancialAccount("cash", "Synthetic investment", "asset", None, product_type="investment")
        )

        def imported(day, fund, bucket, trailing):
            content = (
                csv_source(
                    FIDELITY_ACTIVITY,
                    [
                        (
                            day,
                            "Fictional plan",
                            "PLAN-FAKE",
                            "BUY",
                            "Fictional activity",
                            fund,
                            bucket,
                            "Self",
                            "0.0123456",
                            "12.34",
                        )
                    ],
                )
                + trailing
            )
            declaration = definition(".csv", "fidelity_activity_csv_v1")
            evidence = parse_structured(declaration, content, suffix=".csv")
            store.import_source(content, declaration, evidence, suffix=".csv")
            b = store.source_account_bindings(evidence.source_sha256)[0]
            store.bind_source_account(evidence.source_sha256, b.source_identity, b.source_identity_form, "cash")
            return evidence

        imported("1/2/2026", "Fund Z", "Employee", b"")
        imported(
            "1/3/2026" if change == "date" else "1/2/2026",
            "Fund Y" if change == "fund" else "Fund Z",
            "Employer" if change == "bucket" else "Employee",
            b"\n",
        )
        snapshot = store.evidence_authority_snapshot()
        assert len(snapshot.groups) == expected_groups
        if expected_groups:
            group = snapshot.groups[0]
            assert group.state == "pending" and all(f.draft_id is None for f in group.facts)
            first, second = (f.fact_id for f in group.facts)
            proposal = choice(store, (first,), (second,))
            store.apply_evidence_authority(proposal, request_id="manual-security-observation")
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
            assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone() == (0,)
            store.audit_profile()


def test_independent_older_coffee_and_gas_roots_survive_combined_later_source(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _a, coffee = amount_source(store, "First", (("2026-10-01", -400, "Coffee"),))
        _b, gas = amount_source(store, "Second", (("2026-10-01", -500, "Gas"),))
        _c, incoming = amount_source(store, "Combined", (("2026-10-01", -400, "Coffee"), ("2026-10-01", -500, "Gas")))
        snapshot = store.evidence_authority_snapshot()
        assert len(snapshot.groups) == 2
        assert {i for g in snapshot.groups for i in g.current_fact_ids} == set(coffee + gas)
        selections = tuple(
            EvidenceAuthoritySelection(
                g.group_id, g.current_fact_ids, tuple(f.fact_id for f in g.facts if f.fact_id not in g.current_fact_ids)
            )
            for g in reversed(snapshot.groups)
        )
        proposal = store.preview_evidence_authority(
            selections,
            reason="Retain both independent older movements",
            expected_basis_sha256=snapshot.basis_sha256,
            expected_profile_sha256=snapshot.profile_sha256,
        )
        assert not proposal.blockers
        store.apply_evidence_authority(proposal, request_id="independent-old-roots")
        assert {r.row_id for r in store.cash_activity_review_rows(None)} == set(coffee + gas)
        assert store._unallocated_activity_counts() == (2, 2)
        assert all(i in store.source_overlap_posting_blocks(incoming) for i in incoming)
        assert not store.source_overlap_posting_blocks(coffee + gas)
        for identifier in coffee + gas:
            store.post_reviewed_cash_category(identifier, "expense:food", reason="Two independent movements retained")
        assert sum(store._active_consumed().values()) == -900
        store.audit_profile()


def test_many_independent_resolved_groups_keep_snapshot_and_preview_query_counts_bounded(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        measured = []
        for month in range(1, 13):
            day = f"2026-{month:02d}-15"
            _old, old = amount_source(store, f"Original {month}", ((day, -1000 - month),))
            _new, new = amount_source(store, f"Supporting {month}", ((day, -1000 - month),))
            snapshot = store.evidence_authority_snapshot()
            pending = next(g for g in snapshot.groups if any(f.fact_id == new[0] for f in g.facts))
            selection = EvidenceAuthoritySelection(pending.group_id, old, new)
            proposal = store.preview_evidence_authority(
                (selection,),
                reason="Explicit independent repeat",
                expected_basis_sha256=snapshot.basis_sha256,
                expected_profile_sha256=snapshot.profile_sha256,
            )
            store.apply_evidence_authority(proposal, request_id=f"independent-{month}")
            if month not in {1, 12}:
                continue
            statements = []
            store.connection.set_trace_callback(statements.append)
            current = store.evidence_authority_snapshot()
            store.connection.set_trace_callback(None)
            snapshot_queries = sum(s.lstrip().upper().startswith(("SELECT", "WITH")) for s in statements)
            selections = tuple(
                EvidenceAuthoritySelection(
                    g.group_id,
                    g.current_fact_ids,
                    tuple(f.fact_id for f in g.facts if f.fact_id not in g.current_fact_ids),
                )
                for g in current.groups
            )
            statements.clear()
            store.connection.set_trace_callback(statements.append)
            proposal = store.preview_evidence_authority(
                selections,
                reason="Same exact memberships",
                expected_basis_sha256=current.basis_sha256,
                expected_profile_sha256=current.profile_sha256,
            )
            store.connection.set_trace_callback(None)
            assert not proposal.blockers
            preview_queries = sum(s.lstrip().upper().startswith(("SELECT", "WITH")) for s in statements)
            measured.append((snapshot_queries, preview_queries))
        assert measured[0] == measured[1]
        assert max(measured[1]) <= 25


def test_equal_whole_file_totals_keep_unique_activity_outside_pairwise_overlap(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _a, first = amount_source(store, "A", (("2026-10-01", -400, "Coffee"), ("2026-10-02", -500, "Gas")))
        _b, second = amount_source(store, "B", (("2026-10-02", -500, "Gas"), ("2026-10-03", -400, "Coffee")))
        snapshot = store.evidence_authority_snapshot()
        assert len(snapshot.groups) == 1
        group = snapshot.groups[0]
        assert {f.fact_id for f in group.facts} == {first[1], second[0]}
        assert (group.period_start, group.period_end) == ("2026-10-02", "2026-10-02")
        store.apply_evidence_authority(choice(store, (first[1],), (second[0],)), request_id="only-the-overlap")
        effective = {r.row_id for r in store.cash_activity_review_rows(None)}
        assert effective == {first[0], first[1], second[1]}
        assert not store.source_overlap_posting_blocks(tuple(effective))
        for identifier in effective:
            store.post_reviewed_cash_category(identifier, "expense:food", reason="Retain unique outside activity")
        assert sum(store._active_consumed().values()) == -1300


def test_provider_identity_can_reveal_changed_date_across_disjoint_requested_windows(tmp_path):
    from devtools.parser_engine_pilot.structured_fixtures import bank_source

    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        structured_bank(store, bank_source())
        later = (
            bank_source(xml=True)
            .replace(b"20261101000000", b"20261210000000")
            .replace(b"20261202000000", b"20261231000000")
            .replace(b"20261201120000", b"20261211120000")
        )
        structured_bank(store, later)
        groups = tuple(g for g in store.evidence_authority_snapshot().groups if g.fact_kind == "monetary_activity")
        assert len(groups) == 1 and groups[0].state == "pending"
        assert store.evidence_authority_history() == ()
        assert all(f.fact_id in store.source_overlap_posting_blocks((f.fact_id,)) for f in groups[0].facts)


def test_authority_cannot_label_active_legacy_repeat_support_as_effective(tmp_path):
    from .test_source_overlap import review

    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _a, original = amount_source(store, "Original", (("2026-10-01", -400),))
        _b, supporting = amount_source(store, "Repeat", (("2026-10-01", -400),))
        review(store, original[0], supporting[0], retained=original[0])
        proposal = choice(store, original + supporting, ())
        assert any("saved repeated-evidence decision" in b for b in proposal.blockers)
        with pytest.raises(ProfileFormatError, match="impact_review_required"):
            store.apply_evidence_authority(proposal, request_id="cannot-bypass-legacy")
        assert store.evidence_authority_history() == ()
        assert supporting[0] in store.source_overlap_posting_blocks(supporting)


def test_superseded_request_retry_is_refused_without_rewriting_current_choice(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        setup(store)
        _original, old, _detail, new, _keys = aggregate_detail(store)
        first = choice(store, new, old)
        store.apply_evidence_authority(first, request_id="first")
        second = choice(store, old, new)
        store.apply_evidence_authority(second, request_id="second")
        before = store.profile_revision()
        with pytest.raises(ProfileFormatError, match="request_superseded"):
            store.apply_evidence_authority(first, request_id="first")
        assert store.profile_revision() == before
        assert store.apply_evidence_authority(second, request_id="second").already_applied
        assert {
            f.fact_id
            for g in store.evidence_authority_snapshot().groups
            for f in g.facts
            if f.current_role == "effective"
        } == set(old)
        store.audit_profile()

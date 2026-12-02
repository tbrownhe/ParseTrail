"""Complete transfer proposals change money only through one confirmed atomic set."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_batch import OrdinaryBatchCancelled
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.resolution_batch import pair_key
from parsetrail.core.source_pipeline import build_source_evidence

from .institution_helpers import add_test_financial_account
from .test_pending_transfers import designate
from .test_transaction_store import _tamper
from .test_transfer_batch import _profile
from .test_transfers import BANK_DEFINITION

PREFS = Preferences()


def pending(path, *, competing=False, isolated=False):
    evidence = _profile(path, competing=competing)
    with ProfileStore.open(path) as store:
        for row in evidence.payload.rows:
            designate(store, source_observation_reference(evidence, row.row_id))
        if isolated:
            add_receipt(store, amount="37.00", day="01/20/2026")
    return evidence


def add_receipt(store, *, amount="10.00", day="01/03/2026", designation=True, account="c", identity="Other C"):
    content = f"Date,Account,Description,Amount,ReportedBalance\n{day},{identity},Additional received,${amount},$1037.00\n".encode()
    evidence = build_source_evidence(content, BANK_DEFINITION, suffix=".csv")
    store.import_source(content, BANK_DEFINITION, evidence, suffix=".csv")
    store.bind_source_account(evidence.source_sha256, identity, "opaque", account)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    if designation:
        designate(store, row)
    return row


def prepare(store):
    return store.prepare_transfer_resolutions(preferences=PREFS)


def save_ready(store, *, reason="Owned transfer set reviewed"):
    plan = prepare(store)
    preview = store.preview_transfer_resolution_changes(
        plan, tuple(map(pair_key, plan.ready_proposed_pairs)), reason=reason
    )
    return preview, store.post_transfer_resolution_changes(preview)


def counts(store):
    return tuple(
        store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in (
            "JournalEntries",
            "JournalAllocations",
            "TransferResolutionLinks",
            "TransferResolutionActions",
            "ResolutionDecisionRevisions",
            "ResolutionChangeReceipts",
        )
    )


def test_pending_pairs_isolated_retention_exact_dates_no_expense_retry_and_audit(tmp_path):
    path = tmp_path / "profile.db"
    pending(path, isolated=True)
    with ProfileStore.open(path) as store:
        plan = prepare(store)
        assert len(plan.ready_proposed_pairs) == 2
        assert len(plan.missing_item_ids) == len(plan.waiting_item_ids) == 1
        before = counts(store)
        preview = store.preview_transfer_resolution_changes(
            plan, tuple(map(pair_key, plan.ready_proposed_pairs)), reason="x" * 500
        )
        assert preview.new_entry_count == 4 and preview.record_both_count == 2 and not preview.link_only_count
        assert counts(store) == before
        result = store.post_transfer_resolution_changes(preview)
        assert len(result.links) == 2 and len(result.added_entry_keys) == 4
        assert store.account_positions(as_of=date(2026, 1, 4)).transfer_clearing_debit_minor == 1000
        assert store.account_positions(as_of=date(2026, 1, 31)).transfer_clearing_debit_minor == 0
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 1, 1), end=date(2026, 2, 1)).total_minor
            == 0
        )
        current = prepare(store)
        assert not any(group.needs_review for group in current.groups)
        assert {decision.origin for decision in current.decisions} == {"automatic"}
        saved = counts(store)
        assert store.post_transfer_resolution_changes(preview).already_saved
        assert counts(store) == saved
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert not any(group.needs_review for group in prepare(store).groups)


def test_forced_optimum_proposes_only_necessary_edges_and_equal_ties_remain(tmp_path):
    path = tmp_path / "profile.db"
    pending(path, competing=True)
    with ProfileStore.open(path) as store:
        plan = prepare(store)
        assert len(plan.ready_pairs) == 1 and len(plan.ready_proposed_pairs) == 2
        # The original outflow is Jan 3; Jan 4 receipt beats Jan 5 globally.
        assert sorted(pair.day_gap for pair in plan.ready_proposed_pairs) == [0, 1]
        add_test_financial_account(store, FinancialAccount("d", "Other D", "asset", "synthetic"))
        add_receipt(store, day="01/04/2026", account="d", identity="Other D")
        tied = prepare(store)
        assert len(tied.ready_proposed_pairs) == 1
        assert any(group.status == "conflict" for group in tied.groups)


def test_late_competitor_keep_ack_unrelated_import_and_pin_unpin_are_stable(tmp_path):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        old_preview, saved = save_ready(store)
        old_journals = store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id").fetchall()
        add_receipt(store)
        plan = prepare(store)
        group = next(group for group in plan.groups if group.needs_review)
        assert len(group.current_link_ids) == 1
        keep = store.preview_transfer_resolution_changes(
            plan, reason="Reviewed new alternative; keep existing", keep_group_ids=(group.group_id,)
        )
        result = store.post_transfer_resolution_changes(keep)
        assert not result.links and not result.added_entry_keys and not result.withdrawn_link_ids
        assert not any(group.needs_review for group in prepare(store).groups)
        add_receipt(store, amount="91.00", day="02/01/2026")
        assert not any(group.needs_review for group in prepare(store).groups)
        link_id = group.current_link_ids[0]
        pin = store.preview_transfer_resolution_changes(prepare(store), reason="Keep fixed", pin_link_ids=(link_id,))
        store.post_transfer_resolution_changes(pin)
        pinned = prepare(store)
        assert next(decision for decision in pinned.decisions if decision.link_id == link_id).protected
        assert not any(group.needs_review for group in pinned.groups)
        with pytest.raises(ProfileFormatError, match="unpin_before_replacement"):
            store.preview_transfer_resolution_changes(pinned, reason="Attempt override", withdraw_link_ids=(link_id,))
        unpin = store.preview_transfer_resolution_changes(
            pinned, reason="Allow reconsideration", unpin_link_ids=(link_id,)
        )
        store.post_transfer_resolution_changes(unpin)
        assert not next(decision for decision in prepare(store).decisions if decision.link_id == link_id).protected
        assert not any(group.needs_review for group in prepare(store).groups)
        assert store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id").fetchall() == old_journals
        assert [decision.action for decision in store.transfer_resolution_decision_history(link_id)] == [
            "created",
            "keep",
            "pin",
            "unpin",
        ]
        with pytest.raises(ProfileFormatError, match="superseded"):
            store.post_transfer_resolution_changes(keep)
        store.audit_profile()


def test_explicit_replacement_posts_only_new_side_preserves_all_original_journals(tmp_path):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        first, saved = save_ready(store)
        original = store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id").fetchall()
        new_row = add_receipt(store)
        plan = prepare(store)
        pair = next(pair for pair in plan.proposed_pairs if pair.incoming_id == "row:" + new_row)
        link = next(link for link in saved.links if link.outgoing_id == pair.outgoing_id)
        with pytest.raises(ProfileFormatError, match="explicit_withdrawal_required"):
            store.preview_transfer_resolution_changes(plan, (pair_key(pair),), reason="Choose new receipt")
        preview = store.preview_transfer_resolution_changes(
            plan, (pair_key(pair),), reason="Choose new receipt", withdraw_link_ids=(link.link_id,)
        )
        assert preview.new_entry_count == preview.record_one_count == 1 and len(preview.withdraw_links) == 1
        result = store.post_transfer_resolution_changes(preview)
        assert len(result.links) == 1 and result.withdrawn_link_ids == (link.link_id,)
        assert store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id LIMIT 4").fetchall() == original
        assert counts(store)[:4] == (5, 5, 3, 1)
        assert store.account_positions(as_of=date(2026, 1, 31)).transfer_clearing_debit_minor == -1000
        assert not any(group.needs_review for group in prepare(store).groups)
        assert store.post_transfer_resolution_changes(preview).already_saved
        with pytest.raises(ProfileFormatError, match="retired"):
            store.post_transfer_resolution_changes(first)
        store.audit_profile()


@pytest.mark.parametrize("failure", ["link", "cancel"])
def test_replacement_failure_rolls_back_old_withdrawal_and_new_money(tmp_path, failure):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        _preview, saved = save_ready(store)
        new_row = add_receipt(store)
        plan = prepare(store)
        pair = next(pair for pair in plan.proposed_pairs if pair.incoming_id == "row:" + new_row)
        link = next(link for link in saved.links if link.outgoing_id == pair.outgoing_id)
        change = store.preview_transfer_resolution_changes(
            plan, (pair_key(pair),), reason="Replace", withdraw_link_ids=(link.link_id,)
        )
        before = counts(store)
        if failure == "link":
            store.connection.execute(
                "CREATE TEMP TRIGGER fail_link BEFORE INSERT ON TransferResolutionLinks BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        with pytest.raises(sqlite3.IntegrityError if failure == "link" else OrdinaryBatchCancelled):
            store.post_transfer_resolution_changes(
                change, cancelled=(lambda: counts(store)[3] > before[3]) if failure == "cancel" else None
            )
        assert counts(store) == before and not store.connection.in_transaction
        assert (
            next(
                link for link in prepare(store).snapshot.links if link.link_id == change.withdraw_links[0].link_id
            ).status
            == "active"
        )


def test_stale_preview_cross_profile_and_forged_selection_refused_without_writes(tmp_path):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        plan = prepare(store)
        change = store.preview_transfer_resolution_changes(
            plan, tuple(map(pair_key, plan.ready_proposed_pairs)), reason="Confirm"
        )
        altered = replace(change, added_movements=())
        from parsetrail.core.resolution_changes import preview_digest

        altered = replace(altered, preview_sha256=preview_digest(altered))
        with pytest.raises(ProfileFormatError, match="effects_changed"):
            store.post_transfer_resolution_changes(altered)
        assert counts(store) == (0, 0, 0, 0, 0, 0)
        store.add_category_account("expense:new", "New category", "expense")
        with pytest.raises(ProfileFormatError, match="plan_changed"):
            store.post_transfer_resolution_changes(change)
    clone = ProfileStore.snapshot_to(path, tmp_path / "clone.db")
    with ProfileStore.open(clone) as store:
        with pytest.raises(ProfileFormatError, match="profile_changed"):
            store.post_transfer_resolution_changes(change)


def test_legacy_bulk_receipt_remains_valid_and_decisions_stay_conservatively_protected(tmp_path):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        plan = prepare(store)
        old = store.preview_transfer_resolutions(
            plan, tuple(map(pair_key, plan.ready_pairs)), reason="Existing bulk API"
        )
        store.post_transfer_resolutions(old)
        assert {decision.origin for decision in prepare(store).decisions} == {"historical"}
        assert all(decision.protected for decision in prepare(store).decisions)
        assert not any(group.needs_review for group in prepare(store).groups)
        store.audit_profile()


def _rehash_decision(connection, revision, acknowledged):
    from parsetrail.core.resolution_decisions import digest

    _tamper(
        connection,
        "ResolutionDecisionRevisions",
        "UPDATE ResolutionDecisionRevisions SET acknowledged_evidence_sha256=? WHERE revision_id=?",
        (bytes.fromhex(acknowledged), revision),
    )
    row = connection.execute(
        "SELECT d.revision_id,l.key,d.prior_revision_id,d.origin,d.protected,d.action,"
        "lower(hex(d.acknowledged_evidence_sha256)),d.matching_rule,d.max_day_gap,d.request_id,d.reason,"
        "lower(hex(d.authority_sha256)),d.created_at FROM ResolutionDecisionRevisions d "
        "JOIN TransferResolutionLinks l ON l.link_id=d.link_id WHERE revision_id=?",
        (revision,),
    ).fetchone()
    _tamper(
        connection,
        "ResolutionDecisionRevisions",
        "UPDATE ResolutionDecisionRevisions SET record_sha256=? WHERE revision_id=?",
        (bytes.fromhex(digest(list(row))), revision),
    )


def _rehash_result_envelope(connection, receipt_id, result, *, request=None):
    from parsetrail.core.resolution_change_receipts import HEADER, _header_hash, _logical_result
    from parsetrail.core.resolution_decisions import digest

    records = connection.execute(
        "SELECT p.revision_id,lower(hex(d.record_sha256)),lower(hex(p.group_sha256)) "
        "FROM ResolutionChangePolicies p JOIN ResolutionDecisionRevisions d ON d.revision_id=p.revision_id "
        "WHERE p.receipt_id=? ORDER BY p.ordinal",
        (receipt_id,),
    ).fetchall()
    _tamper(
        connection,
        "ResolutionChangeReceipts",
        "UPDATE ResolutionChangeReceipts SET result_sha256=? WHERE id=?",
        (bytes.fromhex(digest(_logical_result(result, records))), receipt_id),
    )
    if request is not None:
        _tamper(
            connection,
            "ResolutionChangeReceipts",
            "UPDATE ResolutionChangeReceipts SET request_sha256=? WHERE id=?",
            (bytes.fromhex(digest(request)), receipt_id),
        )
    header = dict(
        zip(
            HEADER,
            connection.execute(
                "SELECT " + ",".join(HEADER) + " FROM ResolutionChangeReceipts WHERE id=?", (receipt_id,)
            ).fetchone(),
            strict=True,
        )
    )
    _tamper(
        connection,
        "ResolutionChangeReceipts",
        "UPDATE ResolutionChangeReceipts SET record_sha256=? WHERE id=?",
        (bytes.fromhex(_header_hash(header)), receipt_id),
    )


@pytest.mark.parametrize("action", ["created", "keep"])
def test_rehashed_acknowledgment_and_full_result_envelope_cannot_accept_new_evidence(tmp_path, action):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        _first, saved = save_ready(store)
        add_receipt(store)
        challenged = next(group for group in prepare(store).groups if group.needs_review)
        result = saved
        if action == "keep":
            change = store.preview_transfer_resolution_changes(
                prepare(store), reason="Keep captured evidence", keep_group_ids=(challenged.group_id,)
            )
            result = store.post_transfer_resolution_changes(change)
            add_test_financial_account(store, FinancialAccount("d", "Other D", "asset", "synthetic"))
            add_receipt(store, account="d", identity="Other D", day="01/04/2026")
            challenged = next(group for group in prepare(store).groups if group.needs_review)
        revision = next(
            decision.revision_id
            for decision in prepare(store).decisions
            if decision.link_id in challenged.current_link_ids
        )
        receipt = store.connection.execute(
            "SELECT receipt_id FROM ResolutionChangePolicies WHERE revision_id=?", (revision,)
        ).fetchone()[0]
        forged_ack = challenged.evidence_sha256 if action == "keep" else challenged.candidate_evidence_sha256
    with sqlite3.connect(path) as connection:
        _rehash_decision(connection, revision, forged_ack)
        _rehash_result_envelope(connection, receipt, result)
    with pytest.raises(ProfileFormatError, match="resolution_change_receipt_integrity"):
        ProfileStore.open(path, read_only=True)


def test_withdrawal_only_omission_is_refused_even_after_coherent_request_result_rehash(tmp_path):
    from parsetrail.core.resolution_changes import selected_authority

    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        _first, saved = save_ready(store)
        change = store.preview_transfer_resolution_changes(
            prepare(store), reason="Withdraw this relationship only", withdraw_link_ids=(saved.links[0].link_id,)
        )
        result = store.post_transfer_resolution_changes(change)
        request = selected_authority(change)
        receipt = store.connection.execute(
            "SELECT id FROM ResolutionChangeReceipts WHERE request_id=?",
            ("resolution-change:" + change.preview_sha256,),
        ).fetchone()[0]
        assert result.withdrawn_link_ids and not result.links and not result.decision_revision_ids
    with sqlite3.connect(path) as connection:
        _tamper(connection, "ResolutionChangeLinks", "DELETE FROM ResolutionChangeLinks WHERE receipt_id=?", (receipt,))
        request["withdrawn"] = []
        _rehash_result_envelope(connection, receipt, replace(result, withdrawn_link_ids=()), request=request)
    with pytest.raises(ProfileFormatError, match="resolution_change_receipt_integrity"):
        ProfileStore.open(path, read_only=True)


def test_keep_cannot_hide_relationship_or_protection_changes_in_same_group(tmp_path):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        _first, saved = save_ready(store)
        group = next(group for group in prepare(store).groups if saved.links[0].link_id in group.current_link_ids)
        with pytest.raises(ProfileFormatError, match="keep_cannot_modify_group"):
            store.preview_transfer_resolution_changes(
                prepare(store),
                reason="Incompatible Keep and Pin",
                keep_group_ids=(group.group_id,),
                pin_link_ids=(saved.links[0].link_id,),
            )


@pytest.mark.parametrize("review", ["designation", "posted_side"])
def test_later_authored_purpose_change_challenges_existing_group(tmp_path, review):
    path = tmp_path / "profile.db"
    pending(path)
    with ProfileStore.open(path) as store:
        # Existing manual competitor is farther than the selected receipt, so
        # it participates in the graph without winning the date optimum.
        row = add_receipt(store, day="01/06/2026", designation=False)
        save_ready(store)
        assert not any(group.needs_review for group in prepare(store).groups)
        if review == "designation":
            designate(store, row)
        else:
            frame = store.resolution_snapshot(preferences=PREFS)
            store.post_unresolved_transfer(
                row,
                preferences=PREFS,
                expected_basis_sha256=frame.basis_sha256,
                reason="Explicit independent source-side review",
            )
        assert any(group.needs_review for group in prepare(store).groups)


def _custom_pending(path, source):
    evidence = build_source_evidence(source, BANK_DEFINITION, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(source, BANK_DEFINITION, evidence, suffix=".csv")
        for key, identity in (("a", "Checking A"), ("b", "Savings B")):
            add_test_financial_account(store, FinancialAccount(key, identity, "asset", "synthetic"))
            store.bind_source_account(evidence.source_sha256, identity, "opaque", key)
        for row in evidence.payload.rows:
            designate(store, source_observation_reference(evidence, row.row_id))


def test_complete_two_link_replacement_relinks_only_and_retains_history(tmp_path):
    path = tmp_path / "profile.db"
    source = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"01/03/2026,Checking A,First sent,-$10.00,$990.00\n"
        b"01/05/2026,Savings B,First received,$10.00,$1010.00\n"
        b"01/07/2026,Checking A,Second sent,-$10.00,$980.00\n"
        b"01/07/2026,Savings B,Second received,$10.00,$1020.00\n"
    )
    _custom_pending(path, source)
    with ProfileStore.open(path) as store:
        original, saved = save_ready(store)
        plan = prepare(store)
        assert len(plan.groups) == 1 and len(plan.groups[0].current_link_ids) == 2
        existing = {(link.outgoing_id, link.incoming_id) for link in saved.links}
        alternatives = tuple(pair_key(pair) for pair in plan.snapshot.candidates if pair_key(pair) not in existing)
        assert len(alternatives) == 2
        journals = store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id").fetchall()
        change = store.preview_transfer_resolution_changes(
            plan,
            alternatives,
            manual_pairs=alternatives,
            withdraw_link_ids=tuple(link.link_id for link in saved.links),
            reason="Review complete alternative assignment",
        )
        assert change.link_only_count == 2 and change.new_entry_count == 0
        result = store.post_transfer_resolution_changes(change)
        assert len(result.links) == len(result.withdrawn_link_ids) == 2
        assert counts(store)[:4] == (4, 4, 4, 2)
        assert store.connection.execute("SELECT * FROM JournalEntries ORDER BY entry_id").fetchall() == journals
        assert all(
            decision.protected and decision.origin == "manual"
            for decision in prepare(store).decisions
            if decision.link_id in {link.link_id for link in result.links}
        )
        assert not any(group.needs_review for group in prepare(store).groups)
        assert store.post_transfer_resolution_changes(change).already_saved
        with pytest.raises(ProfileFormatError, match="retired"):
            store.post_transfer_resolution_changes(original)
        store.audit_profile()


def test_specialist_joint_source_ownership_survives_unpin_but_not_relationship_withdrawal(tmp_path):
    from .test_loan_setup import preview as funding_preview
    from .test_loan_setup import setup_profile

    path = tmp_path / "profile.db"
    _source, bank = setup_profile(path)
    with ProfileStore.open(path) as store:
        event = store.post_loan_setup_funding(funding_preview(store, bank))
        plan = prepare(store)
        link = next(link for link in plan.snapshot.links if link.status == "active")
        before = counts(store)
        unpin = store.preview_transfer_resolution_changes(
            plan, reason="Inspect relationship separately", unpin_link_ids=(link.link_id,)
        )
        store.post_transfer_resolution_changes(unpin)
        after = counts(store)
        assert before[:4] == after[:4]
        with pytest.raises(ProfileFormatError, match="loan_setup_withdraw_borrowing_before_match"):
            store.preview_transfer_resolution_changes(
                prepare(store), reason="Cannot dismantle borrowing", withdraw_link_ids=(link.link_id,)
            )
        assert counts(store) == after and store._active_consumed() == {bank: 10000}
        store.audit_profile()
        store.withdraw_loan_setup_funding(
            event.event_id, expected_version=event.version, reason="Correct whole borrowing"
        )
        assert not store._active_consumed()
        store.audit_profile()


def test_whole_set_preflight_reads_consumption_a_bounded_number_of_times(tmp_path, monkeypatch):
    path = tmp_path / "profile.db"
    lines = ["Date,Account,Description,Amount,ReportedBalance"]
    for index in range(40):
        minor = 101 + index
        amount = f"${minor // 100}.{minor % 100:02d}"
        lines.extend(
            (
                f"01/03/2026,Checking A,Sent {index},-{amount},$1000.00",
                f"01/04/2026,Savings B,Received {index},{amount},$1000.00",
            )
        )
    _custom_pending(path, ("\n".join(lines) + "\n").encode())
    with ProfileStore.open(path) as store:
        plan = prepare(store)
        change = store.preview_transfer_resolution_changes(
            plan, tuple(map(pair_key, plan.ready_proposed_pairs)), reason="Confirm complete set"
        )
        assert len(change.added_movements) == 80
        calls, original = [], store._active_consumed

        def counted():
            calls.append(None)
            return original()

        monkeypatch.setattr(store, "_active_consumed", counted)
        store.post_transfer_resolution_changes(change)
        assert len(calls) <= 12  # Fixed phase reads, never one whole scan per leg.
        assert counts(store)[:4] == (80, 80, 40, 0)

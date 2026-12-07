"""Daily reconstruction is a qualified read, never a balance-fixing write."""

from bisect import bisect_right
from dataclasses import replace
from datetime import date, timedelta

import pytest
from parsetrail.core.ledger import JournalEntry, Posting
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.storage_journals import insert_journal
from parsetrail.core.transactions import transaction_scope

from .test_account_anchors import manual, value
from .test_account_positions import _profile
from .test_source_values import withdraw


def account(store, account_id="cash", *, kind="asset", scope="account_total"):
    store.add_financial_account(
        FinancialAccount(
            account_id,
            "Synthetic account",
            kind,
            None,
            product_type="loan" if scope == "principal_component" else "cash",
            tracking_scope=scope,
        )
    )
    if not store.connection.execute("SELECT 1 FROM Accounts WHERE key='income:test'").fetchone():
        store.add_category_account("income:test", "Synthetic income", "income")


def movement(store, day, amount, key="movement", account_id="cash", *, reviewed=True):
    with transaction_scope(store, write=True):
        insert_journal(
            store.connection,
            JournalEntry(
                key,
                key,
                day,
                "Synthetic movement",
                (Posting(account_id, amount), Posting("income:test", -amount)),
                "manual" if reviewed else "imported",
                reviewed,
                "Synthetic reviewed movement" if reviewed else "",
            ),
        )


def history(store, *, start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31), **kwargs):
    return store.account_history_snapshot("cash", start=start, end=end, as_of=as_of, **kwargs)


def curve(snapshot):
    return next(s for s in snapshot.series if s.series_id == "daily_reconstructed")


def daily_points(snapshot):
    """Read exact daily closes from the public sparse right-step representation."""

    class StepPoints(dict):
        def __missing__(self, day):
            dates = tuple(self)
            index = bisect_right(dates, day) - 1
            if index < 0 or day > dates[-1]:
                raise KeyError(day)
            return replace(self[dates[index]], date=day)

    return StepPoints((point.date, point) for point in curve(snapshot).points)


def test_journals_do_not_supply_source_changes_or_invent_leading_history(tmp_path):
    with ProfileStore.create(tmp_path / "daily.db") as store:
        account(store)
        movement(store, date(2026, 1, 3), 100)
        movement(store, date(2026, 1, 10), 200, "anchor-day")
        movement(store, date(2026, 1, 12), -50, "later")
        value(store, amount=1000, day=date(2026, 1, 10))
        snapshot = history(store, start=date.min)
        points = daily_points(snapshot)
        assert min(points) == snapshot.reconstruction.earliest_date == date(2026, 1, 10)
        assert points[date(2026, 1, 10)].debit_minor == points[date(2026, 1, 11)].debit_minor == 1000
        assert points[date(2026, 1, 12)].debit_minor == points[date(2026, 1, 31)].debit_minor == 1000
        assert curve(snapshot).total_count == 22
        assert snapshot.reconstruction.debit_minor == 1000
        assert "carry forward" in curve(snapshot).qualification
        assert store.account_overview_snapshot("cash", as_of=date(2026, 1, 31)).position_debit_minor is None
        # Journal movements cannot establish source history before a reference.
        earlier = history(store, start=date(2026, 1, 3), end=date(2026, 1, 6))
        assert not curve(earlier).points


def test_missing_future_zero_reference_and_withdrawal_are_distinct(tmp_path):
    with ProfileStore.create(tmp_path / "unknown.db") as store:
        account(store)
        movement(store, date(2026, 1, 1), 100)
        assert history(store).reconstruction.status == "missing"
        assert not curve(history(store)).points
        future = value(store, amount=999, day=date(2026, 2, 1))
        assert history(store).reconstruction.status == "missing"
        zero = value(store, amount=0, day=date(2026, 1, 20))
        assert history(store).reconstruction.debit_minor == 0
        withdraw(store, zero)
        assert history(store).reconstruction.status == "missing"
        assert future.state == "active"


def test_latest_reviewed_conflict_no_older_fallback_and_correction(tmp_path):
    with ProfileStore.create(tmp_path / "conflict.db") as store:
        account(store)
        value(store, amount=100, day=date(2026, 1, 1))
        first = value(store, amount=1000, day=date(2026, 1, 20))
        frame = store.account_anchor_snapshot("cash")
        contrary = store.record_reviewed_dated_value(
            "cash",
            amount_minor=2000,
            value_date=date(2026, 1, 20),
            tracking_scope="account_total",
            reference="Contrary independent balance",
            reason="Preserve disagreement",
            expected_basis_sha256=frame.basis_sha256,
            allow_conflict=True,
        )
        conflicted = history(store)
        assert conflicted.reconstruction.status == "conflict"
        assert {p.debit_minor for p in conflicted.reconstruction.anchor_points} == {1000, 2000}
        points = daily_points(conflicted)
        assert points[date(2026, 1, 19)].debit_minor == 100
        assert points[date(2026, 1, 20)].debit_minor is None
        value(store, amount=1000, day=date(2026, 1, 20), corrects=contrary.value_id)
        assert history(store).reconstruction.status == "known"
        assert first.value_id in {p.references[0].value_id for p in history(store).reconstruction.anchor_points}


def test_reviewed_precedence_source_residual_and_exact_source_retirement(tmp_path):
    path = tmp_path / "source.db"
    _profile(path)
    with ProfileStore.open(path) as store:
        # The raw supported statement closing is 9000. An explicit reviewed
        # value interprets the selected date while retaining that comparison.
        manual_value = value(store, amount=12000, day=date(2026, 1, 31))
        snapshot = history(store)
        assert snapshot.reconstruction.debit_minor == 12000
        residual = next(r for r in snapshot.reconstruction.residuals if r.reference.series == "source_observed")
        assert (
            residual.reference.debit_minor,
            residual.reconstructed_debit_minor,
            residual.difference_debit_minor,
        ) == (
            9000,
            12000,
            -3000,
        )
        withdraw(store, manual_value)
        assert history(store).reconstruction.debit_minor == 9000
    other_path = tmp_path / "retired-source.db"
    _profile(other_path)
    with ProfileStore.open(other_path) as store:
        frame = store.account_anchor_snapshot("cash")
        candidate = frame.source_value_candidates[0]
        source_value = store.record_reviewed_source_value(
            "cash",
            candidate.candidate_id,
            expected_candidate_sha256=candidate.version,
            expected_basis_sha256=frame.basis_sha256,
            reference="Reviewed source closing",
            reason="Review source independently",
        )
        corrected = value(store, amount=11000, day=date(2026, 1, 20), corrects=source_value.value_id)
        snapshot = history(store)
        assert snapshot.reconstruction.anchor_points[0].references[0].value_id == corrected.value_id
        assert snapshot.reconstruction.debit_minor == 11000
        assert any(r.reference.series == "source_observed" for r in snapshot.reconstruction.residuals)
        withdraw(store, corrected)
        assert history(store).reconstruction.status == "missing"
        assert next(s for s in history(store).series if s.series_id == "source_observed").points


def test_valid_opening_bounds_newer_reference_and_retirement_is_no_movement(tmp_path):
    with ProfileStore.create(tmp_path / "opening.db") as store:
        account(store)
        opening = manual(store, amount=500, day=date(2026, 1, 5))
        value(store, amount=1000, day=date(2026, 1, 20))
        snapshot = history(store, start=date.min)
        assert snapshot.reconstruction.earliest_date == date(2026, 1, 5)
        assert curve(snapshot).points[0].date == date(2026, 1, 5)
        points = daily_points(snapshot)
        assert points[date(2026, 1, 19)].debit_minor == 500
        assert points[date(2026, 1, 20)].debit_minor == 1000
        store.withdraw_reviewed_opening(
            "cash", expected_decision_version=opening.version, reason="Opening cannot be established"
        )
        snapshot = history(store, start=date.min)
        assert snapshot.reconstruction.earliest_date == date(2026, 1, 20)
        assert {p.debit_minor for p in curve(snapshot).points} == {1000}


def test_reviewed_opening_and_value_at_same_date_must_agree(tmp_path):
    with ProfileStore.create(tmp_path / "opening-conflict.db") as store:
        account(store)
        manual(store, amount=500, day=date(2026, 1, 5))
        value(store, amount=600, day=date(2026, 1, 5))
        snapshot = history(store)
        assert snapshot.reconstruction.status == "conflict"
        assert {p.series for p in snapshot.reconstruction.anchor_points} == {"reviewed_value", "opening_reference"}
        assert not curve(snapshot).points


def test_raw_latest_source_conflict_never_falls_back_to_older_value(tmp_path):
    from .test_opening_corrections import _new_source

    path = tmp_path / "raw-conflict.db"
    original = _profile(path)
    with ProfileStore.open(path) as store:
        value(store, amount=10000, day=date(2026, 1, 1))
        _new_source(store, original, amount=12000, replace_binding=False)
        snapshot = history(store)
        assert snapshot.reconstruction.status == "conflict"
        assert {p.debit_minor for p in snapshot.reconstruction.anchor_points} == {9000, 12000}
        assert next(p for p in curve(snapshot).points if p.date == date(2026, 1, 31)).debit_minor is None


def test_zero_opening_and_stale_opening_do_not_reuse_authority(tmp_path):
    with ProfileStore.create(tmp_path / "zero.db") as store:
        account(store)
        manual(store, amount=0, day=date(2026, 1, 1))
        assert history(store).reconstruction.status == "known"
        assert history(store).reconstruction.debit_minor == 0
        movement(store, date(2025, 12, 1), 100)
        assert history(store).reconstruction.status == "missing"


def test_current_correction_history_and_zero_net_old_date(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.preferences import Preferences

    from .test_card_purchase_review import _chase_profile

    path = tmp_path / "correction.db"
    evidence = _chase_profile(path)
    with ProfileStore.open(path) as store:
        section = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "card")
        original = store.post_reviewed_card_purchase(
            source_observation_reference(evidence, section.rows[0].row_id),
            "expense:food",
            reason="Original date",
            preferences=Preferences(False, True),
        )
        store.correct_reviewed_card_purchase(
            original, "expense:food", reason="Correct date", accounting_date=date(2026, 4, 1)
        )
        value(store, account="card", amount=-10000, day=date(2026, 4, 30))
        result = store.account_history_snapshot(
            "card", start=date(2026, 3, 1), end=date(2026, 5, 1), as_of=date(2026, 4, 30)
        )
        assert result.reconstruction.earliest_date == date.fromisoformat(evidence.payload.start.iso)
        points = daily_points(result)
        assert points[date(2026, 4, 29)].debit_minor == -3000
        assert points[date(2026, 4, 30)].debit_minor == -10000
        assert store.account_activity_page("card", kinds=("journal",)).total_count == 3


def test_large_exact_totals_bounded_queries_no_evidence_reads_and_cancellation(tmp_path):
    with ProfileStore.create(tmp_path / "large.db") as store:
        account(store)
        amount = 2**62
        for i in range(3):
            movement(store, date(2026, 1, 1), amount, f"large:{i}")
        value(store, amount=0, day=date(2025, 12, 31))
        value(store, amount=100, day=date(2026, 1, 2))
        statements = []
        store.connection.set_trace_callback(statements.append)
        snapshot = history(store, start=date(2025, 12, 31))
        store.connection.set_trace_callback(None)
        assert curve(snapshot).points[0].debit_minor == 0
        assert snapshot.reconstruction.debit_minor == 100
        assert not any("SourceOriginals" in sql or "SourceFactRawFields" in sql for sql in statements)
        assert sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements) <= 22
        with pytest.raises(ProfileFormatError, match="cancelled"):
            history(store, cancelled=lambda: True)
        assert not store.connection.in_transaction


def test_bounded_daily_samples_exact_extents_and_readonly_bytes(tmp_path):
    path = tmp_path / "bounded.db"
    with ProfileStore.create(path) as store:
        account(store)
        value(store, amount=123, day=date(2000, 1, 1))
        movement(store, date(2010, 1, 1), 200)
    before = path.read_bytes()
    with ProfileStore.open(path, read_only=True) as store:
        snapshot = history(store, start=date.min, point_budget=16)
        daily = curve(snapshot)
        assert snapshot.returned_point_count <= 16
        assert daily.total_count == (date(2026, 2, 1) - date(2000, 1, 1)).days
        assert daily.reduced and not daily.limited
        assert (daily.minimum_debit_minor, daily.maximum_debit_minor) == (123, 123)
    assert path.read_bytes() == before


def test_dense_mandatory_changes_refuse_curve_instead_of_hiding_extrema(tmp_path):
    with ProfileStore.create(tmp_path / "dense.db") as store:
        account(store)
        value(store, amount=0, day=date(2026, 1, 1))
        for i in range(1, 25):
            value(store, amount=i * 100, day=date(2026, 1, 1) + timedelta(days=i))
        snapshot = history(store, point_budget=16)
        daily = curve(snapshot)
        assert daily.limited and not daily.points
        assert daily.total_count == 31
        assert (daily.minimum_debit_minor, daily.maximum_debit_minor) == (0, 2400)
        assert snapshot.returned_point_count <= 16


def test_principal_sign_scope_and_other_accounts_are_preserved(tmp_path):
    with ProfileStore.create(tmp_path / "principal.db") as store:
        account(store, kind="liability", scope="principal_component")
        account(store, "other")
        value(store, amount=-950000, day=date(2026, 1, 10))
        movement(store, date(2026, 1, 12), 10000, "repayment")
        movement(store, date(2026, 1, 12), 999999, "unrelated", account_id="other")
        snapshot = history(store)
        assert snapshot.reconstruction.debit_minor == -950000
        assert snapshot.tracking_scope == "principal_component"
        assert {p.tracking_scope for p in curve(snapshot).points} == {"principal_component"}
        assert "excludes accrued interest and payoff fees" in curve(snapshot).qualification


def test_transfer_legs_reconstruct_at_their_own_dates_without_expense(tmp_path):
    from parsetrail.core.preferences import Preferences

    from .test_transfers import _profile as transfer_profile

    path = tmp_path / "transfer.db"
    outgoing, incoming = transfer_profile(path, bank_date="01/03/2026")
    with ProfileStore.open(path) as store:
        store.post_reviewed_transfer(outgoing, incoming, preferences=Preferences(), reason="Reviewed repayment")
        value(store, account="checking", amount=10000, day=date(2026, 1, 1))
        value(store, account="card", amount=-12000, day=date(2026, 1, 1))
        value(store, account="card", amount=-10000, day=date(2026, 1, 31))
        checked = store.account_history_snapshot(
            "checking", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        card = store.account_history_snapshot(
            "card", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        checking_points = daily_points(checked)
        card_points = daily_points(card)
        assert checking_points[date(2026, 1, 2)].debit_minor == 10000
        assert checking_points[date(2026, 1, 3)].debit_minor == 8000
        assert card_points[date(2026, 1, 3)].debit_minor == -12000
        assert card_points[date(2026, 1, 5)].debit_minor == -10000
        assert store.account_positions(as_of=date(2026, 1, 3)).transfer_clearing_debit_minor == 2000
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 1, 1), end=date(2026, 2, 1)).total_minor
            == 0
        )


def test_consolidated_duplicate_observations_are_references_never_added(tmp_path):
    from .test_account_consolidation import _confirm
    from .test_account_consolidation import _profile as consolidation_profile

    path = tmp_path / "members.db"
    consolidation_profile(path)
    with ProfileStore.open(path) as store:
        _confirm(store)
        snapshot = store.account_history_snapshot(
            "old", start=date(2026, 1, 1), end=date(2026, 5, 1), as_of=date(2026, 4, 30)
        )
        assert snapshot.account_id == "kept"
        assert snapshot.reconstruction.debit_minor == -3000
        assert len(snapshot.reconstruction.anchor_points) == 2
        assert {p.references[0].account_id for p in snapshot.reconstruction.anchor_points} == {"kept", "old"}


def test_cancel_during_reconstruction_leaves_no_partial_snapshot(tmp_path):
    with ProfileStore.create(tmp_path / "cancel.db") as store:
        account(store)
        value(store, amount=0, day=date(2026, 1, 1))
        for i in range(1, 12):
            movement(store, date(2026, 1, 1) + timedelta(days=i), 10, f"event:{i}")
        calls = 0

        def cancelled():
            nonlocal calls
            calls += 1
            return calls >= 5

        with pytest.raises(ProfileFormatError, match="cancelled"):
            history(store, cancelled=cancelled)
        assert not store.connection.in_transaction
        assert history(store).reconstruction.debit_minor == 0

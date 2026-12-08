"""Closure assertions retain source truth and never fabricate accounting."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.account_closure_types import ClosureRequest
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.schema_migrations import _protected_rows

from .test_account_anchors import value
from .test_source_overlap import account, source
from .test_source_values import samples as samples
from .test_source_values import setup as family_profile
from .test_transfers import _profile as transfer_profile


def endings(store, account_id, *, start=date(2026, 1, 1), end=date(2026, 5, 1), as_of=date(2026, 4, 30)):
    snapshot = store.account_history_snapshot(account_id, start=start, end=end, as_of=as_of)
    return next(series for series in snapshot.series if series.series_id == "account_ending")


def make(store):
    account(store, "old")
    account(store, "new")
    source(store, "Last old activity", account_id="old", source_date="01/31/2026", amount="-$5.00")
    value(store, account="old", amount=19500, day=date(2026, 1, 31))
    source(store, "Final proceeds", account_id="new", source_date="02/05/2026", amount="$195.00")
    return store.search_account_closure_evidence("old", start=date(2026, 1, 24), end=date(2026, 4, 1)).rows[0]


def request(row=None, *, choice="zero", day=date(2026, 2, 5)):
    return ClosureRequest(
        "old",
        day,
        "inferred" if row else "approximate",
        choice,
        "Owner confirms account closed",
        (row.row_id,) if row else (),
    )


def test_rank_save_retry_correction_reopen_preserves_journals_and_actual_history(tmp_path):
    path = tmp_path / "closure.db"
    with ProfileStore.create(path) as store:
        row = make(store)
        snap = store.account_closure_snapshot("old")
        assert snap.last_evidence_date == snap.balance_date == date(2026, 1, 31)
        assert snap.balance_debit_minor == 19500 and snap.balance_reference.value_id is not None
        assert row.account_id == "new" and row.amount_minor == 19500
        before = tuple(store.connection.execute("SELECT * FROM JournalEntries"))
        prepared = store.preview_account_closure(request(row))
        assert prepared.gap_minor == 0 and prepared.linked_total_minor == 19500
        saved = store.confirm_account_closure(prepared)
        assert saved.date_basis == "inferred" and saved.balance_choice == "zero"
        assert saved.evidence[0].row_id == row.row_id and saved.terminal_value_id
        assert store.confirm_account_closure(prepared) == saved
        assert tuple(store.connection.execute("SELECT * FROM JournalEntries")) == before
        assert not store._active_consumed()
        overview = store.account_overview_snapshot("old", as_of=date(2026, 2, 6))
        assert overview.closure == saved and overview.reconstruction.debit_minor == 0
        assert store.account_overview_snapshot("old", as_of=date(2026, 2, 4)).reconstruction.debit_minor == 19500
        worth = store.estimated_net_worth_snapshot(as_of=date(2026, 2, 6), account_ids=("old",)).rows[0]
        assert worth.amount_minor == 0 and worth.basis == "closure_inferred"
        changed = store.confirm_account_closure(store.preview_account_closure(request(row, day=date(2026, 2, 4))))
        assert changed.revision_id != saved.revision_id
        old = next(
            v for v in store.account_anchor_snapshot("old").dated_values if v.value_id == saved.terminal_value_id
        )
        assert old.state == "withdrawn"
        assert store.account_closure_snapshot("old").balance_debit_minor == 19500
        state = store.account_closure_snapshot("old")
        reopened = store.reopen_account_closure(
            "old",
            effective_date=date(2026, 3, 1),
            reason="Actual account reopened",
            expected_basis_sha256=state.basis_sha256,
        )
        assert (
            store.reopen_account_closure(
                "old",
                effective_date=date(2026, 3, 1),
                reason="Actual account reopened",
                expected_basis_sha256=state.basis_sha256,
            )
            == reopened
        )
        assert store.account_closure_snapshot("old").current is None
        assert store.account_overview_snapshot("old", as_of=date(2026, 2, 10)).closure == changed
        assert (
            next(
                v for v in store.account_anchor_snapshot("old").dated_values if v.value_id == changed.terminal_value_id
            ).state
            == "active"
        )
        assert tuple(store.connection.execute("SELECT * FROM JournalEntries")) == before
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        store.audit_profile()
        assert len(store.account_closure_snapshot("old").history) == 2


@pytest.mark.parametrize("basis", ["known", "inferred", "approximate"])
def test_chart_closure_event_keeps_date_basis_provenance_and_no_balance_claim(tmp_path, basis):
    from parsetrail.core.schema_migrations import _protected_rows

    with ProfileStore.create(tmp_path / "chart.db") as store:
        row = make(store)
        saved = store.confirm_account_closure(
            store.preview_account_closure(replace(request(row, choice="unknown"), date_basis=basis))
        )
        before = _protected_rows(store.connection)
        series = endings(store, "old")
        (point,) = series.points
        assert point.date == date(2026, 2, 5) and point.debit_minor is None
        assert point.basis == ("Closed" if basis == "known" else f"Closed ({basis})")
        assert point.status == basis and point.references[0].route == "account_closure"
        assert point.references[0].account_id == "old" and point.references[0].event_id == str(saved.revision_id)
        assert series.minimum_debit_minor is None and "does not establish zero" in series.qualification
        assert not endings(store, "old", as_of=date(2026, 2, 4)).points
        assert not endings(store, "old", end=date(2026, 2, 5)).points
        assert _protected_rows(store.connection) == before


def test_chart_closure_corrections_and_reopened_historical_phases(tmp_path):
    with ProfileStore.create(tmp_path / "phases.db") as store:
        row = make(store)
        store.confirm_account_closure(store.preview_account_closure(request(row, choice="unknown")))
        corrected = store.confirm_account_closure(
            store.preview_account_closure(request(row, choice="unknown", day=date(2026, 2, 4)))
        )
        frame = store.account_closure_snapshot("old")
        store.reopen_account_closure(
            "old",
            effective_date=date(2026, 3, 1),
            reason="Actually reopened",
            expected_basis_sha256=frame.basis_sha256,
        )
        last = store.confirm_account_closure(
            store.preview_account_closure(request(choice="unknown", day=date(2026, 4, 1)))
        )
        points = endings(store, "old").points
        assert [(p.date, p.references[0].event_id) for p in points] == [
            (date(2026, 2, 4), str(corrected.revision_id)),
            (date(2026, 4, 1), str(last.revision_id)),
        ]
        assert len(endings(store, "old", as_of=date(2026, 3, 15)).points) == 1
        store.audit_profile()


def test_chart_generic_lifecycle_closure_uses_edit_provenance(tmp_path):
    from .test_account_anchors import lifecycle

    with ProfileStore.create(tmp_path / "generic.db") as store:
        account(store)
        lifecycle(store, day=date(2026, 1, 31))
        corrected = lifecycle(store, day=date(2026, 1, 30))
        lifecycle(store, state="open", day=date(2026, 3, 1))
        (point,) = endings(store, "cash").points
        assert point.date == date(2026, 1, 30) and point.basis == "Closed"
        assert point.references[0].route == "account_edit"
        assert point.references[0].event_id == str(corrected.revision_id)


def test_chart_unknown_actual_date_marks_only_known_by_status_and_retains_reopened_phase(tmp_path, monkeypatch):
    from parsetrail.core import account_closure

    status_day = date(2026, 3, 10)
    monkeypatch.setattr(account_closure, "_status_day", lambda: status_day)
    with ProfileStore.create(tmp_path / "unknown-date-chart.db") as store:
        account(store)
        value(store, amount=0, day=date(2026, 1, 31))
        saved = store.confirm_account_closure(
            store.preview_account_closure(
                ClosureRequest("cash", None, "unknown", "observed_zero", "Closed; actual date unknown")
            )
        )
        before = _protected_rows(store.connection)
        assert saved.effective_date is None and saved.status_as_of == status_day
        assert not endings(store, "cash", as_of=date(2026, 3, 9)).points
        (point,) = endings(store, "cash").points
        assert point.date == status_day and point.debit_minor is None and point.status == "unknown"
        assert point.basis == "Closed by 2026-03-10 · actual date unknown"
        assert point.references[0].event_id == str(saved.revision_id)
        assert _protected_rows(store.connection) == before
        frame = store.account_closure_snapshot("cash")
        store.reopen_account_closure(
            "cash",
            effective_date=date(2026, 4, 1),
            reason="Actually reopened",
            expected_basis_sha256=frame.basis_sha256,
        )
        assert endings(store, "cash").points == (point,)
        assert store.account_overview_snapshot("cash", as_of=date(2026, 3, 9)).lifecycle_state == "unknown"
        store.audit_profile()


@pytest.mark.parametrize(
    ("kind", "label"),
    [
        ("sale", "Sold"),
        ("theft", "Theft"),
        ("total_loss", "Total loss"),
        ("gift_given", "Gift given"),
        ("retirement", "Retired"),
    ],
)
def test_tangible_ending_events_use_active_specific_kind_and_effective_date(tmp_path, kind, label):
    from parsetrail.core.asset_disposition_types import AssetEventRequest

    from .test_asset_events import current, gift, request_from, save

    with ProfileStore.create(tmp_path / "tangible-chart.db") as store:
        gift(store)
        assert not endings(store, "watch").points  # Gift received begins ownership.
        result = save(
            store,
            AssetEventRequest(
                kind,
                "Ownership ended",
                date(2026, 1, 3),
                "Confirmed ending",
                ("watch",),
                has_claim=False if kind in {"theft", "total_loss"} else None,
                disposition_dates=(("watch", date(2026, 1, 4)),),
            ),
        )
        (point,) = endings(store, "watch").points
        assert point.date == date(2026, 1, 4) and point.basis == label
        assert point.debit_minor is None and point.references[0].route == "asset_event"
        assert point.references[0].event_id == str(result.event_id)
        revised = replace(
            request_from(current(store, result.event_id)),
            disposition_dates=(("watch", date(2026, 1, 5)),),
        )
        save(store, revised)
        assert [p.date for p in endings(store, "watch").points] == [date(2026, 1, 5)]
        event = current(store, result.event_id)
        store.withdraw_asset_event(event.event_id, event.version, "Ending was incorrect")
        assert not endings(store, "watch").points


def test_unknown_terminal_breaks_carry_forward_and_later_evidence_requires_review(tmp_path):
    with ProfileStore.create(tmp_path / "unknown.db") as store:
        row = make(store)
        saved = store.confirm_account_closure(store.preview_account_closure(request(row, choice="unknown")))
        assert saved.terminal_value_id is None
        before = store.account_overview_snapshot("old", as_of=date(2026, 2, 4))
        after = store.account_overview_snapshot("old", as_of=date(2026, 2, 6))
        assert before.reconstruction.debit_minor == 19500
        assert after.reconstruction.debit_minor is None and "unknown" in after.closure_attention[0]
        worth = store.estimated_net_worth_snapshot(as_of=date(2026, 2, 6), account_ids=("old",)).rows[0]
        assert worth.amount_minor is None and worth.basis == "closure_unknown"
        source(store, "Unexpected later movement", account_id="old", source_date="02/10/2026", amount="$3.00")
        state = store.account_closure_snapshot("old")
        assert state.current.revision_id == saved.revision_id
        assert any("Later source" in note for note in state.attention)
        assert (
            store.estimated_net_worth_snapshot(as_of=date(2026, 2, 11), account_ids=("old",)).rows[0].amount_minor
            is None
        )


def test_multilink_history_order_difference_and_exact_large_money(tmp_path):
    with ProfileStore.create(tmp_path / "multi.db") as store:
        first = make(store)
        source(store, "Second proceeds", account_id="new", source_date="02/06/2026", amount="$95.00")
        search = store.search_account_closure_evidence("old", start=date(2026, 1, 1), end=date(2026, 3, 1))
        second = next(item for item in search.rows if item.description.startswith("Second proceeds"))
        selected = tuple(sorted((first.row_id, second.row_id), reverse=True))
        prepared = store.preview_account_closure(replace(request(first), evidence_row_ids=selected))
        assert prepared.gap_minor == -9500
        saved = store.confirm_account_closure(prepared)
        assert len(saved.evidence) == 2
        assert store.account_closure_snapshot("old").current == saved
        store.audit_profile()
        value(store, account="new", amount=2**53 + 123, day=date(2026, 3, 1))
        assert store.account_closure_snapshot("new").balance_debit_minor == 2**53 + 123


def test_stale_forged_preview_and_failed_final_write_are_atomic(tmp_path):
    with ProfileStore.create(tmp_path / "stale.db") as store:
        row = make(store)
        prepared = store.preview_account_closure(request(row))
        source(store, "New evidence", account_id="new", source_date="02/07/2026", amount="$10.00")
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_account_closure(prepared)
        prepared = store.preview_account_closure(request(row))
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_account_closure(
                replace(prepared, request=replace(prepared.request, balance_choice="unknown"))
            )
        before = _protected_rows(store.connection)

        def deny(action, table, _column, _database, _trigger):
            return (
                sqlite3.SQLITE_DENY
                if action == sqlite3.SQLITE_INSERT and table == "AccountClosureEvidence"
                else sqlite3.SQLITE_OK
            )

        store.connection.set_authorizer(deny)
        try:
            with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
                store.confirm_account_closure(prepared)
        finally:
            store.connection.set_authorizer(None)
        assert _protected_rows(store.connection) == before
        assert store.account_closure_snapshot("old").current is None
        assert store.confirm_account_closure(prepared).terminal_value_id is not None


def test_wrong_direction_self_unsupported_and_no_match_paths(tmp_path):
    with ProfileStore.create(tmp_path / "directions.db") as store:
        row = make(store)
        source(store, "Wrong way", account_id="new", source_date="02/05/2026", amount="-$195.00")
        found = store.search_account_closure_evidence("old", start=date(2026, 1, 1), end=date(2026, 3, 1))
        assert len(found.rows) == 1 and found.rows[0].row_id == row.row_id
        self_key = (
            store.search_account_closure_evidence("new", start=date(2026, 1, 1), end=date(2026, 3, 1)).rows[0].row_id
        )
        with pytest.raises(ProfileFormatError, match="evidence_unavailable"):
            store.preview_account_closure(replace(request(row), evidence_row_ids=(self_key,)))
        manual = store.confirm_account_closure(store.preview_account_closure(request(choice="unknown")))
        assert not manual.evidence and manual.balance_choice == "unknown"
        assert not store._active_consumed()


def test_card_effect_direction_and_already_consumed_rows_remain_evidence_only(tmp_path):
    path = tmp_path / "card.db"
    outgoing, incoming = transfer_profile(path, bank_date="01/03/2026")
    from parsetrail.core.preferences import Preferences

    with ProfileStore.open(path) as store:
        value(store, account="checking", amount=2000, day=date(2026, 1, 3))
        found = store.search_account_closure_evidence("checking", start=date(2026, 1, 1), end=date(2026, 1, 31))
        assert incoming in {item.row_id for item in found.rows}
        assert next(item for item in found.rows if item.row_id == incoming).amount_minor == 2000
        store.post_reviewed_transfer(outgoing, incoming, preferences=Preferences(), reason="Confirmed repayment")
        before = store._active_consumed().copy()
        request_ = ClosureRequest(
            "checking", date(2026, 1, 5), "inferred", "unknown", "Closed after final repayment", (incoming,)
        )
        store.confirm_account_closure(store.preview_account_closure(request_))
        assert store._active_consumed() == before
        card = store.search_account_closure_evidence("card", start=date(2026, 1, 1), end=date(2026, 1, 31))
        assert outgoing in {item.row_id for item in card.rows}


def test_no_source_independent_manual_unknown_zero_and_generic_withdrawal(tmp_path):
    with ProfileStore.create(tmp_path / "manual.db") as store:
        account(store, "old")
        snap = store.account_closure_snapshot("old")
        assert snap.last_evidence_date is None and snap.balance_debit_minor is None
        value(store, account="old", amount=0, day=date(2026, 1, 31))
        assert store.account_closure_snapshot("old").balance_debit_minor == 0
        saved = store.confirm_account_closure(store.preview_account_closure(request()))
        zero = next(
            v for v in store.account_anchor_snapshot("old").dated_values if v.value_id == saved.terminal_value_id
        )
        frame = store.account_anchor_snapshot("old")
        store.withdraw_reviewed_dated_value(
            "old",
            zero.value_id,
            expected_value_version=zero.version,
            expected_basis_sha256=frame.basis_sha256,
            reason="Independent withdrawal",
        )
        snap = store.account_closure_snapshot("old")
        assert not snap.current.terminal_value_active
        assert any("withdrawn" in note for note in snap.attention)
        assert (
            store.estimated_net_worth_snapshot(as_of=date(2026, 2, 6), account_ids=("old",)).rows[0].amount_minor
            is None
        )


def test_transaction_date_fallback_contradiction_cannot_leave_inferred_zero_in_networth(tmp_path):
    from parsetrail.core.source_pipeline import build_source_evidence

    from .test_source_overlap import DEFINITION

    with ProfileStore.create(tmp_path / "fallback.db") as store:
        row = make(store)
        store.confirm_account_closure(store.preview_account_closure(request(row)))
        content = b"Date,Account,Description,Amount,ReportedBalance\n02/10/2026,Checking A,Later activity,$3.00,$3.00\n"
        evidence = build_source_evidence(content, DEFINITION, suffix=".csv")
        original = evidence.payload.rows[0]
        changed = original.model_copy(
            update={
                "date": original.date.model_copy(update={"provenance": "assumed", "raw": None}),
                "transaction_date": original.date,
            }
        )
        evidence = evidence.model_copy(update={"payload": evidence.payload.model_copy(update={"rows": (changed,)})})
        store.import_source(content, DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "old")
        assert any("Later source" in note for note in store.account_closure_snapshot("old").attention)
        result = store.estimated_net_worth_snapshot(as_of=date(2026, 2, 11), account_ids=("old",)).rows[0]
        assert result.amount_minor is None and result.basis == "closure_unknown"


def test_section_scope_mismatch_excluded_and_retained_link_survives_rebinding(tmp_path):
    from parsetrail.core.table_bank_source_output import from_anchored_bank

    from devtools.parser_engine_pilot.test_table_bank_source_output import DEFINITION, SOURCE
    from devtools.parser_engine_pilot.test_table_bank_source_output import evidence as bank_channels

    with ProfileStore.create(tmp_path / "scope.db") as store:
        row = make(store)
        evidence = from_anchored_bank(DEFINITION, *bank_channels())
        section = evidence.payload.accounts[0].model_copy(update={"balance_scope": "cash_component"})
        evidence = evidence.model_copy(update={"payload": evidence.payload.model_copy(update={"accounts": (section,)})})
        store.import_source(SOURCE, DEFINITION, evidence, suffix=".pdf")
        store.bind_source_account(evidence.source_sha256, section.source_identity, section.source_identity_form, "new")
        found = store.search_account_closure_evidence("old", start=date(2026, 1, 1), end=date(2026, 3, 1))
        assert tuple(item.row_id for item in found.rows) == (row.row_id,)
        saved = store.confirm_account_closure(store.preview_account_closure(request(row)))
        store.bind_source_account(row.source_sha256, "Checking A", "opaque", "old")
        snap = store.account_closure_snapshot("old")
        assert snap.current.evidence[0].account_id == "new"
        assert snap.current.evidence[0].row_id == saved.evidence[0].row_id
        assert any("rebound" in note for note in snap.attention)
        store.audit_profile()


@pytest.mark.parametrize("day", [date(2026, 2, 5), date(2026, 3, 1)])
def test_later_independent_value_is_a_contradiction_without_rewriting_closure(tmp_path, day):
    with ProfileStore.create(tmp_path / "independent.db") as store:
        row = make(store)
        saved = store.confirm_account_closure(store.preview_account_closure(request(row)))
        store.record_reviewed_dated_value(
            "old",
            amount_minor=12345,
            value_date=day,
            tracking_scope="account_total",
            reference="Independent observation",
            reason="Independent value conflicts with closure",
            expected_basis_sha256=store.account_anchor_snapshot("old").basis_sha256,
            allow_conflict=True,
        )
        snap = store.account_closure_snapshot("old")
        assert snap.current.revision_id == saved.revision_id
        assert any("independent dated value" in note for note in snap.attention)
        overview = store.account_overview_snapshot("old", as_of=date(2026, 3, 2))
        assert overview.reconstruction.debit_minor == (None if day == saved.effective_date else 12345)
        worth = store.estimated_net_worth_snapshot(as_of=date(2026, 3, 2), account_ids=("old",)).rows[0]
        assert worth.amount_minor is None and worth.basis == "closure_unknown"


def test_component_closure_qualification_and_scope_stay_principal_only(tmp_path, samples):
    from datetime import timedelta

    path = tmp_path / "loan.db"
    evidence = family_profile(path, samples)
    day = date.fromisoformat(evidence.payload.end.iso) + timedelta(days=1)
    with ProfileStore.open(path) as store:
        snapshot = store.account_closure_snapshot("target")
        assert snapshot.tracking_scope == "principal_component" and snapshot.balance_debit_minor == -950000
        prepared = store.preview_account_closure(
            ClosureRequest("target", day, "known", "zero", "Lender confirmed paid off")
        )
        assert any("other account components" in note for note in prepared.notes)
        saved = store.confirm_account_closure(prepared)
        assert saved.tracking_scope == "principal_component"
        worth = store.estimated_net_worth_snapshot(as_of=day, account_ids=("target",)).rows[0]
        assert worth.amount_minor == 0 and "principal component" in worth.qualification


def test_search_cancel_limit_and_explicit_request_validation_preserve_every_row(tmp_path, monkeypatch):
    from parsetrail.core import account_closure

    with ProfileStore.create(tmp_path / "limits.db") as store:
        row = make(store)
        with pytest.raises(ProfileFormatError, match="closure_cancelled"):
            store.search_account_closure_evidence(
                "old", start=date(2026, 1, 1), end=date(2026, 3, 1), cancelled=lambda: True
            )
        source(store, "Additional receipt", account_id="new", source_date="02/06/2026", amount="$10.00")
        monkeypatch.setattr(account_closure, "MAX_SEARCH_ROWS", 1)
        limited = store.search_account_closure_evidence("old", start=date(2026, 1, 1), end=date(2026, 3, 1))
        assert not limited.complete and not limited.rows and limited.total_count == 2
        monkeypatch.setattr(account_closure, "MAX_SEARCH_ROWS", 20000)
        found = store.search_account_closure_evidence("old", start=date(2026, 1, 1), end=date(2026, 3, 1))
        assert found.complete and found.total_count == 2
        for invalid in (
            replace(request(row), date_basis=""),
            replace(request(row), balance_choice=""),
            replace(request(row), reason=""),
            replace(request(row), evidence_row_ids=(row.row_id, row.row_id)),
            replace(request(row), date_basis="inferred", evidence_row_ids=()),
        ):
            with pytest.raises(ProfileFormatError, match="closure_request_invalid"):
                store.preview_account_closure(invalid)
        assert store.account_closure_snapshot("old").current is None and not store._active_consumed()


@pytest.mark.parametrize("choice", ["zero", "unknown"])
def test_generic_closed_correction_cannot_remove_guided_terminal_reference(tmp_path, choice):
    with ProfileStore.create(tmp_path / "guard.db") as store:
        row = make(store)
        saved = store.confirm_account_closure(store.preview_account_closure(request(row, choice=choice)))
        frame = store.account_anchor_snapshot("old")
        before = _protected_rows(store.connection)
        from parsetrail.core.transactions import TransactionOwnershipError

        with pytest.raises(TransactionOwnershipError, match="account_lifecycle_write_transaction_required"):
            store._append_account_lifecycle(
                "old",
                state="closed",
                effective_date=date(2026, 2, 10),
                reason="Unowned private append refused",
                expected_version=frame.lifecycle.version,
                expected_basis_sha256=frame.basis_sha256,
            )
        expected = 0 if choice == "zero" else None
        assert store.account_overview_snapshot("old", as_of=date(2026, 2, 6)).reconstruction.debit_minor == expected
        with pytest.raises(ProfileFormatError, match="account_closure_guided_correction_required"):
            store.record_account_lifecycle(
                "old",
                state="closed",
                effective_date=date(2026, 2, 10),
                reason="Generic tracking date correction",
                expected_version=frame.lifecycle.version,
                expected_basis_sha256=frame.basis_sha256,
            )
        assert _protected_rows(store.connection) == before
        assert store.account_closure_snapshot("old").current == saved
        assert store.account_overview_snapshot("old", as_of=date(2026, 2, 6)).reconstruction.debit_minor == expected
        changed = store.confirm_account_closure(
            store.preview_account_closure(request(row, choice=choice, day=date(2026, 2, 4)))
        )
        assert changed.revision_id != saved.revision_id
        assert store.account_overview_snapshot("old", as_of=date(2026, 2, 4)).reconstruction.debit_minor == expected
        frame = store.account_anchor_snapshot("old")
        opened = store.record_account_lifecycle(
            "old",
            state="open",
            effective_date=date(2026, 3, 1),
            reason="Actual account reopened",
            expected_version=frame.lifecycle.version,
            expected_basis_sha256=frame.basis_sha256,
        )
        assert opened.state == "open" and store.account_closure_snapshot("old").current is None
        assert store.account_overview_snapshot("old", as_of=date(2026, 2, 6)).reconstruction.debit_minor == expected
        store.audit_profile()

"""Selected exact account projections use admitted scalars and bounded queries."""

from datetime import date

import pytest
from parsetrail.core.ledger import JournalEntry, Posting
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.storage_journals import insert_journal
from parsetrail.core.transactions import transaction_scope

from .test_account_positions import _profile, _review_and_post, opening_profile


def _series(snapshot, key):
    return next(series for series in snapshot.series if series.series_id == key)


def test_selected_overview_history_exact_opening_and_pending_all_dates(tmp_path, monkeypatch):
    path = tmp_path / "account.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        pending = store.account_overview_snapshot("cash", as_of=date(2025, 1, 1))
        assert pending.pending_activity_all_dates == 2
        assert pending.position_debit_minor is None
        _review_and_post(store, evidence)
        expected = store.account_positions(as_of=date(2026, 1, 31)).accounts[0]

        def forbidden(*_args, **_kwargs):
            raise AssertionError("Profile-wide/full evidence reader used")

        for name in (
            "account_positions",
            "account_anchor_snapshot",
            "_financial_report_facts",
            "load_import",
            "_journal_entry",
        ):
            monkeypatch.setattr(store, name, forbidden)
        from parsetrail.core import journal_reads

        monkeypatch.setattr(journal_reads, "journal_index", forbidden)
        overview = store.account_overview_snapshot("cash", as_of=date(2026, 1, 31))
        assert overview.recorded_debit_minor == overview.position_debit_minor == expected.position_debit_minor == 9000
        assert overview.opening_status == "valid" and overview.pending_activity_all_dates == 0
        assert overview.latest_observed[0].debit_minor == 9000
        assert overview.latest_observed[0].date == date(2026, 1, 31)
        history = store.account_history_snapshot(
            "cash", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        assert [(p.date, p.debit_minor) for p in _series(history, "book").points] == [
            (date(2026, 1, 1), 10000),
            (date(2026, 1, 5), 11000),
            (date(2026, 1, 10), 9000),
            (date(2026, 1, 31), 9000),
        ]
        assert _series(history, "source_observed").points[0].debit_minor == 9000
        assert store.account_activity_page("cash", limit=2).total_count >= 5


def test_zero_opening_and_stale_source_review(tmp_path):
    path = tmp_path / "zero.db"
    evidence = opening_profile(path, amount_minor=0)
    with ProfileStore.open(path) as store:
        store.record_opening_source_review(
            "cash",
            evidence.source_sha256,
            opening_origin="reported",
            timing_confirmed=True,
            source_reference="Printed zero",
        )
        store.post_reviewed_opening("cash")
        zero = store.account_overview_snapshot("cash", as_of=date(2025, 12, 31))
        assert zero.position_debit_minor == 0 and zero.opening_status == "valid"
        store.record_opening_source_review(
            "cash",
            evidence.source_sha256,
            opening_origin="reported",
            timing_confirmed=True,
            source_reference="Changed review",
        )
        stale = store.account_overview_snapshot("cash", as_of=date(2025, 12, 31))
        assert stale.position_debit_minor is None and stale.opening_status == "stale"


def test_paging_stable_dates_filters_and_cancellation(tmp_path):
    path = tmp_path / "page.db"
    _profile(path)
    with ProfileStore.open(path) as store:
        first = store.account_activity_page("cash", limit=1, kinds=("source_activity",))
        second = store.account_activity_page("cash", limit=1, offset=first.next_offset, kinds=("source_activity",))
        assert first.total_count == second.total_count == 2
        assert first.rows[0].row_id != second.rows[0].row_id
        assert first.rows[0].status == "pending"
        assert first.rows[0].references[0].route == "original"
        assert second.next_offset is None
        assert store.account_activity_page("cash", start=date(2027, 1, 1)).total_count == 0
        with pytest.raises(ProfileFormatError, match="cancelled"):
            store.account_activity_page("cash", cancelled=lambda: True)
        with pytest.raises(ProfileFormatError, match="cancelled"):
            store.account_history_snapshot("cash", start=date(2026, 1, 1), end=date(2026, 2, 1), cancelled=lambda: True)
        assert not store.connection.in_transaction


def test_tangible_exact_value_rate_segments_and_audit(tmp_path):
    path = tmp_path / "tangible.db"
    with ProfileStore.create(path) as store:
        store.add_financial_account(FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"))
        point = store.set_tangible_asset_value(
            "watch",
            value_date=date(2026, 1, 1),
            amount_minor=2**53 + 1,
            annual_rate_basis_points=0,
            reason="Exact large value",
        )
        overview = store.account_overview_snapshot("watch", as_of=date(2026, 1, 31))
        assert overview.estimated_value_minor == 2**53 + 1
        assert overview.recorded_cost_minor is None and overview.ownership_start is None
        assert "documents" not in overview.capabilities
        history = store.account_history_snapshot(
            "watch", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        assert all(p.debit_minor == 2**53 + 1 for p in _series(history, "tangible_estimated").points)
        history = store.tangible_asset_value_history("watch")
        store.withdraw_tangible_asset_value(
            point.revision_id,
            expected_revision_id=point.revision_id,
            expected_version=point.version,
            reason="Withdraw mistaken point",
            expected_profile_revision=history.profile_revision,
            expected_history_sha256=history.proof_sha256,
            request_id="workspace-withdraw",
        )
        assert store.account_overview_snapshot("watch", as_of=date(2026, 1, 31)).estimated_value_minor is None
        history = store.account_history_snapshot(
            "watch", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        assert not _series(history, "tangible_observed").points
        assert len(_series(history, "tangible_audit").points) == 1
        assert _series(history, "tangible_audit").points[0].status == "withdrawn"
        page = store.account_activity_page("watch")
        assert page.rows[0].kind == "valuation" and page.rows[0].status == "withdrawn"


def test_blank_rate_unknown_and_budget_refuses_mandatory_loss(tmp_path):
    from parsetrail.core.account_workspace import AccountWorkspacePoint
    from parsetrail.core.account_workspace import _series as reduce_series

    points = tuple(
        AccountWorkspacePoint(str(i), date(2026, 1, i + 1), i * 10, "source_observed", "Observed") for i in range(20)
    )
    reduced = reduce_series("source_observed", "Observed", points, 16)
    assert reduced.limited and reduced.points == () and reduced.total_count == 20
    assert reduced.minimum_debit_minor == 0 and reduced.maximum_debit_minor == 190
    with ProfileStore.create(tmp_path / "blank.db") as store:
        store.add_financial_account(FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"))
        store.set_tangible_asset_value(
            "watch",
            value_date=date(2026, 1, 1),
            amount_minor=10000,
            annual_rate_basis_points=None,
            reason="No rate supplied",
        )
        history = store.account_history_snapshot(
            "watch", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        projected = _series(history, "tangible_estimated").points
        assert projected[0].debit_minor == 10000 and projected[1].debit_minor is None


def test_exact_sql_overflow_fallback_and_selected_account_isolation(tmp_path):
    with ProfileStore.create(tmp_path / "overflow.db") as store:
        store.add_financial_account(FinancialAccount("cash", "Cash", "asset", None, product_type="cash"))
        store.add_financial_account(FinancialAccount("other", "Other", "asset", None, product_type="cash"))
        store.add_category_account("income:test", "Synthetic income", "income")
        with transaction_scope(store, write=True):
            for i in range(3):
                insert_journal(
                    store.connection,
                    JournalEntry(
                        f"large:{i}",
                        f"large:{i}",
                        date(2026, 1, 1),
                        "Synthetic large entry",
                        (Posting("cash", 2**62), Posting("income:test", -(2**62))),
                        "manual",
                        True,
                        "Exact aggregate",
                    ),
                )
        overview = store.account_overview_snapshot("cash", as_of=date(2026, 1, 31))
        assert overview.recorded_debit_minor == 3 * (2**62)
        assert overview.position_debit_minor is None
        assert store.account_overview_snapshot("other", as_of=date(2026, 1, 31)).recorded_debit_minor == 0


def test_date_corrections_restate_books_and_retain_activity_history(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.preferences import Preferences

    from .test_account_anchors import manual
    from .test_card_purchase_review import _chase_profile

    path = tmp_path / "correction.db"
    evidence = _chase_profile(path)
    with ProfileStore.open(path) as store:
        account = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, account.source_identity, account.source_identity_form, "card")
        manual(store, account="card", amount=-10000)
        original = store.post_reviewed_card_purchase(
            source_observation_reference(evidence, account.rows[0].row_id),
            "expense:food",
            reason="Original accounting",
            preferences=Preferences(False, True),
        )
        replacement = store.correct_reviewed_card_purchase(
            original, "expense:food", reason="April accounting date", accounting_date=date(2026, 4, 1)
        )
        store.correct_reviewed_card_purchase(replacement, "expense:travel", reason="Correct category")
        for cutoff, expected in ((date(2026, 3, 31), -10000), (date(2026, 4, 1), -11000)):
            assert store.account_overview_snapshot("card", as_of=cutoff).position_debit_minor == expected
            history = store.account_history_snapshot("card", start=date(2026, 3, 1), end=date(2026, 4, 2), as_of=cutoff)
            assert _series(history, "book").points[-1].debit_minor == expected
            assert expected == store.account_positions(as_of=cutoff).accounts[0].position_debit_minor
        rows = store.account_activity_page("card", kinds=("journal",)).rows
        assert len(rows) == 6  # opening plus all five correction-chain journals
        assert {row.status for row in rows} >= {"reviewed", "reversal", "superseded", "replacement"}
        assert sum(row.debit_minor for row in rows) == -11000


def test_manual_lifecycle_correction_uses_current_boundary_phases(tmp_path):
    from .test_account_anchors import lifecycle, manual

    with ProfileStore.create(tmp_path / "lifecycle.db") as store:
        store.add_financial_account(FinancialAccount("cash", "Cash", "asset", None, product_type="cash"))
        manual(store, day=date(2026, 1, 15), amount=1200)
        lifecycle(store, day=date(2026, 1, 10))
        assert store.account_overview_snapshot("cash", as_of=date(2026, 2, 1)).opening_status == "stale"
        lifecycle(store, day=date(2026, 1, 31))
        assert not store.opening_decision("cash").stale
        assert store.account_overview_snapshot("cash", as_of=date(2026, 2, 1)).position_debit_minor == 1200


def test_canonical_members_observations_not_added_and_cross_member_coverage(tmp_path):
    from .test_account_consolidation import _confirm
    from .test_account_consolidation import _profile as consolidation_profile

    path = tmp_path / "consolidated.db"
    consolidation_profile(path)
    with ProfileStore.open(path) as store:
        _confirm(store)
        overview = store.account_overview_snapshot("old", as_of=date(2026, 4, 30))
        assert overview.account_id == "kept" and set(overview.member_account_ids) == {"kept", "old"}
        assert overview.recorded_debit_minor == -3000
        assert len(overview.latest_observed) == 2
        assert len({point.debit_minor for point in overview.latest_observed}) == 1
        assert overview.observed_status == "known"
        assert {p.references[0].account_id for p in overview.latest_observed} == {"kept", "old"}
        assert any(interval.kind == "overlap" for interval in overview.coverage)
        page = store.account_activity_page("old", kinds=("source_activity",), limit=500)
        assert page.account_id == "kept" and page.total_count == 4


def test_reviewed_dated_values_remain_separate_conflicts_and_corrections(tmp_path):
    from .test_account_anchors import value

    with ProfileStore.create(tmp_path / "values.db") as store:
        store.add_financial_account(FinancialAccount("cash", "Cash", "asset", None, product_type="investment"))
        first = value(store, amount=12300)
        frame = store.account_anchor_snapshot("cash")
        contrary = store.record_reviewed_dated_value(
            "cash",
            amount_minor=45600,
            value_date=date(2026, 1, 31),
            tracking_scope="account_total",
            reference="Independent contrary value",
            reason="Preserve conflict",
            expected_basis_sha256=frame.basis_sha256,
            allow_conflict=True,
        )
        overview = store.account_overview_snapshot("cash", as_of=date(2026, 1, 31))
        assert overview.reviewed_value_status == "conflict" and overview.position_debit_minor is None
        assert {p.debit_minor for p in overview.latest_reviewed_values} == {12300, 45600}
        value(store, amount=12300, corrects=contrary.value_id)
        assert store.account_overview_snapshot("cash", as_of=date(2026, 1, 31)).reviewed_value_status == "known"
        history = store.account_history_snapshot(
            "cash", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        assert not _series(history, "book").points
        assert len(_series(history, "reviewed_value").points) == 2
        assert first.value_id in {p.references[0].value_id for p in _series(history, "reviewed_value").points}


def test_tangible_cost_cutoff_return_review_and_ownership_exclusive(tmp_path):
    from parsetrail.core import ordinary_changes as changes
    from parsetrail.core.asset_disposition_types import AssetEventRequest
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_asset_acquisitions import preview, select
    from .test_ordinary_batch import _profile as purchase_profile

    path = tmp_path / "purchased.db"
    evidence = purchase_profile(path)
    row, refund = tuple(source_observation_reference(evidence, item.row_id) for item in evidence.payload.rows[:2])
    with ProfileStore.open(path) as store:
        store.post_ordinary_changes(preview(store, [select(row)]))
        before = store.account_overview_snapshot("tangible:watch", as_of=date(2026, 9, 30))
        assert before.recorded_cost_minor is None
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=date(2026, 10, 1),
            amount_minor=10000,
            annual_rate_basis_points=0,
            reason="Initial estimate",
        )
        acquisition = store.acquisition_snapshot().acquisitions[0]
        store.post_ordinary_changes(
            preview(
                store,
                [
                    changes.OrdinaryChangeSelection(
                        refund,
                        "classify",
                        "asset_purchase_return",
                        asset_account_id="tangible:watch",
                        return_acquisition_id=acquisition.acquisition_id,
                    )
                ],
            )
        )
        after = store.account_overview_snapshot("tangible:watch", as_of=date(2026, 10, 3))
        assert after.recorded_cost_minor == 0
        assert "valuation_review_required" in {item.code for item in after.attention}
        assert store.acquisition_snapshot(as_of=date(2026, 10, 3)).valuation_review_required == ("tangible:watch",)
        request = AssetEventRequest(
            "retirement", "Retired watch", date(2026, 10, 4), "No longer owned", ("tangible:watch",)
        )
        store.confirm_asset_event(store.preview_asset_event(request))
        ended = store.account_overview_snapshot("tangible:watch", as_of=date(2026, 10, 4))
        assert ended.estimated_value_minor is None and ended.lifecycle_state == "ended"
        history = store.account_history_snapshot(
            "tangible:watch", start=date(2026, 10, 1), end=date(2026, 10, 10), as_of=date(2026, 10, 9)
        )
        projected = _series(history, "tangible_estimated").points
        assert max(p.date for p in projected) == date(2026, 10, 3)
        assert not any(p.debit_minor == 0 for p in projected)
        ownership = store.account_activity_page("tangible:watch", kinds=("ownership",)).rows[0]
        assert ownership.date == date(2026, 10, 4) and ownership.nominal_event_date == date(2026, 10, 4)


def test_snapshot_invalidation_external_writer_and_constant_query_count(tmp_path):
    from .test_account_anchors import value

    path = tmp_path / "external.db"
    with ProfileStore.create(path) as store:
        store.add_financial_account(FinancialAccount("cash", "Cash", "asset", None, product_type="cash"))
        first = store.account_overview_snapshot("cash", as_of=date(2026, 1, 31))
        with ProfileStore.open(path) as writer:
            value(writer, amount=123)
        second = store.account_overview_snapshot("cash", as_of=date(2026, 1, 31))
        assert second.profile_revision > first.profile_revision
        assert second.latest_reviewed_values[0].debit_minor == 123
        counts = []
        for budget in (16, 1000):
            statements = []
            store.connection.set_trace_callback(statements.append)
            store.account_history_snapshot("cash", start=date(2000, 1, 1), end=date(2027, 1, 1), point_budget=budget)
            store.connection.set_trace_callback(None)
            assert not any("Originals" in sql or "SourceFactRawFields" in sql for sql in statements)
            counts.append(sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements))
        assert counts[0] == counts[1]


def test_zero_opening_inside_range_and_start_day_posting_have_one_position(tmp_path):
    path = tmp_path / "zero-range.db"
    evidence = opening_profile(path, amount_minor=0)
    with ProfileStore.open(path) as store:
        store.record_opening_source_review(
            "cash",
            evidence.source_sha256,
            opening_origin="reported",
            timing_confirmed=True,
            source_reference="Printed zero",
        )
        store.post_reviewed_opening("cash")
        history = store.account_history_snapshot(
            "cash", start=date(2025, 12, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        assert [(p.date, p.debit_minor) for p in _series(history, "book").points] == [
            (date(2025, 12, 31), 0),
            (date(2026, 1, 31), 0),
        ]
    path = tmp_path / "start-day.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        _review_and_post(store, evidence)
        history = store.account_history_snapshot(
            "cash", start=date(2026, 1, 5), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        points = _series(history, "book").points
        assert points[0].debit_minor == 11000
        assert len([point for point in points if point.date == date(2026, 1, 5)]) == 1


def test_multiple_selected_postings_have_unique_paged_identities(tmp_path):
    with ProfileStore.create(tmp_path / "multiple.db") as store:
        store.add_financial_account(FinancialAccount("cash", "Cash", "asset", None, product_type="cash"))
        store.add_category_account("income:test", "Income", "income")
        with transaction_scope(store, write=True):
            insert_journal(
                store.connection,
                JournalEntry(
                    "split",
                    "split",
                    date(2026, 1, 1),
                    "Two postings",
                    (Posting("cash", 100), Posting("cash", 200), Posting("income:test", -300)),
                    "manual",
                    True,
                    "Reviewed split",
                ),
            )
        first = store.account_activity_page("cash", kinds=("journal",), limit=1)
        second = store.account_activity_page("cash", kinds=("journal",), limit=1, offset=first.next_offset)
        assert first.rows[0].row_id != second.rows[0].row_id
        assert first.rows[0].debit_minor + second.rows[0].debit_minor == 300
        assert first.rows[0].description.startswith("Posting:")


def test_tangible_same_date_tie_correction_gift_exclusion_and_individual_end_dates(tmp_path):
    from dataclasses import replace

    from parsetrail.core.asset_disposition_types import AssetEventRequest

    from .test_asset_events import current, gift, request_from, save

    with ProfileStore.create(tmp_path / "gift-events.db") as store:
        saved = gift(store)
        initial = current(store, saved.event_id)
        history = store.tangible_asset_value_history("watch")
        added = store.add_tangible_asset_value(
            "watch",
            value_date=date(2026, 1, 1),
            amount_minor=250000,
            annual_rate_basis_points=0,
            reason="Same-date independent observation",
            expected_profile_revision=history.profile_revision,
            expected_history_sha256=history.proof_sha256,
            request_id="same-day-independent",
        )
        latest = store.account_overview_snapshot("watch", as_of=date(2026, 1, 2))
        assert latest.estimated_value_minor == 250000 and latest.observed_status == "known"
        assert len(latest.latest_observed) == 1 and latest.latest_observed[0].debit_minor == 250000
        # Removing gift evidence excludes that gift's descendants, while a separate
        # independent observation still exists as entered evidence.
        save(
            store,
            replace(
                request_from(initial), gift_value_minor=None, gift_annual_rate_basis_points=None, gift_value_date=None
            ),
        )
        snapshot = store.account_history_snapshot(
            "watch", start=date(2026, 1, 1), end=date(2026, 2, 1), as_of=date(2026, 1, 31)
        )
        assert len(_series(snapshot, "tangible_observed").points) == 1
        assert _series(snapshot, "tangible_observed").points[0].references[0].value_id == added.replacement_revision_id
        assert "excluded" in {row.status for row in store.account_activity_page("watch", kinds=("valuation",)).rows}
        store.add_financial_account(FinancialAccount("tools", "Tools", "asset", None, product_type="tangible_asset"))
        save(
            store,
            AssetEventRequest(
                "retirement",
                "Two dates",
                date(2026, 1, 10),
                "Separate asset dates",
                ("watch", "tools"),
                disposition_dates=(("watch", date(2026, 1, 11)), ("tools", date(2026, 1, 12))),
            ),
        )
        watch = store.account_activity_page("watch", kinds=("ownership",)).rows[0]
        tools = store.account_activity_page("tools", kinds=("ownership",)).rows[0]
        assert watch.date == date(2026, 1, 11) and tools.date == date(2026, 1, 12)
        assert watch.nominal_event_date == tools.nominal_event_date == date(2026, 1, 10)


def test_populated_valid_books_bounded_queries_limits_and_exact_extents(tmp_path):
    import tracemalloc
    from datetime import timedelta
    from time import perf_counter

    from .test_account_anchors import manual

    with ProfileStore.create(tmp_path / "populated.db") as store:
        store.add_financial_account(FinancialAccount("cash", "Cash", "asset", None, product_type="cash"))
        store.add_category_account("income:test", "Income", "income")
        manual(store, day=date(2020, 12, 31), amount=100)
        count, amount = 1200, 2**53 + 1
        with transaction_scope(store, write=True):
            for i in range(count):
                insert_journal(
                    store.connection,
                    JournalEntry(
                        f"day:{i}",
                        f"day:{i}",
                        date(2021, 1, 1) + timedelta(days=i),
                        "Synthetic daily movement",
                        (Posting("cash", amount), Posting("income:test", -amount)),
                        "manual",
                        True,
                        "Exact daily history",
                    ),
                )
        query_counts = []
        timings = []
        tracemalloc.start()
        for budget in (1000, 10000):
            statements = []
            store.connection.set_trace_callback(statements.append)
            before = perf_counter()
            snapshot = store.account_history_snapshot(
                "cash", start=date(2021, 1, 1), end=date(2026, 1, 1), as_of=date(2025, 12, 31), point_budget=budget
            )
            timings.append(round((perf_counter() - before) * 1000, 2))
            store.connection.set_trace_callback(None)
            query_counts.append(sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements))
            book = _series(snapshot, "book")
            assert book.minimum_debit_minor == amount + 100
            assert book.maximum_debit_minor == count * amount + 100
            assert snapshot.returned_point_count <= budget
            if budget == 1000:
                assert snapshot.limited and book.points == ()
            else:
                assert not snapshot.limited and len(book.points) == 1201
                assert book.points[-1].debit_minor == count * amount + 100
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        # Continuity adds three fixed identity reads (already present at schema
        # 49). The bound remains independent of journal rows and point budget.
        assert query_counts[0] == query_counts[1] <= 23
        print(
            {"synthetic_journal_days": count, "history_ms": timings, "query_counts": query_counts, "peak_bytes": peak}
        )


def test_selected_historical_entry_inspection_preserves_exact_record_without_report_graph(tmp_path, monkeypatch):
    from parsetrail.core.report_drilldown import reviewed_entry_drilldown_from_store

    from .test_report_drilldown import END, START
    from .test_report_drilldown import _profile as drilldown_profile

    path = tmp_path / "selected-history.db"
    _evidence, current, _tea = drilldown_profile(path)
    with ProfileStore.open(path) as store:
        original = store.connection.execute(
            "SELECT o.key FROM JournalCorrections c JOIN JournalEntries o ON o.entry_id=c.original_id"
        ).fetchone()[0]

        def forbidden(*_args, **_kwargs):
            raise AssertionError("Selected entry requested unrelated report graph")

        monkeypatch.setattr(store, "reviewed_journal_export", forbidden)
        monkeypatch.setattr(store, "document_summaries", forbidden)
        result = reviewed_entry_drilldown_from_store(store, "cash", start=START, end=END, focus_entry_key=original)
        assert result.selected_inspection and result.selected_entry.key == original
        assert not result.selected_entry_active and result.entries == () and result.total_minor == 0
        assert len(result.audit_entries) == 3 and len(result.corrections) == 1
        assert current in {entry.key for entry in result.audit_entries}
        assert {p.account_id for entry in result.audit_entries for p in entry.postings} <= {
            a.id for a in result.report.accounts
        }
        assert {a.observation_id for e in result.audit_entries for p in e.postings for a in p.allocations} <= set(
            dict(result.report.source_rows)
        )
        with pytest.raises(ProfileFormatError, match="selected_entry_missing"):
            reviewed_entry_drilldown_from_store(store, "income:pay", start=START, end=END, focus_entry_key=original)
        result = reviewed_entry_drilldown_from_store(store, "cash", start=START, end=END, focus_entry_key=current)
        assert result.selected_entry_active and result.entries == (result.selected_entry,)
        assert result.total_minor == -400


def test_compound_overview_matches_readers_in_one_readonly_snapshot(tmp_path, monkeypatch):
    from parsetrail.core.profile_commands import CompoundCommand, command_operation, profile_operations, read_compound
    from parsetrail.core.transactions import snapshot_generation

    path = tmp_path / "combined.db"
    evidence = _profile(path)
    kwargs = {"as_of": date(2026, 1, 31), "start": date(2026, 1, 1), "end": date(2026, 2, 1), "point_budget": 1000}
    with ProfileStore.open(path) as store:
        _review_and_post(store, evidence)
        expected = (
            store.account_overview_snapshot("cash", as_of=kwargs["as_of"]),
            store.account_history_snapshot("cash", **kwargs),
        )
        generations = []
        for name in ("account_overview_snapshot", "account_history_snapshot"):
            original = getattr(store, name)

            def observed(*args, _original=original, **kw):
                generations.append(snapshot_generation(store.connection))
                return _original(*args, **kw)

            monkeypatch.setattr(store, name, observed)
        statements = []
        store.connection.set_trace_callback(statements.append)
        command = CompoundCommand("account_workspace_overview", ("cash",), kwargs)
        actual = read_compound(store, command, lambda: False)
        store.connection.set_trace_callback(None)
        assert actual == expected
        assert generations[0] is generations[1] and generations[0] is not None
        assert statements.count("BEGIN") == statements.count("ROLLBACK") == 1
        assert not any(sql.lstrip().upper().startswith(("UPDATE", "INSERT", "DELETE", "COMMIT")) for sql in statements)
        assert command_operation(command) == "compound.read"
        operation = profile_operations()[command_operation(command)]
        assert not operation.write and not operation.evidence_access
        with pytest.raises(TypeError, match="structured_command"):
            command_operation(command, write=True)


@pytest.mark.parametrize("when", ["before", "between", "after"])
def test_compound_overview_cancellation_returns_no_partial_result(tmp_path, monkeypatch, when):
    from parsetrail.core.profile_commands import CompoundCommand, read_compound
    from parsetrail.core.profile_service import ProfileCommandCancelled

    path = tmp_path / "cancel-combined.db"
    _profile(path)
    cancelled = [when == "before"]
    with ProfileStore.open(path) as store:
        name = "account_overview_snapshot" if when == "between" else "account_history_snapshot"
        original = getattr(store, name)

        def cancel_after(*args, **kwargs):
            result = original(*args, **kwargs)
            cancelled[0] = True
            return result

        monkeypatch.setattr(store, name, cancel_after)
        with pytest.raises(ProfileCommandCancelled, match="account_workspace_cancelled"):
            read_compound(
                store,
                CompoundCommand(
                    "account_workspace_overview",
                    ("cash",),
                    {"as_of": date(2026, 1, 31), "start": date(2026, 1, 1), "end": date(2026, 2, 1)},
                ),
                lambda: cancelled[0],
            )
        assert not store.connection.in_transaction


def test_compound_overview_runs_as_normal_actor_read(tmp_path):
    from parsetrail.core.profile_commands import CompoundCommand, command_operation, profile_operations
    from parsetrail.core.profile_service import ProfileService

    from .scoped_preferences_helpers import isolated_preferences

    path = tmp_path / "actor-combined.db"
    _profile(path)
    service = ProfileService(
        path, profile_operations(), preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    try:
        service.ready.result(10)
        command = CompoundCommand(
            "account_workspace_overview",
            ("cash",),
            {"as_of": date(2026, 1, 31), "start": date(2026, 1, 1), "end": date(2026, 2, 1)},
        )
        result = service.submit(command_operation(command), command).result(10)
        overview, history = result.value
        assert overview.profile_revision == history.profile_revision == result.token.revision
        assert overview.account_id == history.account_id == "cash"
        assert overview.latest_observed[0].debit_minor == 9000
        assert not result.committed
    finally:
        assert service.close(10)

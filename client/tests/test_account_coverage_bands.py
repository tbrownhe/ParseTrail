"""Chart evidence ranges never create accounting or completeness assertions."""

from datetime import date

import pytest
from parsetrail.core.account_workspace import _uncovered_intervals
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .test_account_positions import _profile
from .test_source_overlap import DEFINITION, account
from .test_source_values import samples as samples


def history(store, key="cash", **kwargs):
    return store.account_history_snapshot(
        key, start=date(2025, 12, 1), end=date(2026, 3, 1), as_of=date(2026, 2, 28), **kwargs
    )


def spans(snapshot, kind="gap"):
    return [(item.start, item.end) for item in snapshot.intervals if item.kind == kind]


def test_statement_outer_bands_do_not_change_overview_coverage_or_balances(tmp_path):
    path = tmp_path / "statement.db"
    _profile(path)
    before = path.read_bytes()
    with ProfileStore.open(path, read_only=True) as store:
        snapshot = history(store)
        assert spans(snapshot) == [(date(2025, 12, 1), date(2026, 1, 1)), (date(2026, 2, 1), date(2026, 3, 1))]
        assert snapshot.reconstruction.debit_minor == 9000
        assert not any(
            i.kind == "gap" for i in store.account_overview_snapshot("cash", as_of=date(2026, 2, 28)).coverage
        )
        assert store.connection.total_changes == 0
    assert path.read_bytes() == before


@pytest.mark.parametrize("last", ["01/10/2026", "01/20/2026"])
def test_csv_span_uses_transaction_dates_not_declared_export_period(tmp_path, last):
    content = (
        "Date,Account,Description,Amount,ReportedBalance\n"
        "01/10/2026,Checking A,First,-$4.00,$996.00\n"
        f"{last},Checking A,Last,-$5.00,$991.00\n"
    ).encode()
    evidence = build_source_evidence(content, DEFINITION, suffix=".csv")
    # A declared/export header window is not the range of captured activity.
    evidence = evidence.model_copy(
        update={
            "payload": evidence.payload.model_copy(
                update={
                    "activity_start": evidence.payload.activity_start.model_copy(update={"iso": "2020-01-01"}),
                    "activity_end": evidence.payload.activity_end.model_copy(update={"iso": "2030-01-01"}),
                }
            )
        }
    )
    with ProfileStore.create(tmp_path / "export.db") as store:
        account(store)
        store.import_source(content, DEFINITION, evidence, suffix=".csv")
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
        snapshot = history(store)
        final = date(2026, 1, 10 if last == "01/10/2026" else 20)
        assert spans(snapshot, "activity_span") == [(date(2026, 1, 10), final)]
        assert spans(snapshot) == [
            (date(2025, 12, 1), date(2026, 1, 10)),
            (date.fromordinal(final.toordinal() + 1), date(2026, 3, 1)),
        ]
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


def test_overlapping_and_adjacent_ranges_union_before_gap_complement():
    actual = _uncovered_intervals(
        [
            (date(2026, 1, 1), date(2026, 1, 5)),
            (date(2026, 1, 3), date(2026, 1, 10)),
            (date(2026, 1, 11), date(2026, 1, 15)),
            (date(2026, 1, 20), date(2026, 1, 30)),
        ],
        date(2026, 1, 2),
        date(2026, 1, 25),
    )
    assert [(item.start, item.end) for item in actual] == [(date(2026, 1, 16), date(2026, 1, 20))]
    assert _uncovered_intervals([(date.max, date.max)], date.max, date.max) == ()


def test_no_sources_and_valuation_only_asset_have_explicit_unknown_bands(tmp_path):
    with ProfileStore.create(tmp_path / "unknown.db") as store:
        account(store)
        assert spans(history(store)) == [(date(2025, 12, 1), date(2026, 3, 1))]
        store.add_financial_account(FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"))
        assert spans(history(store, "watch"), "ownership_unknown") == [(date(2025, 12, 1), date(2026, 3, 1))]
        store.set_tangible_asset_value(
            "watch",
            value_date=date(2026, 1, 10),
            amount_minor=10000,
            annual_rate_basis_points=0,
            reason="Value evidence only",
        )
        snapshot = history(store, "watch")
        assert spans(snapshot, "before_asset_evidence") == [(date(2025, 12, 1), date(2026, 1, 10))]
        assert store.account_overview_snapshot("watch", as_of=date(2026, 2, 28)).ownership_start is None
        assert store.account_overview_snapshot("watch", as_of=date(2026, 2, 28)).estimated_value_minor == 10000


@pytest.mark.parametrize("kind", ["sale", "theft", "total_loss", "gift_given", "retirement"])
def test_all_disposals_shade_from_effective_day_and_withdrawal_removes_band(tmp_path, kind):
    from parsetrail.core.asset_disposition_types import AssetEventRequest

    from .test_asset_events import current, gift, save

    with ProfileStore.create(tmp_path / "ended.db") as store:
        gift(store)
        ended = save(
            store,
            AssetEventRequest(
                kind,
                "Ownership ended",
                date(2026, 1, 20),
                "Synthetic disposal",
                ("watch",),
                has_claim=False if kind in {"theft", "total_loss"} else None,
            ),
        )
        snapshot = history(store, "watch")
        assert spans(snapshot, "before_ownership_evidence") == [(date(2025, 12, 1), date(2026, 1, 1))]
        assert spans(snapshot, "ownership_ended") == [(date(2026, 1, 20), date(2026, 3, 1))]
        assert spans(snapshot, "ownership") == [(date(2026, 1, 1), date(2026, 1, 20))]
        assert store.account_overview_snapshot("watch", as_of=date(2026, 2, 28)).estimated_value_minor is None
        event = current(store, ended.event_id)
        store.withdraw_asset_event(event.event_id, event.version, "Incorrect disposal")
        restored = history(store, "watch")
        assert not spans(restored, "ownership_ended")
        assert store.account_overview_snapshot("watch", as_of=date(2026, 2, 28)).estimated_value_minor == 200000


def test_assumed_export_dates_do_not_establish_a_coverage_span(tmp_path):
    from .test_source_overlap import source

    with ProfileStore.create(tmp_path / "assumed.db") as store:
        account(store)
        source(store, "Assumed date", source_date="01/10/2026", date_provenance="assumed")
        snapshot = history(store)
        assert not spans(snapshot, "activity_span")
        assert spans(snapshot) == [(date(2025, 12, 1), date(2026, 3, 1))]
        assert spans(snapshot, "unknown_coverage") == [(None, None)]


@pytest.mark.parametrize("empty", [False, True])
def test_wells_unknown_period_is_uncertain_history_not_missing_coverage(tmp_path, samples, empty):
    from datetime import timedelta

    from .test_source_values import setup

    path = tmp_path / "wells.db"
    evidence = setup(path, samples, "wells-loan-pilot-definition.json", empty=empty)
    closing = date.fromisoformat(evidence.payload.end.iso)
    first = min([closing, *(date.fromisoformat(row.date.iso) for row in evidence.payload.accounts[0].rows)])
    start, end = first - timedelta(days=20), closing + timedelta(days=21)
    with ProfileStore.open(path, read_only=True) as store:
        snapshot = store.account_history_snapshot("target", start=start, end=end, as_of=end - timedelta(days=1))
        assert spans(snapshot, "uncertain_statement_history") == [(first, closing)]
        assert spans(snapshot, "uncertain_coverage") == [(first, closing + timedelta(days=1))]
        assert spans(snapshot) == [(start, first), (closing + timedelta(days=1), end)]
        assert store.connection.execute("SELECT start_iso,start_provenance FROM SourceFacts").fetchone() == (
            None,
            "unknown",
        )
        assert any(
            item.kind == "unknown_coverage"
            for item in store.account_overview_snapshot("target", as_of=closing).coverage
        )
        assert store.connection.total_changes == 0


def test_known_statement_coverage_wins_over_uncertain_document_history(tmp_path):
    from .test_source_openings import DEFINITION as statement_definition
    from .test_source_openings import _variant

    path = tmp_path / "mixed.db"
    evidence = _profile(path)
    content = b"%PDF-synthetic-unknown-period"
    changed = _variant(evidence, content)
    changed = changed.model_copy(
        update={
            "payload": changed.payload.model_copy(
                update={
                    "start": changed.payload.start.model_copy(
                        update={"iso": None, "raw": None, "provenance": "unknown", "locations": ()}
                    )
                }
            )
        }
    )
    with ProfileStore.open(path) as store:
        store.import_source(content, statement_definition, changed, suffix=".pdf")
        section = changed.payload.accounts[0]
        store.bind_source_account(changed.source_sha256, section.source_identity, section.source_identity_form, "cash")
        snapshot = history(store)
        assert spans(snapshot, "uncertain_statement_history")
        assert not spans(snapshot, "uncertain_coverage")
        assert spans(snapshot) == [(date(2025, 12, 1), date(2026, 1, 1)), (date(2026, 2, 1), date(2026, 3, 1))]

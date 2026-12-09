"""Investment evidence has visible meaning without granting cash capacity."""

import json
from datetime import date

import pytest
from parsetrail.core.account_structured_activity import records
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.structured_import import parse_structured
from parsetrail.core.transactions import transaction_scope

from devtools.parser_engine_pilot.structured_fixtures import definition

from .qfx_account_helpers import source


def imported(store, content=None, *, owner="retirement", product="investment"):
    if owner not in {a.id for a in store.financial_accounts()}:
        store.add_financial_account(FinancialAccount(owner, owner, "asset", None, product_type=product))
    content = source() if content is None else content
    declaration = definition(".qfx")
    evidence = parse_structured(declaration, content, suffix=".qfx")
    store.import_source(content, declaration, evidence, suffix=".qfx")
    store.bind_source_account(evidence.source_sha256, "FAKE-RETIREMENT", "full", owner)
    return evidence


def test_original_navigation_skips_ambiguous_totals_including_invalid_duplicates(tmp_path):
    from parsetrail.core.evidence_reference import decode_source_allocation
    from parsetrail.core.original_navigation import OriginalNodeRequest

    content = source().replace(b"<TOTAL>200</TOTAL>", b"<TOTAL>200</TOTAL><TOTAL>bad</TOTAL>")
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store, content)
        page = store.account_activity_page("retirement", kinds=("investment_activity",))
        purchase = next(row for row in page.rows if "purchase" in row.description.lower())
        reference = purchase.references[0].structured_node_reference
        targets = store.transaction_original_targets((OriginalNodeRequest(decode_source_allocation(reference)),))
        assert len(targets.targets) == 1
        location = targets.targets[0].location
        assert content[location.start : location.end] == b"2"  # unique source units, not a disputed total
        assert "Source total: bad" in purchase.source_details


def test_original_navigation_without_unique_record_field_uses_whole_document(tmp_path):
    content = source().replace(b"</INVTRANLIST>", b"<UNKNOWN><NOTE>Fictional note</NOTE></UNKNOWN></INVTRANLIST>")
    with ProfileStore.create(tmp_path / "profile.db") as store:
        evidence = imported(store, content)
        page = store.account_activity_page("retirement", kinds=("investment_activity",))
        unknown = next(row for row in page.rows if row.description == "Unknown")
        assert unknown.references[0].structured_node_reference is None
        assert unknown.references[0].source_sha256 == evidence.source_sha256
        assert unknown.references[0].row_id is None
        assert unknown.debit_minor is None


def test_visible_activity_is_not_cash_or_a_portfolio_delta(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        evidence = imported(store)
        page = store.account_activity_page("retirement", kinds=("investment_activity",))
        assert page.total_count == 4
        assert {row.debit_minor for row in page.rows} == {None}
        outgoing = next(row for row in page.rows if "transfer out" in row.description.lower())
        assert outgoing.date == date(2025, 7, 28)
        assert "Units: 12.345" in outgoing.source_details
        assert "Settlement date: 2025-07-29" in outgoing.source_details
        assert outgoing.references[0].structured_node_reference
        assert all("No account-balance movement applied." in " ".join(row.source_details) for row in page.rows)
        observed = store.account_activity_page("retirement", kinds=("portfolio_observation",))
        assert observed.total_count == 1 and observed.rows[0].debit_minor == 0
        assert observed.rows[0].date == date(2026, 12, 7)
        snapshot = store.account_overview_snapshot("retirement", as_of=date(2026, 12, 8))
        assert snapshot.latest_activity_date == date(2025, 7, 28)
        assert snapshot.latest_observed[0].debit_minor == 0
        assert snapshot.latest_observed[0].date == date(2026, 12, 7)
        assert snapshot.reconstruction.debit_minor == 0
        assert store.account_overview_snapshot("retirement", as_of=date(2026, 12, 6)).latest_observed == ()
        assert (
            store.account_activity_page(
                "retirement", as_of=date(2026, 12, 6), kinds=("portfolio_observation",)
            ).total_count
            == 0
        )
        assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM DraftTransactions").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        history = store.account_history_snapshot(
            "retirement",
            start=date(2025, 7, 1),
            end=date(2026, 12, 9),
            as_of=date(2026, 12, 8),
        )
        assert not any(i.kind == "source_period" for i in history.intervals)
        point = next(s for s in history.series if s.series_id == "source_observed").points[0]
        from parsetrail.core.evidence_reference import decode_source_allocation
        from parsetrail.core.original_navigation import OriginalNodeRequest

        target = store.transaction_original_targets(
            (
                OriginalNodeRequest(
                    decode_source_allocation(
                        point.references[0].structured_node_reference,
                    )
                ),
            )
        ).targets[0]
        assert target.location.kind == "structured_span"
        assert evidence.source_sha256 == point.references[0].source_sha256
        content = source()
        assert content[target.location.start : target.location.end] == b"0.00"
        store.audit_profile()


@pytest.mark.parametrize(
    "replacement",
    [
        b"<INV401KBAL><PRETAX>0</PRETAX></INV401KBAL>",
        b"<INV401KBAL><TOTAL>0.001</TOTAL></INV401KBAL>",
        b"<INV401KBAL><TOTAL>not-money</TOTAL></INV401KBAL>",
        b"<INV401KBAL><TOTAL>0</TOTAL><TOTAL>oops</TOTAL></INV401KBAL>",
        b"<INV401KBAL><TOTAL>0</TOTAL><TOTAL>0</TOTAL></INV401KBAL>",
        b"<INV401KBAL><BALLIST><BAL><TOTAL>0</TOTAL></BAL></BALLIST></INV401KBAL>",
        b"<INV401KBAL><TOTAL>0</TOTAL><CORRECTACTION>REPLACE</CORRECTACTION></INV401KBAL>",
        b"<INV401KBAL><TOTAL>0</TOTAL><CURRENCY><CURRATE>2</CURRATE><CURSYM>EUR</CURSYM></CURRENCY></INV401KBAL>",
        b"<INV401KBAL><TOTAL>0</TOTAL><CURRENCY><CURRATE>bad</CURRATE><CURSYM>USD</CURSYM></CURRENCY></INV401KBAL>",
    ],
)
def test_only_unique_direct_exact_portfolio_total_is_an_observation(tmp_path, replacement):
    content = source().replace(b"<INV401KBAL><PRETAX>0</PRETAX><TOTAL>0.00</TOTAL></INV401KBAL>", replacement)
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store, content)
        assert store.account_overview_snapshot("retirement", as_of=date(2026, 12, 8)).latest_observed == ()
        assert store.account_closure_snapshot("retirement").zero_reference is None


@pytest.mark.parametrize("change", ["missing_date", "duplicate_date", "currency", "missing_currency", "product"])
def test_date_currency_and_product_are_explicit(tmp_path, change):
    content = source()
    if change == "missing_date":
        content = content.replace(b"<DTASOF>20261207000000</DTASOF>", b"")
    elif change == "duplicate_date":
        content = content.replace(
            b"<DTASOF>20261207000000</DTASOF>", b"<DTASOF>20261207000000</DTASOF><DTASOF>bad</DTASOF>"
        )
    elif change == "currency":
        content = content.replace(b"<CURDEF>USD</CURDEF>", b"<CURDEF>EUR</CURDEF>")
    elif change == "missing_currency":
        content = content.replace(b"<CURDEF>USD</CURDEF>", b"")
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store, content, product="checking" if change == "product" else "investment")
        assert store.account_overview_snapshot("retirement", as_of=date(2026, 12, 8)).latest_observed == ()
        assert store.account_closure_snapshot("retirement").zero_reference is None
        if change == "product":
            assert (
                store.account_activity_page(
                    "retirement", kinds=("investment_activity", "portfolio_observation")
                ).total_count
                == 0
            )


def test_routine_reader_is_scoped_cached_and_reads_no_originals(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store)
        queries = []
        store.connection.set_trace_callback(queries.append)
        with transaction_scope(store):
            first = records(store, json.dumps(("retirement",)))
            again = records(store, json.dumps(("retirement",)))
            assert first is again
        store.connection.set_trace_callback(None)
        selected = [q for q in queries if q.startswith("SELECT f.fact_id")]
        assert len(selected) == 1
        assert not any("SourceOriginals" in q for q in queries)


def test_nested_component_date_does_not_hide_response_dated_portfolio_zero(tmp_path):
    content = source().replace(
        b"<PRETAX>0</PRETAX><TOTAL>0.00</TOTAL>",
        b"<PRETAX>0</PRETAX><TOTAL>0.00</TOTAL><BALLIST><BAL><DTASOF>20261107000000</DTASOF></BAL></BALLIST>",
    )
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store, content)
        state = store.account_closure_snapshot("retirement")
        assert state.zero_reference.date == date(2026, 12, 7)
        assert state.last_evidence_date == date(2026, 12, 7)
        assert (
            store.account_activity_page(
                "retirement", kinds=("portfolio_observation",), as_of=date(2026, 12, 6)
            ).total_count
            == 0
        )


def test_future_portfolio_date_is_filtered_in_sql_not_revealed_after_paging(tmp_path):
    content = source().replace(b"20261207000000", b"20270107000000")
    # Nested component date makes the generic primary_date ambiguous; the
    # portfolio total still belongs exclusively to the response date.
    content = content.replace(
        b"<PRETAX>0</PRETAX>", b"<PRETAX>0</PRETAX><BALLIST><BAL><DTASOF>20261107000000</DTASOF></BAL></BALLIST>"
    )
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store, content)
        assert (
            store.account_activity_page(
                "retirement", as_of=date(2026, 12, 8), kinds=("portfolio_observation",)
            ).total_count
            == 0
        )
        assert store.account_overview_snapshot("retirement", as_of=date(2026, 12, 8)).latest_observed == ()
        assert store.account_closure_snapshot("retirement").zero_reference is None


def test_noninvestment_account_skips_structured_reader_entirely(tmp_path):
    with ProfileStore.create(tmp_path / "profile.db") as store:
        imported(store, product="checking")
        with transaction_scope(store):
            # Workspace scope already owns this index before calling the reader.
            assert store._financial_account_index()["retirement"].product_type == "checking"
            queries = []
            store.connection.set_trace_callback(queries.append)
            assert records(store, json.dumps(("retirement",))) == ()
            store.connection.set_trace_callback(None)
        assert queries == []

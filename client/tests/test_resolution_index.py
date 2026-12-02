"""Indexed resolution preserves the complete exhaustive candidate policy."""

from dataclasses import replace
from datetime import date
from types import SimpleNamespace

import parsetrail.core.pending_transfers as pending_module
import parsetrail.core.resolution as resolution
from parsetrail.core.preferences import Preferences
from parsetrail.core.resolution import ResolutionCandidate, ResolutionItem
from parsetrail.core.settlements import TransferMovement


class Store:
    def __init__(self, movements):
        self.movements = movements
        self.canonical_calls = []

    def _transfer_movements(self, _preferences, *, _resolution):
        return self.movements

    def canonical_account_id(self, identity):
        self.canonical_calls.append(identity)
        return "a" if identity == "a-alias" else identity

    def _source_overlap_basis(self):
        return "0" * 64


def item(identity, direction, amount, account, dates=("2026-01-03",), **kwargs):
    return ResolutionItem(
        identity,
        "loan",
        (identity,),
        "0" * 64,
        account,
        account,
        dates[0],
        amount,
        direction,
        "unmatched",
        "Initial Review",
        identity,
        source_dates=tuple((day, "observed") for day in dates),
        **kwargs,
    )


def movement(identity, amount, account, day="2026-01-04", *, allowed=True):
    return TransferMovement(
        identity,
        "0" * 64,
        account,
        account,
        "asset",
        day,
        "observed" if allowed else "assumed",
        allowed,
        amount,
        "Synthetic",
    )


def exhaustive(store, items, pending, gap):
    expected = []
    for outgoing in items:
        if outgoing.direction != "outgoing" or outgoing.status not in {"unmatched", "unposted"}:
            continue
        for incoming in items:
            if incoming.direction != "incoming" or incoming.status not in {"unmatched", "unposted"}:
                continue
            dates_out = outgoing.source_dates or ((outgoing.posting_date, outgoing.date_provenance),)
            dates_in = incoming.source_dates or ((incoming.posting_date, incoming.date_provenance),)
            day_gap = max(
                abs((date.fromisoformat(a) - date.fromisoformat(b)).days) for a, _ in dates_out for b, _ in dates_in
            )
            if (
                (
                    outgoing.kind == incoming.kind == "source"
                    and not {outgoing.row_ids[0], incoming.row_ids[0]} & pending
                )
                or store.canonical_account_id(outgoing.account_id) == store.canonical_account_id(incoming.account_id)
                or outgoing.gross_minor != incoming.gross_minor
                or (
                    outgoing.expected_destination_account_id is not None
                    and store.canonical_account_id(outgoing.expected_destination_account_id)
                    != store.canonical_account_id(incoming.account_id)
                )
                or day_gap > gap
            ):
                continue
            automatic = all(value.kind != "source" or value.row_ids[0] in pending for value in (outgoing, incoming))
            expected.append(
                ResolutionCandidate(
                    outgoing.id, incoming.id, day_gap, outgoing.posting_allowed and incoming.posting_allowed, automatic
                )
            )
    return tuple(expected)


def raw_item(value):
    """Independent input construction, before output distillation."""
    return ResolutionItem(
        "row:" + value.row_id,
        "source",
        (value.row_id,),
        value.source_sha256,
        value.account_id,
        value.account_name,
        value.posting_date,
        abs(value.amount_minor),
        "outgoing" if value.amount_minor < 0 else "incoming",
        "unposted",
        "",
        "",
        value.description,
        (),
        value.date_allowed,
        value.date_provenance,
        ((value.posting_date, value.date_provenance),),
    )


def test_index_matches_exhaustive_dates_aliases_expected_destinations_and_disabled_competitors(monkeypatch):
    posted = (
        item("out", "outgoing", 1000, "a"),
        item("bundled", "incoming", 1000, "b", ("2026-01-02", "2026-01-10")),
        item("same-account", "incoming", 1000, "a-alias"),
        item("expected", "outgoing", 2000, "a", expected_destination_account_id="b"),
        item("wrong-destination", "incoming", 2000, "c"),
        item("right-destination", "incoming", 2000, "b"),
        replace(item("withdrawn", "incoming", 1000, "c"), status="withdrawn"),
    )
    movements = (
        movement("raw-in", 1000, "c"),
        movement("disabled-in", 1000, "d", allowed=False),
        movement("raw-out", -1000, "a"),
        movement("amount-mismatch", 2001, "b"),
    )
    store = Store(movements)
    monkeypatch.setattr(resolution, "validate_history", lambda _store: (posted, ()))
    reviews = (SimpleNamespace(row_id="raw-in", action="pending", context_sha256="current"),)
    monkeypatch.setattr(pending_module, "read_history", lambda _store: reviews)
    monkeypatch.setattr(pending_module, "_context", lambda *_args: "current")
    result = resolution.snapshot(store, preferences=Preferences(), max_day_gap=7)
    actual_calls = tuple(store.canonical_calls)
    complete = posted + tuple(raw_item(value) for value in movements)
    expected = exhaustive(store, complete, {"raw-in"}, 7)
    assert result.candidates == expected
    endpoints = {identity for pair in expected for identity in (pair.outgoing_id, pair.incoming_id)}
    assert result.items == posted + tuple(value for value in complete[len(posted) :] if value.id in endpoints)
    assert "row:amount-mismatch" not in {value.id for value in result.items}
    assert "row:disabled-in" in {value.id for value in result.items}
    assert "withdrawn" in {value.id for value in result.items}
    assert any(not pair.posting_allowed for pair in result.candidates)
    assert ("out", "bundled") in {(pair.outgoing_id, pair.incoming_id) for pair in result.candidates}
    assert len(actual_calls) == len(set(actual_calls))
    raw_pairs = tuple(
        pair
        for pair in result.candidates
        if pair.outgoing_id.startswith("row:") and pair.incoming_id.startswith("row:")
    )
    assert raw_pairs and all(pair.incoming_id == "row:raw-in" and not pair.automatic for pair in raw_pairs)


def test_large_raw_only_archive_does_not_build_cartesian_date_pairs(monkeypatch):
    size = 500
    movements = tuple(
        movement(f"raw-{index}", -1000 if index % 2 else 1000, "a" if index % 2 else "b") for index in range(size)
    )
    store = Store(movements)
    monkeypatch.setattr(resolution, "validate_history", lambda _store: ((), ()))
    monkeypatch.setattr(pending_module, "read_history", lambda _store: ())
    calls = []

    class CountingDate:
        @staticmethod
        def fromisoformat(value):
            calls.append(value)
            return date.fromisoformat(value)

    monkeypatch.setattr(resolution, "date", CountingDate)
    result = resolution.snapshot(store, preferences=Preferences())
    assert result.candidates == () and result.items == ()
    assert len(calls) == size and len(store.canonical_calls) == 2

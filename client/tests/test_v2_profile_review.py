"""Profile review captures heterogeneous source choices in one atomic set."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.v2_ordinary_batch import (
    OrdinaryBatchCancelled,
    OrdinaryCategorySelection,
    OrdinaryTransferSelection,
)
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_review import ProfileReviewGroup, digest
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.core.v2_two_date_card_lines import parse_two_date_card

from devtools.parser_engine_pilot import test_two_date_card_lines as yamaha

from .test_v2_card_purchase_review import _chase_profile
from .test_v2_ordinary_batch import DEFINITION
from .test_v2_review_read_performance import _tamper
from .v2_institution_helpers import add_test_financial_account


def prepared(path):
    card = _chase_profile(path)
    with V2ProfileStore.open(path) as store:
        section = card.payload.accounts[0]
        store.bind_source_account(card.source_sha256, section.source_identity, section.source_identity_form, "card")
        add_test_financial_account(store, FinancialAccount("cash", "Cash", "asset", "synthetic"))
        evidence = []
        for day, amount in ((1, "-$4.01"), (3, "$0.00")):
            source = (
                "Date,Account,Description,Amount,ReportedBalance\n"
                f"10/{day:02d}/2026,Checking A,Coffee,{amount},Unavailable\n"
            ).encode()
            item = build_source_evidence(source, DEFINITION, suffix=".csv")
            store.import_source(source, DEFINITION, item, suffix=".csv")
            store.bind_source_account(item.source_sha256, "Checking A", "opaque", "cash")
            evidence.append(item)
    return card, evidence


def preview(store, card, evidence):
    frame = store.profile_review_snapshot(preferences=V2Preferences())
    groups = (
        ProfileReviewGroup(
            evidence[0].source_sha256,
            "cash",
            (OrdinaryCategorySelection(evidence[0].payload.rows[0].row_id, "expense:food", "expense"),),
        ),
        ProfileReviewGroup(
            card.source_sha256,
            "card",
            (
                OrdinaryCategorySelection(
                    card.payload.accounts[0].rows[0].row_id, "expense:food", "expense", date(2026, 3, 17)
                ),
            ),
        ),
        ProfileReviewGroup(
            evidence[1].source_sha256,
            "cash",
            (OrdinaryCategorySelection(evidence[1].payload.rows[0].row_id, "expense:food", "expense"),),
        ),
    )
    return store.preview_profile_review_batch(
        groups,
        reason="Initial Review",
        expected_basis_sha256=frame.basis_sha256,
        expected_profile_sha256=frame.profile_sha256,
        preferences=V2Preferences(),
    )


def counts(store):
    return tuple(
        store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in (
            "JournalEntries",
            "JournalAllocations",
            "ZeroAmountReviews",
            "PendingTransferReviews",
            "UnresolvedTransferLegs",
        )
    )


def test_snapshot_cross_kind_dates_readonly_and_atomic_save_retry(tmp_path):
    path = tmp_path / "global.db"
    card, cash = prepared(path)
    before = path.read_bytes()
    with V2ProfileStore.open(path, read_only=True) as store:
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        assert len(frame.rows) == 4 and all(item.pending for item in frame.rows)
        assert {item.kind for item in frame.rows} == {"cash", "card"}
        assert all(item.financial_account_id in {"card", "cash"} for item in frame.rows)
        assert {item.source_date for item in frame.rows} == {"2026-03-15", "2026-04-01", "2026-10-01", "2026-10-03"}
        result = preview(store, card, cash)
        assert counts(store) == (0, 0, 0, 0, 0)
        assert len(result.entries) == 2 and len(result.zero_reviews) == 1
        assert {entry.posting_date for entry in result.entries} == {date(2026, 10, 1), date(2026, 3, 17)}
    assert path.read_bytes() == before
    with V2ProfileStore.open(path) as store:
        saved = store.post_profile_review_batch(result)
        assert not saved.already_posted and counts(store) == (2, 2, 1, 0, 0)
        assert store.post_profile_review_batch(result).already_posted
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        assert sum(item.pending for item in frame.rows) == 1
        own = next(item for item in frame.rows if item.row_id == cash[0].payload.rows[0].row_id)
        assert own.status == "Posted: Food" and own.owner is None and not own.pending
        assert counts(store) == (2, 2, 1, 0, 0)
        assert store._source_read_evidence is None and store._transfer_verified_sources is None


@pytest.mark.parametrize("failure", ["insert", "cancel", "stale"])
def test_no_child_can_commit_separately(tmp_path, failure):
    path = tmp_path / "global.db"
    card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        proposed = preview(store, card, cash)
        if failure == "insert":
            store.connection.execute(
                "CREATE TEMP TRIGGER fail_second BEFORE INSERT ON JournalAllocations "
                "WHEN (SELECT count(*) FROM JournalAllocations)=1 BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        elif failure == "stale":
            store.add_category_account("expense:new", "New", "expense")
        expected = (
            sqlite3.IntegrityError
            if failure == "insert"
            else OrdinaryBatchCancelled
            if failure == "cancel"
            else ProfileFormatError
        )
        with pytest.raises(expected):
            store.post_profile_review_batch(
                proposed, cancelled=(lambda: counts(store)[0] > 0) if failure == "cancel" else None
            )
        assert counts(store) == (0, 0, 0, 0, 0)
        assert not store.connection.in_transaction and store._source_read_evidence is None


def test_duplicate_members_cloned_profile_and_tampered_child_refuse(tmp_path):
    path = tmp_path / "global.db"
    card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        proposed = preview(store, card, cash)
        changed = replace(proposed, children=proposed.children + proposed.children[:1])
        changed = replace(changed, preview_sha256=digest(changed))
        with pytest.raises(ProfileFormatError, match="selection_invalid"):
            store.post_profile_review_batch(changed)
        assert counts(store) == (0, 0, 0, 0, 0)
    copied = V2ProfileStore.snapshot_to(path, tmp_path / "copy.db")
    with V2ProfileStore.open(copied) as store:
        with pytest.raises(ProfileFormatError, match="profile_changed"):
            store.post_profile_review_batch(proposed)
        assert counts(store) == (0, 0, 0, 0, 0)


def test_cross_source_transfer_and_zero_effects_are_atomic_and_owned(tmp_path):
    path = tmp_path / "global.db"
    _card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        groups = (
            ProfileReviewGroup(
                cash[0].source_sha256, "cash", (OrdinaryTransferSelection(cash[0].payload.rows[0].row_id),)
            ),
            ProfileReviewGroup(
                cash[1].source_sha256,
                "cash",
                (OrdinaryCategorySelection(cash[1].payload.rows[0].row_id, "expense:food", "expense"),),
            ),
        )
        proposed = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        saved = store.post_profile_review_batch(proposed)
        assert len(saved.resolution_event_ids) == 1 and counts(store) == (1, 1, 1, 1, 1)
        assert store.post_profile_review_batch(proposed).already_posted
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        row = next(item for item in frame.rows if item.row_id == cash[0].payload.rows[0].row_id)
        assert not row.pending and row.owner is not None


def test_snapshot_verifies_each_source_once_and_next_read_detects_corruption(tmp_path, monkeypatch):
    path = tmp_path / "global.db"
    _card, cash = prepared(path)
    calls = []
    original = V2ProfileStore._verified_saved_import

    def record(source, row, observations):
        calls.append(source)
        return original(source, row, observations)

    monkeypatch.setattr(V2ProfileStore, "_verified_saved_import", staticmethod(record))
    with V2ProfileStore.open(path, read_only=True) as store:
        store.profile_review_snapshot(preferences=V2Preferences())
    assert len(calls) == 3 and len(set(calls)) == 3
    _tamper(
        path,
        cash[1].source_sha256,
        "Sources",
        "UPDATE Sources SET content=? WHERE sha256=?",
        lambda source: (b"changed", source),
    )
    with V2ProfileStore.open(path, read_only=True) as store:
        with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
            store.profile_review_snapshot(preferences=V2Preferences())
        assert store._transfer_verified_sources is None and not store.connection.in_transaction


@pytest.mark.parametrize("mutation", ["subset", "reordered", "recombined"])
def test_saved_retry_requires_the_complete_original_parent(tmp_path, mutation):
    path = tmp_path / "global.db"
    card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        original = preview(store, card, cash)
        store.post_profile_review_batch(original)
        children = original.children[:1] if mutation == "subset" else tuple(reversed(original.children))
        if mutation == "recombined":
            children = (original.children[0], original.children[2])
        changed = replace(original, children=children)
        changed = replace(changed, preview_sha256=digest(changed))
        with pytest.raises(ProfileFormatError, match="request_changed"):
            store.post_profile_review_batch(changed)
        assert counts(store) == (2, 2, 1, 0, 0)
        assert store.post_profile_review_batch(original).already_posted


def test_register_and_cash_share_atomic_set_with_their_independent_printed_dates(tmp_path):
    path = tmp_path / "mixed-register.db"
    _card, cash = prepared(path)
    register = parse_two_date_card(yamaha.DEFINITION, yamaha.lines())
    with V2ProfileStore.open(path) as store:
        store.import_source(b"%PDF-synthetic", yamaha.DEFINITION, register, suffix=".pdf")
        add_test_financial_account(store, FinancialAccount("register", "Register", "liability", "synthetic"))
        section = register.payload.accounts[0]
        store.bind_source_account(
            register.source_sha256, section.source_identity, section.source_identity_form, "register"
        )
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        rows = [item for item in frame.rows if item.kind == "register"]
        assert [(item.source_date, item.posting_date) for item in rows] == [
            ("2026-02-05", "2026-02-07"),
            ("2026-02-09", "2026-02-10"),
        ]
        groups = (
            ProfileReviewGroup(
                register.source_sha256,
                "register",
                (OrdinaryCategorySelection(rows[0].row_id, "expense:food", "expense"),),
            ),
            ProfileReviewGroup(
                cash[0].source_sha256,
                "cash",
                (OrdinaryCategorySelection(cash[0].payload.rows[0].row_id, "expense:food", "expense"),),
            ),
        )
        result = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        assert {entry.posting_date for entry in result.entries} == {date(2026, 2, 7), date(2026, 10, 1)}
        assert len(store.post_profile_review_batch(result).entry_keys) == 2


def test_preview_and_writer_verify_whole_archive_once_without_retaining_original_bytes(tmp_path, monkeypatch):
    path = tmp_path / "bounded-preview.db"
    _card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        calls = []
        verify = V2ProfileStore._verified_saved_import
        load = V2ProfileStore.load_import

        def record(source, row, observations):
            calls.append(source)
            return verify(source, row, observations)

        def bounded(self, *args, **kwargs):
            result = load(self, *args, **kwargs)
            if self._transfer_verified_sources is not None and self._source_read_evidence is not None:
                assert self._source_read_evidence == {}
            return result

        monkeypatch.setattr(V2ProfileStore, "_verified_saved_import", staticmethod(record))
        monkeypatch.setattr(V2ProfileStore, "load_import", bounded)

        def no_matching_graph(*_args, **_kwargs):
            raise AssertionError("Category-only review must not build transfer candidates")

        monkeypatch.setattr(V2ProfileStore, "_transfer_movements", no_matching_graph)
        groups = (
            ProfileReviewGroup(
                cash[0].source_sha256,
                "cash",
                (OrdinaryCategorySelection(cash[0].payload.rows[0].row_id, "expense:food", "expense"),),
            ),
        )
        result = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        assert len(calls) == len(set(calls)) == 3
        calls.clear()
        store.post_profile_review_batch(result)
        assert len(calls) == len(set(calls)) == 3
        assert store._source_read_evidence is None and store._transfer_verified_sources is None


@pytest.mark.parametrize("operation", ["preview", "post"])
def test_category_only_global_review_still_refuses_corrupt_unselected_sources(tmp_path, operation):
    path = tmp_path / "unselected-corrupt.db"
    card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        groups = (
            ProfileReviewGroup(
                cash[0].source_sha256,
                "cash",
                (OrdinaryCategorySelection(cash[0].payload.rows[0].row_id, "expense:food", "expense"),),
            ),
        )
        proposed = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
    _tamper(
        path,
        card.source_sha256,
        "Sources",
        "UPDATE Sources SET content=? WHERE sha256=?",
        lambda source: (b"changed", source),
    )
    with V2ProfileStore.open(path) as store:
        with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
            if operation == "preview":
                store.preview_profile_review_batch(
                    groups,
                    reason="Initial Review",
                    expected_basis_sha256=frame.basis_sha256,
                    expected_profile_sha256=frame.profile_sha256,
                    preferences=V2Preferences(),
                )
            else:
                store.post_profile_review_batch(proposed)
        assert counts(store) == (0, 0, 0, 0, 0)
        assert store._source_read_evidence is None and store._transfer_verified_sources is None

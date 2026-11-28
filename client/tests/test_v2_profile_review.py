"""Profile review captures heterogeneous source choices in one atomic set."""

import sqlite3
from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.v2_extraction_canonical import source_observation_reference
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
            (
                OrdinaryCategorySelection(
                    source_observation_reference(evidence[0], evidence[0].payload.rows[0].row_id),
                    "expense:food",
                    "expense",
                ),
            ),
        ),
        ProfileReviewGroup(
            card.source_sha256,
            "card",
            (
                OrdinaryCategorySelection(
                    source_observation_reference(card, card.payload.accounts[0].rows[0].row_id),
                    "expense:food",
                    "expense",
                    date(2026, 3, 17),
                ),
            ),
        ),
        ProfileReviewGroup(
            evidence[1].source_sha256,
            "cash",
            (
                OrdinaryCategorySelection(
                    source_observation_reference(evidence[1], evidence[1].payload.rows[0].row_id),
                    "expense:food",
                    "expense",
                ),
            ),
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
        own = next(
            item
            for item in frame.rows
            if item.row_id == source_observation_reference(cash[0], cash[0].payload.rows[0].row_id)
        )
        assert own.status == "Posted: Food" and own.owner is None and not own.pending
        assert counts(store) == (2, 2, 1, 0, 0)
        assert not getattr(store, "_source_read_evidence", None) and not hasattr(store, "_transfer_verified_sources")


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
                cash[0].source_sha256,
                "cash",
                (OrdinaryTransferSelection(source_observation_reference(cash[0], cash[0].payload.rows[0].row_id)),),
            ),
            ProfileReviewGroup(
                cash[1].source_sha256,
                "cash",
                (
                    OrdinaryCategorySelection(
                        source_observation_reference(cash[1], cash[1].payload.rows[0].row_id), "expense:food", "expense"
                    ),
                ),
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
        row = next(
            item
            for item in frame.rows
            if item.row_id == source_observation_reference(cash[0], cash[0].payload.rows[0].row_id)
        )
        assert not row.pending and row.owner is not None


def test_admission_verifies_sources_once_and_normal_reads_do_not_replay_evidence(tmp_path, monkeypatch):
    path = tmp_path / "global.db"
    _card, cash = prepared(path)
    calls = []
    original = V2ProfileStore._verified_saved_import

    def record(current, source, row, *args, **kwargs):
        calls.append(source)
        return original(current, source, row, *args, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "_verified_saved_import", record)
    with V2ProfileStore.open(path, read_only=True) as store:
        assert len(calls) == 3
        store.profile_review_snapshot(preferences=V2Preferences())
        store.profile_review_snapshot(preferences=V2Preferences())
    assert len(calls) == 3 and len(set(calls)) == 3
    _tamper(
        path,
        cash[1].source_sha256,
        "SourceOriginals",
        "UPDATE SourceOriginals SET content=? WHERE source_id=(SELECT id FROM Sources WHERE sha256=?)",
        lambda source: (b"changed", bytes.fromhex(source)),
    )
    with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
        V2ProfileStore.open(path, read_only=True)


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
                (
                    OrdinaryCategorySelection(
                        source_observation_reference(cash[0], cash[0].payload.rows[0].row_id), "expense:food", "expense"
                    ),
                ),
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


def test_preview_and_writer_use_only_admitted_sql_facts_without_archive_access(tmp_path, monkeypatch):
    path = tmp_path / "bounded-preview.db"
    _card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        calls = []
        verify = V2ProfileStore._verified_saved_import

        def record(current, source, row, *args, **kwargs):
            calls.append(source)
            return verify(current, source, row, *args, **kwargs)

        def bounded(_self, *_args, **_kwargs):
            raise AssertionError("Normal preflight must not read a full import")

        monkeypatch.setattr(V2ProfileStore, "_verified_saved_import", record)
        monkeypatch.setattr(V2ProfileStore, "load_import", bounded)

        def no_matching_graph(*_args, **_kwargs):
            raise AssertionError("Category-only review must not build transfer candidates")

        monkeypatch.setattr(V2ProfileStore, "_transfer_movements", no_matching_graph)
        groups = (
            ProfileReviewGroup(
                cash[0].source_sha256,
                "cash",
                (
                    OrdinaryCategorySelection(
                        source_observation_reference(cash[0], cash[0].payload.rows[0].row_id), "expense:food", "expense"
                    ),
                ),
            ),
        )
        result = store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        )
        assert not calls
        calls.clear()
        store.post_profile_review_batch(result)
        assert not calls
        assert not getattr(store, "_source_read_evidence", None) and not hasattr(store, "_transfer_verified_sources")


def test_admission_refuses_corrupt_unselected_source_after_category_preview(tmp_path):
    path = tmp_path / "unselected-corrupt.db"
    card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        groups = (
            ProfileReviewGroup(
                cash[0].source_sha256,
                "cash",
                (
                    OrdinaryCategorySelection(
                        source_observation_reference(cash[0], cash[0].payload.rows[0].row_id), "expense:food", "expense"
                    ),
                ),
            ),
        )
        assert store.preview_profile_review_batch(
            groups,
            reason="Initial Review",
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
            preferences=V2Preferences(),
        ).entries
    _tamper(
        path,
        card.source_sha256,
        "SourceOriginals",
        "UPDATE SourceOriginals SET content=? WHERE source_id=(SELECT id FROM Sources WHERE sha256=?)",
        lambda source: (b"changed", bytes.fromhex(source)),
    )
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
        V2ProfileStore.open(path)
    assert path.read_bytes() == before


def test_mixed_category_and_transfer_set_posts_exact_effects_and_retries(tmp_path):
    path = tmp_path / "mixed-purpose.db"
    card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        frame = store.profile_review_snapshot(preferences=V2Preferences())
        cash_row = cash[0].payload.rows[0]
        card_row = card.payload.accounts[0].rows[0]
        groups = (
            ProfileReviewGroup(
                cash[0].source_sha256,
                "cash",
                (OrdinaryTransferSelection(source_observation_reference(cash[0], cash_row.row_id)),),
            ),
            ProfileReviewGroup(
                card.source_sha256,
                "card",
                (
                    OrdinaryCategorySelection(
                        source_observation_reference(card, card_row.row_id),
                        "expense:food",
                        "expense",
                        date(2026, 3, 17),
                    ),
                ),
            ),
        )
        proposed = store.preview_profile_review_batch(
            groups,
            reason="Two distinct reviewed purposes",
            preferences=V2Preferences(),
            expected_basis_sha256=frame.basis_sha256,
            expected_profile_sha256=frame.profile_sha256,
        )
        saved = store.post_profile_review_batch(proposed)
        assert len(saved.entry_keys) == 2 and len(saved.resolution_event_ids) == 1
        assert counts(store) == (2, 2, 0, 1, 1)
        assert store.post_profile_review_batch(proposed).already_posted
        assert counts(store) == (2, 2, 0, 1, 1)
        current = store.profile_review_snapshot(preferences=V2Preferences())
        owner = next(
            item.owner for item in current.rows if item.row_id == source_observation_reference(cash[0], cash_row.row_id)
        )
        assert owner.owner_kind == "resolution" and owner.event_id == saved.resolution_event_ids[0]
        assert store._active_consumed() == {
            source_observation_reference(cash[0], cash_row.row_id): cash_row.amount.minor,
            source_observation_reference(card, card_row.row_id): card_row.amount.minor,
        }
        store.audit_profile()


def test_review_serialization_keeps_exact_request_hashes_and_receipt_payload(tmp_path):
    import hashlib
    import json
    from dataclasses import asdict

    from parsetrail.core.v2_command_serialization import command_payload
    from parsetrail.core.v2_ordinary_batch import preview_digest as ordinary_digest
    from parsetrail.core.v2_profile_review import _request_digest

    path = tmp_path / "canonical-review.db"
    card, cash = prepared(path)
    with V2ProfileStore.open(path) as store:
        proposed = preview(store, card, cash)
    copied = asdict(proposed)
    copied.pop("preview_sha256")
    assert (
        digest(proposed)
        == hashlib.sha256(json.dumps(["profile-review-1", copied], sort_keys=True, default=str).encode()).hexdigest()
    )
    groups = tuple(ProfileReviewGroup(child.source_sha256, child.kind, child.selections) for child in proposed.children)
    original_request = hashlib.sha256(
        json.dumps(
            [
                "profile-review-request-1",
                [asdict(group) for group in groups],
                proposed.basis_sha256,
                proposed.profile_sha256,
                asdict(proposed.preferences),
                proposed.reason,
            ],
            sort_keys=True,
            default=str,
        ).encode()
    ).hexdigest()
    assert (
        _request_digest(groups, proposed.basis_sha256, proposed.profile_sha256, proposed.preferences, proposed.reason)
        == original_request
        == proposed.request_sha256
    )
    for child in proposed.children:
        copied = asdict(child)
        copied.pop("preview_sha256")
        original = hashlib.sha256(
            json.dumps(
                ["ordinary-category-batch-1", copied], sort_keys=True, separators=(",", ":"), default=str
            ).encode()
        ).hexdigest()
        assert ordinary_digest(child) == original == child.preview_sha256
    assert command_payload(proposed) == json.loads(json.dumps(asdict(proposed), sort_keys=True, default=str))

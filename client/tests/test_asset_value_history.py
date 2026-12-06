"""Independent observations retain corrections without rewriting journals or source facts."""

import gzip
import hashlib
import json
import sqlite3
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from parsetrail.core import asset_acquisitions, schema_migrations
from parsetrail.core import ordinary_changes as changes
from parsetrail.core.asset_disposition_types import AssetEventRequest
from parsetrail.core.asset_values import observed_annualized_change
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.origination import value_history
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore

from .test_asset_acquisitions import preview as purchase_preview
from .test_asset_acquisitions import select as purchase_select
from .test_asset_events import current, gift, request_from, save
from .test_ordinary_batch import _profile


def create(path):
    store = ProfileStore.create(path)
    store.create_tangible_asset(
        FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"),
        value_date=date(2026, 4, 1),
        amount_minor=120001,
        annual_rate_basis_points=0,
        reason="Initial estimate",
    )
    return store


def command(store, action, root=None, **changes):
    point = store.preview_tangible_asset_value("watch", action=action, observation_id=root, **changes)
    kwargs = dict(
        changes,
        expected_profile_revision=point.history.profile_revision,
        expected_history_sha256=point.history.proof_sha256,
        request_id=str(uuid4()),
    )
    if action != "add":
        kwargs.update(expected_revision_id=point.expected_revision_id, expected_version=point.expected_version)
    return (getattr(store, f"{action}_tangible_asset_value"), "watch" if action == "add" else root, kwargs, point)


def apply(store, action, root=None, **changes):
    method, target, kwargs, _preview = command(store, action, root, **changes)
    return method(target, **kwargs)


def test_backward_correction_separate_same_day_ties_withdraw_retry_and_export(tmp_path):
    path = tmp_path / "history.db"
    with create(path) as store:
        original = tuple(store.connection.execute("SELECT * FROM TangibleAssetValues"))
        root = value_history(store)[0][0]
        later = apply(store, "add", value_date=date(2026, 4, 1), amount_minor=140003, reason="Second observation")
        assert store.tangible_asset_values(as_of=date(2026, 4, 1))[0].revision_id == later.replacement_revision_id
        method, target, kwargs, preview = command(
            store,
            "correct",
            root,
            value_date=date(2026, 3, 1),
            amount_minor=100007,
            annual_rate_basis_points=0,
            reason="Correct mistaken date",
        )
        assert preview.before.amount_minor == preview.after.amount_minor == 140003
        changed = method(target, **kwargs)
        assert method(target, **kwargs) == changed
        assert store.tangible_asset_values(as_of=date(2026, 3, 1))[0].amount_minor == 100007
        assert store.tangible_asset_values(as_of=date(2026, 4, 1))[0].amount_minor == 140003
        assert (
            tuple(store.connection.execute("SELECT * FROM TangibleAssetValues WHERE revision_id=?", (root,)))
            == original
        )
        assert len(store.tangible_asset_value_history("watch").observations) == 2
        apply(store, "withdraw", root, reason="Mistaken observation")
        assert store.tangible_asset_values(as_of=date(2026, 3, 1)) == ()
        apply(store, "withdraw", later.observation_id, reason="Withdraw second point")
        assert store.tangible_asset_values(as_of=date(2026, 4, 1)) == ()
        assert not store._active_journal_entries()
        export = store.reviewed_journal_export(start=date(2026, 1, 1), end=date(2027, 1, 1))
        assert len(export.tangible_asset_value_history) == 3
        assert all(item.status == "withdrawn" for item in export.tangible_asset_observations)
        assert len(export.tangible_asset_value_actions) == 4
        store.audit_profile()
    backup = tmp_path / "snapshot.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup, read_only=True) as store:
        store.audit_profile()
        assert len(store.tangible_asset_value_history("watch").actions) == 4


def test_stale_snapshot_target_hash_and_request_conflict_are_atomic(tmp_path):
    with create(tmp_path / "stale.db") as store:
        root = value_history(store)[0][0]
        method, target, kwargs, _ = command(
            store, "correct", root, value_date=date(2026, 3, 1), amount_minor=101, reason="Correction"
        )
        old = kwargs.copy()
        store.add_category_account("expense:other", "Other", "expense")
        before = store.connection.execute("SELECT * FROM TangibleAssetValues").fetchall()
        with pytest.raises(ProfileFormatError, match="history_stale"):
            method(target, **kwargs)
        assert store.connection.execute("SELECT * FROM TangibleAssetValues").fetchall() == before
        method, target, kwargs, _ = command(
            store, "correct", root, value_date=date(2026, 3, 1), amount_minor=101, reason="Correction"
        )
        with pytest.raises(ProfileFormatError, match="target_stale"):
            method(target, **dict(kwargs, expected_version="0" * 64))
        result = method(target, **kwargs)
        assert method(target, **kwargs) == result
        with pytest.raises(ProfileFormatError, match="request_conflict"):
            method(target, **dict(kwargs, amount_minor=102))
        with pytest.raises(ProfileFormatError, match="history_stale"):
            method(target, **old)
        store.audit_profile()


@pytest.mark.parametrize("cancel", [False, True])
def test_failed_acknowledgment_and_late_cancellation_roll_back_entire_chain(tmp_path, monkeypatch, cancel):
    with create(tmp_path / "rollback.db") as store:
        root = value_history(store)[0][0]
        before = schema_migrations._protected_rows(store.connection)
        method, target, kwargs, _ = command(
            store, "correct", root, value_date=date(2026, 2, 1), amount_minor=1, reason="Correction"
        )
        if cancel:
            checks = []

            def cancelled():
                checks.append(1)
                return len(checks) == 2

            kwargs["cancelled"] = cancelled
            expected = "cancelled"
        else:

            def fail(_store, _number):
                raise ProfileFormatError("synthetic_ack_failure")

            monkeypatch.setattr(asset_acquisitions, "acknowledge_value", fail)
            expected = "synthetic_ack"
        with pytest.raises(ProfileFormatError, match=expected):
            method(target, **kwargs)
        schema_migrations._verify_protected_rows(store.connection, before)
        assert store.tangible_asset_values(as_of=date(2026, 4, 1))[0].amount_minor == 120001


def test_gift_descendants_remain_excluded_through_replacement_and_withdrawal(tmp_path):
    with ProfileStore.create(tmp_path / "gift.db") as store:
        result = gift(store)
        event = current(store, result.event_id)
        root = event.gift_value_revision_id
        corrected = apply(
            store,
            "correct",
            root,
            value_date=date(2026, 1, 2),
            amount_minor=310007,
            annual_rate_basis_points=0,
            reason="Independent correction to gift estimate",
        )
        assert store.tangible_asset_values(as_of=date(2026, 1, 2))[0].amount_minor == 310007
        old_history = value_history(store)
        save(store, replace(request_from(event), gift_value_minor=410009, gift_value_date=date(2026, 1, 3)))
        assert store.tangible_asset_values(as_of=date(2026, 1, 2)) == ()
        assert not store.tangible_asset_value_history("watch").observations[0].eligible
        assert tuple(value_history(store)[: len(old_history)]) == old_history
        event = current(store, result.event_id)
        store.withdraw_asset_event(event.event_id, event.version, "Gift was incorrect")
        assert store.tangible_asset_values(as_of=date(2026, 1, 4)) == ()
        inspection = store.asset_disposition_values((("watch", date(2026, 1, 4)),))[0]
        assert inspection.estimated_minor is None
        # Another correction to the excluded chain cannot restore its eligibility.
        apply(
            store,
            "correct",
            root,
            value_date=date(2026, 1, 1),
            amount_minor=999,
            reason="Keep excluded correction history",
        )
        assert store.tangible_asset_values(as_of=date(2026, 1, 4)) == ()
        assert (
            store.tangible_asset_value_history("watch").observations[0].revisions[1].revision_id
            == corrected.replacement_revision_id
        )
        assert not store._active_journal_entries()
        store.audit_profile()


@pytest.mark.parametrize("supersede", [False, True])
def test_current_gift_reusing_corrected_head_keeps_root_eligible_until_replaced_or_withdrawn(tmp_path, supersede):
    with ProfileStore.create(tmp_path / "gift-reuses-corrected-head.db") as store:
        result = gift(store)
        event = current(store, result.event_id)
        root = event.gift_value_revision_id
        corrected = apply(
            store,
            "correct",
            root,
            value_date=date(2026, 1, 2),
            amount_minor=310007,
            annual_rate_basis_points=0,
            reason="Corrected gifted watch estimate",
        )
        original_points = store.connection.execute("SELECT * FROM TangibleAssetValues ORDER BY revision_id").fetchall()
        save(
            store,
            replace(
                request_from(event),
                gift_value_minor=310007,
                gift_value_date=date(2026, 1, 2),
                gift_annual_rate_basis_points=0,
                gift_value_reason="Corrected gifted watch estimate",
            ),
        )
        event = current(store, result.event_id)
        assert event.gift_value_revision_id == corrected.replacement_revision_id
        assert (
            store.connection.execute("SELECT * FROM TangibleAssetValues ORDER BY revision_id").fetchall()
            == original_points
        )
        assert store.tangible_asset_values(as_of=date(2026, 1, 2))[0].amount_minor == 310007
        assert store.asset_disposition_values((("watch", date(2026, 1, 2)),))[0].estimated_minor == 310007
        observation = store.tangible_asset_value_history("watch").observations[0]
        assert observation.observation_id == root and observation.eligible
        assert observation.revisions[-1].eligible
        if supersede:
            save(
                store,
                replace(
                    request_from(event),
                    gift_value_minor=410009,
                    gift_value_date=date(2026, 1, 3),
                    gift_value_reason="Replacement gift estimate",
                ),
            )
            event = current(store, result.event_id)
            assert store.tangible_asset_values(as_of=date(2026, 1, 2)) == ()
            assert store.tangible_asset_values(as_of=date(2026, 1, 3))[0].amount_minor == 410009
            assert not store.tangible_asset_value_history("watch").observations[0].eligible
        store.withdraw_asset_event(event.event_id, event.version, "Withdraw incorrect gift")
        assert store.tangible_asset_values(as_of=date(2026, 1, 4)) == ()
        assert not any(item.eligible for item in store.tangible_asset_value_history("watch").observations)
        assert store.asset_disposition_values((("watch", date(2026, 1, 4)),))[0].estimated_minor is None
        assert (
            store.connection.execute("SELECT * FROM TangibleAssetValues ORDER BY revision_id").fetchall()[:2]
            == original_points
        )
        assert not store._active_journal_entries()
        store.audit_profile()


def test_disposed_history_can_be_corrected_before_end_without_owning_again(tmp_path):
    with create(tmp_path / "disposed.db") as store:
        save(
            store,
            AssetEventRequest("theft", "Lost watch", date(2026, 5, 1), "No insurance", ("watch",), has_claim=False),
        )
        root = value_history(store)[0][0]
        before = tuple(store._active_journal_entries())
        method, target, kwargs, preview = command(
            store,
            "correct",
            root,
            value_date=date(2026, 3, 1),
            amount_minor=90003,
            annual_rate_basis_points=0,
            reason="Correct historical estimate",
        )
        assert preview.after is None and "ownership" in preview.qualification
        method(target, **kwargs)
        assert store.tangible_asset_values(as_of=date(2026, 5, 1)) == ()
        assert store.asset_disposition_values((("watch", date(2026, 5, 1)),))[0].estimated_minor == 90003
        with pytest.raises(ProfileFormatError, match="reconsideration"):
            command(store, "correct", root, value_date=date(2026, 5, 1), amount_minor=1, reason="After end")
        assert tuple(store._active_journal_entries()) == before
        store.audit_profile()


def test_comparison_decimal_bounds_and_no_implicit_policy_change(tmp_path):
    with create(tmp_path / "compare.db") as store:
        apply(store, "add", value_date=date(2027, 4, 1), amount_minor=132001, reason="Later observation")
        first, second = [item.revisions[-1] for item in store.tangible_asset_value_history("watch").observations]
        observed = observed_annualized_change(first, second)
        assert type(observed) is Decimal and Decimal(999) < observed < Decimal(1002)
        assert first.annual_rate_basis_points == 0 and second.annual_rate_basis_points is None
        assert observed_annualized_change(
            replace(first, amount_minor=1), replace(second, amount_minor=2**63 - 1, value_date=date(2026, 4, 2))
        ).is_finite()
        for changed in (
            replace(first, amount_minor=0),
            replace(first, eligible=False),
            replace(first, status="corrected"),
            replace(first, value_date=second.value_date),
            replace(first, amount_minor=True),
        ):
            with pytest.raises(ProfileFormatError, match="comparison_invalid"):
                observed_annualized_change(changed, second)


def test_backdated_correction_does_not_keep_later_return_acknowledgment(tmp_path):
    path = tmp_path / "return.db"
    evidence = _profile(path)
    row, refund = tuple(source_observation_reference(evidence, item.row_id) for item in evidence.payload.rows[:2])
    with ProfileStore.open(path) as store:
        store.post_ordinary_changes(purchase_preview(store, [purchase_select(row)]))
        purchase = store.acquisition_snapshot().acquisitions[0]
        store.post_ordinary_changes(
            purchase_preview(
                store,
                [
                    changes.OrdinaryChangeSelection(
                        refund, "classify", "asset_purchase_return", return_acquisition_id=purchase.acquisition_id
                    )
                ],
            )
        )
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=date(2026, 10, 3),
            amount_minor=0,
            annual_rate_basis_points=0,
            reason="Reviewed after return",
        )
        root = value_history(store)[0][0]
        assert not store.acquisition_snapshot().valuation_review_required
        preview = store.preview_tangible_asset_value(
            "tangible:watch",
            action="correct",
            observation_id=root,
            value_date=date(2026, 10, 1),
            amount_minor=401,
            annual_rate_basis_points=0,
            reason="Earlier observation",
            as_of=date(2026, 10, 3),
        )
        assert not preview.before_valuation_review_required and preview.after_valuation_review_required
        store.correct_tangible_asset_value(
            root,
            expected_revision_id=preview.expected_revision_id,
            expected_version=preview.expected_version,
            value_date=date(2026, 10, 1),
            amount_minor=401,
            annual_rate_basis_points=0,
            reason="Earlier observation",
            expected_profile_revision=preview.history.profile_revision,
            expected_history_sha256=preview.history.proof_sha256,
            request_id="backdate-return",
        )
        assert store.acquisition_snapshot().valuation_review_required == ("tangible:watch",)
        assert store.connection.execute("SELECT count(*) FROM AssetValueAcknowledgements").fetchone() == (1,)
        assert store.tangible_asset_values(as_of=date(2026, 9, 30)) == ()
        store.audit_profile()


@pytest.mark.parametrize("fail", [False, True])
def test_real_frozen44_migration_keeps_original_rows_hashes_and_verified_recovery(tmp_path, monkeypatch, fail):
    fixture = Path(__file__).with_name("fixtures") / "current_profile_0044_valuation_history.sql.gz"
    metadata = json.loads(fixture.with_name("current_profile_0044_valuation_history.metadata.json").read_text())
    content = gzip.decompress(fixture.read_bytes())
    assert hashlib.sha256(content).hexdigest() == metadata["sql_sha256"]
    path = tmp_path / "old44.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(content.decode())
        assert schema_migrations.inspect_revision(connection) == "v2_0044"
        assert schema_migrations.schema_fingerprint(connection) == metadata["schema_sha256"]
        protected = schema_migrations._protected_rows(connection)
    original = path.read_bytes()
    if fail:

        def refuse(_connection):
            raise RuntimeError("synthetic final refusal")

        monkeypatch.setattr(schema_migrations, "_before_commit", refuse)
        with pytest.raises(RuntimeError, match="synthetic"):
            schema_migrations.upgrade_profile(path)
        assert path.read_bytes() == original
        return
    assert schema_migrations.upgrade_profile(path) == schema_migrations.REVISIONS[-1].revision
    with ProfileStore.open(path) as store:
        schema_migrations._verify_protected_rows(store.connection, protected)
        assert not store.tangible_asset_value_history().actions
        assert store.tangible_asset_value_history().observations
        store.audit_profile()
    backup = tmp_path / "recovered.db"
    ProfileStore.snapshot_to(path, backup)
    with ProfileStore.open(backup, read_only=True) as store:
        schema_migrations._verify_protected_rows(store.connection, protected)
        store.audit_profile()

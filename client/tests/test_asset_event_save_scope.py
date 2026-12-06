"""Receipt confirmation validates selected transfer intent without replaying unrelated history."""

from datetime import date

import pytest
from parsetrail.core import asset_dispositions, pending_transfers
from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.transactions import transaction_scope

from .institution_helpers import add_test_financial_account
from .test_ordinary_batch import DEFINITION, _profile
from .test_pending_transfers import designate
from .test_transaction_store import _tamper


def history(store, **kwargs):
    with transaction_scope(store):
        return pending_transfers.read_history(store, **kwargs)


def request(*receipts):
    return AssetEventRequest(
        "theft",
        "Insured loss",
        date(2026, 10, 2),
        "Reviewed actual compensation",
        receipts=tuple(AssetReceiptSelection("bank", row) for row in receipts),
        has_claim=True,
    )


def counts(store):
    return tuple(
        store.connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        for table in (
            "JournalEntries",
            "JournalAllocations",
            "JournalRetirements",
            "PendingTransferReviews",
            "AssetEventRevisions",
            "AssetEventMutationReceipts",
            "DraftVersions",
        )
    )


@pytest.mark.parametrize("state", ["unposted", "pending", "withdrawn", "reviewed"])
def test_receipt_release_preserves_latest_intent_and_exact_money(tmp_path, state):
    path = tmp_path / "receipt.db"
    evidence = _profile(path)
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        original = None
        if state in {"pending", "withdrawn"}:
            prior = designate(store, receipt)
            if state == "withdrawn":
                store.withdraw_pending_transfer(
                    receipt,
                    expected_revision_id=prior.revision_id,
                    expected_basis_sha256=store.pending_transfer_snapshot().basis_sha256,
                    reason="Receipt is compensation",
                )
        if state == "reviewed":
            original = store.post_reviewed_cash_category(receipt, "income:pay", reason="Earlier income review")
        preview = store.preview_asset_event(request(receipt))
        saved = store.confirm_asset_event(preview)
        assert not saved.already_saved
        before_retry = counts(store)
        assert store.confirm_asset_event(preview).already_saved
        assert counts(store) == before_retry
        assert store._active_consumed()[receipt] == 401
        event = store.asset_events_snapshot(event_id=saved.event_id).events[0]
        journal = next(e for e in store._active_journal_entries() if e.key == event.receipts[0].entry_key)
        assert journal.posting_date == date(2026, 10, 3)
        assert [(p.account_id, p.amount_minor) for p in journal.postings] == [
            ("cash", 401),
            ("internal:insurance-recovery:USD", -401),
        ]
        saved_history = history(store, row_ids=frozenset({receipt}))
        assert [part.action for part in saved_history] == (
            ["pending", "withdrawn"] if state in {"pending", "withdrawn"} else []
        )
        if original:
            assert original in store._inactive_journal_keys()
        store.audit_profile()


def test_mixed_receipt_release_rolls_back_pending_retirement_and_journals(tmp_path, monkeypatch):
    path = tmp_path / "mixed.db"
    evidence = _profile(path)
    first, second = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[1:])
    with ProfileStore.open(path) as store:
        designate(store, first)
        original = store.post_reviewed_cash_category(second, "income:pay", reason="Earlier income")
        preview = store.preview_asset_event(request(first, second))
        before = counts(store)
        real_validate = asset_dispositions.validate

        def fail_final(_store):
            raise RuntimeError("Synthetic final validation failure")

        monkeypatch.setattr(asset_dispositions, "validate", fail_final)
        with pytest.raises(RuntimeError, match="Synthetic final"):
            store.confirm_asset_event(preview)
        assert counts(store) == before
        assert not store.connection.in_transaction
        assert history(store, row_ids=frozenset({first}))[-1].action == "pending"
        assert original not in store._inactive_journal_keys()
        assert store._active_consumed().get(first, 0) == 0
        assert store._active_consumed()[second] == 999
        monkeypatch.setattr(asset_dispositions, "validate", real_validate)
        store.confirm_asset_event(preview)
        assert store._active_consumed() == {first: 401, second: 999}
        assert original in store._inactive_journal_keys()
        assert history(store, row_ids=frozenset({first}))[-1].action == "withdrawn"
        store.audit_profile()


def test_receipt_preview_stale_after_new_pending_intent_refuses_without_writes(tmp_path):
    path = tmp_path / "stale.db"
    evidence = _profile(path)
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        preview = store.preview_asset_event(request(receipt))
        designate(store, receipt)
        before = counts(store)
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_asset_event(preview)
        assert counts(store) == before
        assert store._active_consumed() == {}


def test_selected_receipt_validates_older_revisions_before_release(tmp_path):
    path = tmp_path / "corrupt-history.db"
    evidence = _profile(path)
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        first = designate(store, receipt)
        store.withdraw_pending_transfer(
            receipt,
            expected_revision_id=first.revision_id,
            expected_basis_sha256=store.pending_transfer_snapshot().basis_sha256,
            reason="Reconsidered source",
        )
        designate(store, receipt, "Reviewed source again")
        _tamper(
            store.connection,
            "PendingTransferReviews",
            "UPDATE PendingTransferReviews SET reason=? WHERE revision_id=?",
            ("Changed historical note without its proof", first.revision_id),
        )
        preview = store.preview_asset_event(request(receipt))
        before = counts(store)
        with pytest.raises(ProfileFormatError, match="pending_transfer_history_integrity"):
            store.confirm_asset_event(preview)
        assert counts(store) == before
        assert store._active_consumed() == {}
        assert not store.connection.in_transaction


def test_receipt_save_validation_does_not_grow_with_unrelated_pending_history(tmp_path, monkeypatch):
    measurements = []
    for size in (1, 40):
        path = tmp_path / f"scale-{size}.db"
        raw = b"Date,Account,Description,Amount,ReportedBalance\n"
        raw += b"10/03/2026,Checking A,Compensation,$4.01,Unavailable\n"
        raw += b"".join(
            f"10/01/2026,Checking A,Unrelated transfer {index},-$1.01,Unavailable\n".encode() for index in range(size)
        )
        evidence = build_source_evidence(raw, DEFINITION, suffix=".csv")
        identities = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows)
        with ProfileStore.create(path) as store:
            store.import_source(raw, DEFINITION, evidence, suffix=".csv")
            add_test_financial_account(store, FinancialAccount("cash", "Checking", "asset", "synthetic"))
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
            for identity in identities:
                designate(store, identity)
            assert len(history(store)) == size + 1
            preview = store.preview_asset_event(request(identities[0]))
            validated, queries, inventories = [], [], []
            real_validate = store._validate_transfer_movements_source
            real_inventory = store._transaction_source_inventory

            def validate(movements, *, _validated=validated, _validate=real_validate, **kwargs):
                _validated.extend(part.row_id for part in movements)
                return _validate(movements, **kwargs)

            def inventory(_inventories=inventories, _inventory=real_inventory):
                _inventories.append(True)
                return _inventory()

            with monkeypatch.context() as patch:
                patch.setattr(store, "_validate_transfer_movements_source", validate)
                patch.setattr(store, "_transaction_source_inventory", inventory)
                store.connection.set_trace_callback(lambda sql, queries=queries: queries.append(sql.split(None, 1)[0]))
                try:
                    store.confirm_asset_event(preview)
                finally:
                    store.connection.set_trace_callback(None)
            assert validated and set(validated) == {identities[0]}
            assert store._active_consumed() == {identities[0]: 401}
            latest = {part.row_id: part for part in history(store)}
            assert latest[identities[0]].action == "withdrawn"
            assert all(latest[row].action == "pending" for row in identities[1:])
            measurements.append((len(validated), queries.count("SELECT"), len(inventories)))
    assert measurements[1] == measurements[0]

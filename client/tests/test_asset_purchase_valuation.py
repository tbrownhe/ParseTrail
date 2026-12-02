"""Initial independent values share the exact purchase review transaction."""

import sqlite3
from dataclasses import replace
from datetime import date, datetime

import pytest
from parsetrail.core import ordinary_changes as changes
from parsetrail.core.command_serialization import command_payload
from parsetrail.core.compact_receipts import _FIELDS as RECEIPT_TABLES
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_batch import OrdinaryBatchCancelled
from parsetrail.core.ordinary_change_receipts import validate_receipt_effects
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore, _decode_journal
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.transactions import transaction_scope

from .institution_helpers import add_test_financial_account
from .receipt_fixture_helpers import checked_receipt
from .test_asset_acquisitions import preview, select
from .test_ordinary_batch import DEFINITION, SOURCE, _profile
from .test_review_read_performance import _tamper

VALUE = changes.NewAssetValuation(date(2026, 11, 17), 12345, -125, "Independent current estimate")
TABLES = (
    "Accounts",
    "TangibleAssetValues",
    "AssetValueAcknowledgements",
    "AssetAcquisitions",
    "JournalEntries",
    "JournalAllocations",
    "JournalCorrections",
    "JournalRetirements",
    "SourceInterpretationActions",
    "CompactPostingReceipts",
    *RECEIPT_TABLES,
)


def _state(store):
    return store.profile_revision(), tuple(
        tuple(store.connection.execute(f"SELECT * FROM {table}")) for table in TABLES
    )


def _selection(evidence, value=VALUE):
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    return replace(select(row), new_asset_valuation=value)


def _two_outlays(path):
    source = SOURCE.replace(b"Refund,$4.01", b"Second item,-$9.99")
    evidence = build_source_evidence(source, DEFINITION, suffix=".csv")
    with ProfileStore.create(path) as store:
        store.import_source(source, DEFINITION, evidence, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash", "Synthetic checking", "asset", "synthetic"))
        store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
    return evidence


def _proof(store, draft, result):
    payload = command_payload(result)
    payload.pop("already_saved")
    with transaction_scope(store):
        validate_receipt_effects(store.connection, command_payload(draft), payload, _decode_journal)
    return payload


@pytest.mark.parametrize("rate", [None, 0, -125, 275, -10000, 100000])
def test_exact_independent_value_is_atomic_and_retry_reopen_preserve_one_point(tmp_path, rate):
    path = tmp_path / "purchase.db"
    evidence = _profile(path)
    proposal = replace(VALUE, annual_rate_basis_points=rate)
    selection = _selection(evidence, proposal)
    with ProfileStore.open(path) as store:
        before = _state(store)
        draft = preview(store, [selection])
        assert _state(store) == before
        assert draft.effects[0].selection.new_asset_valuation == proposal
        assert draft.effects[0].accounting_date == date(2026, 10, 1)
        result = store.post_ordinary_changes(draft)
        assert len(result.asset_value_revision_ids) == 1
        saved = store.tangible_asset_values(as_of=proposal.value_date)[0]
        assert (saved.revision_id, saved.account_id, saved.value_date, saved.amount_minor) == (
            result.asset_value_revision_ids[0],
            "tangible:watch",
            date(2026, 11, 17),
            12345,
        )
        assert saved.annual_rate_basis_points == rate and saved.reason == proposal.reason
        assert saved.estimated_minor == 12345
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 401
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 401
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
        after = _state(store)
        assert store.post_ordinary_changes(draft).already_saved
        assert _state(store) == after
        _proof(store, draft, result)
        store.audit_profile()
    with ProfileStore.open(path) as store:
        assert store.post_ordinary_changes(draft).already_saved
        assert store.tangible_asset_values(as_of=proposal.value_date)[0] == saved
        assert store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone() == (1,)


@pytest.mark.parametrize("reference_only", [False, True])
def test_shared_draft_has_one_account_one_value_and_two_exact_purchases(tmp_path, reference_only):
    path = tmp_path / "shared.db"
    evidence = _two_outlays(path)
    first = _selection(evidence)
    second = replace(first, row_id=source_observation_reference(evidence, evidence.payload.rows[1].row_id))
    if reference_only:
        second = replace(second, new_asset_name=None, new_asset_valuation=None)
    with ProfileStore.open(path) as store:
        draft = preview(store, [first, second])
        result = store.post_ordinary_changes(draft)
        assert len(result.asset_value_revision_ids) == 1 and len(result.entry_keys) == 2
        assert len(store.tangible_asset_values(as_of=VALUE.value_date)) == 1
        assert len([a for a in store.financial_accounts() if a.product_type == "tangible_asset"]) == 1
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 1400
        assert store._active_consumed() == {first.row_id: -401, second.row_id: -999}
        assert store.post_ordinary_changes(draft).already_saved
        store.audit_profile()


@pytest.mark.parametrize("difference", ["omitted", "amount", "rate", "date", "reason", "name"])
def test_conflicting_named_draft_proposals_are_refused_before_writes(tmp_path, difference):
    path = tmp_path / "conflict.db"
    evidence = _two_outlays(path)
    first = _selection(evidence)
    second = replace(first, row_id=source_observation_reference(evidence, evidence.payload.rows[1].row_id))
    altered = {
        "omitted": None,
        "amount": replace(VALUE, amount_minor=12346),
        "rate": replace(VALUE, annual_rate_basis_points=None),
        "date": replace(VALUE, value_date=date(2026, 11, 18)),
        "reason": replace(VALUE, reason="Other estimate"),
        "name": VALUE,
    }[difference]
    second = replace(second, new_asset_valuation=altered, new_asset_name="Other" if difference == "name" else "Watch")
    with ProfileStore.open(path) as store:
        before = _state(store)
        for selections in ([first, second], [second, first]):
            with pytest.raises(ProfileFormatError, match="new_asset_conflict"):
                preview(store, selections)
        assert _state(store) == before


@pytest.mark.parametrize(
    "field,value",
    [
        ("value_date", "2026-11-17"),
        ("value_date", datetime(2026, 11, 17)),
        ("amount_minor", None),
        ("amount_minor", True),
        ("amount_minor", -1),
        ("amount_minor", 2**63),
        ("amount_minor", 1.0),
        ("annual_rate_basis_points", True),
        ("annual_rate_basis_points", -10001),
        ("annual_rate_basis_points", 100001),
        ("annual_rate_basis_points", 0.5),
        ("reason", ""),
        ("reason", " "),
        ("reason", "x" * 501),
        ("reason", None),
    ],
)
def test_malformed_value_proposals_are_refused_before_dml(tmp_path, field, value):
    path = tmp_path / "invalid.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        before = _state(store)
        with pytest.raises(ProfileFormatError):
            preview(store, [_selection(evidence, replace(VALUE, **{field: value}))])
        assert _state(store) == before


@pytest.mark.parametrize("kind", ["dict", "existing", "expense", "transfer", "return", "needs_review"])
def test_value_proposal_cannot_leak_into_other_review_actions(tmp_path, kind):
    path = tmp_path / "wrong-action.db"
    evidence = _profile(path)
    selection = _selection(evidence)
    if kind == "dict":
        selection = replace(selection, new_asset_valuation=command_payload(VALUE))
    elif kind == "existing":
        selection = replace(selection, new_asset_name=None)
    elif kind == "needs_review":
        selection = replace(selection, action="needs_review", purpose=None)
    else:
        selection = replace(selection, purpose={"return": "asset_purchase_return"}.get(kind, kind))
    with ProfileStore.open(path) as store:
        before = _state(store)
        with pytest.raises(ProfileFormatError, match="selection_invalid"):
            preview(store, [selection])
        assert _state(store) == before


@pytest.mark.parametrize("amount", [0, 2**63 - 1])
def test_value_amount_endpoints_remain_exact(tmp_path, amount):
    path = tmp_path / "endpoint.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        proposal = replace(VALUE, amount_minor=amount, annual_rate_basis_points=0)
        result = store.post_ordinary_changes(preview(store, [_selection(evidence, proposal)]))
        assert result.asset_value_revision_ids
        assert store.tangible_asset_values(as_of=VALUE.value_date)[0].amount_minor == amount


@pytest.mark.parametrize("failure", ["stale", "value", "journal", "receipt", "cancel", "unexpected"])
def test_failed_set_rolls_back_accounts_values_purchases_journals_and_receipt(tmp_path, failure):
    path = tmp_path / "rollback.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        draft = preview(store, [_selection(evidence)])
        if failure == "stale":
            store.rename_category_account("expense:food", "Later rename")
        before = _state(store)
        if failure in {"value", "journal", "receipt"}:
            table = {
                "value": "TangibleAssetValues",
                "journal": "JournalAllocations",
                "receipt": "CompactPostingReceipts",
            }[failure]
            store.connection.execute(
                f"CREATE TEMP TRIGGER injected BEFORE INSERT ON {table} BEGIN SELECT RAISE(ABORT,'injected'); END"
            )
        elif failure == "unexpected":
            store.connection.execute(
                "CREATE TEMP TRIGGER injected AFTER INSERT ON TangibleAssetValues "
                "BEGIN UPDATE Accounts SET name='Unexpected' WHERE key='expense:food'; END"
            )
        expected = (
            sqlite3.IntegrityError
            if failure in {"value", "journal", "receipt"}
            else (OrdinaryBatchCancelled if failure == "cancel" else ProfileFormatError)
        )
        cancelled = (
            (lambda: bool(store.connection.execute("SELECT 1 FROM TangibleAssetValues").fetchone()))
            if failure == "cancel"
            else None
        )
        with pytest.raises(expected):
            store.post_ordinary_changes(draft, cancelled=cancelled)
        assert _state(store) == before and not store.connection.in_transaction
        assert store._active_consumed() == {}


def test_later_estimate_and_purchase_retirement_preserve_initial_historical_receipt(tmp_path):
    path = tmp_path / "history.db"
    evidence = _profile(path)
    selection = _selection(evidence)
    with ProfileStore.open(path) as store:
        draft = preview(store, [selection])
        result = store.post_ordinary_changes(draft)
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=VALUE.value_date,
            amount_minor=8000,
            annual_rate_basis_points=250,
            reason="Later estimate",
        )
        assert store.post_ordinary_changes(draft).already_saved
        _proof(store, draft, result)
        store.post_ordinary_changes(
            preview(
                store,
                [
                    changes.OrdinaryChangeSelection(
                        selection.row_id, "needs_review", expected_entry_key=result.entry_keys[-1]
                    )
                ],
            )
        )
        _proof(store, draft, result)
        with pytest.raises(ProfileFormatError, match="retry_changed"):
            store.post_ordinary_changes(draft)
        assert store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone() == (2,)
        assert store._active_consumed() == {}
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as store:
        assert store.acquisition_snapshot().acquisitions[0].status == "retired"


@pytest.mark.parametrize("change", ["missing_id", "wrong_id", "amount", "rate", "date", "reason", "destination"])
def test_independent_receipt_proof_refuses_changed_value_metadata(tmp_path, change):
    path = tmp_path / "receipt.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        draft = preview(store, [_selection(evidence)])
        result = store.post_ordinary_changes(draft)
        receipt = _proof(store, draft, result)
        payload = command_payload(draft)
        if change == "missing_id":
            receipt.pop("asset_value_revision_ids")
        elif change == "wrong_id":
            receipt["asset_value_revision_ids"] = [999]
        elif change == "destination":
            payload["effects"][0]["selection"]["asset_account_id"] = "cash"
        else:
            field, value = {
                "amount": ("amount_minor", 12346),
                "rate": ("annual_rate_basis_points", -126),
                "date": ("value_date", "2026-11-18"),
                "reason": ("reason", "Altered"),
            }[change]
            payload["effects"][0]["selection"]["new_asset_valuation"][field] = value
        with pytest.raises(ProfileFormatError, match="receipt_effects_changed"):
            with transaction_scope(store):
                validate_receipt_effects(store.connection, payload, receipt, _decode_journal)


def test_independent_receipt_reader_verifies_saved_point_digest(tmp_path):
    path = tmp_path / "bad-digest.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        draft = preview(store, [_selection(evidence)])
        result = store.post_ordinary_changes(draft)
        receipt = _proof(store, draft, result)
    _tamper(
        path,
        None,
        "TangibleAssetValues",
        "UPDATE TangibleAssetValues SET record_sha256=?",
        lambda _ignored: (bytes(32),),
    )
    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        with pytest.raises(ProfileFormatError, match="receipt_effects_changed"):
            validate_receipt_effects(connection, command_payload(draft), receipt, _decode_journal)


def test_later_identical_value_cannot_replace_initial_revision_in_receipt(tmp_path):
    path = tmp_path / "away-and-back.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        draft = preview(store, [_selection(evidence)])
        result = store.post_ordinary_changes(draft)
        store.set_tangible_asset_value(
            "tangible:watch", value_date=VALUE.value_date, amount_minor=1, reason="Intervening estimate"
        )
        later = store.set_tangible_asset_value(
            "tangible:watch",
            value_date=VALUE.value_date,
            amount_minor=VALUE.amount_minor,
            annual_rate_basis_points=VALUE.annual_rate_basis_points,
            reason=VALUE.reason,
        )
        receipt = _proof(store, draft, result)
        assert later.revision_id != result.asset_value_revision_ids[0]
        receipt["asset_value_revision_ids"] = [later.revision_id]
        with pytest.raises(ProfileFormatError, match="receipt_effects_changed"):
            with transaction_scope(store):
                validate_receipt_effects(store.connection, command_payload(draft), receipt, _decode_journal)
        before = _state(store)
        assert store.post_ordinary_changes(draft).already_saved
        assert _state(store) == before


def test_default_none_preserves_previous_request_and_result_shapes(tmp_path):
    path = tmp_path / "old-shape.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        draft = preview(store, [_selection(evidence, None)])
        payload = command_payload(draft)
        assert payload["effects"][0]["selection"] == {
            "row_id": _selection(evidence, None).row_id,
            "action": "classify",
            "purpose": "asset_purchase",
            "category_id": None,
            "expected_entry_key": None,
            "accounting_date": None,
            "asset_account_id": "tangible:watch",
            "new_asset_name": "Watch",
        }
        result = store.post_ordinary_changes(draft)
        receipt = _proof(store, draft, result)
        assert set(receipt) == {
            "row_ids",
            "entry_keys",
            "pending_transfer_revision_ids",
            "zero_review_revision_ids",
            "source_interpretation_action_ids",
        }
        saved, _saved_result = checked_receipt(store.connection)
        assert saved == payload
        store.audit_profile()


def test_existing_value_editor_deduplicates_the_initial_point(tmp_path):
    path = tmp_path / "shared-value-contract.db"
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        result = store.post_ordinary_changes(preview(store, [_selection(evidence)]))
        before = _state(store)
        point = store.set_tangible_asset_value(
            "tangible:watch",
            value_date=VALUE.value_date,
            amount_minor=VALUE.amount_minor,
            annual_rate_basis_points=VALUE.annual_rate_basis_points,
            reason=VALUE.reason,
        )
        assert point.revision_id == result.asset_value_revision_ids[0]
        assert _state(store) == before


def test_initial_value_apply_and_receipt_reads_stay_bounded_for_one_and_twenty_assets(tmp_path):
    counts = []
    for count in (1, 20):
        path = tmp_path / f"batch-{count}.db"
        source = (
            "Date,Account,Description,Amount,ReportedBalance\n"
            + "".join(f"10/01/2026,Checking A,Item {index},-$4.01,Unavailable\n" for index in range(count))
        ).encode()
        evidence = build_source_evidence(source, DEFINITION, suffix=".csv")
        with ProfileStore.create(path) as store:
            store.import_source(source, DEFINITION, evidence, suffix=".csv")
            add_test_financial_account(store, FinancialAccount("cash", "Synthetic checking", "asset", "synthetic"))
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "cash")
            selections = [
                replace(
                    select(
                        source_observation_reference(evidence, row.row_id),
                        asset=f"tangible:item-{index}",
                        name=f"Item {index}",
                    ),
                    new_asset_valuation=VALUE,
                )
                for index, row in enumerate(evidence.payload.rows)
            ]
            draft = preview(store, selections)
            queries = []
            store.connection.set_trace_callback(queries.append)
            try:
                result = store.post_ordinary_changes(draft)
            finally:
                store.connection.set_trace_callback(None)
            apply_reads = [
                q for q in queries if q.lstrip().upper().startswith(("SELECT", "WITH")) and "TangibleAssetValues" in q
            ]
            queries = []
            store.connection.set_trace_callback(queries.append)
            try:
                _proof(store, draft, result)
            finally:
                store.connection.set_trace_callback(None)
            proof_reads = [q for q in queries if q.lstrip().upper().startswith(("SELECT", "WITH"))]
            counts.append((len(apply_reads), len(proof_reads)))
            print(f"initial values {count}: apply value SELECTs={len(apply_reads)}, receipt SELECTs={len(proof_reads)}")
            assert len(result.asset_value_revision_ids) == count
            assert store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone() == (count,)
            assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 401
            store.audit_profile()
    assert counts[0] == counts[1]
    assert counts[0][0] <= 8 and counts[0][1] <= 30

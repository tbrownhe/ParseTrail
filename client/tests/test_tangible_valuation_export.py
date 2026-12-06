"""Frozen exports distinguish retained value revisions from active observations."""

from datetime import date

from openpyxl import load_workbook
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.report_export import write_reviewed_journal_workbook


def _guards(snapshot, request):
    return {
        "expected_profile_revision": snapshot.profile_revision,
        "expected_history_sha256": snapshot.proof_sha256,
        "request_id": request,
    }


def test_frozen_value_export_retains_originals_corrections_withdrawals_and_exact_amounts(tmp_path):
    profile = tmp_path / "profile.db"
    with ProfileStore.create(profile) as store:
        store.add_financial_account(FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"))
        first = store.set_tangible_asset_value(
            "watch",
            value_date=date(2026, 11, 30),
            amount_minor=2**53 + 1,
            annual_rate_basis_points=-1000,
            reason="=Original misdated observation",
        )
        history = store.tangible_asset_value_history("watch")
        observation = history.observations[0]
        correction = store.correct_tangible_asset_value(
            observation.observation_id,
            expected_revision_id=first.revision_id,
            expected_version=first.version,
            value_date=date(2020, 9, 9),
            amount_minor=200000,
            annual_rate_basis_points=-1000,
            reason="Correct the date and amount",
            **_guards(history, "export-correction"),
        )
        history = store.tangible_asset_value_history("watch")
        added = store.add_tangible_asset_value(
            "watch",
            value_date=date(2024, 9, 9),
            amount_minor=150000,
            annual_rate_basis_points=0,
            reason="Later independent observation",
            **_guards(history, "export-add"),
        )
        history = store.tangible_asset_value_history("watch")
        later = next(item for item in history.observations if item.observation_id == added.observation_id)
        point = later.revisions[-1]
        store.withdraw_tangible_asset_value(
            later.observation_id,
            expected_revision_id=point.revision_id,
            expected_version=point.version,
            reason="Mistaken later observation",
            **_guards(history, "export-withdraw"),
        )
        store.audit_profile()
        export = store.reviewed_journal_export(start=date(2026, 1, 1), end=date(2027, 1, 1))
        assert store._active_journal_entries() == ()
    # Writing is entirely from a frozen data snapshot after the profile is closed.
    path = write_reviewed_journal_workbook(export, tmp_path / "values.xlsx")
    workbook = load_workbook(path, data_only=False)
    try:
        rows = list(workbook["Asset Value History"].values)
        values = {row[0]: dict(zip(rows[0], row, strict=True)) for row in rows[1:]}
        assert len(values) == 3
        old = values[first.revision_id]
        assert old["Authored value minor units"] == str(2**53 + 1)
        assert old["Value date"] == "2026-11-30"
        assert old["Revision status"] == "corrected"
        assert old["Observation"] == observation.observation_id
        current = values[correction.replacement_revision_id]
        assert current["Value date"] == "2020-09-09"
        assert current["Revision status"] == "active"
        assert current["Prior revision"] == first.revision_id
        assert current["Annual value change basis points"] == -1000
        withdrawn = values[added.replacement_revision_id]
        assert withdrawn["Revision status"] == "withdrawn"
        assert withdrawn["Annual value change basis points"] == 0
        actions = list(workbook["Asset Value Actions"].values)
        assert [row[2] for row in actions[1:]] == ["correct", "add", "withdraw"]
        assert workbook["Asset Value History"]["F2"].value == "=Original misdated observation"
        assert workbook["Asset Value History"]["F2"].data_type == "s"
        scope = dict(list(workbook["Scope"].values)[1:])
        assert "do not drive estimates" in scope["Tangible valuation history"]
        assert "no journal entry" in scope["Tangible valuation history"]
    finally:
        workbook.close()


def test_value_export_places_purchase_return_review_beside_affected_observation(tmp_path):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.ordinary_changes import OrdinaryChangeSelection

    from .test_asset_acquisitions import _profile, preview, select

    profile = tmp_path / "returned.db"
    evidence = _profile(profile)
    purchase_row, refund_row = (source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(profile) as store:
        store.post_ordinary_changes(preview(store, [select(purchase_row)]))
        purchase = store.acquisition_snapshot().acquisitions[0]
        store.set_tangible_asset_value(
            "tangible:watch",
            value_date=date(2026, 10, 3),
            amount_minor=401,
            annual_rate_basis_points=0,
            reason="Independent observation before return",
        )
        store.post_ordinary_changes(
            preview(
                store,
                [
                    OrdinaryChangeSelection(
                        refund_row,
                        "classify",
                        "asset_purchase_return",
                        return_acquisition_id=purchase.acquisition_id,
                    )
                ],
            )
        )
        assert store.acquisition_snapshot().valuation_review_required == ("tangible:watch",)
        export = store.reviewed_journal_export(start=date(2026, 10, 1), end=date(2026, 11, 1))
    path = write_reviewed_journal_workbook(export, tmp_path / "returned.xlsx")
    workbook = load_workbook(path, data_only=False)
    try:
        rows = list(workbook["Asset Value History"].values)
        row = dict(zip(rows[0], rows[1], strict=True))
        assert row["Value review required after purchase return"] is True
        assert "Value review required after purchase return" in row["Observation qualification"]
        assert row["Authored value minor units"] == "401"
    finally:
        workbook.close()

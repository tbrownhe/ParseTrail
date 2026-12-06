"""Confirmed finite ownership and money remain independent across corrections."""

from dataclasses import replace
from datetime import date

import pytest
from parsetrail.core.asset_disposition_types import AssetAttribution, AssetEventRequest, AssetReceiptSelection
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore

from .test_asset_acquisitions import preview as purchase_preview
from .test_asset_acquisitions import select as purchase_choice
from .test_ordinary_batch import _profile


def save(store, request):
    return store.confirm_asset_event(store.preview_asset_event(request))


def current(store, event_id):
    return store.asset_events_snapshot(event_id=event_id).events[0]


def gift(store, *, amount=200000, rate=0):
    return save(
        store,
        AssetEventRequest(
            "gift",
            "Gifted watch",
            date(2026, 1, 1),
            "Received as gift",
            new_asset=FinancialAccount("watch", "Gift watch", "asset", None, product_type="tangible_asset"),
            gift_value_minor=amount,
            gift_annual_rate_basis_points=rate if amount is not None else None,
        ),
    )


def request_from(event, **changes):
    return AssetEventRequest(
        event.kind,
        event.name,
        event.event_date,
        "Explicit correction",
        tuple(a.account_id for a in event.assets),
        event.event_id,
        event.version,
        event.claim_status,
        event.insurer,
        event.claim_reference,
        event.expected_compensation_minor,
        tuple(AssetReceiptSelection(r.kind, r.identity) for r in event.receipts),
        event.attributions,
        event.gift_value_minor,
        event.gift_annual_rate_basis_points,
        event.gift_value_date,
        disposition_dates=tuple((a.account_id, a.effective_date) for a in event.assets),
        has_claim=event.has_claim,
        **changes,
    )


def test_gift_estimate_correct_remove_and_withdraw_do_not_leave_old_projection(tmp_path):
    with ProfileStore.create(tmp_path / "gift.db") as store:
        result = gift(store)
        original = current(store, result.event_id)
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 1, 1)).known_total_minor == 200000
        changed = replace(request_from(original), gift_value_minor=300000, gift_value_date=date(2026, 1, 2))
        save(store, changed)
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 1, 1)).unknown_account_ids == ("watch",)
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 1, 2)).known_total_minor == 300000
        event = current(store, result.event_id)
        save(
            store,
            replace(
                request_from(event), gift_value_minor=None, gift_annual_rate_basis_points=None, gift_value_date=None
            ),
        )
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 1, 3)).unknown_account_ids == ("watch",)
        event = current(store, result.event_id)
        store.withdraw_asset_event(event.event_id, event.version, "Gift entry was incorrect")
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 1, 3)).known_total_minor == 0
        assert not store._active_journal_entries()
        store.audit_profile()


def test_gift_unknown_rate_date_and_loss_do_not_create_money(tmp_path):
    with ProfileStore.create(tmp_path / "gift.db") as store:
        gift(store, rate=None)
        assert store.estimated_net_worth_snapshot(as_of=date(2025, 12, 31)).known_total_minor == 0
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 1, 2)).unknown_account_ids == ("watch",)
        saved = save(
            store,
            AssetEventRequest("theft", "Stolen watch", date(2026, 1, 3), "No insurance", ("watch",), has_claim=False),
        )
        event = current(store, saved.event_id)
        assert event.claim_status is None and event.proceeds_minor == 0
        assert not store._active_journal_entries()
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 1, 3)).known_total_minor == 0
        with pytest.raises(ProfileFormatError, match="reconsideration"):
            store.set_tangible_asset_value(
                "watch", value_date=date(2026, 1, 4), amount_minor=1, reason="Later incompatible value"
            )
        store.audit_profile()


def test_preview_stale_and_retry_no_orphan_and_rollback(tmp_path, monkeypatch):
    from parsetrail.core import asset_dispositions as domain

    with ProfileStore.create(tmp_path / "stale.db") as store:
        request = AssetEventRequest(
            "gift",
            "Gift",
            date(2026, 1, 1),
            "Received",
            new_asset=FinancialAccount("watch", "Watch", "asset", None, product_type="tangible_asset"),
        )
        preview = store.preview_asset_event(request)
        assert not store.financial_accounts()
        original = domain.validate

        def fail(_store):
            raise RuntimeError("synthetic final failure")

        monkeypatch.setattr(domain, "validate", fail)
        with pytest.raises(RuntimeError, match="synthetic"):
            store.confirm_asset_event(preview)
        assert not store.financial_accounts()
        monkeypatch.setattr(domain, "validate", original)
        saved = store.confirm_asset_event(preview)
        assert store.confirm_asset_event(preview).already_saved
        assert len(store.asset_events_snapshot().events) == 1
        old = store.preview_asset_event(request_from(current(store, saved.event_id)))
        store.add_category_account("test:category", "Test", "expense")
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_asset_event(old)


@pytest.mark.parametrize("kind", ["sale", "theft", "total_loss"])
def test_disposition_preserves_metadata_only_journals_and_blocks_cost_correction(tmp_path, kind):
    path = tmp_path / "sale.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    with ProfileStore.open(path) as store:
        purchase = store.post_ordinary_changes(purchase_preview(store, [purchase_choice(row)]))
        result = save(
            store,
            AssetEventRequest(
                kind,
                "Asset gone",
                date(2026, 10, 2),
                "Confirmed disposition",
                ("tangible:watch",),
                has_claim=False if kind != "sale" else None,
            ),
        )
        event = current(store, result.event_id)
        assert event.assets[0].carrying_minor == 401 and not event.assets[0].cost_complete
        keys = event.entry_keys
        metadata_preview = store.preview_asset_event(replace(request_from(event), name="Updated label"))
        assert not any(effect.action == "reverse_prior" for effect in metadata_preview.effects)
        store.confirm_asset_event(metadata_preview)
        assert current(store, result.event_id).entry_keys == keys
        from parsetrail.core.ordinary_changes import OrdinaryChangeSelection

        with pytest.raises(ProfileFormatError, match="reconsideration"):
            purchase_preview(
                store, [OrdinaryChangeSelection(row, "needs_review", expected_entry_key=purchase.entry_keys[-1])]
            )
        store.audit_profile()


def test_sale_to_loss_corrects_receipt_account_without_duplicate_bank(tmp_path):
    path = tmp_path / "sale.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        result = save(
            store,
            AssetEventRequest(
                "sale",
                "Receipt-first sale",
                date(2026, 10, 3),
                "Classify receipt",
                receipts=(AssetReceiptSelection("bank", row),),
            ),
        )
        first = current(store, result.event_id)
        correction = store.preview_asset_event(
            replace(request_from(first), kind="theft", claim_status="settled", has_claim=True)
        )
        assert [(e.account_id, e.amount_minor) for e in correction.effects if e.action == "reverse_prior"] == [
            ("cash", -401),
            ("internal:asset-sale-proceeds:USD", 401),
        ]
        assert not any(e.action == "unlink_receipt" for e in correction.effects)
        assert correction.effects[-1].action == "receipt"
        assert not any(e.action == "reuse" for e in correction.effects)
        store.confirm_asset_event(correction)
        second = current(store, result.event_id)
        entry = next(e for e in store._active_journal_entries() if e.key == second.receipts[0].entry_key)
        assert entry.postings[1].account_id == "internal:insurance-recovery:USD"
        assert store._active_consumed()[row] == 401
        assert (
            sum(p.amount_minor for e in store._active_journal_entries() for p in e.postings if p.account_id == "cash")
            == 401
        )
        store.audit_profile()


def test_attribution_exact_capacity_duplicate_ownership_and_independent_dates(tmp_path):
    path = tmp_path / "multi.db"
    evidence = _profile(path)
    row = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        for key in ("one", "two"):
            store.add_financial_account(FinancialAccount(key, key, "asset", None, product_type="tangible_asset"))
        request = AssetEventRequest(
            "total_loss",
            "Incident",
            date(2026, 10, 2),
            "Confirmed loss",
            ("one", "two"),
            receipts=(AssetReceiptSelection("bank", row),),
            attributions=(AssetAttribution(row, 200, "one"),),
            disposition_dates=(("two", date(2026, 10, 3)),),
            has_claim=True,
        )
        with pytest.raises(ProfileFormatError, match="overallocated"):
            store.preview_asset_event(replace(request, attributions=(AssetAttribution(row, 402, "one"),)))
        result = save(store, request)
        event = current(store, result.event_id)
        assert event.unassigned_minor == 201
        assert {a.effective_date for a in event.assets} == {date(2026, 10, 2), date(2026, 10, 3)}
        with pytest.raises(ProfileFormatError, match="already_owned"):
            store.preview_asset_event(
                AssetEventRequest(
                    "sale", "Duplicate", date(2026, 10, 3), "Duplicate receipt", receipts=request.receipts
                )
            )
        store.withdraw_asset_event(result.event_id, event.version, "Undo incident review")
        assert store._active_consumed().get(row, 0) == 0
        store.audit_profile()


def test_insurer_reuses_lender_principal_interest_and_resolves_endpoint(tmp_path):
    from .test_loan_payments import PREFERENCES
    from .test_loan_payments import _profile as loan_profile

    path = tmp_path / "loan.db"
    _bank, rows = loan_profile(path)
    with ProfileStore.open(path) as store:
        basis = store.loan_review_snapshot(PREFERENCES).basis_sha256
        payment = store.post_reviewed_loan_payment(
            None,
            rows,
            preferences=PREFERENCES,
            expected_basis_sha256=basis,
            reason="Initial Review",
            reference="Printed lender payment",
        )
        candidates = store.asset_receipt_candidates(kind="loan")
        assert len(candidates) == 1 and candidates[0].principal_minor == 20000 and candidates[0].interest_minor == 2000
        result = save(
            store,
            AssetEventRequest(
                "total_loss",
                "Insurer payoff",
                date(2026, 1, 10),
                "Insurer directly paid lender",
                receipts=(AssetReceiptSelection("loan", payment.event_id),),
                has_claim=True,
            ),
        )
        assert not any(
            i.id == payment.event_id
            for i in store.resolution_snapshot(preferences=PREFERENCES).items
            if i.status == "unmatched"
        )
        assert (
            sum(p.amount_minor for e in store._active_journal_entries() for p in e.postings if p.account_id == "loan")
            == 20000
        )
        assert (
            sum(
                p.amount_minor
                for e in store._active_journal_entries()
                for p in e.postings
                if p.account_id == "internal:transfer-clearing:USD"
            )
            == 0
        )
        with pytest.raises(ProfileFormatError, match="reconsideration"):
            store.withdraw_reviewed_loan(payment.event_id, expected_event_version=payment.version, reason="Change loan")
        event = current(store, result.event_id)
        store.withdraw_asset_event(event.event_id, event.version, "Change insurer explanation")
        assert any(
            i.id == payment.event_id
            for i in store.resolution_snapshot(preferences=PREFERENCES).items
            if i.status == "unmatched"
        )
        store.audit_profile()


@pytest.mark.parametrize("insurer_first", [True, False])
def test_insurer_and_guided_allocations_share_exclusive_capacity(tmp_path, insurer_first):
    from parsetrail.core.loan_resolution_types import LoanClearingSelection, LoanResolutionSelection

    from .test_guided_loan_resolution import SCOPE, guided_profile
    from .test_loan_payments import PREFERENCES

    path = tmp_path / "exclusive.db"
    (loan,), (bank,) = guided_profile(path)
    with ProfileStore.open(path) as store:
        basis = store.loan_review_snapshot(PREFERENCES).basis_sha256
        payment = store.post_reviewed_loan_payment(
            None,
            (loan,),
            preferences=PREFERENCES,
            expected_basis_sha256=basis,
            reason="Initial Review",
            reference="Printed payment",
        )
        request = AssetEventRequest(
            "total_loss",
            "Insurer settlement",
            date(2024, 1, 1),
            "Insurer directly paid lender",
            receipts=(AssetReceiptSelection("loan", payment.event_id),),
            has_claim=True,
        )
        selection = LoanResolutionSelection((loan,), allocations=(LoanClearingSelection(loan, bank, 25000),))
        if insurer_first:
            save(store, request)
            with pytest.raises(ProfileFormatError):
                store.preview_loan_resolution(
                    selection,
                    scope=SCOPE,
                    preferences=PREFERENCES,
                    expected_basis_sha256=store._source_overlap_basis(),
                    reason="Reallocate already funded loan",
                )
        else:
            proposed = store.preview_loan_resolution(
                selection,
                scope=SCOPE,
                preferences=PREFERENCES,
                expected_basis_sha256=store._source_overlap_basis(),
                reason="Use bank as partial payment evidence",
            )
            store.post_loan_resolution(proposed)
            with pytest.raises(ProfileFormatError, match="withdraw_allocation_before_correction"):
                store.preview_asset_event(request)
        store.audit_profile()


def test_receipt_correction_cannot_release_return_under_unrelated_loss(tmp_path):
    from parsetrail.core.ordinary_changes import OrdinaryChangeSelection

    path = tmp_path / "return.db"
    evidence = _profile(path)
    bought, refund = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(path) as store:
        store.post_ordinary_changes(purchase_preview(store, [purchase_choice(bought)]))
        acquisition = store.acquisition_snapshot().acquisitions[0]
        returned = OrdinaryChangeSelection(
            refund,
            "classify",
            "asset_purchase_return",
            asset_account_id="tangible:watch",
            return_acquisition_id=acquisition.acquisition_id,
        )
        store.post_ordinary_changes(purchase_preview(store, [returned]))
        save(
            store,
            AssetEventRequest(
                "theft",
                "Lost after return",
                date(2026, 10, 4),
                "Explicit ownership end",
                ("tangible:watch",),
                has_claim=False,
            ),
        )
        before = store.profile_revision()
        with pytest.raises(ProfileFormatError, match="not_available"):
            store.preview_asset_event(
                AssetEventRequest(
                    "sale",
                    "Unrelated sale",
                    date(2026, 10, 5),
                    "Misidentified return as receipt",
                    receipts=(AssetReceiptSelection("bank", refund),),
                )
            )
        assert store.profile_revision() == before
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 0
        store.audit_profile()


def test_post_loss_opening_refused_but_gift_metadata_stays_editable(tmp_path):
    from .test_account_anchors import manual

    with ProfileStore.create(tmp_path / "ownership.db") as store:
        saved = gift(store)
        original = current(store, saved.event_id)
        save(store, AssetEventRequest("theft", "Gone", date(2026, 2, 1), "No insurance", ("watch",), has_claim=False))
        before = store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone()[0]
        save(store, replace(request_from(original), name="Gold watch from family", reason="Clarified gift description"))
        assert store.connection.execute("SELECT count(*) FROM TangibleAssetValues").fetchone()[0] == before
        with pytest.raises(ProfileFormatError, match="reconsideration"):
            manual(store, account="watch", amount=50000, day=date(2026, 2, 2))
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 2, 2)).known_total_minor == 0
        store.audit_profile()


def test_two_lender_payments_retain_only_explicit_receipt_funding_on_correction(tmp_path):
    from .test_guided_loan_resolution import guided_profile
    from .test_loan_payments import PREFERENCES

    path = tmp_path / "two-loans.db"
    loans, _ = guided_profile(
        path, loans=(("01/15/2026", -45000, -5000, -50000), ("01/16/2026", -45000, -5000, -50000))
    )
    with ProfileStore.open(path) as store:
        payments = []
        for loan in loans:
            basis = store.loan_review_snapshot(PREFERENCES).basis_sha256
            payments.append(
                store.post_reviewed_loan_payment(
                    None,
                    (loan,),
                    preferences=PREFERENCES,
                    expected_basis_sha256=basis,
                    reason="Initial Review",
                    reference="Printed lender payment",
                )
            )
        saved = save(
            store,
            AssetEventRequest(
                "total_loss",
                "Claim",
                date(2026, 1, 10),
                "Insurer paid two loans",
                receipts=tuple(AssetReceiptSelection("loan", p.event_id) for p in payments),
                has_claim=True,
            ),
        )
        event = current(store, saved.event_id)
        assert len({r.funding_entry_key for r in event.receipts}) == 2
        keep = event.receipts[1]
        proposed = store.preview_asset_event(
            replace(request_from(event), receipts=(AssetReceiptSelection("loan", keep.identity),))
        )
        assert any(
            effect.action == "unlink_insurer" and "remain posted" in effect.description for effect in proposed.effects
        )
        reversed_effects = [effect for effect in proposed.effects if effect.action == "reverse_prior"]
        assert [(e.account_id, e.amount_minor) for e in reversed_effects] == [
            ("internal:transfer-clearing:USD", -50000),
            ("internal:insurance-recovery:USD", 50000),
        ]
        assert all(effect.account_id != "loan" for effect in reversed_effects)
        assert all(effect.account_name for effect in reversed_effects)
        store.confirm_asset_event(proposed)
        corrected = current(store, saved.event_id)
        assert corrected.receipts[0].funding_entry_key == keep.funding_entry_key
        assert corrected.proceeds_minor == 50000
        assert (
            sum(
                p.amount_minor
                for e in store._active_journal_entries()
                for p in e.postings
                if p.account_id == "internal:insurance-recovery:USD"
            )
            == -50000
        )
        assert (
            sum(p.amount_minor for e in store._active_journal_entries() for p in e.postings if p.account_id == "loan")
            == 90000
        )
        store.audit_profile()


def test_receipt_replacement_preview_shows_old_inverse_new_source_and_rejects_removed_effects(tmp_path):
    from parsetrail.core import asset_dispositions as domain

    path = tmp_path / "replace.db"
    evidence = _profile(path)
    wrong, correct = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[1:3])
    with ProfileStore.open(path) as store:
        result = save(
            store,
            AssetEventRequest(
                "sale",
                "Tool sale",
                date(2026, 10, 2),
                "Selected wrong receipt",
                receipts=(AssetReceiptSelection("bank", wrong),),
            ),
        )
        event = current(store, result.event_id)
        preview = store.preview_asset_event(
            replace(request_from(event), receipts=(AssetReceiptSelection("bank", correct),))
        )
        assert [(e.action, e.account_id, e.accounting_date, e.amount_minor) for e in preview.effects] == [
            ("unlink_receipt", "cash", date(2026, 10, 3), None),
            ("reverse_prior", "cash", date(2026, 10, 3), -401),
            ("reverse_prior", "internal:asset-sale-proceeds:USD", date(2026, 10, 3), 401),
            ("receipt", "cash", date(2026, 10, 5), 999),
        ]
        assert all(effect.account_name for effect in preview.effects)
        assert all(
            "not a new real-world cash payment" in effect.description
            for effect in preview.effects
            if effect.action == "reverse_prior"
        )
        stripped = replace(preview, effects=tuple(e for e in preview.effects if e.action != "reverse_prior"))
        before = store.profile_revision()
        with pytest.raises(ProfileFormatError, match="preview_invalid"):
            store.confirm_asset_event(stripped)
        forged = replace(
            stripped, request_digest=domain._hash(["asset-event-1", stripped.request, stripped.basis, stripped.effects])
        )
        with pytest.raises(ProfileFormatError, match="changed_since_preview"):
            store.confirm_asset_event(forged)
        assert store.profile_revision() == before
        store.confirm_asset_event(preview)
        assert store._active_consumed().get(wrong, 0) == 0
        assert store._active_consumed().get(correct) == 999
        store.audit_profile()


def test_ordinary_income_reclassification_preview_is_accounting_replacement(tmp_path):
    path = tmp_path / "income.db"
    evidence = _profile(path)
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(path) as store:
        store.post_reviewed_cash_category(receipt, "income:pay", reason="Earlier classification")
        preview = store.preview_asset_event(
            AssetEventRequest(
                "sale",
                "Sale receipt",
                date(2026, 10, 2),
                "Correct earlier income",
                receipts=(AssetReceiptSelection("bank", receipt),),
            )
        )
        inverse = [effect for effect in preview.effects if effect.action == "reverse_prior"]
        assert [(e.account_id, e.amount_minor) for e in inverse] == [("cash", -401), ("income:pay", 401)]
        assert all("Replace the prior transaction classification" in e.description for e in inverse)
        assert not any(e.action == "unlink_receipt" for e in preview.effects)
        store.confirm_asset_event(preview)
        assert store._active_consumed()[receipt] == 401
        store.audit_profile()


@pytest.mark.parametrize("event_kind", ["sale", "theft", "total_loss"])
def test_asset_owned_row_never_changes_profile_statement_or_candidate_scope_for_unowned_siblings(tmp_path, event_kind):
    from parsetrail.core.preferences import Preferences
    from parsetrail.core.transaction_reads import ordinary_review_rows
    from parsetrail.core.transactions import transaction_scope

    path = tmp_path / "siblings.db"
    evidence = _profile(path)
    ids = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows)
    wrong, right = ids[1:3]
    with ProfileStore.open(path) as store:
        result = save(
            store,
            AssetEventRequest(
                event_kind,
                "Reviewed receipt",
                date(2026, 10, 3),
                "Explicit receipt review",
                receipts=(AssetReceiptSelection("bank", wrong),),
                has_claim=True if event_kind != "sale" else None,
            ),
        )
        profile = store.profile_review_snapshot(preferences=Preferences())
        statement = store.ordinary_change_snapshot(preferences=Preferences(), source_sha256=evidence.source_sha256)
        assert {row.row_id for row in profile.rows} == set(ids)
        assert {row.row_id for row in statement.rows} == set(ids)
        assert {row.row_id for row in profile.rows if row.pending} == {ids[0], right}
        assert {row.row_id for row in statement.rows if row.pending} == {ids[0], right}
        assert next(row for row in profile.rows if row.row_id == wrong).owner.owner_kind == "asset_event"
        assert not next(cap for cap in statement.capabilities if cap.row_id == wrong).can_classify
        assert next(cap for cap in statement.capabilities if cap.row_id == right).can_classify
        with transaction_scope(store):
            scoped, _ = ordinary_review_rows(
                store, preferences=Preferences(), source_sha256=evidence.source_sha256, kind="cash"
            )
            assert {record[2].row_id for record in scoped} == set(ids)
        broad = store.asset_receipt_candidates(event_id=result.event_id)
        filtered = store.asset_receipt_candidates(event_id=result.event_id, text="Income")
        exact = store.asset_receipt_candidates(event_id=result.event_id, identity=right)
        assert tuple(row.identity for row in broad) == (right,)
        assert tuple(row.identity for row in filtered) == (right,)
        assert tuple(row.identity for row in exact) == (right,)
        assert wrong not in {row.identity for row in broad}


def test_loan_candidate_query_count_does_not_grow_per_endpoint(tmp_path):
    from .test_guided_loan_resolution import guided_profile
    from .test_loan_payments import PREFERENCES

    counts = []
    for count in (1, 20):
        path = tmp_path / f"loans-{count}.db"
        loans, _ = guided_profile(
            path, loans=tuple((f"01/{day:02d}/2026", -45000, -5000, -50000) for day in range(1, count + 1))
        )
        with ProfileStore.open(path) as store:
            for loan in loans:
                basis = store.loan_review_snapshot(PREFERENCES).basis_sha256
                store.post_reviewed_loan_payment(
                    None,
                    (loan,),
                    preferences=PREFERENCES,
                    expected_basis_sha256=basis,
                    reason="Initial Review",
                    reference="Printed payment",
                )
            statements = []
            store.connection.set_trace_callback(statements.append)
            try:
                assert len(store.asset_receipt_candidates(kind="loan")) == count
            finally:
                store.connection.set_trace_callback(None)
            counts.append(sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements))
    assert counts[1] <= counts[0] + 3, counts


def test_ordinary_correction_queries_stay_bounded_with_existing_asset_history(tmp_path):
    from time import perf_counter

    from parsetrail.core import ordinary_changes as changes

    from .test_ordinary_changes import _preview, _scale_references, _selection
    from .test_single_source_preflight import setup as scale_profile

    counts = []
    for count in (1, 40, 400):
        with ProfileStore.create(tmp_path / f"ordinary-{count}.db") as store:
            evidence = scale_profile(store, count, "category")
            store.add_category_account("other", "Other", "expense")
            for number in range(25):
                save(
                    store,
                    AssetEventRequest(
                        "gift",
                        f"Gift {number}",
                        date(2025, 1, 1),
                        "Received gift",
                        new_asset=FinancialAccount(
                            f"gift:{number}", f"Gift {number}", "asset", None, product_type="tangible_asset"
                        ),
                    ),
                )
            references = _scale_references(evidence)
            selections = tuple(_selection(references[row.row_id], category="food") for row in evidence.payload.rows)
            saved = changes.post(store, _preview(store, selections))
            corrections = tuple(
                _selection(references[row.row_id], category="other", key=key)
                for row, key in zip(evidence.payload.rows, saved.entry_keys, strict=True)
            )
            statements = []
            store.connection.set_trace_callback(statements.append)
            started = perf_counter()
            try:
                changes.post(store, _preview(store, corrections))
            finally:
                store.connection.set_trace_callback(None)
            counts.append(sum(sql.lstrip().upper().startswith(("SELECT", "WITH")) for sql in statements))
            print(f"25 gifts, ordinary corrections {count}: {perf_counter() - started:.4f}s, SELECTs={counts[-1]}")
            assert not any("SourceOriginals" in sql for sql in statements)
            assert len(store.asset_events_snapshot().events) == 25
    # One additional bounded selected-journal phase at400 rows is permitted;
    # a per-row history rebuild (+20 queries each) must never fit this bound.
    assert max(counts) - min(counts) <= 32, counts

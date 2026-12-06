"""Ownership and optional money remain discoverable through the real GUI service."""

from datetime import date

import pytest
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.asset_disposition import (
    AssetAttributionDialog,
    AssetEventEditor,
    AssetHistory,
    AssetReceiptPicker,
    EstimatedNetWorth,
)
from PySide6.QtCore import QDate, QPoint, Qt

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, enter_text
from .test_asset_purchase_desktop import own_views as own_views
from .test_asset_purchase_desktop import workspace


def _review_and_save(qtbot, view):
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.preview is not None, view.status.text()
    assert view.confirm.isEnabled(), view.status.text()
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.saved, view.status.text()
    assert "saved" in view.status.text().lower()
    return view.event_id


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_gift_and_uninsured_loss_end_estimated_holding_without_invented_money(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, size
):
    current, _evidence = workspace(tmp_path)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    gift = own_views(AssetEventEditor(current.profile_path, preferences_paths=current.preferences_paths, kind="gift"))
    gift.resize(*size)
    gift.show()
    wait_for_jobs(gift)
    enter_text(qtbot, gift.name, "Gold watch birthday gift")
    enter_text(qtbot, gift.new_asset_name, "Gold watch")
    gift.event_date.setDate(QDate(2026, 10, 1))
    qtbot.mouseClick(gift.valuation, Qt.LeftButton, pos=QPoint(9, 9))
    enter_text(qtbot, gift.valuation.amount, "2000.00")
    enter_text(qtbot, gift.valuation.rate, "0")
    gift.valuation.value_date.setDate(QDate(2026, 10, 1))
    assert "without a purchase or payment" in gift.ownership_note.text()
    assert not gift.tabs.isTabEnabled(1)
    artifacts.capture("01-gift-value-separate-from-payment", gift)
    gift_id = _review_and_save(qtbot, gift)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        event = next(row for row in store.asset_events_snapshot().events if row.event_id == gift_id)
        asset_id = event.assets[0].account_id
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)

    worth = own_views(
        EstimatedNetWorth(current.profile_path, preferences_paths=current.preferences_paths, as_of=date(2026, 10, 2))
    )
    worth.resize(*size)
    worth.show()
    wait_for_jobs(worth)
    assert worth.snapshot.tangible_total_minor == 200000
    assert "subtotal" in worth.summary.text().lower()  # Checking has no opening.
    artifacts.capture("02-gift-counted-once-in-qualified-estimate", worth)

    loss = own_views(
        AssetEventEditor(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            kind="theft",
            asset_account_id=asset_id,
        )
    )
    loss.resize(*size)
    loss.show()
    wait_for_jobs(loss)
    enter_text(qtbot, loss.name, "Watch stolen, uninsured")
    loss.event_date.setDate(QDate(2026, 10, 3))
    assert loss.claim_choice.currentData() is None
    assert not loss.claim_fields.isVisible()
    assert "No payout is required" in loss.proceeds_note.text()
    loss.tabs.setCurrentIndex(1)
    loss.claim_choice.setCurrentIndex(loss.claim_choice.findData(False))
    loss_id = _review_and_save(qtbot, loss)
    artifacts.capture("03-uninsured-loss-saved-without-claim", loss)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        event = next(row for row in store.asset_events_snapshot().events if row.event_id == loss_id)
        assert event.claim_status is None and not event.receipts
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.estimated_net_worth_snapshot(as_of=date(2026, 10, 4)).tangible_total_minor == 0
    worth.as_of.setDate(QDate(2026, 10, 4))
    qtbot.mouseClick(worth.refresh_button, Qt.LeftButton)
    wait_for_jobs(worth)
    assert worth.snapshot.tangible_total_minor == 0
    artifacts.capture("04-disposed-gift-does-not-keep-projecting", worth)


def test_gift_without_estimate_is_unvalued_not_a_zero_purchase(qtbot, tmp_path, own_views):
    current, _evidence = workspace(tmp_path)
    gift = own_views(AssetEventEditor(current.profile_path, preferences_paths=current.preferences_paths, kind="gift"))
    gift.show()
    wait_for_jobs(gift)
    enter_text(qtbot, gift.name, "Unvalued family gift")
    enter_text(qtbot, gift.new_asset_name, "Family watch")
    assert not gift.valuation.isChecked()
    event_id = _review_and_save(qtbot, gift)
    history = own_views(AssetHistory(current.profile_path, preferences_paths=current.preferences_paths))
    history.show()
    wait_for_jobs(history)
    assert len(history.events) == 1
    assert history.events[0].event_id == event_id
    assert history.table.item(0, 2).text() == "Gift received"
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        snapshot = store.estimated_net_worth_snapshot(as_of=date.today())
        watch = next(row for row in snapshot.rows if row.account_name == "Family watch")
        assert watch.amount_minor is None
        assert not snapshot.complete
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_preview_is_automatically_invalidated_by_a_new_choice(qtbot, tmp_path, own_views):
    current, _evidence = workspace(tmp_path)
    gift = own_views(AssetEventEditor(current.profile_path, preferences_paths=current.preferences_paths, kind="gift"))
    gift.show()
    wait_for_jobs(gift)
    enter_text(qtbot, gift.name, "Gift")
    enter_text(qtbot, gift.new_asset_name, "Watch")
    qtbot.mouseClick(gift.review, Qt.LeftButton)
    wait_for_jobs(gift)
    assert gift.preview and gift.confirm.isEnabled()
    enter_text(qtbot, gift.reason, "Changed explicit reason")
    assert not gift.confirm.isEnabled()
    qtbot.waitUntil(
        lambda: gift.preview is not None and gift.preview.request.reason == "Changed explicit reason", timeout=10000
    )
    wait_for_jobs(gift)
    assert gift.confirm.isEnabled()
    assert not gift.saved


def test_sale_can_be_saved_before_a_receipt_then_reopened_from_that_receipt(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    from parsetrail.core.extraction_canonical import source_observation_reference

    from .test_asset_acquisitions import preview as purchase_preview
    from .test_asset_acquisitions import select as purchase_choice

    current, evidence = workspace(tmp_path)
    bought, receipt = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    with ProfileStore.open(current.profile_path) as store:
        store.post_ordinary_changes(purchase_preview(store, [purchase_choice(bought)]))
    sale = own_views(
        AssetEventEditor(
            current.profile_path,
            preferences_paths=current.preferences_paths,
            kind="sale",
            asset_account_id="tangible:watch",
        )
    )
    sale.resize(900, 672)
    sale.show()
    wait_for_jobs(sale)
    enter_text(qtbot, sale.name, "Watch sale")
    sale.event_date.setDate(QDate(2026, 10, 2))
    assert "proceeds are unknown" in sale.proceeds_note.text()
    event_id = _review_and_save(qtbot, sale)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        original = next(event for event in store.asset_events_snapshot().events if event.event_id == event_id)
        disposition_key = original.assets[0].entry_key
        before = store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
    linked = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="sale", source_row_id=receipt
        )
    )
    linked.resize(900, 672)
    linked.show()
    wait_for_jobs(linked)
    assert linked.tabs.currentIndex() == 1
    assert len(linked._receipts) == 1
    linked.event_target.setCurrentIndex(linked.event_target.findData(event_id))
    wait_for_jobs(linked)
    assert linked.name.text() == "Watch sale"
    assert len(linked._receipts) == 1
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    artifacts.capture("05-sale-later-receipt-existing-event", linked)
    assert _review_and_save(qtbot, linked) == event_id
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        current_event = next(event for event in store.asset_events_snapshot().events if event.event_id == event_id)
        assert current_event.assets[0].entry_key == disposition_key
        assert current_event.proceeds_minor == 401
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0] == before + 1
        assert store._active_consumed()[receipt] == 401
    reopened = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", source_row_id=receipt
        )
    )
    reopened.show()
    wait_for_jobs(reopened)
    assert reopened.event_id == event_id
    assert reopened.kind.currentData() == "sale"
    assert len(reopened._receipts) == 1


def test_insurance_can_cover_several_assets_with_unassigned_compensation(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    from parsetrail.core.asset_disposition_types import AssetEventRequest
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.profile_store import FinancialAccount
    from PySide6.QtWidgets import QDialogButtonBox

    from .qt_journey_helpers import ModalSteps

    current, evidence = workspace(tmp_path)
    receipt = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(current.profile_path) as store:
        for account_id in ("watch", "camera"):
            store.confirm_asset_event(
                store.preview_asset_event(
                    AssetEventRequest(
                        kind="gift",
                        name=account_id.title() + " gift",
                        event_date=date(2026, 9, 1),
                        reason="Known gift",
                        new_asset=FinancialAccount(
                            account_id, account_id.title(), "asset", None, product_type="tangible_asset"
                        ),
                    )
                )
            )
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="theft", source_row_id=receipt
        )
    )
    view.resize(900, 672)
    view.show()
    wait_for_jobs(view)
    view.tabs.setCurrentIndex(0)
    enter_text(qtbot, view.name, "Home burglary")
    view.event_date.setDate(QDate(2026, 10, 2))
    for row in range(view.asset_table.rowCount()):
        view.asset_table.item(row, 0).setCheckState(Qt.Checked)
    view.tabs.setCurrentIndex(1)
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(True))
    assert view.claim_choice.currentData() is True
    enter_text(qtbot, view.insurer, "Example insurer")
    enter_text(qtbot, view.expected, "10.00")
    assert "Difference from actual payments" in view.attribution_summary.text()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    artifacts.capture("06-multiple-assets-partial-insurance-payout", view)
    modal = ModalSteps(qtbot)

    def allocate(dialog):
        dialog.asset.setCurrentIndex(dialog.asset.findData("watch"))
        enter_text(qtbot, dialog.amount, "2.00")
        add = next(button for button in dialog.findChildren(type(view.confirm)) if button.text() == "Add allocation")
        qtbot.mouseClick(add, Qt.LeftButton)
        qtbot.mouseClick(dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok), Qt.LeftButton)

    modal.arm((AssetAttributionDialog, allocate))
    qtbot.mouseClick(view.attribute, Qt.LeftButton)
    modal.finish()
    assert len(view._attributions) == 1
    assert "Unassigned: $2.01" in view.attribution_summary.text()
    event_id = _review_and_save(qtbot, view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        event = next(event for event in store.asset_events_snapshot().events if event.event_id == event_id)
        assert len(event.assets) == 2
        assert event.proceeds_minor == 401 and event.unassigned_minor == 201


def test_direct_insurer_payment_reuses_saved_loan_components(qtbot, tmp_path, own_views):
    from parsetrail.core.workspace import Workspace

    from .scoped_preferences_helpers import isolated_preferences
    from .test_loan_payments import _post, _profile

    path = tmp_path / "loan.db"
    _bank, rows = _profile(path)
    with ProfileStore.open(path) as store:
        payment = _post(store, None, rows)
        before = sum(
            p.amount_minor
            for entry in store._active_journal_entries()
            for p in entry.postings
            if p.account_id == "loan"
        )
    preferences = isolated_preferences(tmp_path / "preferences.json")
    current = Workspace.open(path, tmp_path / "catalog", trusted_keys={}, preferences_paths=preferences)
    view = own_views(
        AssetEventEditor(
            path,
            preferences_paths=current.preferences_paths,
            kind="total_loss",
            source_row_id=rows[0],
            receipt_kind="loan",
        )
    )
    view.show()
    wait_for_jobs(view)
    view.tabs.setCurrentIndex(0)
    enter_text(qtbot, view.name, "Insurer directly paid lender")
    assert len(view._receipts) == 1
    assert view._receipts[0].kind == "loan"
    assert view._receipts[0].principal_minor == 20000
    view.tabs.setCurrentIndex(1)
    assert "Existing lender payment reused" in view.receipt_table.item(0, 3).text()
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(True))
    _review_and_save(qtbot, view)
    with ProfileStore.open(path, read_only=True) as store:
        after = sum(
            p.amount_minor
            for entry in store._active_journal_entries()
            for p in entry.postings
            if p.account_id == "loan"
        )
        assert before == after == 20000
        assert set(payment.entry_keys) <= {entry.key for entry in store._active_journal_entries()}


def test_incoming_review_actions_capture_the_clicked_row_at_both_scopes(tmp_path, own_views, monkeypatch):
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from parsetrail.gui.global_review import GlobalReview
    from PySide6.QtWidgets import QMenu

    current, evidence = workspace(tmp_path)
    opened = []
    monkeypatch.setattr(
        "parsetrail.gui.asset_disposition.open_asset_event", lambda *args, **kwargs: opened.append(kwargs) or False
    )
    for scope in ("profile", "statement"):
        view = own_views(
            GlobalReview(current)
            if scope == "profile"
            else CashActivityReview(
                current.profile_path,
                evidence.source_sha256,
                workspace=current,
                preferences_paths=current.preferences_paths,
            )
        )
        view.show()
        wait_for_jobs(view)
        menu = QMenu(view)
        if scope == "profile":
            view.queue_tabs.setCurrentIndex(1)
            position = next(i for i, row in enumerate(view.model.nodes) if row.amount_minor and row.amount_minor > 0)
            index = view.model.index(position, 0)
            identity = view.model.nodes[position].row_id
            view._original_context_actions(menu, index)
        else:
            position = next(i for i, row in enumerate(view.model.rows) if row.amount_minor and row.amount_minor > 0)
            index = view.navigation.proxy.mapFromSource(view.model.index(position, 0))
            identity = view.model.rows[position].row_id
            view._asset_context_actions(menu, index)
        actions = {action.text(): action for action in menu.actions()}
        assert actions["Sale proceeds…"].isEnabled()
        actions["Sale proceeds…"].trigger()
        assert opened[-1]["kind"] == "sale" and opened[-1]["source_row_id"] == identity
        actions["Insurance recovery…"].trigger()
        assert opened[-1]["kind"] == "theft" and opened[-1]["source_row_id"] == identity
        menu.deleteLater()


def test_saved_receipt_has_named_review_choice_and_opens_its_asset_workflow(qtbot, tmp_path, own_views, monkeypatch):
    from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSelection
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.gui.cash_activity_review import CashActivityReview
    from parsetrail.gui.global_review import GlobalReview
    from parsetrail.gui.review_columns import column_index
    from PySide6.QtWidgets import QMenu

    current, evidence = workspace(tmp_path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(current.profile_path) as store:
        store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    kind="sale",
                    name="Camera sale",
                    event_date=date(2026, 10, 2),
                    reason="Known sale receipt",
                    receipts=(AssetReceiptSelection("bank", row_id),),
                )
            )
        )
    opened = []
    monkeypatch.setattr(
        "parsetrail.gui.asset_disposition.open_asset_event", lambda *args, **kwargs: opened.append(kwargs) or False
    )
    profile = own_views(GlobalReview(current))
    profile.show()
    wait_for_jobs(profile)
    profile.state.setCurrentIndex(profile.state.findData("reviewed"))
    profile.saved_type.setCurrentIndex(profile.saved_type.findData("sale_proceeds"))
    assert len(profile.model.nodes) == 1
    assert "Sale proceeds" in profile.model.choice_text(profile.model.nodes[0])
    assert "Camera sale" in profile.model.choice_text(profile.model.nodes[0])
    menu = QMenu(profile)
    profile._original_context_actions(menu, profile.model.index(0, 0))
    labels = {action.text(): action for action in menu.actions()}
    assert "View asset history event…" in labels and "Insurance recovery…" not in labels
    labels["View asset history event…"].trigger()
    assert opened[-1]["source_row_id"] == row_id
    menu.deleteLater()

    source = own_views(
        CashActivityReview(
            current.profile_path, evidence.source_sha256, workspace=current, preferences_paths=current.preferences_paths
        )
    )
    source.show()
    wait_for_jobs(source)
    source.navigation.status_filter.setCurrentIndex(source.navigation.status_filter.findData("all"))
    position = next(index for index, row in enumerate(source.model.rows) if row.row_id == row_id)
    proxy = source.navigation.proxy.mapFromSource(source.model.index(position, 0))
    qtbot.mouseClick(source.table.viewport(), Qt.LeftButton, pos=source.table.visualRect(proxy).center())
    qtbot.waitUntil(lambda: source.action_button.isVisible() and source.action_button.isEnabled(), timeout=10000)
    assert source.action_button.text() == "Open asset history"
    assert "Sale proceeds" in source.model.data(
        source.model.index(position, column_index(source.model, "review_choice"))
    )
    qtbot.mouseClick(source.action_button, Qt.LeftButton)
    assert opened[-1]["source_row_id"] == row_id


def test_scope_switch_replaces_details_even_when_selected_row_index_is_unchanged(
    qtbot, tmp_path, own_views, monkeypatch
):
    from parsetrail.core.asset_disposition_types import AssetEventRequest
    from parsetrail.core.profile_store import FinancialAccount

    current, _evidence = workspace(tmp_path)
    with ProfileStore.open(current.profile_path) as store:
        for key, day, amount in (("watch", date(2026, 10, 1), 200000), ("tools", date(2026, 9, 1), 35000)):
            store.confirm_asset_event(
                store.preview_asset_event(
                    AssetEventRequest(
                        kind="gift",
                        name=key.title() + " gift",
                        event_date=day,
                        reason="Gift received",
                        new_asset=FinancialAccount(key, key.title(), "asset", None, product_type="tangible_asset"),
                        gift_value_minor=amount,
                        gift_annual_rate_basis_points=0,
                    )
                )
            )
        store.add_financial_account(
            FinancialAccount("unused", "No recorded history", "asset", None, product_type="tangible_asset")
        )
    opened = []
    monkeypatch.setattr(AssetHistory, "_gift", lambda _self: opened.append("gift"))
    monkeypatch.setattr(AssetHistory, "_sale", lambda _self: opened.append("sale"))
    monkeypatch.setattr(AssetHistory, "_loss", lambda _self: opened.append("loss"))
    view = own_views(AssetHistory(current.profile_path, preferences_paths=current.preferences_paths))
    view.show()
    wait_for_jobs(view)
    view.scope.setCurrentIndex(view.scope.findData("watch"))
    assert view.table.currentRow() == 0 and "$2,000.00" in view.details.text()
    view.scope.setCurrentIndex(view.scope.findData("tools"))
    assert view.table.currentRow() == 0
    assert "2026-09-01" in view.details.text() and "$350.00" in view.details.text()
    assert "2026-10-01" not in view.details.text() and "$2,000.00" not in view.details.text()
    view.scope.setFocus()
    qtbot.keyClick(view.scope, Qt.Key_Up)
    qtbot.keyClick(view.scope, Qt.Key_Return)
    assert not opened and view.isVisible()
    view.scope.setCurrentIndex(view.scope.findData("unused"))
    assert view.table.rowCount() == 0 and not view.details.text() and not view.open.isEnabled()


def test_saved_kind_choices_keep_gift_separate_and_allow_reviewed_sale_to_loss_correction(qtbot, tmp_path, own_views):
    from parsetrail.core.asset_disposition_types import AssetEventRequest, AssetReceiptSelection
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.profile_store import FinancialAccount

    current, evidence = workspace(tmp_path)
    row_id = source_observation_reference(evidence, evidence.payload.rows[1].row_id)
    with ProfileStore.open(current.profile_path) as store:
        gift = store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    kind="gift",
                    name="Family watch",
                    event_date=date(2026, 10, 1),
                    reason="Gift received",
                    new_asset=FinancialAccount("gift", "Family watch", "asset", None, product_type="tangible_asset"),
                )
            )
        )
        sale = store.confirm_asset_event(
            store.preview_asset_event(
                AssetEventRequest(
                    kind="sale",
                    name="Receipt awaiting asset details",
                    event_date=date(2026, 10, 3),
                    reason="Earlier review",
                    receipts=(AssetReceiptSelection("bank", row_id),),
                )
            )
        )
    gift_view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, event_id=gift.event_id, kind="gift"
        )
    )
    gift_view.show()
    wait_for_jobs(gift_view)
    assert not gift_view.kind.isEnabled() and gift_view.kind.count() == 1
    assert "Gift ownership" in gift_view.kind.toolTip()
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, event_id=sale.event_id, kind="sale"
        )
    )
    view.show()
    wait_for_jobs(view)
    assert view.kind.isEnabled() and view.kind.findData("gift") == -1
    view.kind.setCurrentIndex(view.kind.findData("theft"))
    assert "Unsaved correction" in view.context.text()
    view.tabs.setCurrentIndex(1)
    view.claim_choice.setCurrentIndex(view.claim_choice.findData(True))
    _review_and_save(qtbot, view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        updated = next(event for event in store.asset_events_snapshot().events if event.event_id == sale.event_id)
        assert updated.kind == "theft" and updated.proceeds_minor == 401
        assert store._active_consumed()[row_id] == 401


def test_unsaved_wrong_receipt_removal_and_reopened_picker_preserve_explicit_choices(
    qtbot, qapp, tmp_path, own_views, journey_artifacts
):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.source_pipeline import build_source_evidence

    from .qt_journey_helpers import ModalSteps
    from .test_ordinary_batch import DEFINITION

    current, _evidence = workspace(tmp_path)
    raw = (
        b"Date,Account,Description,Amount,ReportedBalance\n"
        b"10/20/2026,Checking A,Car insurer settlement balance,$8000.00,Unavailable\n"
        b"10/21/2026,Checking A,Tool sale receipt,$350.00,Unavailable\n"
    )
    source = build_source_evidence(raw, DEFINITION, suffix=".csv")
    wrong, right = tuple(source_observation_reference(source, row.row_id) for row in source.payload.rows)
    with ProfileStore.open(current.profile_path) as store:
        store.import_source(raw, DEFINITION, source, suffix=".csv")
        store.bind_source_account(source.source_sha256, "Checking A", "opaque", "cash")
    view = own_views(
        AssetEventEditor(
            current.profile_path, preferences_paths=current.preferences_paths, kind="sale", source_row_id=wrong
        )
    )
    view.resize(900, 672)
    view.show()
    wait_for_jobs(view)
    view.tabs.setCurrentIndex(0)
    enter_text(qtbot, view.name, "Workshop tools sale")
    event_id = _review_and_save(qtbot, view)
    assert "saved" in view.status.text().lower()
    view.tabs.setCurrentIndex(1)
    view.receipt_table.selectRow(0)
    qtbot.mouseClick(view.remove_receipt, Qt.LeftButton)
    assert "Unsaved correction" in view.context.text()
    assert "Unsaved correction" in view.status.text() and "Changes saved" not in view.status.text()
    assert not view.confirm.isEnabled() and view.effects.rowCount() == 0
    modal = ModalSteps(qtbot)

    def choose_receipt(dialog):
        wait_for_jobs(dialog)
        assert any(candidate.source_row_id == right for candidate in dialog.candidates), dialog.status.text()
        assert not dialog.use.isEnabled() and not dialog.table.selectionModel().selectedRows()
        position = next(i for i, candidate in enumerate(dialog.candidates) if candidate.source_row_id == right)
        qtbot.mouseClick(
            dialog.table.viewport(),
            Qt.LeftButton,
            pos=dialog.table.visualItemRect(dialog.table.item(position, 0)).center(),
        )
        assert dialog.use.isEnabled()
        enter_text(qtbot, dialog.search, "Tool")
        assert not dialog.use.isEnabled()
        wait_for_jobs(dialog)
        assert len(dialog.candidates) == 1 and dialog.candidates[0].source_row_id == right
        assert not dialog.use.isEnabled() and not dialog.table.selectionModel().selectedRows()
        assert dialog.table.currentRow() == -1
        qtbot.mouseClick(
            dialog.table.viewport(), Qt.LeftButton, pos=dialog.table.visualItemRect(dialog.table.item(0, 0)).center()
        )
        assert dialog.use.isEnabled()
        qtbot.mouseClick(dialog.use, Qt.LeftButton)

    modal.arm((AssetReceiptPicker, choose_receipt))
    qtbot.mouseClick(view.bank_button, Qt.LeftButton)
    modal.finish()
    assert len(view._receipts) == 1 and view._receipts[0].source_row_id == right
    assert "Unsaved correction" in view.context.text()
    qtbot.mouseClick(view.review, Qt.LeftButton)
    wait_for_jobs(view)
    assert any(effect.action == "unlink_receipt" for effect in view.preview.effects)
    assert any(effect.action == "reverse_prior" and effect.amount_minor == -800000 for effect in view.preview.effects)
    assert any(effect.action == "receipt" and effect.amount_minor == 35000 for effect in view.preview.effects)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    artifacts.capture("07-explicit-wrong-receipt-correction-effects", view)
    qtbot.mouseClick(view.confirm, Qt.LeftButton)
    wait_for_jobs(view)
    assert view.saved and "saved" in view.status.text().lower()
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        event = next(event for event in store.asset_events_snapshot().events if event.event_id == event_id)
        assert event.proceeds_minor == 35000
        assert wrong not in store._active_consumed() and store._active_consumed()[right] == 35000

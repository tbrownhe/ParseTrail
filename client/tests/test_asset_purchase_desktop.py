"""Asset outlays share exact review staging at statement and profile scope."""

from datetime import date
from threading import get_ident

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace
from parsetrail.gui.cash_activity_review import CashActivityReview
from parsetrail.gui.global_review import GlobalReview
from parsetrail.gui.profile_jobs import _SERVICES
from PySide6.QtCore import QCoreApplication, QEvent, QItemSelectionModel, Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLineEdit, QPlainTextEdit
from shiboken6 import isValid

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo, enter_text
from .scoped_preferences_helpers import isolated_preferences
from .test_ordinary_batch import _profile


@pytest.fixture
def own_views(qtbot, qapp):
    views = []
    gui_thread = get_ident()

    def own(view):
        assert view.thread() == qapp.thread()
        destroyed = []
        view.destroyed.connect(lambda: destroyed.append(get_ident()), Qt.DirectConnection)
        views.append((view, destroyed))
        return view

    yield own
    profiles = set()
    for view, _destroyed in reversed(views):
        wait_for_jobs(view)
        # This fixture owns native deletion. Flush optional debounced layout
        # writes before asking the financial controller to dispose its view.
        columns = getattr(view, "columns", None)
        if columns is not None:
            qtbot.waitUntil(columns.prepare_close, timeout=15000)
            qtbot.waitUntil(lambda columns=columns: not columns.presentation.pending, timeout=15000)
        profiles.add(view.jobs.profile)
        value_jobs = getattr(view, "value_jobs", None)
        if value_jobs is not None:
            qtbot.waitUntil(lambda value_jobs=value_jobs: not value_jobs.pending, timeout=15000)
            assert value_jobs.close()
        if isinstance(view, GlobalReview):
            view.staged.clear()
            assert view.shutdown()
        elif hasattr(view, "batch"):
            view.batch.staged.clear()
            assert view.request_cancel()
        else:
            assert view.jobs.close()
        view.hide()
        view.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    qtbot.waitUntil(lambda: all(profile not in _SERVICES for profile in profiles), timeout=15000)
    assert all(not isValid(view) and destroyed == [gui_thread] for view, destroyed in views)


def workspace(tmp_path):
    path = tmp_path / "profile.db"
    evidence = _profile(path)
    preferences = tmp_path / "preferences.json"
    save_preferences(isolated_preferences(preferences), Preferences())
    return Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(preferences)
    ), evidence


def select(view, row_id):
    if isinstance(view, GlobalReview):
        selection = view.table.selectionModel()
        selection.clearSelection()
        for index, item in enumerate(view.model.nodes):
            if item.row_id == row_id:
                selection.select(view.model.index(index, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
        assert {item.row_id for item in view.selected_items()} == {row_id}
    else:
        view.navigation.select_ids((row_id,))
        view.batch.select_scope()
        assert {item.row_id for item in view.navigation.selected()} == {row_id}


def confirm(qtbot, dialog, accepted, artifacts, state):
    text = dialog.findChild(QPlainTextEdit).toPlainText()
    assert "Asset purchases budget change" in text
    assert "current value" in text
    artifacts.capture(state, dialog)
    buttons = dialog.findChild(QDialogButtonBox)
    target = (
        next(button for button in buttons.buttons() if button.text() == "Confirm and save set")
        if accepted
        else buttons.button(QDialogButtonBox.Cancel)
    )
    qtbot.mouseClick(target, Qt.LeftButton)


@pytest.mark.parametrize("scope", ["statement", "profile"])
@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_draft_cancel_confirm_and_linked_return_preserve_cost_budget_and_unknown_value(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, scope, size
):
    current, evidence = workspace(tmp_path)
    purchase, refund = tuple(source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows[:2])
    view = own_views(
        GlobalReview(current)
        if scope == "profile"
        else CashActivityReview(
            current.profile_path,
            evidence.source_sha256,
            workspace=current,
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )
    view.resize(*size)
    view.show()
    wait_for_jobs(view)
    select(view, purchase)
    choose_combo(qtbot, view.purpose, "asset_purchase")
    panel = view if scope == "profile" else view.batch
    create = view.categories_button if scope == "profile" else view.manage_categories_button
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    modals = ModalSteps(qtbot)

    def draft(dialog):
        assert dialog.windowTitle() == "New asset for review set"
        enter_text(qtbot, dialog.findChild(QLineEdit), "Vintage watch")
        button = next(
            button for button in dialog.findChild(QDialogButtonBox).buttons() if button.text() == "Use in review set"
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((QDialog, draft))
    qtbot.mouseClick(create, Qt.LeftButton)
    modals.finish()
    asset_id = view.category.currentData()
    assert asset_id and view.category.currentText().startswith("Vintage watch")
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert not any(account.id == asset_id for account in store.financial_accounts())
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert panel.staged[purchase].asset_account_id == asset_id
    assert panel.staged[purchase].new_asset_name == "Vintage watch"
    assert panel.staged[purchase].category_id is None
    artifacts.capture("01-draft-asset-staged-no-persistent-account", view)
    modals.arm((QDialog, lambda dialog: confirm(qtbot, dialog, False, artifacts, "02-cancel-exact-purchase-preview")))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        assert not any(account.id == asset_id for account in store.financial_accounts())
        assert store.acquisition_snapshot().acquisitions == ()
    modals.arm((QDialog, lambda dialog: confirm(qtbot, dialog, True, artifacts, "03-confirm-exact-purchase-preview")))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        acquired = store.acquisition_snapshot().acquisitions[0]
        assert acquired.asset_account_id == asset_id and acquired.amount_minor == 401
        assert store.tangible_asset_values() == ()
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 401
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 0
        )
    if scope == "profile":
        view.queue_tabs.setCurrentIndex(view._queue_keys.index("receipts"))
    select(view, refund)
    choose_combo(qtbot, view.purpose, "asset_purchase_return")
    choose_combo(qtbot, view.category, acquired.acquisition_id)
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert panel.staged[refund].return_acquisition_id == acquired.acquisition_id
    artifacts.capture("04-return-selects-original-acquisition", view)
    modals.arm((QDialog, lambda dialog: confirm(qtbot, dialog, True, artifacts, "05-confirm-source-backed-return")))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        acquired = store.acquisition_snapshot()
        assert acquired.totals[0].recorded_cost_minor == 0
        assert acquired.valuation_review_required == (asset_id,)
        assert store.monthly_budget_summary(date(2026, 10, 1)).total_reviewed_spending_minor == 0
        assert store.tangible_asset_values() == ()
        assert store.load_import(evidence.source_sha256).evidence == evidence
        store.audit_profile()


@pytest.mark.parametrize("scope", ["statement", "profile"])
def test_card_acquisition_then_expense_correction_preserves_debt_and_budget(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, scope
):
    from parsetrail.core.profile_store import FinancialAccount
    from parsetrail.gui.card_purchase_review import CardPurchaseReview

    from .test_card_purchase_review import _chase_profile

    path = tmp_path / "card.db"
    evidence = _chase_profile(path)
    source = evidence.payload.accounts[0]
    row_id = source_observation_reference(evidence, source.rows[0].row_id)
    with ProfileStore.open(path) as store:
        store.bind_source_account(evidence.source_sha256, source.source_identity, source.source_identity_form, "card")
        store.add_financial_account(
            FinancialAccount("tangible:watch", "Watch", "asset", None, product_type="tangible_asset")
        )
    preferences = tmp_path / "prefs.json"
    save_preferences(isolated_preferences(preferences), Preferences(allow_assumed_posting_dates=True))
    current = Workspace.open(
        path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(preferences)
    )
    view = own_views(
        GlobalReview(current) if scope == "profile" else CardPurchaseReview(current, evidence.source_sha256)
    )
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    select(view, row_id)
    panel = view if scope == "profile" else view.batch
    cost = abs(view._items[row_id].amount_minor if scope == "profile" else view._change_items[row_id].amount_minor)
    choose_combo(qtbot, view.purpose, "asset_purchase")
    choose_combo(qtbot, view.category, "tangible:watch")
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    modals = ModalSteps(qtbot)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    modals.arm(
        (QDialog, lambda dialog: confirm(qtbot, dialog, True, artifacts, "06-card-purchase-cost-not-second-borrowing"))
    )
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(path, read_only=True) as store:
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == cost
        assert (
            sum(
                posting.amount_minor
                for entry in store._active_journal_entries()
                for posting in entry.postings
                if posting.account_id == "card"
            )
            == -cost
        )
        budget_month = store.acquisition_snapshot().acquisitions[0].accounting_date.replace(day=1)
        assert store.monthly_budget_summary(budget_month).total_reviewed_spending_minor == cost
    if scope == "profile":
        view.state.setCurrentIndex(view.state.findData("all"))
    else:
        view.navigation.status_filter.setCurrentIndex(view.navigation.status_filter.findData("all"))
    select(view, row_id)
    choose_combo(qtbot, view.purpose, "expense")
    choose_combo(qtbot, view.category, "expense:food")
    enter_text(qtbot, view.reason, "Reconsider asset treatment using the original purchase")
    qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert panel.staged[row_id].category_id == "expense:food"
    modals.arm((QDialog, lambda dialog: confirm(qtbot, dialog, True, artifacts, "07-reclassify-with-debt-unchanged")))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(path, read_only=True) as store:
        assert store.acquisition_snapshot().totals[0].recorded_cost_minor == 0
        assert (
            sum(
                posting.amount_minor
                for entry in store._active_journal_entries()
                for posting in entry.postings
                if posting.account_id == "card"
            )
            == -cost
        )
        assert store.monthly_budget_summary(budget_month).total_reviewed_spending_minor == cost
        store.audit_profile()


@pytest.mark.parametrize("scope", ["statement", "profile"])
def test_separate_same_name_asset_drafts_remain_distinct_in_one_confirmed_set(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, scope
):
    from .test_multirow_review import workspace_rows

    current, evidence, _raw = workspace_rows(tmp_path)
    rows = (evidence.payload.rows[0], evidence.payload.rows[2])
    ids = tuple(source_observation_reference(evidence, row.row_id) for row in rows)
    view = own_views(
        GlobalReview(current)
        if scope == "profile"
        else CashActivityReview(
            current.profile_path,
            evidence.source_sha256,
            workspace=current,
            preferences_paths=isolated_preferences(current.preferences_paths),
        )
    )
    view.resize(1050, 700)
    view.show()
    wait_for_jobs(view)
    panel = view if scope == "profile" else view.batch
    create = view.categories_button if scope == "profile" else view.manage_categories_button
    modals = ModalSteps(qtbot)
    assets = []

    def draft(dialog):
        enter_text(qtbot, dialog.findChild(QLineEdit), "Collection")
        qtbot.mouseClick(
            next(
                button
                for button in dialog.findChild(QDialogButtonBox).buttons()
                if button.text() == "Use in review set"
            ),
            Qt.LeftButton,
        )

    for row_id in ids:
        select(view, row_id)
        choose_combo(qtbot, view.purpose, "asset_purchase")
        modals.arm((QDialog, draft))
        qtbot.mouseClick(create, Qt.LeftButton)
        modals.finish()
        assets.append(view.category.currentData())
        qtbot.mouseClick(panel.stage_button, Qt.LeftButton)
    assert len(set(assets)) == 2
    assert {selection.asset_account_id for selection in panel.staged.values()} == set(assets)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))

    def accept(dialog):
        text = dialog.findChild(QPlainTextEdit).toPlainText()
        assert "Collection · separate asset 1" in text and "Collection · separate asset 2" in text
        confirm(qtbot, dialog, True, artifacts, "08-distinct-assets-one-review-set")

    modals.arm((QDialog, accept))
    qtbot.mouseClick(panel.preview_button, Qt.LeftButton)
    modals.finish()
    wait_for_jobs(view)
    with ProfileStore.open(current.profile_path, read_only=True) as store:
        costs = store.acquisition_snapshot()
        assert {item.asset_account_id for item in costs.acquisitions} == set(assets)
        assert sum(item.recorded_cost_minor for item in costs.totals) == 700
        assert len([asset for asset in store.financial_accounts() if asset.name == "Collection"]) == 2

"""Saved classification browsing never uses unsaved choices as filter authority."""

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.transaction_tags import TagFilter
from parsetrail.gui.global_review import GlobalReview
from PySide6.QtCore import Qt

from .institution_helpers import add_test_financial_account
from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts, choose_combo, enter_text
from .test_multirow_review import workspace_rows
from .test_ordinary_changes_gui import release_view, select_ids
from .test_ordinary_review_async import DEFINITION


@pytest.fixture
def filtered_review(qtbot, tmp_path):
    workspace, first, raw = workspace_rows(tmp_path)
    second_bytes = (
        raw.replace(b"10/", b"09/")
        .replace(b"Checking A", b"Checking B")
        .replace(b"Coffee", b"REI Outdoors")
        .replace(b"Tea", b"Bookshop")
        .replace(b"Deposit", b"REI refund")
    )
    second = build_source_evidence(second_bytes, DEFINITION, suffix=".csv")
    with ProfileStore.open(workspace.profile_path) as store:
        store.import_source(second_bytes, DEFINITION, second, suffix=".csv")
        add_test_financial_account(store, FinancialAccount("cash:rei", "US Bank REI account", "asset", "synthetic"))
        store.bind_source_account(second.source_sha256, "Checking B", "opaque", "cash:rei")
        coffee = source_observation_reference(first, first.payload.rows[0].row_id)
        refund = source_observation_reference(second, second.payload.rows[1].row_id)
        store.post_reviewed_cash_category(coffee, "expense:food", reason="Checked purchase")
        store.post_reviewed_cash_category(refund, "expense:food", purpose="expense_refund", reason="Checked refund")
        store.add_category_account("expense:gear", "Outdoor gear", "expense")
    view = GlobalReview(workspace)
    qtbot.addWidget(view, before_close_func=release_view)
    wait_for_jobs(view)
    view.descriptions.setCurrentIndex(view.descriptions.findData("ungrouped"))
    return view, coffee, refund


def visible(view):
    return {node.row_id for node in view.model.nodes}


def test_search_column_excludes_account_only_hits_without_reads_or_hidden_selection(
    filtered_review, monkeypatch, qtbot, qapp, journey_artifacts
):
    view, _coffee, _refund = filtered_review
    view.resize(900, 672)
    view.show()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (900, 672))
    view.state.setCurrentIndex(view.state.findData("all"))
    requests = []
    monkeypatch.setattr(view.jobs, "submit", lambda *args, **kwargs: requests.append((args, kwargs)))
    enter_text(qtbot, view.search, "REI")
    assert view.search_field.currentData() == "description"
    merchants = visible(view)
    assert {view._items[key].description for key in merchants} == {"REI Outdoors", "REI refund"}
    artifacts.capture("description-rei-matches", view)
    select_ids(view, merchants)
    view.search_field.setCurrentIndex(view.search_field.findData("account"))
    assert len(visible(view)) == 4 and merchants < visible(view)
    assert {item.row_id for item in view.selected_items()} == merchants
    artifacts.capture("account-rei-matches", view)
    view.search_field.setCurrentIndex(view.search_field.findData("all"))
    assert len(visible(view)) == 4
    view.search_field.setCurrentIndex(view.search_field.findData("kind"))
    view.search.setText("cash")
    assert len(visible(view)) == len(view.snapshot.rows)
    assert not requests


def test_review_choice_search_matches_visible_saved_and_unreviewed_labels(filtered_review):
    view, coffee, refund = filtered_review
    view.state.setCurrentIndex(view.state.findData("all"))
    view.search_field.setCurrentIndex(view.search_field.findData("review_choice"))
    view.search.setText("Unreviewed")
    expected = {item.row_id for item in view.snapshot.rows if item.pending}
    assert expected and visible(view) == expected
    view.search.setText("not posted")
    assert visible(view) == expected
    view.search.setText("Food · Posted")
    assert visible(view) == {coffee, refund}
    column = view.model.COLUMN_IDS.index("review_choice")
    assert all("Food · Posted" in view.model.data(view.model.index(i, column)) for i in range(view.model.rowCount()))


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_empty_description_search_offers_explicit_account_recovery_without_changing_other_filters(
    filtered_review, qtbot, qapp, journey_artifacts, monkeypatch, size
):
    view, coffee, refund = filtered_review
    view.resize(*size)
    view.show()
    view.state.setCurrentIndex(view.state.findData("all"))
    select_ids(view, (coffee,))
    view.staged[coffee] = OrdinaryChangeSelection(
        coffee, "classify", "expense", "expense:gear", view._items[coffee].row.entry_key
    )
    staged = dict(view.staged)
    requests = []
    monkeypatch.setattr(view.jobs, "submit", lambda *args, **kwargs: requests.append((args, kwargs)))
    view.search.setText("US Bank REI")
    assert not visible(view) and view.search_recovery.isVisible()
    assert view.search_accounts_button.isVisible() and "Other filters" in view.search_recovery_text.text()
    assert view.search_field.currentData() == "description"
    JourneyArtifacts(journey_artifacts, qapp, size).capture("empty-description-account-search-recovery", view)
    view.search_accounts_button.setFocus()
    qtbot.keyClick(view.search_accounts_button, Qt.Key_Space)
    assert view.search_field.currentData() == "account" and view.search.text() == "US Bank REI"
    assert len(visible(view)) == 4 and refund in visible(view)
    assert not view.selected_items() and view.staged == staged
    assert view.state.currentData() == "all" and not view.search_recovery.isVisible()
    assert not requests


def test_empty_description_recovery_keeps_restrictive_filters_and_never_broadens_automatically(filtered_review):
    view, _coffee, _refund = filtered_review
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    view.account.setCurrentIndex(view.account.findData("cash"))
    view.search.setText("US Bank REI")
    assert not visible(view) and view.search_field.currentData() == "description"
    assert view.search_accounts_button.isHidden()
    view.search_all_button.click()
    assert not visible(view) and view.search_field.currentData() == "all"
    assert view.account.currentData() == "cash" and view.state.currentData() == "reviewed"


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_reset_filters_is_one_local_projection_preserving_review_mode_and_staged_ids(
    filtered_review, qtbot, qapp, journey_artifacts, monkeypatch, size
):
    view, coffee, refund = filtered_review
    wait_for_jobs(view.tag_bar)
    view.resize(*size)
    view.show()
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    view.account.setCurrentIndex(view.account.findData("cash"))
    view.saved_type.setCurrentIndex(view.saved_type.findData("expense"))
    view.saved_category.setCurrentIndex(view.saved_category.findData("expense:food"))
    view.kind.setCurrentIndex(view.kind.findData("cash"))
    view.start.setText("2026-10-01")
    view.end.setText("2026-10-31")
    view.date_toggle.setChecked(True)
    view.search_field.setCurrentIndex(view.search_field.findData("account"))
    view.search.setText("Everyday")
    view.tag_bar.predicate = TagFilter(untagged=True)
    view.tag_bar.selection(())
    view.tag_bar.filter_changed.emit()
    assert visible(view) == {coffee}
    select_ids(view, (coffee,))
    original = view._items[coffee].row.entry_key
    view.staged[coffee] = OrdinaryChangeSelection(coffee, "classify", "expense", "expense:gear", original)
    staged = dict(view.staged)
    projections, requests = [], []
    original_filter = view._filter

    def counted_filter(*args):
        projections.append(1)
        return original_filter(*args)

    monkeypatch.setattr(view, "_filter", counted_filter)
    monkeypatch.setattr(view.jobs, "submit", lambda *args, **kwargs: requests.append((args, kwargs)))
    monkeypatch.setattr(view.tag_bar.jobs, "submit", lambda *args, **kwargs: requests.append((args, kwargs)))
    view.reset_filters_button.setFocus()
    qtbot.keyClick(view.reset_filters_button, Qt.Key_Space)
    assert projections == [1] and not requests
    assert visible(view) == {coffee, refund}
    assert {item.row_id for item in view.selected_items()} == {coffee}
    assert view.staged == staged
    assert view.state.currentData() == "reviewed" and not view.queue_tabs.isVisible()
    assert not view.search.text() and view.search_field.currentData() == "description"
    assert all(
        control.currentData() is None for control in (view.account, view.saved_type, view.saved_category, view.kind)
    )
    assert not view.start.text() and not view.end.text() and not view.date_toggle.isChecked()
    assert view.tag_bar.predicate == TagFilter() and "active" not in view.tag_bar.filters.text()
    qapp.processEvents()
    assert view.width() == size[0]
    JourneyArtifacts(journey_artifacts, qapp, size).capture("reset-filters-retains-reviewed-selection-and-stage", view)
    # Invalid or empty scopes recover locally too, without restoring a hidden
    # selection or interpreting the reset as permission to select new rows.
    view.start.setText("invalid")
    view.search.setText("No matching merchant")
    view.tag_bar.predicate = TagFilter(include_tag_ids=(999999,))
    view._reset_filters()
    assert visible(view) == {coffee, refund} and view.staged == staged
    assert not requests
    view.state.setCurrentIndex(view.state.findData("pending"))
    queue = view._queue
    view.search.setText("No matching merchant")
    view._reset_filters()
    assert view.state.currentData() == "pending" and view._queue == queue


@pytest.mark.parametrize("size", [(900, 672), (1280, 800)])
def test_reviewed_category_combines_purchase_refund_and_preserves_renamed_id(
    filtered_review, qtbot, qapp, journey_artifacts, size
):
    view, coffee, refund = filtered_review
    view.resize(*size)
    view.show()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    choose_combo(qtbot, view.state, "reviewed")
    choose_combo(qtbot, view.saved_type, "expense")
    choose_combo(qtbot, view.saved_category, "expense:food")
    assert visible(view) == {coffee, refund}
    assert {view._items[key].row.purpose for key in visible(view)} == {"expense", "expense_refund"}
    assert not view.queue_tabs.isVisible() and "Reviewed · all directions" in view.counts.text()
    assert view.width() == size[0]
    artifacts.capture("reviewed-food-purchases-and-refunds", view)
    select_ids(view, (coffee,))
    original = view._items[coffee].row.entry_key
    view.staged[coffee] = OrdinaryChangeSelection(coffee, "classify", "expense", "expense:gear", original)
    view._filter()
    assert visible(view) == {coffee, refund} and coffee in view.staged
    choose_combo(qtbot, view.saved_category, "expense:gear")
    assert not visible(view) and "No matching transactions" in view.counts.text()
    assert coffee in view.staged and not view.selected_items()
    artifacts.capture("empty-saved-filter-retains-staged-work", view)
    view.staged.clear()
    choose_combo(qtbot, view.saved_category, "expense:food")
    with ProfileStore.open(view.workspace.profile_path) as store:
        store.rename_category_account(
            "expense:food", "Dining and restaurant purchases with a deliberately long recognizable category name"
        )
    view.refresh()
    wait_for_jobs(view)
    assert "Dining" in view.saved_category.currentText() and visible(view) == {coffee, refund}
    assert view.saved_category.currentData() == "expense:food"
    view.date_toggle.setChecked(True)
    qapp.processEvents()
    assert view.width() == size[0]
    artifacts.capture("long-saved-category-with-date-controls", view)
    assert not view.jobs.writing


def test_saved_type_includes_unposted_transfer_and_pending_draft_returns(filtered_review):
    view, coffee, _refund = filtered_review
    pending = next(item for item in view.snapshot.rows if item.description == "Tea")
    select_ids(view, (pending.row_id,))
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:gear"))
    view.reason.setText("Checked the pending source")
    view.stage_button.click()
    assert pending.row_id in view.staged
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    assert coffee in visible(view) and not view.selected_items()
    view.state.setCurrentIndex(view.state.findData("pending"))
    assert view._queue == "outlays"
    assert {item.row_id for item in view.selected_items()} == {pending.row_id}
    assert view.reason.text() == "Checked the pending source"
    assert pending.row_id in view.staged
    view.staged.clear()
    with ProfileStore.open(view.workspace.profile_path) as store:
        frame = store.pending_transfer_snapshot()
        store.set_pending_transfer(
            pending.row_id, reason="Reviewed as transfer", expected_basis_sha256=frame.basis_sha256
        )
    view.refresh()
    wait_for_jobs(view)
    view.state.setCurrentIndex(view.state.findData("reviewed"))
    view.saved_type.setCurrentIndex(view.saved_type.findData("transfer"))
    assert pending.row_id in visible(view)
    assert view._capabilities[pending.row_id].state == "pending_transfer"
    assert view._items[pending.row_id].row.entry_key is None

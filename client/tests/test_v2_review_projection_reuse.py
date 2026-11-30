"""Selection ranges and reused projections retain exact review authority."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from parsetrail.core.v2_description_clustering import DescriptionGroup
from parsetrail.core.v2_profile_review import ProfileReviewItem
from parsetrail.core.v2_profile_store import CashActivityReviewRow, V2ProfileStore
from parsetrail.gui.v2_global_review import ProfileReviewModel, V2GlobalReview, _Group
from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtWidgets import QTreeView

from .qt_journey_helpers import JourneyArtifacts
from .test_v2_bulk_review_followup import followup_workspace
from .v2_job_wait import wait_for_jobs


def _items(count):
    return tuple(
        ProfileReviewItem(
            "public-synthetic-source",
            "cash",
            CashActivityReviewRow(
                str(index),
                "2026-01-01",
                "Synthetic merchant",
                -100,
                "Synthetic checking",
                "Ready for purpose review",
                allowed_purposes=("expense", "income_adjustment"),
            ),
            "cash",
        )
        for index in range(count)
    )


def _context(qtbot, rows):
    table = QTreeView()
    qtbot.addWidget(table)
    model = ProfileReviewModel(table)
    table.setModel(model)
    table.setSelectionMode(QTreeView.ExtendedSelection)
    model.replace(rows, grouped=True, column=model.COLUMN_IDS.index("description"))
    context = SimpleNamespace(table=table, model=model, _selection_items=None)
    return context


def test_range_projection_respects_partial_column_coverage_and_overlapping_group_selection(qtbot):
    rows = _items(8)
    context = _context(qtbot, rows)
    model, selection = context.model, context.table.selectionModel()
    parent = model.index(0, 0)
    selection.select(QItemSelection(model.index(1, 0, parent), model.index(3, 2, parent)), QItemSelectionModel.Select)
    selection.select(
        QItemSelection(model.index(2, 3, parent), model.index(4, model.columnCount() - 1, parent)),
        QItemSelectionModel.Select,
    )
    assert {item.row_id for item in V2GlobalReview.selected_items(context)} == {"2", "3"}
    # A selected group authorizes only its current shown members; overlapping
    # child rectangles neither duplicate nor enlarge that scope.
    selection.select(parent, QItemSelectionModel.Select | QItemSelectionModel.Rows)
    context._selection_items = None
    assert {item.row_id for item in V2GlobalReview.selected_items(context)} == {item.row_id for item in rows}
    model.replace(rows[:3], grouped=True)
    selection.select(model.index(0, 0), QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
    context._selection_items = None
    assert {item.row_id for item in V2GlobalReview.selected_items(context)} == {"0", "1", "2"}


def _native_cell_scope(model, selection):
    identifiers = set()
    for position, group in enumerate(model.nodes):
        parent = model.index(position, 0)
        if all(selection.isSelected(model.index(position, column)) for column in range(model.columnCount())):
            identifiers.update(item.row_id for item in group.rows)
        for child, item in enumerate(group.rows):
            if all(selection.isSelected(model.index(child, column, parent)) for column in range(model.columnCount())):
                identifiers.add(item.row_id)
    return identifiers


@pytest.mark.parametrize("case", ["partial-columns", "complete-rows"])
def test_mixed_tree_rectangles_authorize_exact_complete_native_cell_scope(qtbot, case):
    rows = tuple(
        replace(item, row=replace(item.row, description=f"Group {index // 5}")) for index, item in enumerate(_items(30))
    )
    context = _context(qtbot, rows)
    model, selection = context.model, context.table.selectionModel()

    def children(group, top, bottom, left=0, right=None):
        parent = model.index(group, 0)
        return QItemSelection(
            model.index(top, left, parent),
            model.index(bottom, model.columnCount() - 1 if right is None else right, parent),
        )

    if case == "partial-columns":
        selection.select(children(4, 0, 4, 0, 0), QItemSelectionModel.Toggle)
        selection.select(children(2, 1, 1), QItemSelectionModel.Select)
        selection.select(children(4, 0, 3, 0, 1), QItemSelectionModel.Toggle)
        expected = {"11"}
    else:
        selection.select(children(2, 0, 3), QItemSelectionModel.Select | QItemSelectionModel.Rows)
        selection.select(
            QItemSelection(model.index(3, 0), model.index(4, model.columnCount() - 1)),
            QItemSelectionModel.Select | QItemSelectionModel.Rows,
        )
        selection.select(children(2, 2, 4), QItemSelectionModel.Toggle | QItemSelectionModel.Rows)
        expected = {"10", "11", "14", *(str(index) for index in range(15, 25))}
    # Independent native-cell observation is the contract. Qt selectedRows()
    # omits visibly selected rows in these mixed-parent selections on Qt6.11.
    assert _native_cell_scope(model, selection) == expected
    assert {item.row_id for item in V2GlobalReview.selected_items(context)} == expected


@pytest.mark.parametrize("count", [10, 10000])
def test_selected_range_projection_does_not_enumerate_qt_indexes_per_child(qtbot, monkeypatch, count):
    rows = _items(count)
    context = _context(qtbot, rows)
    parent = context.model.index(0, 0)
    selection = context.table.selectionModel()
    selection.select(
        QItemSelection(
            context.model.index(0, 0, parent), context.model.index(count - 1, context.model.columnCount() - 1, parent)
        ),
        QItemSelectionModel.ClearAndSelect,
    )
    callbacks = []
    original = context.model.index

    def index(*args, **kwargs):
        callbacks.append(1)
        return original(*args, **kwargs)

    def forbidden(*_args):
        raise AssertionError("selectedRows enumerates per-child Qt indexes")

    # Restore methods while their native owners are still alive; qtbot may
    # dispose those owners before the outer monkeypatch fixture tears down.
    with monkeypatch.context() as patch:
        patch.setattr(context.model, "index", index)
        patch.setattr(selection, "selectedRows", forbidden)
        selected = V2GlobalReview.selected_items(context)
        assert {item.row_id for item in selected} == {item.row_id for item in rows}
        assert all(item is rows[int(item.row_id)] for item in selected)
        assert len(callbacks) <= 2


def test_projection_reuse_invalidates_on_snapshot_item_state_group_sort_labels_and_staging(qtbot):
    rows = _items(4)
    context = _context(qtbot, rows)
    model = context.model
    resets = []
    model.replace(rows, grouped=True)
    model.modelReset.connect(lambda: resets.append(1))
    assert model.replace(tuple(rows), grouped=True) is False and not resets
    assert model.replace(rows, grouped=True, column=1) is True
    model.category_labels = {"expense:food": "Renamed food"}
    assert model.replace(rows, grouped=True, column=1) is True
    group = DescriptionGroup(
        "fit", "Suggested", tuple(item.row_id for item in rows), (), frozenset(), (), "", "similar"
    )
    assert model.replace(rows, clusters=(group,)) is True
    assert model.replace(rows, clusters=(replace(group, label="Refitted suggestion"),)) is True
    model.prepare(rows)  # A new accepted snapshot also invalidates equal object/ID sequences.
    assert model.replace(rows, clusters=(replace(group, label="Refitted suggestion"),)) is True
    changed = replace(rows[0], row=replace(rows[0].row, amount_minor=-750, entry_key="saved", status="Posted: Food"))
    assert model.replace((changed, *rows[1:]), grouped=True) is True
    assert model.nodes[0].total_minor == -1050 and model.nodes[0].rows[0] is changed
    model.staged = {"1": SimpleNamespace(purpose="expense", category_id="expense:food")}
    assert model.replace((changed, *rows[1:]), grouped=True) is False
    assert model.nodes[0].staged_count == 1
    assert model.replace((changed, *rows[1:]), grouped=True, column=6) is True
    model.staged["2"] = SimpleNamespace(purpose="income_adjustment", category_id="income:pay")
    assert model.replace((changed, *rows[1:]), grouped=True, column=6) is True


def test_same_projection_find_preserves_current_explicit_selection_and_staged_scope(qtbot, tmp_path):
    view = V2GlobalReview(followup_workspace(tmp_path))
    qtbot.addWidget(view)
    wait_for_jobs(view)
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    view.search.setText("Harbor")
    parent = view.model.index(0, 0)
    assert isinstance(parent.internalPointer(), _Group)
    view.table.setCurrentIndex(view.model.index(0, 0, parent))
    view._select_ids({parent.internalPointer().rows[1].row_id})
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.stage_button.click()
    staged = dict(view.staged)
    selected = {item.row_id for item in view.selected_items()}
    current = view.table.currentIndex()
    nodes = view.model.nodes
    with qtbot.assertNotEmitted(view.model.modelReset):
        view.search.setText("Cafe")
    assert view.model.nodes is nodes and view.table.currentIndex() == current
    assert {item.row_id for item in view.selected_items()} == selected and view.staged == staged
    view.search.setText("Overdraft")
    assert not view.selected_items() and view.staged == staged
    view.search.clear()
    assert not view.selected_items() and view.staged == staged
    # Discard only this test's explicit unsaved staging during cleanup.
    view.staged.clear()
    assert view.shutdown()


def test_native_group_click_builds_one_form_for_same_authorized_parent_and_child_scope(qtbot, tmp_path, monkeypatch):
    view = V2GlobalReview(followup_workspace(tmp_path))
    qtbot.addWidget(view)
    view.resize(1280, 800)
    view.show()
    wait_for_jobs(view)
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    view.search.setText("Harbor")
    calls = []
    original = view._purposes_changed

    def purposes(*args):
        calls.append(1)
        return original(*args)

    parent = view.model.index(0, 0)
    expected = {item.row_id for item in parent.internalPointer().rows}
    with monkeypatch.context() as patch:
        patch.setattr(view, "_purposes_changed", purposes)
        qtbot.mouseClick(view.table.viewport(), Qt.LeftButton, pos=view.table.visualRect(parent).center())
        assert {item.row_id for item in view.selected_items()} == expected
        assert calls == [1]
        assert view.model.nodes[0].selected_count == len(expected)
    assert view.shutdown()


def test_native_mixed_group_click_ctrl_deselect_and_find_keep_exact_selection_and_staging(
    qtbot, qapp, tmp_path, journey_artifacts
):
    workspace = followup_workspace(tmp_path)
    before = workspace.profile_path.read_bytes()
    view = V2GlobalReview(workspace)
    qtbot.addWidget(view)
    view.resize(1280, 800)
    view.show()
    wait_for_jobs(view)
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    qtbot.waitUntil(lambda: view.isVisible())

    def group_index(name):
        return next(
            view.model.index(position, 0) for position, group in enumerate(view.model.nodes) if group.name == name
        )

    def click(index, modifiers=Qt.NoModifier):
        view.table.scrollTo(index)
        qapp.processEvents()
        qtbot.mouseClick(view.table.viewport(), Qt.LeftButton, modifiers, pos=view.table.visualRect(index).center())

    cafe = group_index("Harbor Cafe")
    cafe_ids = {item.row_id for item in cafe.internalPointer().rows}
    click(cafe)
    assert {item.row_id for item in view.selected_items()} == cafe_ids
    other = group_index("Overdraft")
    other_ids = {item.row_id for item in other.internalPointer().rows}
    click(other, Qt.ControlModifier)
    assert {item.row_id for item in view.selected_items()} == cafe_ids | other_ids
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    qtbot.mouseClick(view.stage_button, Qt.LeftButton)
    staged = dict(view.staged)
    assert set(staged) == cafe_ids | other_ids
    excluded = cafe.internalPointer().rows[1].row_id
    click(view.model.index(1, 0, cafe), Qt.ControlModifier)
    assert {item.row_id for item in view.selected_items()} == (cafe_ids - {excluded}) | other_ids
    view.search.setFocus()
    qtbot.keyClicks(view.search, "Harbor")
    assert {item.row_id for item in view.selected_items()} == cafe_ids - {excluded}
    assert view.staged == staged
    view.search.clear()
    assert {item.row_id for item in view.selected_items()} == cafe_ids - {excluded}
    assert view.staged == staged and workspace.profile_path.read_bytes() == before
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone()[0]
    JourneyArtifacts(journey_artifacts, qapp, (1280, 800)).capture(
        "mixed-group-deselection-retains-explicit-staged-set", view
    )
    view.staged.clear()
    assert view.shutdown()

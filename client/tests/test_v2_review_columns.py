"""Column presentation preserves exact review authority and asynchronous intent."""

from dataclasses import replace
from types import SimpleNamespace

import pytest
from parsetrail.core.v2_profile_commands import StoreCommand
from parsetrail.core.v2_profile_service import ProfileCommitUncertain
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_review_presentation import (
    COLUMN_IDS,
    KindColorOverride,
    ReviewColumnLayout,
    ReviewPresentationPatch,
    ReviewPresentationSnapshot,
    default_layout,
)
from parsetrail.gui import v2_review_presentation as presentation
from parsetrail.gui.v2_global_review import ProfileReviewModel, V2GlobalReview
from parsetrail.gui.v2_review_columns import ReviewColumnsDialog, ReviewTagCells, column_index
from PySide6.QtCore import QItemSelectionModel, QObject, Qt, Signal
from PySide6.QtWidgets import QPushButton, QWidget

from .qt_journey_helpers import JourneyArtifacts, ModalSteps
from .test_v2_bulk_review_followup import followup_workspace
from .test_v2_multirow_review import workspace_rows
from .test_v2_review_cues import open_review
from .test_v2_review_projection_reuse import _items
from .v2_job_wait import wait_for_jobs


def _ready(qtbot, view):
    wait_for_jobs(view)
    qtbot.waitUntil(lambda: not view.columns.presentation.pending, timeout=15000)
    qtbot.waitUntil(lambda: not view.tag_bar.jobs.pending, timeout=15000)


def _custom(family, *, sort="source_amount"):
    return ReviewColumnLayout(
        family,
        (
            "date",
            "tags",
            "description",
            "review_choice",
            "source_amount",
            "account",
            "kind",
            "state",
            "source_date",
            "posting_date",
        ),
        ("account", "state", "kind", "source_date", "posting_date"),
        (("description", 255), ("tags", 185)),
        sort,
        True,
    )


def test_statement_layout_keeps_selected_rows_stages_note_focus_and_original_target(qtbot, tmp_path):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    _window, view = open_review(qtbot, workspace)
    _ready(qtbot, view)
    rows = tuple(row for row in view.model.rows if row.description in {"Coffee", "Tea"})
    ids = {row.row_id for row in rows}
    view.navigation.select_ids(ids)
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.reason.setText("Exact selected set, keep this note")
    view.batch.stage_button.click()
    staged, note = dict(view.batch.staged), view.reason.text()
    focus = view.navigation.proxy.mapFromSource(view.model.index(view.model.rows.index(rows[0]), 0))
    view.table.selectionModel().setCurrentIndex(focus, QItemSelectionModel.NoUpdate)
    view.columns.apply_layout(_custom("statement"))
    assert {row.row_id for row in view.navigation.selected()} == ids
    assert view.batch.staged == staged and view.reason.text() == note
    assert view.navigation.current().row_id == rows[0].row_id
    assert view._original_request(view.table.currentIndex()).row_id == rows[0].row_id
    assert view.table.isColumnHidden(column_index(view.model, "account"))
    view.navigation.search.setText("Everyday checking")  # hidden account facts remain searchable
    assert {row.row_id for row in view.navigation.selected()} == ids
    assert view.batch.staged == staged
    view.batch.clear()
    view.reason.clear()


def test_profile_group_selection_does_not_grow_when_missing_column_is_hidden(qtbot, tmp_path):
    view = V2GlobalReview(followup_workspace(tmp_path))
    qtbot.addWidget(view)
    _ready(qtbot, view)
    view.descriptions.setCurrentIndex(view.descriptions.findData("exact"))
    group_position = next(index for index, node in enumerate(view.model.nodes) if hasattr(node, "rows"))
    parent = view.model.index(group_position, 0)
    node = parent.internalPointer()
    child = view.model.index(0, 0, parent)
    selection = view.table.selectionModel()
    selection.select(child, QItemSelectionModel.ClearAndSelect | QItemSelectionModel.Rows)
    selection.setCurrentIndex(child, QItemSelectionModel.NoUpdate)
    selected = {node.rows[0].row_id}
    # A second row has every visible cell except Account selected. Hiding it must
    # never convert that incomplete rectangle into an authorized transaction.
    if len(node.rows) > 1:
        for column, identifier in enumerate(view.model.COLUMN_IDS):
            if identifier != "account" and not view.table.isColumnHidden(column):
                selection.select(view.model.index(1, column, parent), QItemSelectionModel.Select)
    view.reason.setText("Keep group subset note")
    before = {item.row_id for item in view.selected_items()}
    assert before == selected
    view.columns.apply_layout(_custom("profile", sort="date"))
    assert {item.row_id for item in view.selected_items()} == selected
    assert view.reason.text() == "Keep group subset note"
    assert view.table.currentIndex().internalPointer().row_id in selected
    view.reason.clear()


def test_default_columns_dialog_cancel_keyboard_order_restore_and_reopen(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, _evidence, _raw = workspace_rows(tmp_path)
    _window, view = open_review(qtbot, workspace)
    _ready(qtbot, view)

    def visible():
        return tuple(
            view.model.COLUMN_IDS[view.columns.header.logicalIndex(index)]
            for index in range(view.columns.header.count())
            if not view.table.isColumnHidden(view.columns.header.logicalIndex(index))
        )

    assert visible() == COLUMN_IDS[:6]
    dialog = ReviewColumnsDialog(view.columns.capture(), view)
    qtbot.addWidget(dialog)
    for row in range(dialog.columns.count()):
        item = dialog.columns.item(row)
        if item.data(Qt.UserRole) in {"date", "description"}:
            assert not item.flags() & Qt.ItemIsUserCheckable
    dialog.columns.setCurrentRow(5)
    dialog.show()
    up = next(button for button in dialog.findChildren(QPushButton) if button.text() == "Move up")
    up.setFocus()
    qtbot.keyClick(up, Qt.Key_Space)
    assert dialog.columns.item(4).data(Qt.UserRole) == "tags"
    artifacts = JourneyArtifacts(journey_artifacts, qapp, (1050, 700))
    artifacts.capture("columns-keyboard-order", dialog)
    dialog.reject()
    assert visible() == COLUMN_IDS[:6]
    dialog._defaults()
    assert dialog.result_layout() == default_layout("statement")
    layout = _custom("statement", sort="description")
    view.columns.apply_layout(layout)
    view.columns._save()
    qtbot.waitUntil(lambda: not view.columns.presentation.pending, timeout=15000)
    with V2ProfileStore.open(workspace.profile_path) as store:
        saved = store.review_presentation_snapshot().layout("statement")
    assert saved.order == layout.order and set(saved.hidden) == set(layout.hidden)
    assert dict(saved.widths)["description"] == 255
    # Reopen through a second actual view; family metadata is profile-owned.
    _second_window, second = open_review(qtbot, workspace)
    _ready(qtbot, second)
    assert second.columns.capture().order == layout.order
    assert second.table.columnWidth(column_index(second.model, "description")) == 255
    assert second.columns.capture().sort_column == "description"
    artifacts.capture("custom-columns-reopened", _second_window)


class _Jobs(QObject):
    completed = Signal(object, object)
    failed = Signal(object, object)

    def __init__(self, parent, _profile, **_kwargs):
        super().__init__(parent)
        self.pending = self.writing = False
        self.commands = []

    def submit(self, key, command, *, write=False):
        assert not self.writing
        self.pending, self.writing = True, write
        self.commands.append((key, command))
        return True

    def finish(self, result=None, error=None):
        key = self.commands[-1][0]
        self.pending = self.writing = False
        if error is not None:
            self.failed.emit(key, error)
        else:
            self.completed.emit(key, result)

    def close(self):
        return not self.writing


def _snapshot(revision=0, **kwargs):
    return ReviewPresentationSnapshot(
        "synthetic",
        revision,
        str(revision),
        (default_layout("profile"), default_layout("statement")),
        kwargs.get("show_kind_names", False),
        kwargs.get("kind_colors", ()),
    )


@pytest.fixture
def controller(qtbot, monkeypatch, tmp_path):
    monkeypatch.setattr(presentation, "ProfileJobs", _Jobs)
    parent = QWidget()
    qtbot.addWidget(parent)
    yield presentation.ReviewPresentationController(parent, tmp_path / "synthetic.db")


def test_burst_changes_merge_fields_and_queued_close_cannot_drop_intent(controller):
    layout = _custom("profile")
    controller.save_patch(ReviewPresentationPatch(layouts=(layout,)))
    controller.save_patch(ReviewPresentationPatch(kind_colors=(KindColorOverride(1, "#123456"),)))
    controller.save_patch(ReviewPresentationPatch(show_kind_names=True))
    assert not controller.close()
    controller.jobs.finish(_snapshot())
    patch = controller.jobs.commands[-1][1].args[0]
    assert patch.layouts == (layout,)
    assert patch.kind_colors == (KindColorOverride(1, "#123456"),) and patch.show_kind_names is True
    assert controller.jobs.writing and not controller.close()
    controller.jobs.finish(
        replace(
            _snapshot(1, show_kind_names=True, kind_colors=patch.kind_colors),
            layouts=(layout, default_layout("statement")),
        )
    )
    assert controller.close()


def test_failed_read_stops_retry_loop_keeps_intent_until_explicit_apply(controller):
    patch = ReviewPresentationPatch(show_kind_names=True)
    messages = []
    controller.failed.connect(messages.append)
    controller.save_patch(patch)
    controller.jobs.finish(error=RuntimeError("synthetic unavailable"))
    assert len(controller.jobs.commands) == 1 and controller._pending_patch == patch
    assert not controller.close() and len(controller.jobs.commands) == 1
    assert "attention" in messages[-1]
    controller.save_patch(patch)
    assert len(controller.jobs.commands) == 2
    controller.jobs.finish(_snapshot())
    controller.jobs.finish(_snapshot(1, show_kind_names=True))
    assert controller.close()


def test_known_refusal_can_explicitly_discard_only_unsaved_display_intent(controller):
    original = _snapshot()
    controller.jobs.finish(original)
    controller.save_patch(ReviewPresentationPatch(show_kind_names=True))
    controller.jobs.finish(error=RuntimeError("synthetic refused"))
    count = len(controller.jobs.commands)
    assert controller.blocked and controller.has_pending_intent and controller.can_discard_pending
    assert controller.discard_pending()
    assert len(controller.jobs.commands) == count and controller.snapshot is original
    assert not controller.has_pending_intent and controller.close()


def test_stale_retry_is_bounded_and_retains_newer_unrelated_intent(controller):
    controller.jobs.finish(_snapshot())
    controller.save_patch(ReviewPresentationPatch(show_kind_names=True))
    controller.save_patch(ReviewPresentationPatch(layouts=(_custom("profile"),)))
    controller.jobs.finish(error=RuntimeError("review_presentation_stale"))
    assert controller.jobs.commands[-1][0] == "read"
    controller.jobs.finish(_snapshot(1))
    patch = controller.jobs.commands[-1][1].args[0]
    assert patch.show_kind_names is True and patch.layouts
    controller.jobs.finish(error=RuntimeError("review_presentation_stale"))
    assert not controller.jobs.pending and controller._pending_patch == patch
    assert controller._blocked and not controller.close()


@pytest.mark.parametrize("was_saved", [False, True])
def test_uncertain_save_reconciles_without_blind_replay(controller, was_saved):
    messages = []
    controller.failed.connect(messages.append)
    controller.jobs.finish(_snapshot())
    controller.save_patch(ReviewPresentationPatch(show_kind_names=True))
    controller.jobs.finish(error=ProfileCommitUncertain("synthetic uncertain"))
    assert "may have been saved" in messages[-1]
    assert not controller.can_discard_pending and not controller.discard_pending()
    assert controller.jobs.commands[-1][0] == "read"
    controller.jobs.finish(_snapshot(1, show_kind_names=was_saved))
    assert len(controller.jobs.commands) == 3
    assert controller.pending is (not was_saved)
    assert controller.close() is was_saved


def test_replaced_profile_publication_cannot_reuse_kind_ids_or_override_basis(controller):
    original = _snapshot()
    controller.jobs.finish(original)
    messages = []
    controller.failed.connect(messages.append)
    replacement = replace(_snapshot(90, kind_colors=(KindColorOverride(1, "#ABCDEF"),)), profile_id="different-profile")
    presentation.publish_presentation(controller.profile, replacement)
    assert controller.snapshot is original and controller._blocked
    assert "profile was replaced" in messages[-1]


def test_refused_global_close_preserves_financial_read_staging_note_and_display_discard(qtbot, tmp_path):
    view = V2GlobalReview(followup_workspace(tmp_path))
    qtbot.addWidget(view)
    _ready(qtbot, view)
    view._select_ids({view.model.nodes[0].row_id})
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    view.stage_button.click()
    view.reason.setText("Keep this independent financial note")
    staged, ids = dict(view.staged), {item.row_id for item in view.selected_items()}
    assert staged
    before = view.columns.presentation.snapshot
    view.columns.apply_layout(_custom("profile", sort="date"))
    view.columns.timer.stop()
    controller = view.columns.presentation
    controller._pending_patch = ReviewPresentationPatch(layouts=(view.columns.capture(),))
    controller._blocked = True  # A known refused optional save, no database write.
    controller._notice("Synthetic refused display save; retry or discard the unsaved display choices.")
    view.jobs.submit(
        "preserved-read",
        StoreCommand(
            "ordinary_change_snapshot",
            kwargs={
                "preferences": view.workspace.preferences(),
            },
        ),
        delay=1000,
    )
    requested = view.jobs._requested
    assert not view.shutdown()
    assert not view.jobs._closed and view.jobs._requested == requested
    assert view.jobs.pending and not controller._closed
    modals = ModalSteps(qtbot)

    def discard_display(dialog):
        button = next(
            button for button in dialog.findChildren(QPushButton) if button.text() == "Discard unsaved display settings"
        )
        qtbot.mouseClick(button, Qt.LeftButton)

    modals.arm((ReviewColumnsDialog, discard_display))
    view.columns.configure()
    modals.finish()
    assert view.staged == staged and {item.row_id for item in view.selected_items()} == ids
    assert view.reason.text() == "Keep this independent financial note"
    assert controller.snapshot is before
    assert view.columns.capture().order == before.layout("profile").order
    view.staged.clear()
    view.reason.clear()
    assert view.shutdown()


def test_tag_snapshot_refresh_notifies_only_tags_in_groups_and_children(qtbot):
    owner = QWidget()
    qtbot.addWidget(owner)
    model = ProfileReviewModel(owner)
    model.replace(_items(2), grouped=True)
    snapshot = SimpleNamespace(
        kinds=(SimpleNamespace(id=1, name="Travel", archived=False),),
        tags=(SimpleNamespace(id=7, kind_id=1, name="Japan", archived=False),),
        transactions=(SimpleNamespace(row_id="0", tag_ids=(7,)), SimpleNamespace(row_id="1", tag_ids=())),
    )
    changes, resets = [], []
    model.dataChanged.connect(lambda first, last, roles: changes.append((first, last, roles)))
    model.modelReset.connect(lambda: resets.append(True))
    model.set_tag_snapshot(snapshot)
    tags = column_index(model, "tags")
    assert len(changes) == 2 and not resets
    assert all(first.column() == last.column() == tags for first, last, _roles in changes)
    assert changes[1][0].parent().isValid()
    group = model.nodes[0]
    first = model.tag_projection(group.member_ids)
    assert model.tag_projection(group.member_ids) is first
    assert first.shown_members == 2 and first.badges[0].count == 1
    assert "1/2" in model.data(model.index(0, tags), Qt.AccessibleTextRole)


class _ProjectionCells(ReviewTagCells):
    COLUMN_IDS = COLUMN_IDS

    def rowCount(self):
        return 0


def _projection_snapshot(count):
    return SimpleNamespace(
        kinds=(SimpleNamespace(id=1, name="Travel", archived=False),),
        tags=(SimpleNamespace(id=7, kind_id=1, name="Japan", archived=False),),
        transactions=tuple(
            SimpleNamespace(row_id=str(index), tag_ids=(7,) if index % 3 == 0 else ()) for index in range(count)
        ),
    )


def test_projection_cache_bounds_single_rows_and_keeps_recent_paint_hits():
    cells = _ProjectionCells()
    cells.set_tag_snapshot(_projection_snapshot(5002))
    calls = []
    original = cells.tag_projector.for_rows

    def project(row_ids):
        calls.append(tuple(row_ids))
        return original(row_ids)

    cells.tag_projector.for_rows = project
    for index in range(5001):
        projection = cells.tag_projection((str(index),))
        assert projection.state == "known" and projection.shown_members == 1
        assert bool(projection.badges) == (index % 3 == 0)
    cache = cells._tag_projections
    assert len(cache) == cache.max_entries == 4096
    assert cache.member_refs == 4096 <= cache.member_budget
    assert ("0",) not in cache
    recent = cells.tag_projection(("905",))
    before = len(calls)
    assert cells.tag_projection(("905",)) is recent and len(calls) == before
    cells.tag_projection(("5001",))
    assert ("905",) in cache and ("906",) not in cache
    assert cells.tag_projection(("905",)) is recent
    assert set(calls) == {(str(index),) for index in range(5002)}


def test_projection_cache_bounds_many_exact_scopes_and_retains_one_large_group():
    cells = _ProjectionCells()
    cells.set_tag_snapshot(_projection_snapshot(40000))
    calls = []
    original = cells.tag_projector.for_rows

    def project(row_ids):
        calls.append(frozenset(row_ids))
        return original(row_ids)

    cells.tag_projector.for_rows = project
    for offset in range(700):
        members = frozenset(str(index) for index in range(offset, offset + 128))
        projection = cells.tag_projection(members)
        assert calls[-1] == members
        assert projection.shown_members == len(members)
        assert projection.badges[0].count == sum(int(identifier) % 3 == 0 for identifier in members)
        assert cells._tag_projections.member_refs <= 40000
    cache = cells._tag_projections
    assert len(cache) <= 40000 // 128 < cache.max_entries
    assert cache.member_refs == len(cache) * 128
    assert frozenset(str(index) for index in range(128)) not in cache
    before = len(calls)
    # Ordering and duplicate member references cannot manufacture new scopes.
    assert cells.tag_projection((*reversed(tuple(members)), next(iter(members)))) is projection
    assert len(calls) == before
    all_members = frozenset(str(index) for index in range(40000))
    large = cells.tag_projection(all_members)
    assert large.shown_members == 40000 and large.badges[0].count == 13334
    assert len(cache) == 1 and cache.member_refs == cache.member_budget == 40000
    assert cells.tag_projection(all_members) is large and calls[-1] == all_members
    assert len(calls) == before + 1


def test_projection_cache_recounts_after_profile_pruning_and_resets_with_metadata():
    cells = _ProjectionCells()
    cells.set_tag_snapshot(_projection_snapshot(4))
    one = cells.tag_projection(("0",))
    group = cells.tag_projection(frozenset(("0", "1", "2")))
    # The profile model prunes obsolete groups at its projection boundary.
    cells._tag_projections = {key: value for key, value in cells._tag_projections.items() if isinstance(key, tuple)}
    assert cells.tag_projection(("0",)) is one
    assert cells._tag_projections.member_refs == 1
    assert cells.tag_projection(("2", "1", "0")) == group
    assert cells._tag_projections.member_refs == 4
    replacement = _projection_snapshot(2)
    replacement.transactions[0].tag_ids = ()
    cells.set_tag_snapshot(replacement)
    assert len(cells._tag_projections) == cells._tag_projections.member_refs == 0
    assert not cells.tag_projection(("0",)).badges
    assert cells.tag_projection(("3",)).state == "unavailable"

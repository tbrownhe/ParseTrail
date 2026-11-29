"""Native row selection must finish before form reflow changes its hit target."""

from parsetrail.gui.v2_ordinary_review import OrdinaryReviewMixin
from PySide6.QtCore import Qt

from .qt_journey_helpers import JourneyArtifacts
from .test_v2_multirow_review import workspace_rows
from .test_v2_review_cues import open_review


def test_tail_press_does_not_reflow_table_or_apply_previous_rows_draft(qtbot, qapp, tmp_path, journey_artifacts):
    workspace, _, _ = workspace_rows(tmp_path)
    window, view = open_review(qtbot, workspace)
    assert isinstance(view, OrdinaryReviewMixin)
    old_id = view._current().row_id
    assert view.batch._selection_ids == (old_id,)
    view.purpose.setCurrentIndex(view.purpose.findData("expense"))
    view.category.setCurrentIndex(view.category.findData("expense:food"))
    index = next(
        view.navigation.proxy.index(i, 1)
        for i in range(view.navigation.proxy.rowCount())
        if view.navigation.proxy.index(i, 1).data() == "Snack"
    )
    row_id = view.model.rows[view.navigation.proxy.mapToSource(index).row()].row_id
    view.table.scrollTo(index)
    # Settle the setup's queued form/scrollbar layout before measuring the
    # native press boundary. Otherwise its pre-existing width change can be
    # mistaken for a reflow caused by selecting the tail row.
    qapp.processEvents()
    point = view.table.visualRect(index).center()
    geometry = view.table.viewport().geometry()
    qtbot.mousePress(view.table.viewport(), Qt.LeftButton, pos=point)
    assert view.table.viewport().geometry() == geometry
    assert view.review_pending
    qapp.processEvents()
    assert view.table.viewport().geometry() == geometry
    assert view.batch._selection_ids == (old_id,)
    assert view.purpose.currentData() == "expense" and view.category.currentData() == "expense:food"
    qtbot.mouseRelease(view.table.viewport(), Qt.LeftButton, pos=point)
    qtbot.waitUntil(lambda: not view.review_pending)
    assert [row.row_id for row in view.navigation.selected()] == [row_id]
    assert view.batch._selection_ids == (row_id,)
    previous = view.batch._row_forms[old_id][1]
    assert (previous.purpose, previous.category) == ("expense", "expense:food")
    assert view.purpose.currentData() is None and view.category.currentData() is None
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("tail-row-after-native-release", window)

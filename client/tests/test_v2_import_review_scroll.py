"""A complete review keeps keyboard/scroll tail rows inside ancestor clips."""

from PySide6.QtCore import QRect, Qt

from .qt_journey_helpers import JourneyArtifacts
from .test_v2_import_account_review import create, group, open_import, workspace
from .test_v2_import_account_review import pickers as pickers


def test_last_row_is_revealed_through_the_outer_scroll_area(qtbot, qapp, tmp_path, journey_artifacts):
    model, source = workspace(tmp_path)
    lines = ["Date,Account,Description,Amount,ReportedBalance"]
    for i in range(61):
        account = "Checking A" if i < 60 else "Savings B"
        lines.append(f"10/{i % 28 + 1:02d}/2026,{account},Public row {i + 1},-$4.00,$996.00")
    source.write_text("\n".join(lines) + "\n", encoding="utf-8")
    window, view = open_import(qtbot, model, source, (1050, 700))
    create(qtbot, view, "Public checking", "checking")
    group(qtbot, view, 1)
    create(qtbot, view, "Public savings", "savings")
    view.next_button.click()
    table, outer = view.preview.rows, view.preview.scroll.viewport()

    def tail_visible():
        column = table.currentIndex().column() if table.currentIndex().isValid() else 0
        rect = table.visualRect(table.model().index(60, column))
        rect = QRect(table.viewport().mapTo(outer, rect.topLeft()), rect.size())
        return outer.rect().contains(rect)

    table.setFocus()
    qtbot.keyClick(table, Qt.Key_End, Qt.ControlModifier)
    qtbot.waitUntil(tail_visible)
    assert table.currentIndex().row() == 60 and view.original_pane.isVisible()
    JourneyArtifacts(journey_artifacts, qapp, (1050, 700)).capture("keyboard-tail-through-parent", view)
    qtbot.keyClick(table, Qt.Key_Home, Qt.ControlModifier)
    qtbot.waitUntil(lambda: table.currentIndex().row() == 0)
    table.verticalScrollBar().setValue(table.verticalScrollBar().maximum())
    qtbot.waitUntil(tail_visible)
    view.preview.rows_model.replace(())
    qapp.processEvents()
    assert not table.currentIndex().isValid()
    view.cancel_button.click()
    qtbot.waitUntil(lambda: window.import_worker is None and not window.inventory_pending)
    assert view.review is None and view.preview.rows_model.rowCount() == 0
    window.close()

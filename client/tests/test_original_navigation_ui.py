"""Synthetic row actions, recorded locations, independent windows and shutdown."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import textwrap
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from parsetrail.core.original_navigation import (
    OriginalResolution,
    OriginalRowRequest,
    OriginalTarget,
    original_document_targets,
)
from parsetrail.core.source_evidence import CsvCell, PdfLine
from parsetrail.gui import original_navigation as navigation
from parsetrail.gui.document_viewer import DocumentViewer
from PySide6.QtCore import QCoreApplication, QEvent, QItemSelectionModel, Qt
from PySide6.QtGui import QContextMenuEvent, QStandardItem, QStandardItemModel
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QTableView
from shiboken6 import delete, isValid

from client.tests.test_document_viewer import saved_original, synthetic_pdf, wait_until

from .scoped_preferences_helpers import isolated_preferences


@pytest.fixture(autouse=True)
def cleanup(qapp):
    assert qapp is not None
    yield
    for manager in tuple(navigation._MANAGERS):
        manager.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def target(source, location, context="Synthetic checking · Transaction B", suffix=".pdf"):
    return OriginalTarget(hashlib.sha256(source).hexdigest(), suffix, location, context=context)


def test_right_press_and_keyboard_capture_row_without_changing_selected_batch(qtbot):
    owner = QDialog()
    qtbot.addWidget(owner)
    table = QTableView(owner)
    model = QStandardItemModel(3, 1, table)
    for row, name in enumerate(("A", "B", "C")):
        model.setItem(row, 0, QStandardItem(name))
    table.setModel(model)
    table.setSelectionMode(QTableView.MultiSelection)
    table.selectRow(0)
    table.selectRow(2)
    table.setCurrentIndex(model.index(0, 0))
    # Setting the current index is distinct from the staged batch selection.
    table.selectRow(2)
    table.show()
    owner.show()
    captured = []

    def request(index):
        captured.append(index.row())
        return OriginalRowRequest(str(index.row()), context=index.data())

    helper = navigation.install_original_navigation(table, owner, request)
    before = [(index.row(), index.column()) for index in table.selectedIndexes()]
    point = table.visualRect(model.index(1, 0)).center()
    QTest.mousePress(table.viewport(), Qt.RightButton, pos=point)
    try:
        assert [(index.row(), index.column()) for index in table.selectedIndexes()] == before
        helper.show_menu(point)
        assert captured == [1]
        assert "B" == helper._menu.actions()[0].text()
        assert helper._menu.actions()[1].text() == "See in original document"
        helper._menu.close()
    finally:
        QTest.mouseRelease(table.viewport(), Qt.RightButton, pos=point)
    assert QApplication.mouseButtons() == Qt.NoButton
    qtbot.wait(50)
    QTest.keyClick(table, Qt.Key_Menu)
    assert captured[-1] == table.currentIndex().row()
    helper._menu.close()
    qtbot.wait(50)
    owner.close()


@pytest.mark.parametrize("preceding_shortcut", [None, Qt.Key_Menu, Qt.Key_F10])
def test_keyboard_context_event_targets_current_row_even_when_event_position_is_elsewhere(qtbot, preceding_shortcut):
    owner = QDialog()
    qtbot.addWidget(owner)
    table = QTableView(owner)
    model = QStandardItemModel(2, 1, table)
    model.setItem(0, 0, QStandardItem("Focused breakfast"))
    model.setItem(1, 0, QStandardItem("Pointer snack"))
    table.setModel(model)
    table.setCurrentIndex(model.index(0, 0))
    captures = []

    def request(index):
        captures.append(index.row())
        return OriginalRowRequest(str(index.row()), context=index.data())

    helper = navigation.install_original_navigation(table, owner, request)
    owner.show()
    point = table.visualRect(model.index(1, 0)).center()
    if preceding_shortcut is not None:
        QTest.keyClick(
            table, preceding_shortcut, Qt.ShiftModifier if preceding_shortcut == Qt.Key_F10 else Qt.NoModifier
        )
        first_menu = helper._menu
    event = QContextMenuEvent(QContextMenuEvent.Keyboard, point, table.viewport().mapToGlobal(point))
    QCoreApplication.sendEvent(table.viewport(), event)
    try:
        assert table.currentIndex().row() == 0
        assert helper._menu.actions()[0].text() == "Focused breakfast"
        assert captures == [0]
        if preceding_shortcut is not None:
            assert helper._menu is first_menu
    finally:
        helper._menu.close()
        qtbot.wait(50)


@pytest.mark.parametrize("shortcut", [Qt.Key_Menu, Qt.Key_F10])
def test_qt_popup_keyboard_activation_uses_focused_row_without_changing_batch(qtbot, monkeypatch, shortcut):
    owner = QDialog()
    qtbot.addWidget(owner)
    table = QTableView(owner)
    model = QStandardItemModel(3, 1, table)
    for row, label in enumerate(("Selected A", "Focused breakfast", "Selected C")):
        model.setItem(row, 0, QStandardItem(label))
    table.setModel(model)
    table.setSelectionMode(QTableView.MultiSelection)
    table.selectRow(0)
    table.selectRow(2)
    table.selectionModel().setCurrentIndex(model.index(1, 0), QItemSelectionModel.NoUpdate)
    before = tuple((index.row(), index.column()) for index in table.selectedIndexes())
    assert {row for row, _column in before} == {0, 2} and table.currentIndex().row() == 1
    expected = OriginalRowRequest("captured-breakfast", context="Focused breakfast")
    calls = []
    manager = SimpleNamespace(navigate=lambda *args, **kwargs: calls.append((args, kwargs)))
    monkeypatch.setattr(navigation, "navigation_manager", lambda *_args, **_kwargs: manager)
    helper = navigation.install_original_navigation(
        table,
        owner,
        lambda index: (
            expected if index.row() == 1 else OriginalRowRequest(f"other-{index.row()}", context=index.data())
        ),
    )
    owner.show()
    QTest.keyClick(table, shortcut, Qt.ShiftModifier if shortcut == Qt.Key_F10 else Qt.NoModifier)
    popup = QApplication.activePopupWidget()
    assert popup is helper._menu
    assert popup.actions()[0].text() == "Focused breakfast"
    QTest.keyClick(popup, Qt.Key_Down)
    assert popup.activeAction().text() == "See in original document"
    QTest.keyClick(popup, Qt.Key_Return)
    assert len(calls) == 1 and calls[0][0] == (owner, expected)
    assert tuple((index.row(), index.column()) for index in table.selectedIndexes()) == before
    assert table.currentIndex().row() == 1
    qtbot.wait(50)


def test_pdf_target_missing_page_and_latest_navigation_supersedes_search(qtbot):
    source = synthetic_pdf()
    viewer = DocumentViewer(
        saved_original(source),
        independent=True,
        navigation_target=target(source, PdfLine(kind="pdf_line", page=2, line=1)),
    )
    wait_until(lambda: not viewer.pending)
    assert viewer.page.value() == 2
    viewer.find_text.setText("statement")
    viewer._search()
    viewer.view.navigate_target(target(source, PdfLine(kind="pdf_line", page=2, line=1), "Latest target"))
    qtbot.wait(250)
    assert viewer.page.value() == 2 and viewer.heading.text() == "Latest target"
    viewer.view.navigate_target(target(source, PdfLine(kind="pdf_line", page=99, line=1)))
    assert "outside this PDF" in viewer.scope.text()
    viewer.view.navigate_target(target(source, None))
    assert "missing" in viewer.scope.text()
    viewer.close()


def test_csv_logical_record_multiline_cell_and_limit_fallback(monkeypatch):
    from parsetrail.gui import document_viewer as module

    monkeypatch.setattr(module, "MAX_CSV_ROWS", 1)
    source = b'Code,Description\n0001,"first\nsecond"\n0002,last\n'
    viewer = DocumentViewer(
        saved_original(source, ".csv"),
        independent=True,
        navigation_target=target(source, CsvCell(kind="csv_cell", row=2, column=2), suffix=".csv"),
    )
    wait_until(lambda: not viewer.pending)
    assert viewer.csv_table.currentIndex().row() == 0
    assert viewer.csv_model.headerData(0, Qt.Vertical) == "2"
    assert viewer.csv_cell.toPlainText() == "first\nsecond"
    assert "record 2, column 2" in viewer.scope.text() and "limit reached" in viewer.scope.text()
    viewer.view.navigate_target(target(source, CsvCell(kind="csv_cell", row=3, column=2), suffix=".csv"))
    assert not viewer.csv_table.currentIndex().isValid()
    assert "location not selected" in viewer.scope.text()
    viewer.close()


def test_origin_close_pending_and_ready_reuse_zoom_and_separate_sources(tmp_path):
    source = synthetic_pdf()
    path = tmp_path / "public-synthetic.pdf"
    path.write_bytes(source)
    owner = QDialog()
    owner.show()
    manager = navigation.OriginalNavigationManager(None)
    first = target(source, PdfLine(kind="pdf_line", page=1, line=1))
    manager.navigate(owner, first, selected_path=path, expected_sha256=first.source_sha256)
    operation = manager.operations[first.source_sha256]
    owner.reject()
    wait_until(lambda: not operation.pending)
    viewer = operation.viewer
    assert viewer.ready and viewer.isVisible() and viewer.parent() is None
    viewer.zoom_in.click()
    zoom = viewer.pdf_view.zoomFactor()
    manager.navigate(
        None,
        target(source, PdfLine(kind="pdf_line", page=2, line=1)),
        selected_path=path,
        expected_sha256=first.source_sha256,
    )
    assert operation.viewer is viewer and viewer.page.value() == 2
    assert viewer.pdf_view.zoomFactor() == zoom
    second_source = b"Code,Amount\n0001,0.00\n"
    second_path = tmp_path / "public-synthetic.csv"
    second_path.write_bytes(second_source)
    second = target(second_source, CsvCell(kind="csv_cell", row=2, column=1), suffix=".csv")
    manager.navigate(None, second, selected_path=second_path, expected_sha256=second.source_sha256)
    wait_until(lambda: manager.operations[second.source_sha256].viewer is not None)
    assert len(manager.operations) == 2 and viewer.isVisible()
    manager.close()
    assert viewer._saved is None and viewer.pdf_document.pageCount() == 0


def test_multiple_locations_and_group_members_require_explicit_choice():
    source = synthetic_pdf()
    manager = navigation.OriginalNavigationManager(None)
    targets = (
        target(source, PdfLine(kind="pdf_line", page=1, line=1)),
        target(source, PdfLine(kind="pdf_line", page=2, line=1)),
    )
    manager.navigate(None, targets)
    assert len(manager.choices) == 1 and not manager.operations
    choice = next(iter(manager.choices))
    assert choice.findChild(navigation.QListWidget).currentRow() == -1
    choice.reject()


def test_parser_row_multifield_pdf_locations_coalesce_only_same_page():
    saved = saved_original()
    row = saved.evidence.payload.accounts[0].rows[0]
    locations = (
        *row.date.locations,
        *row.description.locations,
        *row.amount.locations,
        *(fragment.location for fragment in row.fragments),
    )
    assert len(locations) > 1
    manager = navigation.OriginalNavigationManager(None)
    results = []
    targets = tuple(
        OriginalTarget(saved.evidence.source_sha256, ".pdf", location, row_id=row.row_id, context="Parser transaction")
        for location in locations
    )
    manager._choose(targets, results.append)
    pages = {location.page for location in locations}
    if len(pages) == 1:
        assert len(results) == 1 and not manager.choices
    else:
        assert not results and len(manager.choices) == 1
        listing = next(iter(manager.choices)).findChild(navigation.QListWidget)
        assert listing.count() == len(pages)


def test_distinct_row_identities_same_pdf_page_remain_explicit_choices():
    source = synthetic_pdf()
    manager = navigation.OriginalNavigationManager(None)
    same_description = target(source, PdfLine(kind="pdf_line", page=1, line=8), "Repeated payment")
    rows = (
        replace(same_description, row_id="row-A", primary_location=same_description.location),
        replace(
            same_description,
            row_id="row-B",
            location=PdfLine(kind="pdf_line", page=1, line=9),
            primary_location=PdfLine(kind="pdf_line", page=1, line=9),
        ),
    )
    opened = []
    manager._choose(rows, opened.append)
    assert not opened
    listing = next(iter(manager.choices)).findChild(navigation.QListWidget)
    assert listing.count() == 2
    assert "recorded line 8" in listing.item(0).text() and "recorded line 9" in listing.item(1).text()


def test_primary_transaction_anchor_bypasses_header_and_continuation_choices():
    source = synthetic_pdf()
    primary = PdfLine(kind="pdf_line", page=2, line=7)
    locations = (PdfLine(kind="pdf_line", page=1, line=2), primary, PdfLine(kind="pdf_line", page=3, line=1))
    targets = tuple(
        replace(target(source, location), row_id="exact-row", primary_location=primary) for location in locations
    )
    manager = navigation.OriginalNavigationManager(None)
    opened = []
    manager._choose(targets, opened.append)
    assert len(opened) == 1 and opened[0].location == primary and not manager.choices


def test_single_supporting_location_without_row_primary_opens_qualified_full_document():
    source = synthetic_pdf()
    supporting = replace(target(source, PdfLine(kind="pdf_line", page=1, line=2)), row_id="exact-row")
    manager = navigation.OriginalNavigationManager(None)
    opened = []
    manager._choose((supporting,), opened.append)
    assert len(opened) == 1 and opened[0].location is None
    assert any("No reliable primary transaction page" in text for text in opened[0].qualifications)


@pytest.mark.parametrize("description", ["Payment $20.00", "payment $20.00", "Second   page - orchid\nPayment  $20.00"])
def test_unique_full_description_on_recorded_page_uses_qt_search_geometry(description):
    source = synthetic_pdf()
    selected = replace(target(source, PdfLine(kind="pdf_line", page=2, line=2)), printed_description=description)
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=selected)
    try:
        wait_until(lambda: not viewer.pending and "Checking" not in viewer.scope.text())
        assert viewer.ready and viewer.page.value() == 2
        assert "Unique full-description match highlighted" in viewer.scope.text()
        assert viewer.pdf_view.searchModel() is viewer._auto_search_model
        results = viewer._auto_search_model.resultsOnPage(1)
        assert len(results) == 1 and results[0].rectangles()
        assert len(results[0].rectangles()) == (2 if "orchid" in description else 1)
        assert viewer.find_text.text() == "" and viewer.pdf_view.currentSearchResultIndex() == -1
    finally:
        viewer.close()


def _five_page_find_pdf():
    from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page

    pages = (
        ("Public synthetic cover",),
        ("Transaction Merchant Name or Transaction Description $ Amount", "10/02 CAFE BREAKFAST 10.00"),
        ("Public synthetic continuation information", "This page has no financial activity."),
        ("Public synthetic terms", "Retained original inspection practice."),
        (
            "Transaction Merchant Name or Transaction Description $ Amount",
            "10/06 PAYMENT THANK YOU -30.00",
            "10/08 CAFE DINNER 20.00",
        ),
    )
    return pdf_document(tuple(text_page(*lines) for lines in pages))


def test_first_manual_find_reaches_later_page_without_next_match(qtbot):
    source = _five_page_find_pdf()
    selected = replace(target(source, PdfLine(kind="pdf_line", page=2, line=1)), printed_description="CAFE BREAKFAST")
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=selected)
    viewer.resize(1050, 700)
    viewer.show()
    try:
        qtbot.waitUntil(lambda: not viewer.pending and "Unique full-description" in viewer.scope.text())
        viewer.next_page.click()
        assert viewer.page.value() == 3 and viewer._auto_description is None
        viewer.page_text_toggle.setChecked(True)
        viewer.view._focus_find()
        default_clicks = []
        viewer.previous_page.clicked.connect(lambda: default_clicks.append("previous"))
        QTest.keyClicks(viewer.find_text, "CAFE DINNER")
        QTest.keyClick(viewer.find_text, Qt.Key_Return)
        assert not default_clicks
        qtbot.waitUntil(lambda: viewer.find_count.text() == "1 of 1")
        qtbot.wait(150)
        assert viewer.page.value() == 5
        assert viewer.pdf_view.pageNavigator().currentPage() == 4
        assert "CAFE DINNER" in viewer.page_text.toPlainText()
    finally:
        viewer.close()


def test_first_manual_find_never_navigates_inside_pdf_paint(monkeypatch, qtbot):
    from parsetrail.gui import document_viewer as module

    base = module.QPdfView

    class PaintProbe(base):
        in_paint = False

        def paintEvent(self, event):
            self.in_paint = True
            try:
                super().paintEvent(event)
            finally:
                self.in_paint = False

    monkeypatch.setattr(module, "QPdfView", PaintProbe)
    viewer = module.DocumentViewer(saved_original(_five_page_find_pdf()), initial_page=5)
    viewer.resize(1050, 700)
    viewer.show()
    try:
        qtbot.waitUntil(lambda: not viewer.pending)
        qtbot.wait(50)
        observations = []
        viewer.pdf_view.pageNavigator().jumped.connect(lambda _link: observations.append(viewer.pdf_view.in_paint))
        viewer.find_text.setText("CAFE DINNER")
        viewer.view._search()
        assert viewer.search_model.count() == 0
        viewer.pdf_view.viewport().repaint()  # Qt's lazy page search emits countChanged during painting.
        qtbot.waitUntil(lambda: viewer.find_count.text() == "1 of 1")
        assert observations and not any(observations)
        assert viewer.page.value() == 5
    finally:
        viewer.close()


def test_manual_return_submits_latest_query_and_stops_old_debounce(qtbot):
    viewer = DocumentViewer(saved_original(_five_page_find_pdf()), initial_page=3)
    viewer.show()
    try:
        qtbot.waitUntil(lambda: not viewer.pending)
        viewer.find_text.setText("CAFE DINNER")
        viewer.view._search()
        viewer.search_model.updatePage(4)  # Result queued, not yet delivered.
        viewer.find_text.setText("CAFE BREAKFAST")
        queries = []
        viewer.search_model.searchStringChanged.connect(lambda: queries.append(viewer.search_model.searchString()))
        QTest.keyClick(viewer.find_text, Qt.Key_Return)
        assert viewer.search_model.searchString() == "CAFE BREAKFAST"
        assert not viewer._search_timer.isActive()
        qtbot.waitUntil(lambda: viewer.find_count.text() == "1 of 1")
        qtbot.wait(250)
        assert queries == ["CAFE BREAKFAST"]
        assert viewer.page.value() == 2
    finally:
        viewer.close()


def test_manual_navigation_supersedes_pending_first_find_jump(qtbot):
    viewer = DocumentViewer(saved_original(_five_page_find_pdf()), initial_page=3)
    viewer.show()
    try:
        qtbot.waitUntil(lambda: not viewer.pending)
        viewer.find_text.setText("CAFE DINNER")
        viewer.view._search()
        viewer.search_model.updatePage(4)
        viewer.page.setValue(2)
        qtbot.waitUntil(lambda: viewer.find_next.isEnabled())
        assert viewer.page.value() == 2
        viewer.find_next.click()
        assert viewer.page.value() == 5 and viewer.find_count.text() == "1 of 1"
    finally:
        viewer.close()


@pytest.mark.parametrize("case", ["repeated", "absent", "empty_text"])
def test_description_fallback_retains_recorded_page_without_guessing(case):
    source = synthetic_pdf()
    description = "Payment"
    expected = "more than once"
    if case == "repeated":
        original = b"Second page - orchid"
        source = source.replace(original, b"Payment".ljust(len(original)))
    elif case == "absent":
        description, expected = "Synthetic statement", "not found on the recorded page"
    else:
        for original in (b"Second page - orchid", b"Payment $20.00"):
            source = source.replace(original, b" ".ljust(len(original)))
        expected = "No searchable text"
    selected = replace(target(source, PdfLine(kind="pdf_line", page=2, line=2)), printed_description=description)
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=selected)
    try:
        wait_until(lambda: not viewer.pending and "Checking" not in viewer.scope.text())
        assert viewer.page.value() == 2 and expected in viewer.scope.text()
        assert viewer._auto_description is None and viewer.pdf_view.searchModel() is viewer.search_model
    finally:
        viewer.close()


def test_description_embedded_in_larger_word_is_not_an_automatic_match():
    source = synthetic_pdf().replace(b"Payment $20.00", b"PAYMENTX STORE")
    selected = replace(target(source, PdfLine(kind="pdf_line", page=2, line=2)), printed_description="Payment")
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=selected)
    try:
        wait_until(lambda: not viewer.pending and "Checking" not in viewer.scope.text())
        assert viewer.page.value() == 2 and "not found on the recorded page" in viewer.scope.text()
        assert viewer.pdf_view.searchModel() is viewer.search_model and viewer._auto_description is None
    finally:
        viewer.close()


def test_reentrant_new_target_supersedes_old_description_before_geometry(monkeypatch, qtbot):
    source = synthetic_pdf()
    first = replace(target(source, PdfLine(kind="pdf_line", page=1, line=1)), printed_description="Synthetic statement")
    latest = replace(
        target(source, PdfLine(kind="pdf_line", page=2, line=2), "Latest target"), printed_description="Payment $20.00"
    )
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=first)
    try:
        wait_until(lambda: not viewer.pending)
        original = viewer.pdf_document.getAllText
        changed = []

        def change_during_text(page):
            selection = original(page)
            if not changed:
                changed.append(True)
                viewer.view.navigate_target(latest)
            return selection

        monkeypatch.setattr(viewer.pdf_document, "getAllText", change_during_text)
        viewer.view.navigate_target(first)
        viewer.view._highlight_description()
        qtbot.waitUntil(lambda: "Unique full-description" in viewer.scope.text())
        assert changed and viewer.page.value() == 2 and viewer.heading.text() == "Latest target"
        assert viewer._auto_search_model.searchString() == "Payment $20.00"
    finally:
        viewer.close()


def test_automatic_description_is_page_local_and_does_not_scan_background(qtbot):
    source = synthetic_pdf()
    original = b"Synthetic statement"
    source = source.replace(original, b"Payment $20.00".ljust(len(original)))
    selected = replace(target(source, PdfLine(kind="pdf_line", page=2, line=2)), printed_description="Payment $20.00")
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=selected)
    try:
        wait_until(lambda: not viewer.pending and "Checking" not in viewer.scope.text())
        assert viewer._auto_search_model.count() == 1
        qtbot.wait(350)
        assert viewer._auto_search_model.count() == 1 and viewer.page.value() == 2
    finally:
        viewer.close()


def test_repeated_page_highlight_timer_clear_and_detach_have_no_native_timer_warnings(qtbot, qtlog):
    source = synthetic_pdf()
    selected = replace(target(source, PdfLine(kind="pdf_line", page=2, line=2)), printed_description="Payment $20.00")
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=selected)
    wait_until(lambda: not viewer.pending)
    try:
        for _number in range(5):
            viewer.view.navigate_target(selected)
            qtbot.waitUntil(lambda: "Unique full-description" in viewer.scope.text())
            qtbot.wait(130)  # Qt's automatic-search timer interval is 100ms.
            assert viewer._auto_search_model.count() == 1
            viewer.view._focus_find()
            qtbot.wait(130)
            assert viewer._auto_description is None and viewer._auto_search_model.searchString() == ""
        automatic_search = viewer._auto_search_model
        viewer.close()
        assert not isValid(automatic_search) and viewer._auto_search_model is None
        assert viewer.pdf_document.pageCount() == 0
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(viewer)
        assert not [
            record.message
            for record in qtlog.records
            if "killTimer" in record.message or "startTimer" in record.message or "QBasicTimer" in record.message
        ]
    finally:
        if isValid(viewer):
            viewer.close()


def test_manual_navigation_search_and_latest_target_cancel_automatic_description(qtbot):
    source = synthetic_pdf()
    first = replace(target(source, PdfLine(kind="pdf_line", page=1, line=1)), printed_description="Synthetic statement")
    latest = replace(
        target(source, PdfLine(kind="pdf_line", page=2, line=2), "Latest target"), printed_description="Payment $20.00"
    )
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=first)
    try:
        wait_until(lambda: not viewer.pending)
        viewer.view.navigate_target(first)
        viewer.view.navigate_target(latest)
        qtbot.waitUntil(lambda: "Unique full-description" in viewer.scope.text())
        assert viewer.page.value() == 2 and viewer.heading.text() == "Latest target"
        viewer.view.navigate_target(latest)
        viewer.previous_page.click()
        qtbot.wait(250)
        assert viewer.page.value() == 1 and viewer._auto_description is None
        assert viewer.pdf_view.searchModel() is viewer.search_model
        viewer.view.navigate_target(latest)
        viewer.find_text.setText("statement")
        qtbot.waitUntil(lambda: viewer.page.value() == 1)
        assert viewer._auto_description is None and viewer.pdf_view.searchModel() is viewer.search_model
        viewer.view._highlight_description()  # A stale deferred delivery has no remaining authority.
        assert viewer.page.value() == 1 and viewer.find_text.text() == "statement"
    finally:
        viewer.close()


@pytest.mark.parametrize("limit", ["pages", "text", "description"])
def test_description_highlight_limits_are_explicit_and_preserve_page(monkeypatch, limit):
    from parsetrail.gui import document_viewer as module

    monkeypatch.setattr(
        module,
        {
            "pages": "MAX_AUTO_HIGHLIGHT_PAGES",
            "text": "MAX_AUTO_HIGHLIGHT_TEXT",
            "description": "MAX_AUTO_HIGHLIGHT_DESCRIPTION",
        }[limit],
        1,
    )
    source = synthetic_pdf()
    selected = replace(target(source, PdfLine(kind="pdf_line", page=2, line=2)), printed_description="Payment $20.00")
    viewer = DocumentViewer(saved_original(source), independent=True, navigation_target=selected)
    try:
        wait_until(lambda: not viewer.pending and "Checking" not in viewer.scope.text())
        assert viewer.page.value() == 2 and "limit" in viewer.scope.text()
        assert viewer._auto_description is None
    finally:
        viewer.close()


def test_close_session_during_pending_selected_read_drains_without_window(monkeypatch, tmp_path):
    from parsetrail.gui import original_document as opener

    source = synthetic_pdf()
    started, release = threading.Event(), threading.Event()
    original = opener.read_selected_original

    def delayed(*args, **kwargs):
        started.set()
        assert release.wait(5)
        return original(*args, **kwargs)

    monkeypatch.setattr(opener, "read_selected_original", delayed)
    path = tmp_path / "public-pending.pdf"
    path.write_bytes(source)
    manager = navigation.OriginalNavigationManager(None)
    selected = target(source, PdfLine(kind="pdf_line", page=2, line=1))
    manager.navigate(None, selected, selected_path=path, expected_sha256=selected.source_sha256)
    operation = manager.operations[selected.source_sha256]
    try:
        wait_until(started.is_set)
        manager.close()
        release.set()
        wait_until(lambda: not operation.pending)
        assert operation.viewer is None and operation._reader is None
    finally:
        release.set()


def test_close_and_immediate_reopen_keeps_new_operation_after_old_deletion(tmp_path):
    source = synthetic_pdf()
    path = tmp_path / "public-reopen.pdf"
    path.write_bytes(source)
    manager = navigation.OriginalNavigationManager(None)
    selected = target(source, PdfLine(kind="pdf_line", page=2, line=1))
    manager.navigate(None, selected, selected_path=path, expected_sha256=selected.source_sha256)
    previous = manager.operations[selected.source_sha256]
    wait_until(lambda: not previous.pending)
    previous.viewer.close()
    manager.navigate(None, selected, selected_path=path, expected_sha256=selected.source_sha256)
    current = manager.operations[selected.source_sha256]
    assert current is not previous
    wait_until(lambda: not current.pending)
    assert manager.operations[selected.source_sha256] is current and current.viewer.ready


def test_direct_and_member_intents_supersede_old_resolver_completion(monkeypatch):
    manager = navigation.OriginalNavigationManager(None)
    submitted, opened = [], []
    manager.jobs = SimpleNamespace(
        cancel_reads=lambda: None, close=lambda: None, submit=lambda key, command: submitted.append((key, command))
    )
    monkeypatch.setattr(manager, "_open", lambda item, *_args: opened.append(item))
    request = OriginalRowRequest("captured-row", context="Older request")
    source = synthetic_pdf()
    latest = target(source, PdfLine(kind="pdf_line", page=2, line=1), "Latest direct target")
    old_result = OriginalResolution("synthetic-identity", (target(source, PdfLine(kind="pdf_line", page=1, line=1)),))
    manager.navigate(None, request)
    first_generation = submitted[-1][0]
    manager.navigate(None, latest)
    manager._resolved(first_generation, old_result)
    assert opened == [latest]
    manager.navigate(None, request)
    second_generation = submitted[-1][0]
    manager.navigate(
        None,
        tuple(
            OriginalRowRequest(str(number), context=f"Member {number}") for number in range(navigation.MAX_REQUESTS + 1)
        ),
    )
    manager._resolved(second_generation, old_result)
    assert opened == [latest] and len(manager.choices) == 1


def test_parser_csv_row_prefers_record_over_redundant_cells():
    from parsetrail.core.source_pipeline import build_source_evidence

    from client.tests.test_reviewed_journal import DEFINITION, SOURCE

    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    row = evidence.payload.rows[0]
    locations = (
        *row.date.locations,
        *row.description.locations,
        *row.amount.locations,
        *(fragment.location for fragment in row.fragments),
    )
    assert any(location.kind == "csv_row" for location in locations)
    assert any(location.kind == "csv_cell" for location in locations)
    targets = original_document_targets(evidence.source_sha256, ".csv", tuple(locations), context="CSV transaction")
    targets = tuple(replace(item, row_id=row.row_id) for item in targets)
    manager = navigation.OriginalNavigationManager(None)
    selected = []
    manager._choose(targets, selected.append)
    assert len(selected) == 1 and selected[0].location.kind == "csv_row"


def test_reused_encrypted_original_retains_unlocked_state_and_latest_target(tmp_path):
    source = synthetic_pdf(password="synthetic-password")
    path = tmp_path / "public-encrypted.pdf"
    path.write_bytes(source)
    manager = navigation.OriginalNavigationManager(None)
    selected = target(source, PdfLine(kind="pdf_line", page=1, line=1))
    manager.navigate(None, selected, selected_path=path, expected_sha256=selected.source_sha256)
    operation = manager.operations[selected.source_sha256]
    wait_until(lambda: operation.viewer is not None and operation.viewer.needs_password)
    viewer = operation.viewer
    latest = target(source, PdfLine(kind="pdf_line", page=2, line=1), "Latest encrypted target")
    manager.navigate(None, latest, selected_path=path, expected_sha256=selected.source_sha256)
    viewer.password.setText("synthetic-password")
    viewer.unlock.click()
    wait_until(lambda: not operation.pending)
    assert viewer.ready and viewer.page.value() == 2
    manager.navigate(None, selected, selected_path=path, expected_sha256=selected.source_sha256)
    assert operation.viewer is viewer and viewer.ready and not viewer.needs_password and viewer.page.value() == 1


def test_window_resource_limit_is_explicit_and_does_not_evict_open_work(monkeypatch):
    manager = navigation.OriginalNavigationManager(None)
    source = synthetic_pdf()
    selected = target(source, PdfLine(kind="pdf_line", page=1, line=1))
    # Existing open slots need not load additional PDFs to prove admission behavior.
    manager.operations = {f"slot-{number}": None for number in range(navigation.MAX_ORIGINAL_WINDOWS)}
    messages = []
    monkeypatch.setattr(manager, "_notice", messages.append)
    manager._open(selected)
    assert len(manager.operations) == navigation.MAX_ORIGINAL_WINDOWS
    assert messages and "Close an original window" in messages[0]
    manager.operations.clear()


@pytest.mark.parametrize("session_host", [False, True])
def test_origin_workspace_attribute_never_owns_navigation_session(session_host):
    session = QDialog() if session_host else None
    workspace = SimpleNamespace(profile_path=None, preferences_paths=isolated_preferences(None))
    if session is not None:
        session._original_navigation_session_owner = True
        session.workspace = workspace
    origin = QDialog(session)
    origin.workspace = workspace  # Ordinary review dialogs also expose this.
    manager = navigation.navigation_manager(origin)
    assert manager.parent() is not origin
    if session is not None:
        assert manager.parent() is session
    saved = saved_original()
    selected = target(saved.source, PdfLine(kind="pdf_line", page=2, line=1))
    manager.navigate(origin, selected, saved=saved)
    operation = manager.operations[selected.source_sha256]
    wait_until(lambda: not operation.pending)
    viewer = operation.viewer
    delete(origin)
    assert isValid(viewer) and viewer.ready and viewer.isVisible()
    if session is not None:
        another_origin = QDialog(session)
        another_origin.workspace = workspace
        assert navigation.navigation_manager(another_origin) is manager
        navigation.close_original_navigation(session)
        delete(session)
    else:
        manager.close()


def test_profile_readmission_scope_retires_cached_originals_but_revision_does_not(monkeypatch):
    from parsetrail.core.profile_service import ProfileToken

    saved = saved_original()
    selected = target(saved.source, PdfLine(kind="pdf_line", page=2, line=1))
    manager = navigation.OriginalNavigationManager(None)
    manager.navigate(None, selected, saved=saved)
    operation = manager.operations[selected.source_sha256]
    wait_until(lambda: not operation.pending)
    viewer = operation.viewer
    token = ProfileToken("profile-A", (5, 101), "session", 1, 1, "prefs")
    manager.jobs = SimpleNamespace(token=token, close=lambda: None)
    monkeypatch.setattr(manager, "_choose", lambda *_args, **_kwargs: None)
    manager._resolved(manager._navigation_generation, OriginalResolution("profile-A", (selected,)))
    manager.jobs.token = replace(token, revision=2, generation=2)
    manager._resolved(manager._navigation_generation, OriginalResolution("profile-A", (selected,)))
    assert viewer.ready and manager.operations[selected.source_sha256] is operation
    # Re-admission of a replacement at the same path delivers a new UUID/inode.
    manager.jobs.token = replace(token, profile_id="profile-B", file_instance=(5, 202), generation=3)
    manager._resolved(manager._navigation_generation, OriginalResolution("profile-B", (selected,)))
    assert viewer._saved is None and not manager.operations
    assert manager._profile_scope == ("profile-B", (5, 202), "session")


def test_resolution_uuid_mismatch_is_refused_without_opening(monkeypatch):
    from parsetrail.core.profile_service import ProfileToken

    manager = navigation.OriginalNavigationManager(None)
    manager.jobs = SimpleNamespace(
        token=ProfileToken("current", (5, 202), "session", 1, 1, "prefs"), close=lambda: None
    )
    opened, notices = [], []
    monkeypatch.setattr(manager, "_open", opened.append)
    monkeypatch.setattr(manager, "_notice", notices.append)
    source = synthetic_pdf()
    selected = target(source, PdfLine(kind="pdf_line", page=2, line=1))
    manager._resolved(0, OriginalResolution("obsolete", (selected,)))
    assert not opened and "no longer matches" in notices[0]


def test_unsupported_original_format_refuses_before_reading(monkeypatch):
    manager = navigation.OriginalNavigationManager(None)
    notices = []
    monkeypatch.setattr(manager, "_notice", notices.append)
    monkeypatch.setattr(navigation, "OriginalDocumentOpen", lambda **_kwargs: pytest.fail("unsupported original read"))
    selected = OriginalTarget(
        "0" * 64,
        ".xlsx",
        context="Synthetic spreadsheet transaction",
        qualifications=("This document format has no in-app location viewer.",),
    )
    manager._open(selected, selected_path=Path("unused-public.xlsx"), expected_sha256=selected.source_sha256)
    assert not manager.operations and "no in-app document viewer" in notices[0]


def test_notice_keeps_source_text_literal_and_modeless():
    manager = navigation.OriginalNavigationManager(None)
    manager._notice("<b>Merchant & source</b>")
    notice = next(iter(manager.choices))
    assert notice.textFormat() == Qt.PlainText
    assert notice.windowModality() == Qt.NonModal
    assert notice.text() == "<b>Merchant & source</b>"
    notice.close()


@pytest.mark.parametrize("code", ["request_limit", "result_limit", "location_limit"])
def test_bounded_resolution_failure_directs_smaller_selection_without_partial_targets(monkeypatch, code):
    manager = navigation.OriginalNavigationManager(None)
    notices = []
    monkeypatch.setattr(manager, "_notice", notices.append)
    manager._failed(0, navigation.OriginalNavigationError(f"original_navigation_{code}"))
    assert len(notices) == 1 and "Select one transaction or a smaller set" in notices[0]
    assert "No partial source locations were opened" in notices[0]
    assert not manager.operations and not manager.choices
    manager._navigation_generation = 1
    manager._failed(0, navigation.OriginalNavigationError(f"original_navigation_{code}"))
    assert len(notices) == 1  # Superseded failures cannot replace the current intent.


def test_actual_workspace_profile_switch_releases_cached_original(qtbot, tmp_path, monkeypatch):
    from parsetrail.core.extraction_canonical import source_observation_reference
    from parsetrail.core.profile_store import ProfileStore
    from parsetrail.core.source_pipeline import build_source_evidence
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QMessageBox

    from client.tests.test_document_browser import _populated_workspace, wait_for_inventory
    from client.tests.test_workspace_window import DEFINITION, SOURCE

    monkeypatch.setattr(QMessageBox, "warning", lambda _parent, title, message: pytest.fail(f"{title}: {message}"))
    workspace = _populated_workspace(tmp_path)
    second_path = tmp_path / "separate-synthetic.db"
    with ProfileStore.create(second_path) as second:
        second_identity = second.profile_identity()
    evidence = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    row = evidence.payload.rows[0]
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    window.show()
    try:
        wait_for_inventory(window)
        manager = navigation.navigation_manager(window)
        manager.navigate(
            window,
            OriginalRowRequest(
                source_observation_reference(evidence, row.row_id), context="Synthetic checking · Coffee"
            ),
        )
        qtbot.waitUntil(lambda: bool(manager.operations), timeout=10000)
        operation = manager.operations[evidence.source_sha256]
        qtbot.waitUntil(lambda: not operation.pending, timeout=10000)
        viewer, jobs = operation.viewer, manager.jobs
        assert viewer.ready and viewer.isVisible() and viewer.csv_model.headerData(0, Qt.Vertical) == "2"
        assert manager.parent() is window
        window._switch_profile(second_path)
        wait_for_inventory(window)
        assert window.workspace.profile_path == second_path.resolve()
        assert window.profile_jobs.profile == second_path.resolve()
        assert window.profile_jobs.token.profile_id == second_identity
        assert manager._closed and not manager.operations and not manager.choices
        assert jobs._closed and not jobs.pending
        assert not operation.pending and not operation._read_pending and operation.viewer is None
        assert viewer._saved is None
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        assert not isValid(manager) and not isValid(viewer) and not isValid(operation)
        fresh_manager = navigation.navigation_manager(window)
        assert fresh_manager is not manager and fresh_manager.profile == second_path.resolve()
        assert not fresh_manager.operations
    finally:
        window.close()


def test_late_accept_from_superseded_chooser_cannot_reopen_old_target(monkeypatch):
    source = synthetic_pdf()
    manager = navigation.OriginalNavigationManager(None)
    opened = []
    monkeypatch.setattr(manager, "_open", lambda selected, *_args: opened.append(selected))
    old = target(source, PdfLine(kind="pdf_line", page=1, line=1), "Older target")
    other = target(source, PdfLine(kind="pdf_line", page=2, line=1), "Other older target")
    latest = target(source, PdfLine(kind="pdf_line", page=2, line=2), "Latest target")
    manager.navigate(None, (old, other))
    choice = next(iter(manager.choices))
    choice.findChild(navigation.QListWidget).setCurrentRow(0)
    manager.navigate(None, latest)
    assert opened == [latest]
    choice.accept()  # A queued native completion can arrive before DeferredDelete.
    assert opened == [latest]


def test_retired_chooser_cannot_accept_again_with_same_navigation_generation(monkeypatch):
    source = synthetic_pdf()
    manager = navigation.OriginalNavigationManager(None)
    opened = []
    monkeypatch.setattr(manager, "_open", lambda selected, *_args: opened.append(selected))
    manager.navigate(
        None,
        (
            target(source, PdfLine(kind="pdf_line", page=1, line=1)),
            target(source, PdfLine(kind="pdf_line", page=2, line=1)),
        ),
    )
    choice = next(iter(manager.choices))
    choice.findChild(navigation.QListWidget).setCurrentRow(0)
    generation = manager._navigation_generation
    manager._retire_documents()
    assert manager._navigation_generation == generation
    choice.accept()
    assert not opened and not manager.choices


def test_native_modal_origin_accepts_input_and_raw_shutdown(tmp_path, journey_artifacts):
    """Check native ownership/hit testing, not only synthetic widget events."""
    script = textwrap.dedent("""
        import ctypes,gc,hashlib,sys
        from ctypes import wintypes
        from pathlib import Path
        from PySide6.QtCore import QTimer,Qt,QEvent,QCoreApplication
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import QApplication,QDialog,QLineEdit,QVBoxLayout
        from shiboken6 import isValid
        from parsetrail.core.source_evidence import PdfLine
        from parsetrail.core.original_navigation import OriginalTarget
        from parsetrail.gui.original_navigation import OriginalNavigationManager
        from client.tests.test_document_viewer import synthetic_pdf
        app=QApplication([])
        app.setQuitOnLastWindowClosed(False)
        source=synthetic_pdf(); path=Path(sys.argv[1]);path.write_bytes(source)
        digest=hashlib.sha256(source).hexdigest()
        manager=OriginalNavigationManager(None)
        errors=[]; observations=[]
        artifacts=Path(sys.argv[2])
        if sys.platform=='win32':
            user32=ctypes.WinDLL('user32',use_last_error=True)
            user32.GetWindow.argtypes=[wintypes.HWND,wintypes.UINT]
            user32.GetWindow.restype=wintypes.HWND
            user32.GetAncestor.argtypes=[wintypes.HWND,wintypes.UINT]
            user32.GetAncestor.restype=wintypes.HWND
            user32.WindowFromPoint.argtypes=[wintypes.POINT]
            user32.WindowFromPoint.restype=wintypes.HWND
        def native_check(viewer,origin):
            assert viewer.parent() is None
            assert viewer.windowHandle().transientParent() is origin.windowHandle()
            if sys.platform=='win32':
                assert user32.GetWindow(int(viewer.winId()),4)==int(origin.winId()), 'Native owner still wrong'
                point=viewer.next_page.mapToGlobal(viewer.next_page.rect().center())
                hit=user32.WindowFromPoint(wintypes.POINT(point.x(),point.y()))
                assert user32.GetAncestor(hit,2)==int(viewer.winId()), 'Viewer covered by modal origin'
        def check():
            try:
                op=manager.operations[digest]
                if op.pending: QTimer.singleShot(10,check);return
                viewer=op.viewer
                assert viewer.ready and origin.isVisible()
                if manager._modal_timer.isActive(): QTimer.singleShot(10,check);return
                native_check(viewer,origin)
                QTest.mouseClick(viewer.next_page,Qt.LeftButton)
                assert viewer.page.value()==2, 'Modal origin blocked page input'
                assert draft.text()=='Retained closure draft'
                assert viewer.grab().save(str(artifacts/f'modal-original-{cycle}.png'))
                assert origin.grab().save(str(artifacts/f'retained-origin-{cycle}.png'))
                origin.accept()
                QTest.mouseClick(viewer.previous_page,Qt.LeftButton)
                assert viewer.page.value()==1 and viewer.isVisible()
                observations.append(viewer)
            except BaseException as exc: errors.append(repr(exc));origin.reject()
        def start():
            manager.navigate(origin,OriginalTarget(digest,'.pdf',PdfLine(kind='pdf_line',page=1,line=1)),selected_path=path,expected_sha256=digest)
            QTimer.singleShot(10,check)
        for cycle in range(3):
            origin=QDialog();origin.setWindowTitle('Synthetic account closure draft')
            origin.setWindowModality(Qt.ApplicationModal);origin.resize(900,700)
            layout=QVBoxLayout(origin);draft=QLineEdit('Retained closure draft');layout.addWidget(draft)
            QTimer.singleShot(0,start)
            deadline=QTimer(origin);deadline.setSingleShot(True);deadline.timeout.connect(origin.reject);deadline.start(10000)
            origin.exec()
            assert not errors, errors
            assert len(observations)==cycle+1,'No native observation'
            viewer=observations[-1]
            assert all(item is viewer for item in observations), 'Reopen lost the session viewer'
            origin.deleteLater();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
            app.processEvents()
            assert isValid(viewer) and viewer.isVisible()
            assert viewer.windowHandle().transientParent() is None
            if sys.platform=='win32': assert not user32.GetWindow(int(viewer.winId()),4)
            QTest.mouseClick(viewer.next_page,Qt.LeftButton)
            assert viewer.page.value()==2
        viewer.close();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        assert not isValid(viewer)
        manager.navigate(None,OriginalTarget(digest,'.pdf',PdfLine(kind='pdf_line',page=1,line=1)),selected_path=path,expected_sha256=digest)
        from client.tests.test_document_viewer import wait_until
        wait_until(lambda: not manager.operations[digest].pending)
        viewer=manager.operations[digest].viewer
        assert viewer.ready and viewer.isVisible()
        manager.close();QCoreApplication.sendPostedEvents(None,QEvent.DeferredDelete)
        assert not isValid(viewer)
        gc.collect();print('native modal input and destruction passed',flush=True)
    """)
    root = Path(__file__).resolve().parents[2]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(root), str(root / "client/src"), str(root / "client")))
    env.pop("QT_QPA_PLATFORM", None)
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path / "native-synthetic.pdf"), str(journey_artifacts)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert result.returncode == 0, result.stderr + result.stdout
    assert "native modal input and destruction passed" in result.stdout

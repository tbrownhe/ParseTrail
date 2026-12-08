"""Read-only structured originals, exact source fields, search and numeric sorting."""

import hashlib
from dataclasses import replace
from types import SimpleNamespace

import pytest
from parsetrail.core.source_evidence import StructuredFieldEvidence, StructuredSpan
from parsetrail.core.source_originals import OriginalDocumentBytes
from parsetrail.gui.document_viewer import DocumentView, DocumentViewer
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QDesktopServices
from shiboken6 import isValid


def original():
    source = b'<?xml version="1.0" encoding="UTF-8"?><OFX><MEMO>Fictional orchid &amp; cafe</MEMO><TRNAMT>-9.20</TRNAMT><REF>https://example.invalid/no-fetch</REF></OFX>'
    start = source.index(b"-9.20")
    field = StructuredFieldEvidence(
        role="amount",
        source_name="/OFX/TRNAMT",
        value_kind="decimal",
        raw="-9.20",
        decimal="-9.20",
        locations=(StructuredSpan(kind="structured_span", start=start, end=start + 5, ordinal=1),),
    )
    records = tuple(
        SimpleNamespace(
            fact_id=f"fictional-fact-{index}",
            fact_kind="monetary_activity" if index < 2 else "security_activity",
            record_type="STMTTRN" if index < 2 else "TRANSFER",
            source_account="Fictional account 1234",
            currency="USD",
            primary_date="2026-11-03",
            amount_decimal=amount,
            noncandidate_reason="projected_cash_observation" if index < 2 else "noncash_security_record",
            fields=(field,),
        )
        for index, amount in enumerate(("-9.20", "-100.00", None))
    )
    return OriginalDocumentBytes(source, ".ofx", hashlib.sha256(source).hexdigest(), source.decode(), records, "utf-8")


def test_original_text_is_literal_searchable_and_record_amounts_sort_numerically(qtbot, monkeypatch):
    monkeypatch.setattr(
        QDesktopServices,
        "openUrl",
        lambda *_args: (_ for _ in ()).throw(AssertionError("No reference may be followed")),
    )
    saved = original()
    viewer = DocumentViewer(saved)
    qtbot.addWidget(viewer)
    viewer.show()
    qtbot.waitUntil(lambda: viewer.ready)
    assert viewer.original_text.isReadOnly()
    assert "<OFX>" in viewer.original_text.toPlainText()
    assert "&amp;" in viewer.original_text.toPlainText()
    assert "https://example.invalid/no-fetch" in viewer.original_text.toPlainText()
    viewer.find_text.setText("orchid")
    viewer._find_next()
    assert viewer.original_text.textCursor().selectedText() == "orchid"
    viewer.records_table.sortByColumn(3, Qt.AscendingOrder)
    assert viewer.records_proxy.index(0, 3).data() == "-100.00"
    assert viewer.records_proxy.index(1, 3).data() == "-9.20"
    assert viewer.records_proxy.index(2, 3).data() == "Unknown"
    viewer.record_search.setText("security")
    assert viewer.records_proxy.rowCount() == 1
    assert "noncash" in viewer.records_proxy.index(0, 6).data()
    viewer.close()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    assert not isValid(viewer)


def test_parsed_field_selects_exact_half_open_original_byte_span(qtbot):
    viewer = DocumentViewer(original())
    qtbot.addWidget(viewer)
    viewer.show()
    qtbot.waitUntil(lambda: viewer.ready)
    viewer.records_table.setCurrentIndex(viewer.records_proxy.index(0, 0))
    assert "/OFX/TRNAMT" in viewer.record_details.toPlainText()
    assert "bytes" in viewer.record_fields.currentText()
    viewer._show_structured_field()
    assert viewer.structured_tabs.currentIndex() == 0
    assert viewer.original_text.textCursor().selectedText() == "-9.20"
    assert "Recorded original bytes" in viewer.status.text()
    viewer.close()


def test_intact_original_is_readable_when_parsed_records_fail_verification(qtbot):
    saved = replace(original(), parsed_records=(), parsed_records_unavailable=True)
    viewer = DocumentViewer(saved)
    qtbot.addWidget(viewer)
    viewer.show()
    qtbot.waitUntil(lambda: viewer.ready)
    assert viewer.original_text.toPlainText() == saved.original_text
    assert "Parsed records unavailable" in viewer.status.text()
    assert viewer.records_model.rowCount() == 0
    viewer.close()


@pytest.mark.parametrize("suffix", [".ofx", ".qfx"])
def test_selected_structured_original_is_viewable_before_import(qtbot, tmp_path, suffix):
    from parsetrail.core.original_document import read_selected_original

    from devtools.parser_engine_pilot.structured_fixtures import bank_source

    source = bank_source(xml=True)
    path = tmp_path / ("fictional-selected" + suffix)
    path.write_bytes(source)
    saved = read_selected_original(path, hashlib.sha256(source).hexdigest())
    viewer = DocumentViewer(saved)
    qtbot.addWidget(viewer)
    viewer.show()
    qtbot.waitUntil(lambda: viewer.ready or viewer.error is not None)
    assert viewer.ready and viewer.error is None
    assert viewer.original_text.toPlainText() == source.decode()
    assert not viewer.structured_tabs.isTabVisible(1)
    assert "not loaded" in viewer.original_notice.text()
    viewer.close()


def test_whole_csv_document_navigation_does_not_claim_a_missing_row(qtbot):
    from parsetrail.core.original_navigation import OriginalTarget

    source = b"Description,Amount\nFictional merchant,-12.34\n"
    saved = OriginalDocumentBytes(source, ".csv", hashlib.sha256(source).hexdigest())
    viewer = DocumentViewer(saved)
    try:
        viewer.show()
        qtbot.waitUntil(lambda: viewer.ready)
        viewer.navigate_target(
            OriginalTarget(saved.source_sha256, ".csv", context="Whole document", whole_document=True)
        )
        assert "no specific row" in viewer.scope.text().lower()
        assert "missing" not in viewer.scope.text()
    finally:
        # This disposable viewer owns asynchronous CSV delivery and schedules
        # deletion on close. Retain it through completion, without registering
        # a second close against an already-deleted native object at teardown.
        if isValid(viewer):
            viewer.close()
        qtbot.waitUntil(lambda: not isValid(viewer))


def test_compact_embedded_records_keep_rows_visible_and_offer_full_details_separately(qtbot):
    view = DocumentView(original(), embedded=True)
    qtbot.addWidget(view)
    view.resize(640, 300)
    view.show()
    qtbot.waitUntil(lambda: view.ready)
    view.structured_tabs.setCurrentIndex(1)
    qtbot.wait(20)
    assert view.records_proxy.rowCount() == 3
    assert view.records_table.viewport().height() >= 2 * view.records_table.verticalHeader().defaultSectionSize()
    assert not view.record_details_panel.isVisible()
    view.close()


def test_structured_original_compact_and_wide_rendering(qtbot, journey_artifacts):
    viewer = DocumentViewer(original())
    qtbot.addWidget(viewer)
    viewer.show()
    qtbot.waitUntil(lambda: viewer.ready)
    for width, height in ((900, 700), (1280, 800)):
        viewer.resize(width, height)
        viewer.structured_tabs.setCurrentIndex(1)
        viewer.records_table.setCurrentIndex(viewer.records_proxy.index(0, 0))
        qtbot.wait(20)
        assert viewer.width() == width and viewer.height() == height
        assert viewer.grab().save(str(journey_artifacts / f"structured-{width}.png"))
    viewer.close()


def test_import_preview_keeps_exact_noncash_values_and_unknown_amounts(qapp):
    assert qapp is not None
    from parsetrail.core.format_recognition import FormatPreviewRow
    from parsetrail.core.source_evidence import DateValue, MoneyValue
    from parsetrail.gui.import_rows import ImportRowsModel

    row = FormatPreviewRow(
        "fictional-fact",
        DateValue(raw=None, iso=None, provenance="unknown", locations=()),
        "unknown",
        "Security transfer",
        MoneyValue(raw=None, minor=None, provenance="unknown", locations=()),
        None,
        (),
        "Fictional account",
        (),
        "account_value_movement",
        "1234.56789",
        "USD",
        "noncash_account_value_movement",
    )
    model = ImportRowsModel()
    model.replace((row,))
    assert model.data(model.index(0, 3)) == "1234.56789 USD"
    assert "account value movement" in model.data(model.index(0, 6))
    assert "noncash" in model.data(model.index(0, 6))
    assert "Unknown" in model.data(model.index(0, 0))

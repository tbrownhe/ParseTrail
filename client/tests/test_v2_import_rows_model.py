"""Complete source-row rendering remains lazy, exact and read-only."""

from dataclasses import replace

from parsetrail.core.v2_format_recognition import review_rows_from_evidence
from parsetrail.core.v2_source_pipeline import build_source_evidence
from parsetrail.gui import v2_import_rows
from parsetrail.gui.v2_import_rows import ImportRowsModel
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget

from .test_v2_catalog_import import DEFINITION
from .test_v2_full_import_review_rows import source_rows


def full_rows():
    return review_rows_from_evidence(build_source_evidence(source_rows(), DEFINITION.read_bytes(), suffix=".csv")).rows


def test_full_tail_row_keeps_raw_values_locations_and_read_only_flags(qtbot):
    owner = QWidget()
    qtbot.addWidget(owner)
    model = ImportRowsModel(owner)
    rows = full_rows()
    model.replace(rows)
    assert model.rowCount() == 8 and model.columnCount() == 6
    assert model.index(7, 1).data() == rows[7].source_account
    assert len(model.index(7, 1).data()) > 160 and len(model.index(7, 2).data()) > 240
    assert model.index(7, 3).data() == "-$4.01"
    assert model.index(7, 4).data() == "$995.99"
    assert "row 9" in model.index(7, 5).data()
    assert "Raw amount: '-$4.01'" in model.index(7, 3).data(Qt.ToolTipRole)
    assert "observed" in model.index(7, 0).data(Qt.AccessibleDescriptionRole)
    assert model.index(7, 0).data(Qt.UserRole) == rows[7].row_id
    assert not model.flags(model.index(7, 3)) & Qt.ItemIsEditable
    stale = model.index(7, 3)
    model.replace(())
    assert model.rowCount() == 0 and stale.data() is None


def test_large_review_formats_only_requested_cells(qtbot, monkeypatch):
    owner = QWidget()
    qtbot.addWidget(owner)
    row = full_rows()[0]
    rows = tuple(replace(row, row_id=f"{i:064x}") for i in range(100_000))
    formatted = []

    def money(minor):
        formatted.append(minor)
        return "requested amount"

    monkeypatch.setattr(v2_import_rows, "_money", money)
    model = ImportRowsModel(owner)
    model.replace(rows)
    assert model.rowCount() == 100_000 and model.entries is rows and not formatted
    assert model.index(99_999, 3).data() == "requested amount" and formatted == [-401]
    assert model.index(99_999, 0).data(Qt.UserRole) == f"{99_999:064x}"

"""Read-only 2.0 preview displays uncertainty from reopened source evidence."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import replace
from pathlib import Path

from parsetrail.core.citi_source_output import from_citi
from parsetrail.core.legacy_citi_lines import parse_legacy_citi
from parsetrail.core.profile_store import ProfileStore, SavedImport
from parsetrail.core.source_evidence import PdfImage, PdfLine, PdfRegion, SourceDisposition, SourceEvidence
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.synchrony_source_output import from_synchrony_table
from parsetrail.gui.evidence_preview import EvidencePreview, _DispositionsModel, _location, preview_saved_source
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QTabWidget

from devtools.parser_engine_pilot.preview_source import main as preview_main
from devtools.parser_engine_pilot.test_citi_source_output import DEFINITION_BYTES as RECENT_CITI_DEFINITION
from devtools.parser_engine_pilot.test_citi_source_output import sample as recent_citi_sample
from devtools.parser_engine_pilot.test_legacy_citi_lines import DEFINITION as CITI_DEFINITION
from devtools.parser_engine_pilot.test_legacy_citi_lines import lines as citi_lines
from devtools.parser_engine_pilot.test_synchrony_source_output import DEFINITION as CARD_DEFINITION
from devtools.parser_engine_pilot.test_synchrony_source_output import SOURCE as CARD_SOURCE
from devtools.parser_engine_pilot.test_synchrony_source_output import channels as card_channels

from .scoped_preferences_helpers import isolated_preferences

DEFINITION = Path(__file__).parents[2] / "devtools" / "parser_engine_pilot" / "mohela-account-history-definition.json"
SOURCE = (
    b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
    b"Date,Description,Principal,Interest,Fees,Total,\n"
    b"10/01/2026,Payment,-$80.00,-$20.00,$0.00,-$100.00,\n"
)


def test_graphic_support_has_readable_locations_and_complete_tooltip() -> None:
    image = PdfImage(
        kind="pdf_image",
        page=1,
        ordinal=2,
        region=(10.0, 20.0, 60.0, 80.0),
        sha256="d" * 64,
        fingerprint_version="citi-image-stream-v1",
    )
    regions = tuple(
        PdfRegion(kind="pdf_region", page=2, region=(10.0, float(20 + index), 50.0, float(21 + index)))
        for index in range(15)
    )
    proof = SourceDisposition(
        code="citi_savings_information",
        location=PdfLine(kind="pdf_line", page=1, line=3),
        raw_values=("$1.00",),
        supporting_locations=(*regions, image),
    )
    model = _DispositionsModel((proof,))
    assert _location(image) == "Page 1, image 2 (10, 20, 60, 80 pt)"
    assert _location(regions[0]) == "Page 2, region (10, 20, 50, 21 pt)"
    display = model.data(model.index(0, 1), Qt.DisplayRole)
    assert "16 supporting locations" in display
    tooltip = model.data(model.index(0, 1), Qt.ToolTipRole)
    assert image.sha256 in tooltip and image.fingerprint_version in tooltip
    assert _location(regions[-1]) in tooltip


def test_saved_graphic_support_preview_is_readable_and_read_only(qtbot, journey_artifacts, tmp_path) -> None:
    evidence = parse_legacy_citi(CITI_DEFINITION, citi_lines())
    raw = evidence.model_dump(mode="json")
    raw["schema_version"] = 3
    proof = SourceDisposition(
        code="citi_savings_information",
        location=PdfLine(kind="pdf_line", page=1, line=3),
        raw_values=("$1.00",),
        supporting_locations=(
            PdfImage(
                kind="pdf_image",
                page=1,
                ordinal=1,
                region=(10.0, 20.0, 60.0, 80.0),
                sha256="e" * 64,
                fingerprint_version="citi-image-stream-v1",
            ),
            PdfRegion(kind="pdf_region", page=2, region=(10.0, 20.0, 50.0, 30.0)),
        ),
    )
    raw["payload"]["dispositions"].insert(0, proof.model_dump(mode="json"))
    graphic = SourceEvidence.model_validate_json(json.dumps(raw))
    profile = tmp_path / "graphic.db"
    with ProfileStore.create(profile) as store:
        store.import_source(b"%PDF-synthetic", CITI_DEFINITION, graphic, suffix=".pdf")
    before = profile.read_bytes()
    dialog = preview_saved_source(
        profile, graphic.source_sha256, preferences_paths=isolated_preferences(profile.with_suffix(".preferences.json"))
    )
    qtbot.addWidget(dialog)
    dialog.show()
    tabs = dialog.findChild(QTabWidget)
    tabs.setCurrentIndex(1)
    tabs.widget(1).setCurrentIndex(dialog.dispositions_model.index(0, 0))
    dialog.details_button.click()
    qtbot.waitUntil(dialog.isVisible)
    assert "2 supporting locations" in dialog.dispositions_model.data(dialog.dispositions_model.index(0, 1))
    assert "Selected source line: citi_savings_information" in dialog.details.toPlainText()
    assert "e" * 64 in dialog.details.toPlainText()
    assert dialog.grab().save(str(journey_artifacts / "graphic-support.png"))
    dialog.close()
    qtbot.wait(20)
    assert profile.read_bytes() == before


def test_preview_reopens_unknown_account_without_writing_profile(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    profile = tmp_path / "v2.db"
    definition = DEFINITION.read_bytes()
    evidence = build_source_evidence(SOURCE, definition, suffix=".csv")
    with ProfileStore.create(profile) as store:
        assert store.import_source(SOURCE, definition, evidence, suffix=".csv")
    before = hashlib.sha256(profile.read_bytes()).hexdigest()
    dialog = preview_saved_source(
        profile,
        evidence.source_sha256,
        preferences_paths=isolated_preferences(profile.with_suffix(".preferences.json")),
    )
    try:
        labels = dialog.findChildren(QLabel)
        assert any("Saved source evidence" in label.text() for label in labels)
        assert any("Source capture needs review" in label.text() for label in labels)
        assert dialog.rows_model.rowCount() == 1
        assert dialog.rows_model.data(dialog.rows_model.index(0, 3)) == "Not identified by source"
        assert dialog.rows_model.data(dialog.rows_model.index(0, 5)) == "-$100.00"
        assert dialog.findChild(QTabWidget).count() == 2
    finally:
        dialog.close()
        app.processEvents()
    assert hashlib.sha256(profile.read_bytes()).hexdigest() == before


def test_synthetic_preview_launcher_uses_disposable_profile(monkeypatch) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.evidence_preview import EvidencePreview

    opened = []
    monkeypatch.setattr(
        EvidencePreview,
        "exec",
        lambda self: opened.append((self.rows_model.rowCount(), self.dispositions_model.rowCount())),
    )
    assert preview_main(["--demo"]) == 0
    assert opened == [(5, 1)]


def test_preview_shows_statement_balance_check_and_dispositions(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    evidence = from_synchrony_table(CARD_DEFINITION, *card_channels())
    profile = tmp_path / "statement.db"
    with ProfileStore.create(profile) as store:
        store.import_source(CARD_SOURCE, CARD_DEFINITION, evidence, suffix=".pdf")
    dialog = preview_saved_source(
        profile,
        evidence.source_sha256,
        preferences_paths=isolated_preferences(profile.with_suffix(".preferences.json")),
    )
    try:
        assert any("Printed balance equation passed" in label.text() for label in dialog.findChildren(QLabel))
        assert dialog.rows_model.rowCount() == 1
        assert dialog.dispositions_model.rowCount() == 4
        assert dialog.rows_model.data(dialog.rows_model.index(0, 0)) == "2025-12-31 (derived from source)"
        assert dialog.rows_model.data(dialog.rows_model.index(0, 2)) == "2026-01-01 (assumed)"
    finally:
        dialog.close()
        app.processEvents()


def test_preview_surfaces_unclassified_dollar_lines(tmp_path: Path) -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    evidence = parse_legacy_citi(CITI_DEFINITION, citi_lines(extra=("Offer balance $2.34",)))
    profile = tmp_path / "older-citi.db"
    with ProfileStore.create(profile) as store:
        store.import_source(b"%PDF-synthetic", CITI_DEFINITION, evidence, suffix=".pdf")
    dialog = preview_saved_source(
        profile,
        evidence.source_sha256,
        preferences_paths=isolated_preferences(profile.with_suffix(".preferences.json")),
    )
    try:
        assert any("Unclassified dollar lines: 1" in label.text() for label in dialog.findChildren(QLabel))
        assert dialog.dispositions_model.rowCount() >= 1
    finally:
        dialog.close()
        app.processEvents()


def test_preview_separates_recent_citi_unclassified_page_text() -> None:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])
    source = replace(recent_citi_sample(), simple_text_pages=("01/02 01/02 SHOP $10.00\nGeneral notice",))
    evidence = from_citi(source, RECENT_CITI_DEFINITION)
    dialog = EvidencePreview(SavedImport(b"synthetic", RECENT_CITI_DEFINITION, evidence, ".pdf"))
    try:
        assert any("Unclassified page text lines: 1" in label.text() for label in dialog.findChildren(QLabel))
        assert dialog.unclassified_text_model.rowCount() == 1
        assert dialog.unclassified_text_model.data(dialog.unclassified_text_model.index(0, 2)) == "General notice"
        tabs = dialog.findChild(QTabWidget)
        assert tabs.tabText(2) == "Unclassified page text"
    finally:
        dialog.close()
        app.processEvents()

"""Assumed card dates stay distinguishable and require the global posting choice."""

from __future__ import annotations

import json
from pathlib import Path

from parsetrail.core.card_lines import parse_card_lines
from parsetrail.core.card_source_output import from_card
from parsetrail.core.pdf_lines import page_lines
from parsetrail.core.preferences import Preferences, load_preferences
from parsetrail.core.review_dates import permitted_posting_date, posting_date_candidate
from parsetrail.core.synchrony_source_output import from_synchrony_table
from parsetrail.core.table_card_source_output import from_anchored_card
from parsetrail.core.workspace import Workspace

from devtools.parser_engine_pilot.test_card_lines import pages
from devtools.parser_engine_pilot.test_card_source_output import DEFINITION as CHASE_DEFINITION
from devtools.parser_engine_pilot.test_synchrony_source_output import DEFINITION as SYNCHRONY_DEFINITION
from devtools.parser_engine_pilot.test_synchrony_source_output import channels
from devtools.parser_engine_pilot.test_table_card_source_output import DEFINITION as TABLE_DEFINITION
from devtools.parser_engine_pilot.test_table_card_source_output import evidence as table_evidence

from .qt_owned_windows import owned_windows as owned_windows
from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory


def test_printed_posting_and_assumed_card_dates_have_distinct_gates() -> None:
    chase_lines = page_lines(b"%PDF-synthetic", pages(), extraction_library="synthetic-pdf-1")
    chase = from_card(parse_card_lines(CHASE_DEFINITION, chase_lines), chase_lines).payload.accounts[0].rows[0]
    printed = from_anchored_card(TABLE_DEFINITION, *table_evidence()).payload.accounts[0].rows[0]
    synchrony = from_synchrony_table(SYNCHRONY_DEFINITION, *channels()).payload.accounts[0].rows[0]
    off = Preferences()
    on = Preferences(allow_assumed_posting_dates=True)

    assert posting_date_candidate(chase).provenance == "assumed"
    assert permitted_posting_date(chase, off) is None
    assert permitted_posting_date(chase, on).iso == chase.date.iso
    from parsetrail.gui.evidence_preview import _RowsModel

    preview = _RowsModel((chase,))
    assert preview.data(preview.index(0, 0)) == "2026-03-15 (derived from source)"
    assert preview.data(preview.index(0, 2)) == "2026-03-16 (assumed)"
    assert printed.date.provenance == "derived"
    assert permitted_posting_date(printed, off).iso == printed.date.iso
    assert synchrony.date_role == "activity_date" and synchrony.date.iso == "2025-12-31"
    assert posting_date_candidate(synchrony).iso == "2026-01-01"
    assert permitted_posting_date(synchrony, off) is None
    assert permitted_posting_date(synchrony, on).provenance == "assumed"


def test_assumed_date_choice_is_profile_scoped_and_preserves_other_preference(tmp_path: Path) -> None:
    workspace = Workspace.create(
        tmp_path / "profile.db",
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    assert workspace.preferences() == Preferences()
    workspace.set_allow_abbreviated_account_matching(True)
    workspace.set_allow_assumed_posting_dates(True)
    assert workspace.preferences() == Preferences(True, True)
    workspace.set_allow_abbreviated_account_matching(False)
    assert workspace.preferences().allow_assumed_posting_dates is True

    workspace.preferences_paths.profile.write_text(
        json.dumps({"schema_version": 1, "preferences": {"allow_abbreviated_account_matching": True}})
    )
    before = workspace.preferences_paths.profile.read_bytes()
    assert load_preferences(isolated_preferences(workspace.preferences_paths)) == Preferences(True, False)
    assert workspace.preferences_paths.profile.read_bytes() == before


def test_assumed_date_menu_toggle_persists_across_windows(tmp_path: Path, monkeypatch, owned_windows) -> None:
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    workspace = Workspace.create(
        tmp_path / "profile.db",
        tmp_path / "catalog",
        trusted_keys={},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    first = owned_windows(WorkspaceWindow(workspace))
    wait_for_inventory(first)
    try:
        assert not first.assumed_posting_action.isChecked()
        first.assumed_posting_action.trigger()
        assert workspace.preferences().allow_assumed_posting_dates
    finally:
        first.close()
        app.processEvents()
    second = owned_windows(WorkspaceWindow(workspace))
    wait_for_inventory(second)
    try:
        assert second.assumed_posting_action.isChecked()
        second.assumed_posting_action.trigger()
        assert not workspace.preferences().allow_assumed_posting_dates
    finally:
        second.close()
        app.processEvents()

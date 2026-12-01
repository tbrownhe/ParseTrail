"""Saved context keeps enough table space for navigation at supported sizes."""

from datetime import date

import pytest
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.workspace import Workspace

from .qt_correction_note_scenarios import LONG_NOTE, cash_workspace, saved_row
from .qt_journey_helpers import JourneyArtifacts
from .scoped_preferences_helpers import isolated_preferences
from .test_card_purchase_review import _chase_profile
from .test_review_cues import open_review


@pytest.mark.parametrize("kind,minimum_rows", [("cash", 4), ("card", 3)])
@pytest.mark.parametrize("size", [(1050, 700), (1280, 800)])
def test_saved_context_preserves_table_space(qtbot, qapp, tmp_path, journey_artifacts, kind, minimum_rows, size):
    if kind == "cash":
        workspace, _evidence, _raw, _original = cash_workspace(tmp_path)
        description, note = "Coffee", LONG_NOTE
    else:
        path = tmp_path / "card.db"
        evidence = _chase_profile(path)
        section = evidence.payload.accounts[0]
        with ProfileStore.open(path) as store:
            store.bind_source_account(
                evidence.source_sha256, section.source_identity, section.source_identity_form, "card"
            )
            store.post_reviewed_card_purchase(
                source_observation_reference(evidence, section.rows[0].row_id),
                "expense:food",
                reason=LONG_NOTE,
                preferences=Preferences(),
                accounting_date=date(2026, 3, 17),
            )
        workspace = Workspace.open(
            path, tmp_path / "catalog", trusted_keys={}, preferences_paths=isolated_preferences(tmp_path / "prefs.json")
        )
        description, note = section.rows[0].description.text, LONG_NOTE
    window, view = open_review(qtbot, workspace, size=size)
    saved_row(qtbot, view, description)
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    assert (window.width(), window.height()) == size
    assert view.saved_review_note.toPlainText() == note
    assert view.saved_review_note.isVisible() and view.saved_review_note.isReadOnly()
    assert view.reason.isVisible() and view.reason.isEnabled() and not view.reason.text()
    assert view.table.viewport().height() >= minimum_rows * view.table.verticalHeader().defaultSectionSize()
    assert view.status.geometry().top() > view.saved_review_note.geometry().bottom()
    artifacts.capture("saved-context-table-space", window)

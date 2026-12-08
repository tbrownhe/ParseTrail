"""Configuration continuity requires a visible separate same-account confirmation."""

import json

import pytest
from parsetrail.core.account_continuity import continuity_aliases
from parsetrail.core.account_setup import export_setup
from parsetrail.core.profile_store import ProfileStore
from parsetrail.gui.account_setup import AccountSetupImport
from PySide6.QtCore import QPoint, Qt

from .job_wait import wait_for_jobs
from .qt_journey_helpers import JourneyArtifacts
from .test_account_setup_continuity import continuity_setup
from .test_account_setup_desktop import target
from .test_asset_purchase_desktop import own_views as own_views


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_metadata_continuity_preview_is_masked_and_requires_separate_attestation(
    qtbot, qapp, tmp_path, own_views, journey_artifacts, size
):
    content = continuity_setup(tmp_path / "source.db")
    workspace = target(tmp_path)
    dialog = own_views(AccountSetupImport(workspace, content))
    dialog.resize(*size)
    dialog.show()
    wait_for_jobs(dialog)
    assert dialog.preview is not None
    assert dialog.continuity_table.isVisible() and dialog.continuity_table.rowCount() == 1
    assert dialog.confirm_continuities.isVisible() and not dialog.confirm_continuities.isChecked()
    assert not dialog.confirm.isEnabled()
    assert "source proof are not imported" in dialog.continuity_note.text()
    scope = dialog.continuity_table.item(0, 2).text()
    assert "Happen Bank" in scope and "LendingClub" in scope and "savings" in scope
    assert "1111110177" not in scope and "2222222468" not in scope
    assert "1111110177" not in dialog.details.toPlainText()
    assert "2222222468" not in dialog.details.toPlainText()
    artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
    artifacts.capture("01-masked-configured-continuity", dialog)
    assert (dialog.width(), dialog.height()) == size
    qtbot.mouseClick(
        dialog.confirm_continuities, Qt.LeftButton, pos=QPoint(8, dialog.confirm_continuities.height() // 2)
    )
    assert dialog.confirm.isEnabled()
    qtbot.mouseClick(dialog.confirm, Qt.LeftButton)
    wait_for_jobs(dialog)
    assert dialog.import_result is not None, dialog.status.toolTip()
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.canonical_account_id("older") == "current"
        assert {alias.provenance_kind for alias in continuity_aliases(store)} == {"imported_configuration"}
        assert store.connection.execute("SELECT count(*) FROM Sources").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert export_setup(store) == content


def test_exact_opaque_configured_identity_can_be_inspected_before_confirmation(qtbot, tmp_path, own_views):
    value = json.loads(continuity_setup(tmp_path / "source.db"))
    identity = value["continuities"][0]["identities"][0]
    identity.update(form="opaque", value="fictional-only-reviewed-reference-0123")
    dialog = own_views(AccountSetupImport(target(tmp_path), json.dumps(value).encode()))
    dialog.show()
    wait_for_jobs(dialog)
    dialog.continuity_table.selectRow(0)
    assert "fictional-only-reviewed-reference-0123" not in dialog.details.toPlainText()
    qtbot.mouseClick(dialog.reveal, Qt.LeftButton, pos=QPoint(8, dialog.reveal.height() // 2))
    text = dialog.details.toPlainText()
    assert "fictional-only-reviewed-reference-0123" in text
    assert "opaque" in text and "USD" in text and "asset" in text and "account total" in text
    assert not dialog.confirm.isEnabled()

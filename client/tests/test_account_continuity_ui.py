"""Scoped statement identities: explicit confirmation, evidence and retained history."""

import json
from pathlib import Path
from threading import Event

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.data_catalog import key_id_for_public_key
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.workspace import Workspace
from parsetrail.gui.account_continuity import AccountContinuity
from parsetrail.gui.original_navigation import navigation_manager
from parsetrail.gui.workspace_window import WorkspaceWindow
from PySide6.QtCore import Qt
from scripts.catalog_release import signed_catalog_bytes

from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page
from devtools.parser_engine_pilot.test_savings_lines import pages as happen_pages
from devtools.parser_engine_pilot.test_summary_savings_lines import pages as lending_pages

from .qt_journey_helpers import JourneyArtifacts, ModalSteps, choose_combo
from .scoped_preferences_helpers import isolated_preferences
from .test_account_consolidation_desktop import dispose, settled
from .test_document_browser import wait_for_inventory


def continuity_workspace(tmp_path):
    """Actual parsed synthetic old-bank/new-bank PDFs + isolated signed catalog."""
    pilot = Path(__file__).resolve().parents[2] / "devtools/parser_engine_pilot"
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    names = ("lendingclub-savings-pilot-definition.json", "happen-savings-pilot-definition.json")
    for name in names:
        (definitions / name).write_bytes((pilot / name).read_bytes())
    contexts = json.loads((pilot / "account-contexts.json").read_bytes())
    (definitions / "account-contexts.json").write_text(
        json.dumps({key: contexts[key] for key in ("lendingclub_savings_line_pilot", "happen_savings_line_pilot")})
    )
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    catalog, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=1, source_revision="a" * 40)
    preferences = isolated_preferences(tmp_path / "preferences.json")
    workspace = Workspace.create(
        tmp_path / "profile.db",
        tmp_path / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=preferences,
    )
    release = tmp_path / "release"
    release.mkdir()
    (release / "catalog.json").write_bytes(catalog)
    (release / "catalog.sig").write_bytes(signature)
    workspace.install_catalog_release(release)
    old = [p.replace("1234567890", "4111100997") for p in lending_pages()]
    new = [
        p.replace("1234", "0997")
        .replace("09/", "11/")
        .replace("10/", "12/")
        .replace("100.00", "116.00")
        .replace("110.00", "126.00")
        for p in happen_pages()
    ]
    sources = []
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_financial_account(
            FinancialAccount(
                "old",
                "Former LevelUp savings",
                "asset",
                "lendingclub",
                full_account_number="4111100997",
                product_type="savings",
            )
        )
        store.add_financial_account(
            FinancialAccount(
                "current",
                "Continuing LevelUp savings",
                "asset",
                "happen",
                full_account_number="6600552",
                product_type="savings",
            )
        )
        for account, name, pages in (("old", names[0], old), ("current", names[1], new)):
            content = pdf_document(tuple(text_page(*page.splitlines()) for page in pages))
            definition = (pilot / name).read_bytes()
            evidence = build_source_evidence(content, definition, suffix=".pdf")
            store.import_source(content, definition, evidence, suffix=".pdf")
            section = evidence.payload.accounts[0]
            store.bind_source_account(
                evidence.source_sha256, section.source_identity, section.source_identity_form, account
            )
            sources.append(evidence.source_sha256)
    return workspace, tuple(sources)


def workspace_config(workspace):
    return {
        "profile_path": workspace.profile_path,
        "catalog_cache_path": workspace.catalog_cache.root,
        "trusted_keys": workspace.catalog_cache.trusted_keys,
        "preferences_paths": workspace.preferences_paths,
    }


def dialog_for(workspace, parent=None):
    return AccountContinuity(
        workspace.profile_path,
        "current",
        parent,
        preferences_paths=workspace.preferences_paths,
        workspace_config=workspace_config(workspace),
    )


def prepare(qtbot, dialog):
    settled(qtbot, dialog)
    choose_combo(qtbot, dialog.absorb, "old")
    settled(qtbot, dialog)
    assert dialog.snapshot is not None, dialog.status.text()
    assert not dialog.snapshot.blockers, dialog.snapshot.blockers


def complete(dialog):
    dialog.reference.setText("Compared prior and continuing bank statements")
    dialog.reason.setText("Same savings account with a changed statement identity")
    dialog.same_account.setChecked(True)


@pytest.mark.parametrize("size", [(900, 700), (1280, 800)])
def test_accounts_entrypoint_explicitly_approves_retains_sources_and_reopens_identity_history(
    qtbot, qapp, tmp_path, journey_artifacts, size
):
    workspace, sources = continuity_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    window.resize(*size)
    window.show()
    try:
        wait_for_inventory(window)
        window.navigation.setCurrentRow(window.ACCOUNTS)
        for index in range(window.accounts_list.count()):
            if window.accounts_list.item(index).data(Qt.UserRole) == "current":
                window.accounts_list.setCurrentRow(index)
        artifacts = JourneyArtifacts(journey_artifacts, qapp, size)
        modals = ModalSteps(qtbot)

        def approve(dialog):
            dialog.resize(*size)
            prepare(qtbot, dialog)
            assert dialog.boundaries.rowCount() == 2 and dialog.aliases.rowCount() >= 3
            text = " ".join(
                dialog.aliases.item(r, c).text()
                for r in range(dialog.aliases.rowCount())
                for c in range(dialog.aliases.columnCount())
            )
            assert "4111100997" not in text and "6600552" not in text
            assert "ending 0997" in text and "Retained statement" in text
            assert not dialog.same_account.isChecked() and not dialog.action_button.isEnabled()
            assert not dialog.reference.text() and not dialog.reason.text()
            assert dialog.reference.property("formState") == "required"
            artifacts.capture("01-review-exact-source-contexts", dialog)
            source = dialog.source_choice.currentData()
            dialog.original_button.click()
            manager = navigation_manager(dialog)
            qtbot.waitUntil(
                lambda: source in manager.operations and manager.operations[source].viewer is not None, timeout=20000
            )
            viewer = manager.operations[source].viewer
            qtbot.waitUntil(lambda: viewer.ready, timeout=20000)
            assert viewer.isVisible() and viewer.parent() is None
            assert viewer.windowHandle().transientParent() is dialog.windowHandle()
            viewer.close()
            complete(dialog)
            assert dialog.action_button.isEnabled()
            dialog.action_button.click()
            settled(qtbot, dialog)
            assert dialog.continuity_result is not None, dialog.status.text()
            dialog.tabs.setCurrentIndex(1)
            assert dialog.history_table.rowCount() >= 3
            artifacts.capture("02-saved-approved-identities", dialog)
            dialog.close_button.click()

        modals.arm((AccountContinuity, approve))
        window.account_continuity_action.trigger()
        modals.finish()
        wait_for_inventory(window)
        assert window.accounts_list.count() == 1
        assert window.accounts_list.currentItem().data(Qt.UserRole) == "current"
        assert window.account_continuity_action.isEnabled()

        def inspect(dialog):
            dialog.resize(*size)
            settled(qtbot, dialog)
            assert dialog.tabs.currentIndex() == 1 and dialog.history_table.rowCount() >= 3
            assert "Same savings account" in dialog.history_details.text()
            assert not dialog.same_account.isVisible() and not dialog.action_button.isVisible()
            assert "No new approval" in dialog.status.text()
            assert not dialog.history_original.isEnabled()
            statement_row = next(i for i, alias in enumerate(dialog._history_rows) if alias.source_sha256)
            dialog.history_table.selectRow(statement_row)
            assert dialog.history_original.isEnabled()
            artifacts.capture("03-reopened-history", dialog)
            dialog.close_button.click()

        modals.arm((AccountContinuity, inspect))
        window.account_continuity_action.trigger()
        modals.finish()
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            assert len(store.active_financial_accounts()) == 1
            assert store.connection.execute("SELECT COUNT(*) FROM Sources").fetchone() == (len(sources),)
            assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)
            assert len(store.account_continuity_history()) == 1
    finally:
        dispose(qtbot, window)


def test_cancel_pair_change_and_stale_retry_keep_draft_without_authority(qtbot, tmp_path, monkeypatch):
    workspace, _ = continuity_workspace(tmp_path)
    dialog = dialog_for(workspace)
    dialog.show()
    try:
        prepare(qtbot, dialog)
        complete(dialog)
        dialog.absorb.setCurrentIndex(0)
        assert not dialog.same_account.isChecked()
        assert dialog.reference.text() and dialog.reason.text()
        choose_combo(qtbot, dialog.absorb, "old")
        settled(qtbot, dialog)
        complete(dialog)
        original = ProfileStore.approve_account_continuity

        def stale(*_args, **_kwargs):
            raise ProfileFormatError("account_consolidation_changed_since_selection")

        monkeypatch.setattr(ProfileStore, "approve_account_continuity", stale)
        dialog.action_button.click()
        settled(qtbot, dialog)
        assert dialog.snapshot is None and not dialog.same_account.isChecked()
        assert dialog.reference.text() and dialog.reason.text()
        assert "Not saved" in dialog.status.text()
        monkeypatch.setattr(ProfileStore, "approve_account_continuity", original)
        dialog.reload_button.click()
        settled(qtbot, dialog)
        assert dialog.snapshot is not None and not dialog.same_account.isChecked()
        assert dialog.reference.text() and dialog.reason.text()
    finally:
        dispose(qtbot, dialog)
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not store.account_continuity_history()


def test_opening_conflicts_are_named_and_unsupported_products_remain_blocked(qtbot, tmp_path):
    from datetime import date

    workspace, _ = continuity_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        for account in ("old", "current"):
            basis = store.account_anchor_snapshot(account)
            store.post_reviewed_manual_opening(
                account,
                amount_minor=10000,
                cutoff_date=date(2026, 1, 1),
                tracking_scope="account_total",
                reference="Fictional baseline",
                reason="Initial Review",
                expected_basis_sha256=basis.basis_sha256,
                expected_decision_version=None,
            )
        store.add_financial_account(
            FinancialAccount(
                "loan",
                "Separate loan",
                "liability",
                "wellsfargo",
                product_type="loan",
                tracking_scope="principal_component",
            )
        )
    dialog = dialog_for(workspace)
    dialog.show()
    try:
        settled(qtbot, dialog)
        choose_combo(qtbot, dialog.absorb, "old")
        settled(qtbot, dialog)
        assert dialog.snapshot.blockers and "opening" in dialog.blockers.text().lower()
        assert not dialog.same_account.isEnabled() and not dialog.action_button.isEnabled()
        assert "Cancel" in dialog.blockers.text()
        choose_combo(qtbot, dialog.absorb, "loan")
        settled(qtbot, dialog)
        assert dialog.snapshot.blockers and "products only" in dialog.blockers.text()
        assert not dialog.action_button.isEnabled()
    finally:
        dispose(qtbot, dialog)


def test_close_waits_for_confirmed_write_and_cleans_up_on_gui_thread(qtbot, tmp_path, monkeypatch):
    workspace, _ = continuity_workspace(tmp_path)
    original = ProfileStore.approve_account_continuity
    entered, release = Event(), Event()

    def hold(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(ProfileStore, "approve_account_continuity", hold)
    dialog = dialog_for(workspace)
    dialog.show()
    try:
        prepare(qtbot, dialog)
        complete(dialog)
        dialog.action_button.click()
        qtbot.waitUntil(entered.is_set, timeout=10000)
        dialog.reject()
        assert dialog._close_pending and dialog.jobs.writing and dialog.isVisible()
        release.set()
        settled(qtbot, dialog)
        assert dialog.continuity_result is not None
        assert not dialog.isVisible()
    finally:
        release.set()
        dispose(qtbot, dialog)

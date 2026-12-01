"""Signed catalogue activation and profile retention use one admitted actor."""

import json
import sqlite3
import threading

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.data_catalog import CatalogCache, key_id_for_public_key
from parsetrail.core.institutions import Institution
from parsetrail.core.profile_commands import (
    CompoundCommand,
    ExternalCommand,
    StoreCommand,
    command_operation,
    profile_operations,
)
from parsetrail.core.profile_service import ProfileService
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.workspace import Workspace
from scripts.catalog_release import signed_catalog_bytes

from .scoped_preferences_helpers import isolated_preferences
from .test_document_browser import wait_for_inventory
from .test_profile_store import CSV_DEFINITION


def catalog_workspace(tmp_path):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    contexts = {}
    for index, key in enumerate(("alpha_bank", "zulu_bank")):
        declaration = json.loads(CSV_DEFINITION)
        declaration["parser_id"] = f"synthetic_registry_{index}"
        (definitions / f"{index}-definition.json").write_text(json.dumps(declaration), encoding="utf-8")
        contexts[declaration["parser_id"]] = {"institution_key": key, "kind": "asset"}
    (definitions / "account-contexts.json").write_text(json.dumps(contexts), encoding="utf-8")
    snapshot, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=1, source_revision="a" * 40)
    release = tmp_path / "release"
    release.mkdir()
    (release / "catalog.json").write_bytes(snapshot)
    (release / "catalog.sig").write_bytes(signature)
    return Workspace.create(
        tmp_path / "fresh.db",
        tmp_path / "cache",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    ), release


def install_command(workspace, release):
    return CompoundCommand(
        "catalog_install",
        (release,),
        {
            "profile_path": workspace.profile_path,
            "catalog_cache_path": workspace.catalog_cache.root,
            "trusted_keys": workspace.catalog_cache.trusted_keys,
            "preferences_paths": workspace.preferences_paths,
        },
    )


def test_gui_catalog_install_reuses_admitted_actor_without_another_open_or_audit(qtbot, tmp_path, monkeypatch):
    from parsetrail.gui.workspace_window import WorkspaceWindow
    from PySide6.QtWidgets import QFileDialog

    workspace, release = catalog_workspace(tmp_path)
    window = WorkspaceWindow(workspace)
    qtbot.addWidget(window)
    wait_for_inventory(window)
    service = window.profile_jobs.service
    calls = []
    original_inspect = CatalogCache.inspect_directory
    original_register = ProfileStore.register_catalog_institutions

    def inspect(cache, selected):
        calls.append(("inspect", threading.get_ident()))
        return original_inspect(cache, selected)

    def register(store, catalog):
        calls.append(("register", threading.get_ident()))
        assert store is service._store
        return original_register(store, catalog)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("Catalogue installation reopened or reaudited an admitted profile")

    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *_args: str(release))
    monkeypatch.setattr(CatalogCache, "inspect_directory", inspect)
    monkeypatch.setattr(ProfileStore, "register_catalog_institutions", register)
    monkeypatch.setattr(ProfileStore, "open", forbidden)
    monkeypatch.setattr(ProfileStore, "audit_profile", forbidden)
    try:
        window.install_catalog_button.click()
        wait_for_inventory(window)
        assert window.profile_jobs.service is service
        assert calls == [("inspect", service._thread.ident), ("register", service._thread.ident)]
        assert window.import_button.isEnabled()
        assert "Verified catalog release 1" in window.catalog_label.text()
    finally:
        window.close()
    with pytest.raises(TypeError, match="structured_command"):
        command_operation(ExternalCommand("install_catalog"), write=True)


def test_conflicting_catalog_is_refused_before_activation_with_unchanged_profile(tmp_path):
    workspace, release = catalog_workspace(tmp_path)
    with ProfileStore.open(workspace.profile_path) as store:
        store.register_institution(Institution("zulu_bank", "Existing identity"))
    before = workspace.profile_path.read_bytes()
    with pytest.raises(ProfileFormatError, match="institution_identity_conflict"):
        workspace.install_catalog_release(release)
    assert workspace.catalog_cache.load_current() is None
    assert workspace.profile_path.read_bytes() == before


def test_catalog_descriptor_for_another_profile_cannot_mutate_actor_or_activate_cache(tmp_path):
    workspace, release = catalog_workspace(tmp_path)
    other_path = tmp_path / "other.db"
    with ProfileStore.create(other_path):
        pass
    service = ProfileService(
        other_path, profile_operations(), preferences_paths=isolated_preferences(workspace.preferences_paths)
    )
    try:
        before = service.submit("store.read", StoreCommand("institutions")).result(5)
        with pytest.raises(ValueError, match="profile_service_workspace_mismatch"):
            service.submit("compound.write", install_command(workspace, release), expected=before.token).result(5)
        assert workspace.catalog_cache.load_current() is None
        after = service.submit("store.read", StoreCommand("institutions")).result(5)
        assert after.value == before.value and after.token.revision == before.token.revision
    finally:
        service.close()


def test_registration_failure_keeps_verified_activation_rolls_back_all_identities_and_cache_then_retries(
    tmp_path, monkeypatch
):
    workspace, release = catalog_workspace(tmp_path)
    original_register = ProfileStore.register_institution
    original_invalidate = ProfileStore._invalidate_rollback_caches
    invalidated = []

    def register(store, institution):
        if institution.id == "zulu_bank":
            raise sqlite3.OperationalError("synthetic retention unavailable")
        return original_register(store, institution)

    def invalidate(store):
        original_invalidate(store)
        invalidated.append(True)
        assert store._normal_fact_inventory is None
        assert store._normal_transaction_inventory is None
        assert store._normal_account_bindings is None
        assert store._normal_journal_index is None
        assert store._transfer_history_cache is None

    service = ProfileService(
        workspace.profile_path,
        profile_operations(),
        preferences_paths=isolated_preferences(workspace.preferences_paths),
    )
    try:
        before = service.submit("store.read", StoreCommand("institutions")).result(5)
        monkeypatch.setattr(ProfileStore, "register_institution", register)
        monkeypatch.setattr(ProfileStore, "_invalidate_rollback_caches", invalidate)
        outcome = service.submit("compound.write", install_command(workspace, release), expected=before.token).result(5)
        assert outcome.committed and outcome.value.institution_error_code == "synthetic retention unavailable"
        assert workspace.catalog_cache.load_current().release_sequence == 1
        current = service.submit("store.read", StoreCommand("institutions")).result(5)
        assert current.value == before.value and invalidated == [True]
        monkeypatch.setattr(ProfileStore, "register_institution", original_register)
        retry = workspace.install_catalog_release(release, service=service)
        assert retry.institution_error_code is None
        retained = service.submit("store.read", StoreCommand("institutions")).result(5).value
        assert {"alpha_bank", "zulu_bank"} <= {item.id for item in retained}
        assert service.submit("store.read", StoreCommand("source_ids")).result(5).value == ()
    finally:
        service.close()

"""Explicit configuration adoption preserves the profile and exact signed inputs."""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.catalog_admission import admit_pilot_definition
from parsetrail.core.data_catalog import CatalogCache, key_id_for_public_key
from parsetrail.core.preferences import Preferences, PreferencesPaths, load_preferences
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.release_trust import key_id_for_public_key as release_key_id
from scripts.catalog_release import signed_catalog_bytes

from devtools.local_profiles import adopt_configuration as adoption


@pytest.fixture
def selected(tmp_path):
    root = tmp_path / "Selected"
    root.mkdir()
    profile = root / "profile.db"
    with ProfileStore.create(profile) as store:
        identity = store.profile_identity()
        revision = store.profile_revision()
    originals = root / "Originals"
    originals.mkdir()
    (originals / "synthetic.csv").write_bytes(b"original source sentinel")
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    fixture = Path(__file__).resolve().parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json"
    (definitions / fixture.name).write_bytes(fixture.read_bytes())
    snapshot, signature, _ = signed_catalog_bytes(definitions, private, release_sequence=7, source_revision="a" * 40)
    catalog = root / "catalog"
    CatalogCache(catalog, {key_id_for_public_key(public): public}, admit_pilot_definition).activate(snapshot, signature)
    trust = root / "catalog-public-trust.json"
    trust.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "keys": [{"key_id": release_key_id(public), "public_key": base64.b64encode(public).decode()}],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    preferences = Preferences(
        allow_abbreviated_account_matching=True,
        allow_assumed_posting_dates=True,
        full_startup_audit=False,
        preparation_workers=2,
        import_intro_profiles=("a" * 64,),
    )
    source = root / "preferences.json"
    source.write_text(json.dumps(asdict(preferences)), encoding="utf-8")
    (root / "README.txt").write_text("prior instructions", encoding="utf-8")
    old_presentation = tmp_path / "previous-presentation"
    old_presentation.mkdir()
    (old_presentation / "v2-documents-browser.json").write_bytes(b'{"search":"synthetic"}\n')
    paths = PreferencesPaths(
        root / "profile-settings.json", tmp_path / "roaming/settings.json", tmp_path / "local/settings.json"
    )
    arguments = {
        "preferences_paths": paths,
        "catalog_destination": tmp_path / "local/catalog",
        "trust_destination": tmp_path / "roaming/catalog-public-trust.json",
        "presentation_directory": old_presentation,
    }
    return profile, source, catalog, trust, arguments, identity, revision


def plan(selected):
    return adoption.plan_adoption(*selected[:4], **selected[4])


def test_plan_is_read_only_and_application_adoption_preserves_database_originals_and_exact_inputs(selected):
    prepared = plan(selected)
    before = selected[0].read_bytes()
    assert not prepared.preferences_paths.profile.exists()
    assert not prepared.catalog_destination.exists()
    assert not (prepared.profile.parent / "Backups").exists()
    trust_bytes = selected[3].read_bytes()
    backup = adoption.apply_adoption(prepared)
    assert prepared.profile.read_bytes() == before
    assert all(adoption._manifest(root) == manifest for root, manifest in prepared.originals_manifests)
    assert load_preferences(prepared.preferences_paths) == prepared.preferences
    assert prepared.preferences.import_intro_profiles == ()  # An unrelated old acknowledgment grants no consent.
    assert prepared.trust_destination.read_bytes() == trust_bytes
    assert adoption._manifest(prepared.catalog_destination) == prepared.catalog_manifest
    assert adoption._manifest(backup / "catalog") == prepared.catalog_manifest
    assert not selected[1].exists() and not selected[2].exists() and not selected[3].exists()
    assert (prepared.profile.parent / "documents-browser.json").read_bytes() == b'{"search":"synthetic"}\n'
    assert (backup / "README-before.txt").read_text() == "prior instructions"
    with ProfileStore.open(prepared.profile, read_only=True) as store:
        assert store.profile_identity() == selected[5] and store.profile_revision() == selected[6]


def test_conflicting_destination_refuses_before_any_publication(selected):
    arguments = selected[4]
    target = arguments["preferences_paths"].application
    target.parent.mkdir()
    target.write_bytes(b"existing choices")
    with pytest.raises(ValueError, match="destination_conflict"):
        plan(selected)
    assert target.read_bytes() == b"existing choices"
    assert not arguments["preferences_paths"].profile.exists()
    assert not (selected[0].parent / "Backups").exists()


@pytest.mark.parametrize("changed", ["preferences", "profile", "catalog", "originals"])
def test_changed_source_refuses_before_publication(selected, changed):
    prepared = plan(selected)
    target = {
        "preferences": selected[1],
        "profile": selected[0],
        "catalog": selected[2] / "current.json",
        "originals": selected[0].parent / "Originals/synthetic.csv",
    }[changed]
    target.write_bytes(target.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="changed"):
        adoption.apply_adoption(prepared)
    assert not prepared.preferences_paths.profile.exists()
    assert selected[1].exists() and selected[2].exists()


def test_partial_publication_preserves_sources_and_can_be_explicitly_retried(selected, monkeypatch):
    prepared = plan(selected)
    publish = adoption._publish
    count = 0

    def interrupted(item):
        nonlocal count
        count += 1
        if count == 2:
            raise OSError("synthetic publication interruption")
        publish(item)

    monkeypatch.setattr(adoption, "_publish", interrupted)
    with pytest.raises(OSError, match="interruption"):
        adoption.apply_adoption(prepared)
    assert selected[1].exists() and selected[2].exists() and selected[3].exists()
    assert prepared.preferences_paths.profile.exists()
    monkeypatch.setattr(adoption, "_publish", publish)
    assert adoption.apply_adoption(prepared).is_dir()
    assert load_preferences(prepared.preferences_paths) == prepared.preferences


def test_existing_managed_import_choices_merge_into_profile_document(selected):
    from parsetrail.core.import_settings import load_import_settings

    old = selected[0].with_suffix(".import-settings.json")
    old.write_text(
        json.dumps({"managed_originals_directory": None, "include_import_subfolders": False}), encoding="utf-8"
    )
    prepared = plan(selected)
    adoption.apply_adoption(prepared)
    assert load_import_settings(prepared.preferences_paths.profile).settings.include_import_subfolders is False
    assert load_preferences(prepared.preferences_paths).allow_assumed_posting_dates is True


def test_active_sqlite_sidecars_refuse_adoption(selected):
    selected[0].with_name("profile.db-wal").write_bytes(b"active writer sentinel")
    with pytest.raises(ValueError, match="close_application"):
        plan(selected)
    assert not selected[4]["preferences_paths"].profile.exists()


def test_tampered_trust_cannot_install_any_configuration(selected):
    selected[3].write_bytes(b"{}")
    with pytest.raises(ValueError):
        plan(selected)
    assert not selected[4]["preferences_paths"].profile.exists()


def test_only_proven_selected_profile_introduction_acknowledgment_is_mapped(selected):
    info = selected[0].stat()
    prior = json.loads(selected[1].read_bytes())
    prior["import_intro_profiles"] = [hashlib.sha256(f"{selected[0]}:{info.st_dev}:{info.st_ino}".encode()).hexdigest()]
    selected[1].write_text(json.dumps(prior), encoding="utf-8")
    prepared = plan(selected)
    assert prepared.preferences.import_intro_profiles == (hashlib.sha256(selected[5].encode()).hexdigest(),)


def test_originals_cannot_be_used_as_catalog_or_modified_during_adoption(selected):
    originals = selected[0].parent / "Originals"
    shutil.copytree(selected[2], originals, dirs_exist_ok=True)
    before = adoption._manifest(originals)
    with pytest.raises(ValueError, match="overlap"):
        adoption.plan_adoption(selected[0], selected[1], originals, selected[3], **selected[4])
    assert adoption._manifest(originals) == before
    assert not (selected[0].parent / "Backups").exists()


def test_publication_inside_source_catalog_is_refused_before_any_mutation(selected):
    arguments = dict(selected[4])
    arguments["preferences_paths"] = PreferencesPaths(
        arguments["preferences_paths"].profile, selected[2] / "app-settings.json", arguments["preferences_paths"].local
    )
    before = adoption._manifest(selected[2])
    with pytest.raises(ValueError, match="refused"):
        adoption.plan_adoption(*selected[:4], **arguments)
    assert adoption._manifest(selected[2]) == before


@pytest.mark.parametrize("during_catalog", [False, True])
def test_archive_interruption_restores_inputs_for_explicit_retry(selected, monkeypatch, during_catalog):
    prepared = plan(selected)
    rename = Path.rename
    interrupted = False

    def fail_once(source, target):
        nonlocal interrupted
        chosen = selected[2] if during_catalog else selected[3]
        if source == chosen and not interrupted:
            interrupted = True
            raise OSError("synthetic archive interruption")
        return rename(source, target)

    monkeypatch.setattr(Path, "rename", fail_once)
    with pytest.raises(OSError, match="archive interruption"):
        adoption.apply_adoption(prepared)
    assert all(source.path.read_bytes() == source.content for source in prepared.source_files)
    assert adoption._manifest(prepared.source_catalog) == prepared.catalog_manifest
    monkeypatch.setattr(Path, "rename", rename)
    assert adoption.apply_adoption(prepared).is_dir()


def test_plan_closes_read_only_database_connection_before_return(selected):
    plan(selected)
    moved = selected[0].with_name("temporary-check.db")
    selected[0].rename(moved)
    moved.rename(selected[0])


def test_custom_managed_originals_root_is_also_protected(selected):
    old = selected[0].with_suffix(".import-settings.json")
    old.write_text(
        json.dumps({"managed_originals_directory": str(selected[2]), "include_import_subfolders": True}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="originals_overlap"):
        plan(selected)
    assert not (selected[0].parent / "Backups").exists()


@pytest.mark.parametrize("phase", ["plan", "apply"])
def test_archive_directory_junction_is_refused_before_writes(selected, tmp_path, phase):
    prepared = plan(selected) if phase == "apply" else None
    archive = selected[0].parent / "Backups"
    outside = tmp_path / "unrelated"
    outside.mkdir()
    (outside / "keep.txt").write_bytes(b"unrelated sentinel")
    if sys.platform == "win32":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(archive), str(outside)], capture_output=True, check=False
        )
        if result.returncode:
            pytest.skip("Windows junction creation is unavailable")
        assert archive.is_junction()
    else:
        archive.symlink_to(outside, target_is_directory=True)
    try:
        with pytest.raises(ValueError, match="archive_path_refused"):
            adoption.apply_adoption(prepared) if prepared is not None else plan(selected)
        assert sorted(path.name for path in outside.iterdir()) == ["keep.txt"]
        assert selected[1].exists() and selected[2].exists()
        assert not selected[4]["preferences_paths"].profile.exists()
    finally:
        if sys.platform == "win32":
            assert archive.is_junction() and archive.resolve() == outside.resolve()
            archive.rmdir()
        else:
            archive.unlink()


@pytest.mark.parametrize("kind", ["presentation", "publication"])
def test_post_plan_parent_redirect_cannot_mutate_originals(selected, kind):
    originals = selected[0].parent / "Originals"
    if kind == "presentation":
        parent = selected[4]["presentation_directory"]
        source = parent / "v2-documents-browser.json"
        (originals / source.name).write_bytes(source.read_bytes())
    prepared = plan(selected)
    if kind == "presentation":
        source.unlink()
        parent.rmdir()
    else:
        parent = prepared.preferences_paths.application.parent
    if sys.platform == "win32":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(parent), str(originals)], capture_output=True, check=False
        )
        if result.returncode:
            pytest.skip("Windows junction creation is unavailable")
        assert parent.is_junction()
    else:
        parent.symlink_to(originals, target_is_directory=True)
    before = adoption._manifest(originals)
    try:
        with pytest.raises(ValueError, match="redirected|source_shape"):
            adoption.apply_adoption(prepared)
        assert adoption._manifest(originals) == before
        assert not prepared.preferences_paths.profile.exists()
        assert not (selected[0].parent / "Backups").exists()
    finally:
        if sys.platform == "win32":
            assert parent.is_junction() and parent.resolve() == originals.resolve()
            parent.rmdir()
        else:
            parent.unlink()

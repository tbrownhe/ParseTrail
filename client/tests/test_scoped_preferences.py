"""Scoped configuration preserves portable policy, exact consent and filing."""

import hashlib
import json
import shutil
from dataclasses import replace

import pytest
from parsetrail.core.import_settings import ManagedImportSettings, load_import_settings, save_import_settings
from parsetrail.core.preferences import (
    Preferences,
    PreferencesPaths,
    load_preferences,
    load_preferences_snapshot,
    preferences_file_fingerprint,
    preferences_scope_bytes,
    preferences_target_fingerprint,
    save_preferences,
)
from parsetrail.core.profile_commands import ExternalCommand, PreferencesCommand, execute_external, profile_operations
from parsetrail.core.profile_service import ProfileService, ProfileServiceError
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.settings_io import parse_settings, read_settings_bytes
from parsetrail.core.workspace import Workspace


@pytest.fixture
def paths(tmp_path):
    return PreferencesPaths(
        tmp_path / "Tobias" / "profile-settings.json",
        tmp_path / "roaming" / "settings.json",
        tmp_path / "local" / "settings.json",
    ).resolved()


def test_missing_scopes_use_defaults_without_writes(paths):
    assert load_preferences(paths) == Preferences()
    assert preferences_file_fingerprint(paths) == "missing"
    save_preferences(paths, Preferences(), expected_fingerprint="missing")
    assert all(not path.exists() for path in (paths.profile, paths.application, paths.local))


@pytest.mark.parametrize(
    "field,value,scope",
    [
        ("allow_assumed_posting_dates", True, "profile"),
        ("auto_post_loan_payments", False, "profile"),
        ("import_preview_mode", "always", "application"),
        ("full_startup_audit", False, "application"),
        ("preparation_workers", 2, "local"),
    ],
)
def test_only_the_owner_scope_is_published_and_predicted_fingerprint_is_exact(paths, field, value, scope):
    desired = replace(Preferences(), **{field: value})
    target = preferences_target_fingerprint(paths, desired)
    save_preferences(paths, desired, expected_fingerprint="missing")
    assert load_preferences(paths) == desired
    assert preferences_file_fingerprint(paths) == target
    assert [name for name in ("profile", "application", "local") if getattr(paths, name).exists()] == [scope]
    document = json.loads(getattr(paths, scope).read_bytes())
    assert document["schema_version"] == 1 and field in document["preferences"]


def test_mixed_scope_publication_is_refused_without_partial_files(paths):
    with pytest.raises(ValueError, match="preferences_cross_scope_update"):
        save_preferences(paths, replace(Preferences(), allow_assumed_posting_dates=True, preparation_workers=2))
    assert all(not path.exists() for path in (paths.profile, paths.application, paths.local))


def test_raw_external_rewrite_and_other_scope_changes_invalidate_consent(paths):
    save_preferences(paths, replace(Preferences(), allow_assumed_posting_dates=True))
    basis = load_preferences_snapshot(paths)
    paths.profile.write_text(json.dumps(json.loads(paths.profile.read_bytes()), indent=2))
    assert load_preferences(paths) == basis.preferences
    with pytest.raises(OSError, match="preferences_file_changed"):
        save_preferences(
            paths, replace(basis.preferences, preparation_workers=2), expected_fingerprint=basis.file_fingerprint
        )
    assert not paths.local.exists()
    fresh = load_preferences_snapshot(paths)
    save_preferences(paths, replace(fresh.preferences, full_startup_audit=False))
    with pytest.raises(OSError, match="preferences_file_changed"):
        save_preferences(
            paths, replace(fresh.preferences, preparation_workers=2), expected_fingerprint=fresh.file_fingerprint
        )


@pytest.mark.parametrize("scope", ["profile", "application", "local"])
@pytest.mark.parametrize(
    "payload", [b"{", b"[]", b'{"schema_version":2}', b'{"allow_abbreviated_account_matching":false}']
)
def test_invalid_or_old_flat_documents_are_refused(paths, scope, payload):
    target = getattr(paths, scope)
    target.parent.mkdir(parents=True)
    target.write_bytes(payload)
    with pytest.raises(ValueError):
        load_preferences(paths)
    assert target.read_bytes() == payload


def test_filing_and_preference_updates_merge_without_losing_the_other_group(paths):
    save_preferences(paths, replace(Preferences(), allow_assumed_posting_dates=True))
    basis = load_import_settings(paths.profile)
    filing = ManagedImportSettings("Archive/Originals", False)
    save_import_settings(paths.profile, filing, expected_fingerprint=basis.file_fingerprint)
    before = load_preferences_snapshot(paths)
    save_preferences(
        paths, replace(before.preferences, auto_post_loan_payments=False), expected_fingerprint=before.file_fingerprint
    )
    assert load_import_settings(paths.profile).settings == filing
    assert load_preferences(paths).allow_assumed_posting_dates
    assert not load_preferences(paths).auto_post_loan_payments


def test_profile_move_retains_policy_originals_and_introduction_identity(paths, tmp_path):
    source = paths.profile.parent / "profile.db"
    source.parent.mkdir(parents=True)
    with ProfileStore.create(source) as store:
        identity = hashlib.sha256(store.profile_identity().encode()).hexdigest()
    save_preferences(paths, replace(Preferences(), import_intro_profiles=(identity,), allow_assumed_posting_dates=True))
    (source.parent / "Originals").mkdir()
    relocated = tmp_path / "Renamed"
    shutil.copytree(source.parent, relocated)
    moved_paths = paths.for_profile(relocated / "profile.db")
    assert moved_paths.application == paths.application and moved_paths.local == paths.local
    work = Workspace(relocated / "profile.db", tmp_path / "catalog", trusted_keys={}, preferences_paths=moved_paths)
    assert work.preferences().allow_assumed_posting_dates
    assert not work.import_introduction_needed()
    assert work.managed_originals_path() == relocated / "Originals"
    assert work.presentation_path("documents-browser.json") == relocated / "documents-browser.json"


def test_profile_actor_writes_scope_without_financial_mutation_and_refuses_mixed_patch(paths):
    profile = paths.profile.parent / "profile.db"
    profile.parent.mkdir(parents=True)
    with ProfileStore.create(profile):
        pass
    before = profile.read_bytes()
    actor = ProfileService(profile, profile_operations(), preferences_paths=paths)
    try:
        actor.ready.result(10)
        basis = actor.submit("preferences.read", PreferencesCommand()).result(5)
        command = PreferencesCommand("patch", {"preparation_workers": 2}, basis.value.file_fingerprint)
        outcome = actor.submit("preferences.update", command, expected=basis.token).result(5)
        assert outcome.committed and outcome.current
        assert outcome.value.file_fingerprint == preferences_file_fingerprint(paths)
        assert outcome.token.revision == basis.token.revision and profile.read_bytes() == before
        mixed = PreferencesCommand(
            "patch", {"preparation_workers": 3, "allow_assumed_posting_dates": True}, outcome.value.file_fingerprint
        )
        with pytest.raises(ProfileServiceError, match="preferences_cross_scope_update"):
            actor.submit("preferences.update", mixed, expected=outcome.token).result(5)
    finally:
        assert actor.close(10)


def test_scope_bytes_are_explicit_valid_setup_documents(paths):
    for scope in ("profile", "application", "local"):
        path = getattr(paths, scope)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(preferences_scope_bytes(scope, Preferences()))
        assert parse_settings(read_settings_bytes(path))["schema_version"] == 1
    assert load_preferences(paths) == Preferences()


def test_named_creation_is_explicit_never_overwrites_and_cleans_only_its_empty_directories(tmp_path, monkeypatch):
    target = tmp_path / "Profiles" / "New profile" / "profile.db"
    execute_external(ExternalCommand("create_profile", (target,), {"parents": True}), lambda: False)
    before = target.read_bytes()
    with pytest.raises(FileExistsError):
        execute_external(ExternalCommand("create_profile", (target,), {"parents": True}), lambda: False)
    assert target.read_bytes() == before
    failed = tmp_path / "Other profiles" / "Failed profile" / "profile.db"
    monkeypatch.setattr(ProfileStore, "create", lambda *_: (_ for _ in ()).throw(ValueError("synthetic failure")))
    with pytest.raises(ValueError, match="synthetic failure"):
        execute_external(ExternalCommand("create_profile", (failed,), {"parents": True}), lambda: False)
    assert not failed.parent.parent.exists()
    assert target.read_bytes() == before


def test_preferences_and_filing_writers_share_one_exact_profile_document_guard(paths):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    save_import_settings(paths.profile, ManagedImportSettings())
    initial = load_preferences_snapshot(paths)
    filing = load_import_settings(paths.profile)
    gate = Barrier(2)

    def update_preferences():
        gate.wait(5)
        try:
            save_preferences(
                paths,
                replace(initial.preferences, allow_assumed_posting_dates=True),
                expected_fingerprint=initial.file_fingerprint,
            )
            return "preferences"
        except OSError as exc:
            assert str(exc) == "preferences_file_changed"
            return "stale"

    def update_filing():
        gate.wait(5)
        try:
            save_import_settings(
                paths.profile, ManagedImportSettings("Archive/Originals"), expected_fingerprint=filing.file_fingerprint
            )
            return "filing"
        except ValueError as exc:
            assert str(exc) == "import_settings_changed"
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = [pool.submit(update_preferences), pool.submit(update_filing)]
        results = [future.result(10) for future in results]
    assert results.count("stale") == 1
    assert load_preferences(paths).allow_assumed_posting_dates == ("preferences" in results)
    assert load_import_settings(paths.profile).settings.managed_originals_directory == (
        "Archive/Originals" if "filing" in results else None
    )


def test_resolving_scope_locations_does_not_hide_a_settings_file_symlink(paths, tmp_path):
    target = tmp_path / "real-settings.json"
    target.write_bytes(preferences_scope_bytes("profile", Preferences()))
    paths.profile.parent.mkdir(parents=True)
    try:
        paths.profile.symlink_to(target)
    except OSError as exc:
        pytest.skip(f"Creating a synthetic symlink is unavailable: {type(exc).__name__}")
    with pytest.raises(ValueError, match="settings_invalid"):
        load_preferences(paths.resolved())
    assert target.read_bytes() == preferences_scope_bytes("profile", Preferences())


def test_reentrant_other_scope_write_cannot_change_the_confirmed_publication_basis(paths, monkeypatch):
    from parsetrail.core import preferences as preference_files

    publish = preference_files.publish_settings

    def interleave(target, document, *, expected_bytes):
        assert target == paths.local
        basis = load_preferences_snapshot(paths)
        save_preferences(
            paths,
            replace(basis.preferences, allow_assumed_posting_dates=True),
            expected_fingerprint=basis.file_fingerprint,
        )
        publish(target, document, expected_bytes=expected_bytes)

    monkeypatch.setattr(preference_files, "publish_settings", interleave)
    with pytest.raises(ValueError, match="settings_reentrant_save"):
        save_preferences(paths, replace(Preferences(), preparation_workers=2), expected_fingerprint="missing")
    assert all(not path.exists() for path in (paths.profile, paths.application, paths.local))
    assert load_preferences(paths) == Preferences()


@pytest.mark.parametrize("different_profile", [False, True], ids=["same-profile", "shared-global-scopes"])
def test_other_scope_writer_waits_for_publication_then_rejects_its_stale_basis(
    paths, tmp_path, monkeypatch, different_profile
):
    from concurrent.futures import ThreadPoolExecutor
    from contextlib import contextmanager
    from threading import Event, get_ident

    from parsetrail.core import preferences as preference_files

    other = (
        PreferencesPaths(tmp_path / "Second profile" / "profile-settings.json", paths.application, paths.local)
        if different_profile
        else paths
    )
    first_basis = load_preferences_snapshot(paths)
    second_basis = load_preferences_snapshot(other)
    entered_publication, release_publication, second_attempted, second_finished = (Event() for _ in range(4))
    second_thread = []
    publish, guard = preference_files.publish_settings, preference_files.settings_guard

    def paused_publish(target, document, *, expected_bytes):
        assert target == paths.local
        entered_publication.set()
        assert release_publication.wait(5), "Synthetic publication gate was not released"
        return publish(target, document, expected_bytes=expected_bytes)

    @contextmanager
    def observed_guard(path):
        if second_thread and get_ident() == second_thread[0]:
            second_attempted.set()
        with guard(path):
            yield

    def second_write():
        second_thread.append(get_ident())
        try:
            save_preferences(
                other,
                replace(second_basis.preferences, allow_assumed_posting_dates=True),
                expected_fingerprint=second_basis.file_fingerprint,
            )
        finally:
            second_finished.set()

    monkeypatch.setattr(preference_files, "publish_settings", paused_publish)
    monkeypatch.setattr(preference_files, "settings_guard", observed_guard)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(
            save_preferences,
            paths,
            replace(first_basis.preferences, preparation_workers=2),
            expected_fingerprint=first_basis.file_fingerprint,
        )
        try:
            assert entered_publication.wait(5)
            second = pool.submit(second_write)
            assert second_attempted.wait(5)
            assert not second_finished.wait(0.1), "Other scope escaped the combined configuration guard"
        finally:
            release_publication.set()
        assert first.result(5) is None
        with pytest.raises(OSError, match="preferences_file_changed"):
            second.result(5)
    assert load_preferences(paths) == replace(Preferences(), preparation_workers=2)
    assert load_preferences(other) == replace(Preferences(), preparation_workers=2)
    assert paths.local.exists() and not paths.application.exists()
    assert not paths.profile.exists() and not other.profile.exists()

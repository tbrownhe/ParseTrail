"""A default-on startup choice cannot weaken readmission or explicit audits."""

import json
import sqlite3
from dataclasses import replace

import pytest
from parsetrail.core.v2_preferences import V2Preferences, load_preferences, preferences_bytes, save_preferences
from parsetrail.core.v2_profile_commands import (
    PreferencesCommand,
    StoreCommand,
    command_operation,
    profile_operations,
)
from parsetrail.core.v2_profile_service import ProfileService, ProfileServiceError
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore

from .test_v2_statement_summary_review import prepared
from .test_v2_transaction_store import _tamper


def service(path, preferences):
    return ProfileService(path, profile_operations(), preferences_path=preferences)


def request(actor, command):
    return actor.submit(command_operation(command), command).result(10)


def observe_checks(monkeypatch):
    seen = []
    full = V2ProfileStore.audit_profile
    structure = V2ProfileStore.check_profile_structure

    def audited(store, **kwargs):
        seen.append("full")
        return full(store, **kwargs)

    def checked(store, **kwargs):
        seen.append("structure")
        return structure(store, **kwargs)

    monkeypatch.setattr(V2ProfileStore, "audit_profile", audited)
    monkeypatch.setattr(V2ProfileStore, "check_profile_structure", checked)
    return seen


@pytest.mark.parametrize("configuration", ["missing", "omitted", "on", "off"])
def test_default_on_and_explicit_startup_policy(tmp_path, monkeypatch, configuration):
    path, preferences = tmp_path / "profile.db", tmp_path / "prefs.json"
    prepared(path)
    if configuration == "omitted":
        preferences.write_text(json.dumps({"allow_abbreviated_account_matching": False}))
    elif configuration != "missing":
        save_preferences(preferences, V2Preferences(full_startup_audit=configuration == "on"))
    seen = observe_checks(monkeypatch)
    actor = service(path, preferences)
    try:
        actor.ready.result(10)
        assert request(actor, StoreCommand("source_ids")).value
        assert seen == ["structure" if configuration == "off" else "full"]
    finally:
        assert actor.close(10)


@pytest.mark.parametrize("value", [None, 0, 1, "false", []])
def test_startup_choice_requires_a_boolean(tmp_path, value):
    preferences = tmp_path / "prefs.json"
    preferences.write_text(json.dumps({"allow_abbreviated_account_matching": False, "full_startup_audit": value}))
    with pytest.raises(ValueError, match="v2_preferences_shape"):
        load_preferences(preferences)
    with pytest.raises(ValueError, match="v2_preferences_shape"):
        preferences_bytes(replace(V2Preferences(), full_startup_audit=value))


def test_setting_patch_is_owned_and_takes_effect_on_next_open(tmp_path, monkeypatch):
    path, preferences = tmp_path / "profile.db", tmp_path / "prefs.json"
    prepared(path)
    save_preferences(preferences, V2Preferences(full_startup_audit=False))
    seen = observe_checks(monkeypatch)
    actor = service(path, preferences)
    try:
        initial = actor.ready.result(10)
        snapshot = actor.submit("preferences.read", PreferencesCommand()).result(10)
        saved = actor.submit(
            "preferences.update",
            PreferencesCommand("patch", {"full_startup_audit": True}, snapshot.value.file_fingerprint),
            expected=snapshot.token,
        ).result(10)
        assert saved.current and saved.committed and saved.value.preferences.full_startup_audit
        assert saved.token.revision == initial.revision and seen == ["structure"]
        assert load_preferences(preferences).full_startup_audit
    finally:
        assert actor.close(10)
    reopened = service(path, preferences)
    try:
        reopened.ready.result(10)
        assert seen == ["structure", "full"]
    finally:
        assert reopened.close(10)


def test_policy_change_during_fast_admission_never_publishes_ready(tmp_path, monkeypatch):
    path, preferences = tmp_path / "profile.db", tmp_path / "prefs.json"
    prepared(path)
    save_preferences(preferences, V2Preferences(full_startup_audit=False))
    structure = V2ProfileStore.check_profile_structure

    def changed(store, **kwargs):
        structure(store, **kwargs)
        save_preferences(preferences, V2Preferences(full_startup_audit=True))

    monkeypatch.setattr(V2ProfileStore, "check_profile_structure", changed)
    actor = service(path, preferences)
    try:
        with pytest.raises(ProfileServiceError, match="preferences_changed_during_admission"):
            actor.ready.result(10)
        assert not actor._admitted
    finally:
        assert actor.close(10)


def test_outside_commit_readmission_is_full_even_with_startup_audit_off(tmp_path, monkeypatch):
    path, preferences = tmp_path / "profile.db", tmp_path / "prefs.json"
    prepared(path)
    save_preferences(preferences, V2Preferences(full_startup_audit=False))
    seen = observe_checks(monkeypatch)
    actor = service(path, preferences)
    try:
        actor.ready.result(10)
        with sqlite3.connect(path) as outside:
            outside.execute("UPDATE Accounts SET name=name||' externally edited' WHERE role='financial'")
        assert request(actor, StoreCommand("source_ids")).value
        assert seen == ["structure", "full"]
    finally:
        assert actor.close(10)


def test_fast_open_defers_archive_parity_but_detail_and_backup_still_refuse_corruption(tmp_path, monkeypatch):
    path, preferences = tmp_path / "profile.db", tmp_path / "prefs.json"
    prepared(path)
    save_preferences(preferences, V2Preferences(full_startup_audit=False))
    with sqlite3.connect(path, isolation_level=None) as outside:
        _tamper(outside, "EvidenceSnapshots", "UPDATE EvidenceSnapshots SET content=x'00'")
    seen = observe_checks(monkeypatch)
    actor = service(path, preferences)
    try:
        actor.ready.result(10)
        source = request(actor, StoreCommand("source_ids")).value[0]
        assert seen == ["structure"]
        with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
            request(actor, StoreCommand("load_import", (source,)))
    finally:
        assert actor.close(10)
    with pytest.raises(ProfileFormatError, match="saved_snapshot_integrity"):
        V2ProfileStore.snapshot_to(path, tmp_path / "backup.db")
    assert not (tmp_path / "backup.db").exists()

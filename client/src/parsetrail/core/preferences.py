"""Explicit profile, application and machine preference ownership."""

from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path

from parsetrail.core.parallel_preparation import MAX_PREPARATION_WORKERS
from parsetrail.core.settings_io import (
    SettingsSaveError,
    parse_settings,
    publish_settings,
    read_settings_bytes,
    settings_bytes,
    settings_guard,
)

DEFAULT_IMPORT_PREVIEW_MODE = "when_needed"
PREFERENCE_SCOPES = {
    "profile": frozenset(
        {
            "allow_abbreviated_account_matching",
            "allow_assumed_posting_dates",
            "auto_post_loan_payments",
            "auto_record_statement_values",
            "import_intro_profiles",
        }
    ),
    "application": frozenset({"import_preview_mode", "show_original_for_new_accounts", "full_startup_audit"}),
    "local": frozenset({"preparation_workers"}),
}


@dataclass(frozen=True)
class PreferencesPaths:
    profile: Path
    application: Path
    local: Path

    def resolved(self) -> PreferencesPaths:
        # Resolve directory placement without following a settings-file symlink;
        # the bounded reader must still be able to refuse that leaf explicitly.
        paths = tuple(
            Path(value).expanduser().absolute().parent.resolve() / Path(value).name
            for value in (self.profile, self.application, self.local)
        )
        if len({os.path.normcase(str(path)) for path in paths}) != 3:
            raise ValueError("preferences_scopes_overlap")
        return PreferencesPaths(*paths)

    def for_profile(self, profile: Path) -> PreferencesPaths:
        from parsetrail.core.application_paths import profile_settings_path

        return PreferencesPaths(profile_settings_path(profile), self.application, self.local).resolved()


def default_preferences_paths(profile: Path, *, application: Path | None = None, local: Path | None = None):
    from parsetrail.core.application_paths import (
        default_app_settings_path,
        default_local_settings_path,
        profile_settings_path,
    )

    return PreferencesPaths(
        profile_settings_path(profile),
        application if application is not None else default_app_settings_path(),
        local if local is not None else default_local_settings_path(),
    ).resolved()


@dataclass(frozen=True)
class Preferences:
    allow_abbreviated_account_matching: bool = False
    allow_assumed_posting_dates: bool = False
    import_preview_mode: str = DEFAULT_IMPORT_PREVIEW_MODE
    auto_post_loan_payments: bool = True
    auto_record_statement_values: bool = True
    show_original_for_new_accounts: bool = True
    preparation_workers: int | None = None
    import_intro_profiles: tuple[str, ...] = ()
    full_startup_audit: bool = True


@dataclass(frozen=True)
class PreferencesSnapshot:
    preferences: Preferences
    file_fingerprint: str
    introduction_needed: bool | None = None


@dataclass(frozen=True)
class PreferencesContext:
    snapshot: PreferencesSnapshot
    introduction_identity: str


class PreferencesSaveError(SettingsSaveError):
    pass


def _valid_introductions(values):
    return (
        type(values) in {tuple, list}
        and len(values) <= 32
        and all(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) for value in values)
        and len(set(values)) == len(values)
    )


def preferences_bytes(preferences: Preferences) -> bytes:
    """Canonical effective values for authorization, never a scoped settings file."""
    if (
        type(preferences) is not Preferences
        or any(
            type(getattr(preferences, field)) is not bool
            for field in (
                "allow_abbreviated_account_matching",
                "allow_assumed_posting_dates",
                "auto_post_loan_payments",
                "auto_record_statement_values",
                "show_original_for_new_accounts",
                "full_startup_audit",
            )
        )
        or type(preferences.import_preview_mode) is not str
        or preferences.import_preview_mode not in {"always", "when_needed"}
        or type(preferences.import_intro_profiles) is not tuple
        or not _valid_introductions(preferences.import_intro_profiles)
        or (
            preferences.preparation_workers is not None
            and (
                type(preferences.preparation_workers) is not int
                or not 1 <= preferences.preparation_workers <= MAX_PREPARATION_WORKERS
            )
        )
    ):
        raise ValueError("preferences_shape")
    return json.dumps(asdict(preferences)).encode("utf-8")


def _scope_document(scope: str, raw: bytes | None) -> dict:
    try:
        document = parse_settings(raw)
    except ValueError as exc:
        raise ValueError("preferences_shape") from exc
    if document is None:
        return {"schema_version": 1, "preferences": {}}
    allowed = (
        {"schema_version", "preferences", "importing"} if scope == "profile" else {"schema_version", "preferences"}
    )
    if (
        set(document) - allowed
        or type(document.get("schema_version")) is not int
        or document.get("schema_version") != 1
        or type(document.get("preferences", {})) is not dict
        or set(document.get("preferences", {})) - PREFERENCE_SCOPES[scope]
        or ("importing" in document and type(document["importing"]) is not dict)
    ):
        raise ValueError("preferences_shape")
    return document


def _raw_files(paths: PreferencesPaths) -> dict[str, bytes | None]:
    if type(paths) is not PreferencesPaths:
        raise TypeError("preferences_paths_required")
    return {scope: read_settings_bytes(getattr(paths, scope)) for scope in PREFERENCE_SCOPES}


def profile_settings_document(raw: bytes | None) -> dict:
    """Validate the portable document envelope without changing sibling groups."""
    return _scope_document("profile", raw)


def _fingerprint(raws: dict[str, bytes | None]) -> str:
    if all(raw is None for raw in raws.values()):
        return "missing"
    return hashlib.sha256(
        json.dumps(
            [(scope, None if raw is None else hashlib.sha256(raw).hexdigest()) for scope, raw in raws.items()],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()


def _effective(raws: dict[str, bytes | None]) -> Preferences:
    values = {}
    for scope, raw in raws.items():
        values.update(_scope_document(scope, raw).get("preferences", {}))
    try:
        if "import_intro_profiles" in values:
            if not _valid_introductions(values["import_intro_profiles"]):
                raise ValueError("preferences_shape")
            values["import_intro_profiles"] = tuple(values["import_intro_profiles"])
        preferences = Preferences(**values)
        preferences_bytes(preferences)
    except (TypeError, ValueError):
        raise ValueError("preferences_shape") from None
    return preferences


def preferences_file_fingerprint(paths: PreferencesPaths) -> str:
    raws = _raw_files(paths)
    _effective(raws)
    return _fingerprint(raws)


def load_preferences_snapshot(paths: PreferencesPaths) -> PreferencesSnapshot:
    raws = _raw_files(paths)
    return PreferencesSnapshot(_effective(raws), _fingerprint(raws))


def load_preferences(paths: PreferencesPaths) -> Preferences:
    return load_preferences_snapshot(paths).preferences


def preferences_scope_bytes(scope: str, preferences: Preferences) -> bytes:
    """A complete new scope document for explicit configuration adoption/setup."""
    preferences_bytes(preferences)
    if scope not in PREFERENCE_SCOPES:
        raise ValueError("preferences_scope_invalid")
    values = asdict(preferences)
    return settings_bytes(
        {"schema_version": 1, "preferences": {name: values[name] for name in PREFERENCE_SCOPES[scope]}}
    )


def _replacement(raws, preferences):
    preferences_bytes(preferences)
    current = _effective(raws)
    scopes = [
        scope
        for scope, fields in PREFERENCE_SCOPES.items()
        if any(getattr(current, name) != getattr(preferences, name) for name in fields)
    ]
    if len(scopes) > 1:
        raise ValueError("preferences_cross_scope_update")
    if not scopes:
        return None, None
    scope = scopes[0]
    document = _scope_document(scope, raws[scope])
    document["preferences"] = json.loads(preferences_scope_bytes(scope, preferences))["preferences"]
    return scope, document


def preferences_target_fingerprint(paths: PreferencesPaths, preferences: Preferences) -> str:
    raws = _raw_files(paths)
    scope, document = _replacement(raws, preferences)
    if scope is not None:
        raws[scope] = settings_bytes(document)
    return _fingerprint(raws)


def save_preferences(
    paths: PreferencesPaths, preferences: Preferences, *, expected_fingerprint: str | None = None
) -> None:
    raws = _raw_files(paths)
    if expected_fingerprint is not None and _fingerprint(raws) != expected_fingerprint:
        raise PreferencesSaveError("preferences_file_changed", publication_attempted=False)
    scope, _ = _replacement(raws, preferences)
    if scope is None:
        if expected_fingerprint is not None and _fingerprint(raws) != expected_fingerprint:
            raise PreferencesSaveError("preferences_file_changed", publication_attempted=False)
        return
    target = getattr(paths, scope)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Consent covers all three files. Hold their cooperating writer guards in
    # one global path order through the authoritative reread and replacement;
    # locking only the target would allow a different scope to change the basis
    # between its validation and publication. Shared global scopes serialize
    # consistently even when the writers belong to different profiles.
    ordered_paths = sorted(
        (paths.profile, paths.application, paths.local),
        key=lambda path: os.path.normcase(str(path.absolute().resolve())),
    )
    with ExitStack() as guards:
        for path in ordered_paths:
            if os.name != "nt":
                path.parent.mkdir(parents=True, exist_ok=True)
            guards.enter_context(settings_guard(path))
        current = _raw_files(paths)
        if expected_fingerprint is not None and _fingerprint(current) != expected_fingerprint:
            raise PreferencesSaveError("preferences_file_changed", publication_attempted=False)
        current_scope, document = _replacement(current, preferences)
        if current_scope != scope:
            raise PreferencesSaveError("preferences_file_changed", publication_attempted=False)
        try:
            publish_settings(target, document, expected_bytes=current[scope])
        except SettingsSaveError as exc:
            message = "preferences_file_changed" if "settings_file_changed" in str(exc) else str(exc)
            raise PreferencesSaveError(message, publication_attempted=exc.publication_attempted) from exc

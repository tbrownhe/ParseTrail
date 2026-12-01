"""Explicit scoped settings for isolated synthetic tests."""

from __future__ import annotations

from pathlib import Path

from parsetrail.core.preferences import PreferencesPaths, preferences_scope_bytes


def isolated_preferences(path: Path | PreferencesPaths | None) -> PreferencesPaths | None:
    if path is None or isinstance(path, PreferencesPaths):
        return path
    return PreferencesPaths(
        profile=path,
        application=path.with_name("app-settings.json"),
        local=path.with_name("machine-settings.json"),
    )


def seed_preferences(paths: PreferencesPaths, preferences) -> None:
    """Create current-format fixture files; never reinterpret an old flat file."""
    for scope in ("profile", "application", "local"):
        path = getattr(paths, scope)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(preferences_scope_bytes(scope, preferences))

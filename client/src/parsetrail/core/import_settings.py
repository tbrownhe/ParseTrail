"""Profile-relative managed filing options share the portable settings document."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from pathlib import Path

from parsetrail.core.settings_io import (
    publish_settings,
    read_settings_bytes,
    settings_bytes,
    settings_guard,
)


@dataclass(frozen=True)
class ManagedImportSettings:
    managed_originals_directory: str | None = None
    include_import_subfolders: bool = True


@dataclass(frozen=True)
class ImportSettingsSnapshot:
    settings: ManagedImportSettings
    file_fingerprint: str


def _validate(settings):
    if type(settings) is not ManagedImportSettings or type(settings.include_import_subfolders) is not bool:
        raise ValueError("import_settings_invalid")
    path = settings.managed_originals_directory
    if path is not None:
        if not (type(path) is str and 0 < len(path) <= 32767 and path.strip() == path and "\x00" not in path):
            raise ValueError("import_settings_invalid")
        parsed = Path(path)
        if not parsed.is_absolute() and (parsed.anchor or ".." in parsed.parts or not parsed.parts):
            raise ValueError("import_settings_invalid")


def _document(raw):
    from parsetrail.core.preferences import profile_settings_document

    try:
        return profile_settings_document(raw)
    except ValueError as exc:
        raise ValueError("import_settings_invalid") from exc


def _settings(document):
    value = document.get("importing")
    if value is None:
        return ManagedImportSettings()
    if type(value) is not dict or set(value) != {"managed_originals_directory", "include_import_subfolders"}:
        raise ValueError("import_settings_invalid")
    try:
        settings = ManagedImportSettings(**value)
        _validate(settings)
    except (ValueError, TypeError):
        raise ValueError("import_settings_invalid") from None
    return settings


def load_import_settings(path: Path) -> ImportSettingsSnapshot:
    raw = read_settings_bytes(path)
    return ImportSettingsSnapshot(
        _settings(_document(raw)), "missing" if raw is None else hashlib.sha256(raw).hexdigest()
    )


def save_import_settings(path: Path, settings: ManagedImportSettings, *, expected_fingerprint=None):
    _validate(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with settings_guard(path):
        raw = read_settings_bytes(path)
        fingerprint = "missing" if raw is None else hashlib.sha256(raw).hexdigest()
        if expected_fingerprint is not None and fingerprint != expected_fingerprint:
            raise ValueError("import_settings_changed")
        document = _document(raw)
        _settings(document)
        document["importing"] = asdict(settings)
        publish_settings(path, document, expected_bytes=raw)
        return ImportSettingsSnapshot(settings, hashlib.sha256(settings_bytes(document)).hexdigest())

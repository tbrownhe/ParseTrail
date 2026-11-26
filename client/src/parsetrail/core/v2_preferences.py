"""Small, separate 2.0 application preferences file; never opens a 1.x profile."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from parsetrail.core.v2_parallel_preparation import MAX_PREPARATION_WORKERS

DEFAULT_IMPORT_PREVIEW_MODE = "when_needed"


@dataclass(frozen=True)
class V2Preferences:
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
    preferences: V2Preferences
    file_fingerprint: str
    introduction_needed: bool | None = None


@dataclass(frozen=True)
class PreferencesContext:
    snapshot: PreferencesSnapshot
    introduction_identity: str


class PreferencesSaveError(OSError):
    def __init__(self, message, *, publication_attempted):
        super().__init__(message)
        self.publication_attempted = publication_attempted


def _read_preferences_bytes(path: Path) -> bytes | None:
    if path.is_symlink():
        raise ValueError("v2_preferences_shape")
    if not path.exists():
        return None
    before = path.stat()
    if not path.is_file() or before.st_size > 4096:
        raise ValueError("v2_preferences_shape")
    raw = path.read_bytes()
    after = path.stat()
    if (before.st_dev, before.st_ino, before.st_mtime_ns, before.st_size) != (
        after.st_dev,
        after.st_ino,
        after.st_mtime_ns,
        after.st_size,
    ) or len(raw) != before.st_size:
        raise ValueError("preferences_file_changed")
    return raw


def preferences_file_fingerprint(path: Path) -> str:
    raw = _read_preferences_bytes(path)
    return "missing" if raw is None else hashlib.sha256(raw).hexdigest()


def load_preferences_snapshot(path: Path) -> PreferencesSnapshot:
    raw = _read_preferences_bytes(path)
    return PreferencesSnapshot(_parse_preferences(raw), "missing" if raw is None else hashlib.sha256(raw).hexdigest())


def _valid_introductions(values):
    return (
        type(values) in {tuple, list}
        and len(values) <= 32
        and all(type(value) is str and re.fullmatch(r"[0-9a-f]{64}", value) for value in values)
        and len(set(values)) == len(values)
    )


def default_preferences_path() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming"))) / "ParseTrail"
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support" / "ParseTrail"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config"))) / "parsetrail"
    return root / "v2-preferences.json"


def load_preferences(path: Path) -> V2Preferences:
    return load_preferences_snapshot(path).preferences


def _parse_preferences(content: bytes | None) -> V2Preferences:
    if content is None:
        return V2Preferences()
    try:
        raw = json.loads(content)
    except (OSError, UnicodeError, ValueError):
        raise ValueError("v2_preferences_shape") from None
    if (
        type(raw) is not dict
        or "allow_abbreviated_account_matching" not in raw
        or set(raw)
        - {
            "allow_abbreviated_account_matching",
            "allow_assumed_posting_dates",
            "import_preview_mode",
            "auto_post_loan_payments",
            "auto_record_statement_values",
            "show_original_for_new_accounts",
            "preparation_workers",
            "import_intro_profiles",
            "full_startup_audit",
        }
        or type(raw["allow_abbreviated_account_matching"]) is not bool
        or type(raw.get("allow_assumed_posting_dates", False)) is not bool
        or type(raw.get("import_preview_mode", DEFAULT_IMPORT_PREVIEW_MODE)) is not str
        or raw.get("import_preview_mode", DEFAULT_IMPORT_PREVIEW_MODE) not in {"always", "when_needed"}
        or type(raw.get("auto_post_loan_payments", False)) is not bool
        or type(raw.get("auto_record_statement_values", False)) is not bool
        or type(raw.get("show_original_for_new_accounts", True)) is not bool
        or type(raw.get("full_startup_audit", True)) is not bool
        or not _valid_introductions(raw.get("import_intro_profiles", []))
        or (
            raw.get("preparation_workers") is not None
            and (
                type(raw["preparation_workers"]) is not int
                or not 1 <= raw["preparation_workers"] <= MAX_PREPARATION_WORKERS
            )
        )
    ):
        raise ValueError("v2_preferences_shape")
    return V2Preferences(
        raw["allow_abbreviated_account_matching"],
        raw.get("allow_assumed_posting_dates", False),
        raw.get("import_preview_mode", DEFAULT_IMPORT_PREVIEW_MODE),
        raw.get("auto_post_loan_payments", False),
        raw.get("auto_record_statement_values", False),
        raw.get("show_original_for_new_accounts", True),
        raw.get("preparation_workers"),
        tuple(raw.get("import_intro_profiles", [])),
        raw.get("full_startup_audit", True),
    )


def preferences_bytes(preferences: V2Preferences) -> bytes:
    if (
        not isinstance(preferences, V2Preferences)
        or type(preferences.allow_abbreviated_account_matching) is not bool
        or type(preferences.allow_assumed_posting_dates) is not bool
        or type(preferences.import_preview_mode) is not str
        or preferences.import_preview_mode not in {"always", "when_needed"}
        or type(preferences.auto_post_loan_payments) is not bool
        or type(preferences.auto_record_statement_values) is not bool
        or type(preferences.show_original_for_new_accounts) is not bool
        or type(preferences.full_startup_audit) is not bool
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
        raise ValueError("v2_preferences_shape")
    return json.dumps(
        {
            "allow_abbreviated_account_matching": preferences.allow_abbreviated_account_matching,
            "allow_assumed_posting_dates": preferences.allow_assumed_posting_dates,
            "import_preview_mode": preferences.import_preview_mode,
            "auto_post_loan_payments": preferences.auto_post_loan_payments,
            "auto_record_statement_values": preferences.auto_record_statement_values,
            "show_original_for_new_accounts": preferences.show_original_for_new_accounts,
            "preparation_workers": preferences.preparation_workers,
            "import_intro_profiles": list(preferences.import_intro_profiles),
            "full_startup_audit": preferences.full_startup_audit,
        }
    ).encode("utf-8")


def save_preferences(path: Path, preferences: V2Preferences, *, expected_fingerprint: str | None = None) -> None:
    content = preferences_bytes(preferences)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("v2_preferences_shape")
    descriptor, name = tempfile.mkstemp(prefix="v2-preferences-", suffix=".tmp", dir=path.parent)
    publication_attempted = False
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        if expected_fingerprint is not None and preferences_file_fingerprint(path) != expected_fingerprint:
            raise ValueError("preferences_file_changed")
        publication_attempted = True
        os.replace(name, path)
    except Exception as exc:
        raise PreferencesSaveError(str(exc), publication_attempted=publication_attempted) from exc
    finally:
        Path(name).unlink(missing_ok=True)

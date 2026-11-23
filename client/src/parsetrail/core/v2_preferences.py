"""Small, separate 2.0 application preferences file; never opens a 1.x profile."""

from __future__ import annotations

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
    if not path.exists():
        return V2Preferences()
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
        raise ValueError("v2_preferences_shape")
    try:
        raw = json.loads(path.read_bytes())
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
        }
        or type(raw["allow_abbreviated_account_matching"]) is not bool
        or type(raw.get("allow_assumed_posting_dates", False)) is not bool
        or type(raw.get("import_preview_mode", DEFAULT_IMPORT_PREVIEW_MODE)) is not str
        or raw.get("import_preview_mode", DEFAULT_IMPORT_PREVIEW_MODE) not in {"always", "when_needed"}
        or type(raw.get("auto_post_loan_payments", False)) is not bool
        or type(raw.get("auto_record_statement_values", False)) is not bool
        or type(raw.get("show_original_for_new_accounts", True)) is not bool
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
    )


def save_preferences(path: Path, preferences: V2Preferences) -> None:
    if (
        not isinstance(preferences, V2Preferences)
        or type(preferences.allow_abbreviated_account_matching) is not bool
        or type(preferences.allow_assumed_posting_dates) is not bool
        or type(preferences.import_preview_mode) is not str
        or preferences.import_preview_mode not in {"always", "when_needed"}
        or type(preferences.auto_post_loan_payments) is not bool
        or type(preferences.auto_record_statement_values) is not bool
        or type(preferences.show_original_for_new_accounts) is not bool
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
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("v2_preferences_shape")
    descriptor, name = tempfile.mkstemp(prefix="v2-preferences-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(
                {
                    "allow_abbreviated_account_matching": preferences.allow_abbreviated_account_matching,
                    "allow_assumed_posting_dates": preferences.allow_assumed_posting_dates,
                    "import_preview_mode": preferences.import_preview_mode,
                    "auto_post_loan_payments": preferences.auto_post_loan_payments,
                    "auto_record_statement_values": preferences.auto_record_statement_values,
                    "show_original_for_new_accounts": preferences.show_original_for_new_accounts,
                    "preparation_workers": preferences.preparation_workers,
                    "import_intro_profiles": list(preferences.import_intro_profiles),
                },
                stream,
            )
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)

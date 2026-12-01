"""Optional, explicitly located import-window presentation state; no finance data."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def read_presentation(path: Path | None) -> dict:
    if path is None:
        return {}
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 4096:
            return {}
        state = json.loads(path.read_bytes())
        if (
            type(state) is not dict
            or set(state) != {"normal", "maximized", "horizontal", "vertical"}
            or type(state["normal"]) is not list
            or len(state["normal"]) != 4
            or any(type(value) is not int for value in state["normal"])
            or any(abs(value) > 100_000 for value in state["normal"])
            or any(value <= 0 for value in state["normal"][2:])
            or type(state["maximized"]) is not bool
            or any(type(state[key]) is not int or not 1000 <= state[key] <= 9000 for key in ("horizontal", "vertical"))
        ):
            return {}
        return state
    except (OSError, UnicodeError, ValueError):
        return {}


def write_presentation(path: Path | None, state: dict) -> None:
    if path is None:
        return
    if path.is_symlink():
        raise ValueError("import_presentation_path")
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, name = tempfile.mkstemp(prefix="import-presentation-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(state, stream, separators=(",", ":"))
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)

"""Resolve application resources from source or a PyInstaller bundle."""

from __future__ import annotations

import sys
from pathlib import Path


def resource_path(relative_path: str) -> Path:
    """Use the client source root, or PyInstaller's extracted data root."""
    base_dir = getattr(sys, "_MEIPASS", None)
    if base_dir is None:
        return Path(__file__).resolve().parents[3] / relative_path
    return Path(base_dir).resolve() / relative_path

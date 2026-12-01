"""Small machine-owned UI state; never financial authority or parser trust."""

from __future__ import annotations

import hashlib
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from uuid import UUID

from parsetrail.core.application_paths import default_state_path, profile_display_name
from parsetrail.core.settings_io import (
    parse_settings,
    publish_settings,
    read_settings_bytes,
    settings_guard,
)

MAX_RECENT_PROFILES = 10


@dataclass(frozen=True)
class RecentProfile:
    path: str
    name: str
    profile_id: str


@dataclass(frozen=True)
class ApplicationState:
    recent_profiles: tuple[RecentProfile, ...] = ()
    window_geometry: tuple[int, int, int, int] | None = None


@dataclass(frozen=True)
class StateSnapshot:
    state: ApplicationState
    file_fingerprint: str


def _path_key(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def _recent(value) -> RecentProfile:
    if type(value) is not dict or set(value) != {"path", "name", "profile_id"}:
        raise ValueError("application_state_invalid")
    if not (
        type(value["path"]) is str
        and 0 < len(value["path"]) <= 32767
        and "\x00" not in value["path"]
        and Path(value["path"]).is_absolute()
        and type(value["name"]) is str
        and 0 < len(value["name"]) <= 256
        and type(value["profile_id"]) is str
    ):
        raise ValueError("application_state_invalid")
    try:
        if str(UUID(value["profile_id"])) != value["profile_id"]:
            raise ValueError
    except (ValueError, AttributeError):
        raise ValueError("application_state_invalid") from None
    return RecentProfile(**value)


def _geometry(value) -> tuple[int, int, int, int] | None:
    if value is None:
        return None
    if not (
        type(value) in {list, tuple}
        and len(value) == 4
        and all(type(number) is int for number in value)
        and all(-1000000 <= number <= 1000000 for number in value[:2])
        and 320 <= value[2] <= 32768
        and 240 <= value[3] <= 32768
    ):
        raise ValueError("application_state_geometry_invalid")
    return tuple(value)


def _parse(raw: bytes | None) -> StateSnapshot:
    value = parse_settings(raw)
    if value is None:
        return StateSnapshot(ApplicationState(), "missing")
    if (
        set(value) != {"schema_version", "recent_profiles", "window_geometry"}
        or type(value["schema_version"]) is not int
        or value["schema_version"] != 1
        or type(value["recent_profiles"]) is not list
        or len(value["recent_profiles"]) > MAX_RECENT_PROFILES
    ):
        raise ValueError("application_state_invalid")
    recents = tuple(_recent(item) for item in value["recent_profiles"])
    if len({_path_key(item.path) for item in recents}) != len(recents):
        raise ValueError("application_state_invalid")
    state = ApplicationState(recents, _geometry(value["window_geometry"]))
    return StateSnapshot(state, hashlib.sha256(raw).hexdigest())


def load_state(path: Path | None = None) -> StateSnapshot:
    return _parse(read_settings_bytes(path if path is not None else default_state_path()))


def _update(path: Path, change) -> StateSnapshot:
    path.parent.mkdir(parents=True, exist_ok=True)
    with settings_guard(path):
        raw = read_settings_bytes(path)
        current = _parse(raw).state
        desired = change(current)
        if desired == current:
            return _parse(raw)
        value = {"schema_version": 1, **asdict(desired)}
        publish_settings(path, value, expected_bytes=raw)
        return load_state(path)


def remember_profile(path: Path, profile_path: Path, profile_id: str) -> StateSnapshot:
    profile_path = Path(profile_path).absolute()
    recent = _recent({"path": str(profile_path), "name": profile_display_name(profile_path), "profile_id": profile_id})

    def update(current):
        remaining = tuple(
            item
            for item in current.recent_profiles
            if _path_key(item.path) != _path_key(recent.path) and item.profile_id != recent.profile_id
        )
        return replace(current, recent_profiles=(recent, *remaining)[:MAX_RECENT_PROFILES])

    return _update(Path(path), update)


def save_window_geometry(path: Path, geometry: tuple[int, int, int, int]) -> StateSnapshot:
    geometry = _geometry(geometry)
    return _update(Path(path), lambda current: replace(current, window_geometry=geometry))

"""Recent/profile-window updates merge atomically without owning preferences."""

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from parsetrail.core.app_state import load_state, remember_profile, save_window_geometry


def test_missing_state_is_read_only_and_remember_uses_profile_folder_name(tmp_path):
    path = tmp_path / "machine/state.json"
    assert load_state(path).state.recent_profiles == ()
    assert list(tmp_path.iterdir()) == []
    profile = tmp_path / "Tobias/profile.db"
    identity = str(uuid4())
    result = remember_profile(path, profile, identity)
    assert result.state.recent_profiles[0].name == "Tobias"
    assert result.state.recent_profiles[0].profile_id == identity
    assert not profile.parent.exists()


def test_window_and_recent_updates_preserve_each_other_and_follow_relocation(tmp_path):
    path = tmp_path / "state.json"
    geometry = (-800, 30, 1200, 800)
    save_window_geometry(path, geometry)
    identity = str(uuid4())
    remember_profile(path, tmp_path / "Old/profile.db", identity)
    state = remember_profile(path, tmp_path / "Moved/profile.db", identity).state
    assert state.window_geometry == geometry
    assert len(state.recent_profiles) == 1 and state.recent_profiles[0].name == "Moved"
    save_window_geometry(path, (0, 0, 1400, 900))
    assert load_state(path).state.recent_profiles == state.recent_profiles


def test_concurrent_state_updates_are_bounded_and_do_not_touch_machine_preferences(tmp_path):
    path = tmp_path / "state.json"
    machine = tmp_path / "settings.json"
    machine.write_bytes(b"preferences sentinel")
    save_window_geometry(path, (10, 20, 1200, 800))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(remember_profile, path, tmp_path / f"Profile {number}/profile.db", str(uuid4()))
            for number in range(20)
        ]
        for future in futures:
            future.result()
    state = load_state(path).state
    assert len(state.recent_profiles) == 10
    assert len({entry.path for entry in state.recent_profiles}) == 10
    assert state.window_geometry == (10, 20, 1200, 800)
    assert machine.read_bytes() == b"preferences sentinel"


@pytest.mark.parametrize("payload", [b"{", b"{}", b'{"schema_version":2}', b"[]"])
def test_malformed_state_is_never_overwritten_by_updates(tmp_path, payload):
    path = tmp_path / "state.json"
    path.write_bytes(payload)
    with pytest.raises(ValueError):
        remember_profile(path, tmp_path / "Profile/profile.db", str(uuid4()))
    assert path.read_bytes() == payload


def test_invalid_geometry_or_identity_cannot_create_state(tmp_path):
    path = tmp_path / "machine/state.json"
    with pytest.raises(ValueError):
        save_window_geometry(path, (0, 0, True, 900))
    with pytest.raises(ValueError):
        remember_profile(path, tmp_path / "Profile/profile.db", "invalid")
    assert list(tmp_path.iterdir()) == []

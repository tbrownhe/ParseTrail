"""Consent collection shares the immutable handoff traversal, never caller metadata."""

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass, replace
from types import MappingProxyType

import pytest
from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_service import ProfileOperation, ProfileServiceError, _data

from .scoped_preferences_helpers import isolated_preferences
from .test_profile_service import make_service, profile, read, write


@dataclass(frozen=True)
class Payload:
    child: object


def digest(value):
    return hashlib.sha256(json.dumps(asdict(value), sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def test_all_nested_consent_is_collected_while_mutable_containers_are_frozen():
    first = Preferences()
    second = replace(first, allow_assumed_posting_dates=True)
    raw = {"nested": [Payload((first, {"other": second})), first]}
    fingerprints = set()
    result = _data(Payload(raw), authorization_preferences=fingerprints)
    raw["nested"].append(second)
    assert isinstance(result.child, MappingProxyType) and len(result.child["nested"]) == 2
    assert fingerprints == {digest(first), digest(second)}


def test_fresh_token_and_caller_supplied_hash_cannot_authorize_stale_nested_consent(tmp_path):
    path, preferences = profile(tmp_path), tmp_path / "preferences.json"
    current = Preferences()
    stale = replace(current, allow_assumed_posting_dates=True)
    save_preferences(isolated_preferences(preferences), current)
    called = []

    def handler(store, _arguments, cancelled):
        called.append(True)
        return write(store, 20, cancelled)

    service, _audits, _owners = make_service(
        path,
        {"read": ProfileOperation(read), "save": ProfileOperation(handler, write=True)},
        preferences_paths=isolated_preferences(preferences),
    )
    try:
        token = service.submit("read").result(5).token
        arguments = Payload(
            {"current": current, "child": [Payload({"stale": stale})], "authorization_preferences": (digest(current),)}
        )
        with pytest.raises(ProfileServiceError, match="authorization_preferences_stale"):
            service.submit("save", arguments, expected=token).result(5)
        assert not called
        assert service.submit("save", Payload({"actual": current})).result(5).committed
    finally:
        assert service.close(5)
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT amount FROM Facts").fetchone() == (20,)


def test_malformed_widget_preference_is_rejected_before_digest_or_queue(qtbot, monkeypatch):
    import parsetrail.core.profile_service as module
    from PySide6.QtWidgets import QWidget

    widget = QWidget()
    qtbot.addWidget(widget)
    malformed = Preferences(auto_post_loan_payments=widget)

    def no_digest(_value):
        pytest.fail("An invalid widget graph reached serialization/deepcopy")

    monkeypatch.setattr(module, "_preferences_digest", no_digest)
    with pytest.raises(TypeError, match="profile_command_requires_data"):
        _data(Payload(malformed), authorization_preferences=set())

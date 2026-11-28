"""The new physical archive boundary is enforced by SQLite authorization."""

import sqlite3

import pytest
from parsetrail.core.v2_profile_commands import StoreCommand, command_operation, read_original
from parsetrail.core.v2_profile_service import ProfileOperation, ProfileService, ProfileServiceError


def test_ordinary_operation_can_read_metadata_but_cannot_touch_original_bytes():
    with sqlite3.connect(":memory:", cached_statements=0) as connection:
        connection.executescript(
            "CREATE TABLE Sources(id INTEGER PRIMARY KEY,size INTEGER);"
            "CREATE TABLE SourceOriginals(source_id INTEGER PRIMARY KEY,content BLOB);"
            "INSERT INTO Sources VALUES(1,3);INSERT INTO SourceOriginals VALUES(1,x'010203');"
        )
        service = object.__new__(ProfileService)
        ordinary = ProfileOperation(lambda *_args: None)
        connection.set_authorizer(service._authorizer(ordinary))
        assert connection.execute("SELECT id,size FROM Sources").fetchone() == (1, 3)
        for expression in ["content", "length(content)", "typeof(content)"]:
            with pytest.raises(sqlite3.DatabaseError):
                connection.execute(f"SELECT {expression} FROM SourceOriginals").fetchall()
        explicit = ProfileOperation(lambda *_args: None, evidence_access=True)
        connection.set_authorizer(service._authorizer(explicit))
        assert connection.execute("SELECT content FROM SourceOriginals").fetchone() == (b"\x01\x02\x03",)


def test_original_command_has_explicit_access_and_forwards_cancellation():
    captured = []

    def cancel():
        return False

    class Store:
        def load_original(self, identity, *, cancelled):
            captured.append((identity, cancelled))
            return "verified original"

    command = StoreCommand("load_original", args=("a" * 64,))
    assert command_operation(command) == "original.detail"
    assert read_original(Store(), command, cancel) == "verified original"
    assert captured == [("a" * 64, cancel)]
    with pytest.raises(ProfileServiceError):
        read_original(Store(), StoreCommand("load_import"), cancel)
    with pytest.raises(ProfileServiceError):
        command_operation(command, write=True)

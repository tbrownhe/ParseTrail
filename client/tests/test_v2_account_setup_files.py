"""Local setup files preserve old data through invalid/cancelled publications."""

import json
from pathlib import Path

import pytest
from parsetrail.core.v2_account_setup_files import read_setup_file, write_setup_file
from parsetrail.core.v2_profile_commands import (
    CompoundCommand,
    ExternalCommand,
    command_operation,
    execute_external,
)


def document():
    return json.dumps({"format": "parsetrail.account-setup", "version": 1, "institutions": [], "accounts": []}).encode()


def test_atomic_export_overwrite_and_bounded_read(tmp_path):
    target = tmp_path / "Account setup.json"
    previous = b"previous local configuration"
    target.write_bytes(previous)
    content = document()
    assert write_setup_file(target, content) == target.resolve()
    assert read_setup_file(target) == content
    assert list(tmp_path.iterdir()) == [target]


def test_failed_and_cancelled_publication_preserve_existing_file(tmp_path, monkeypatch):
    import parsetrail.core.v2_account_setup_files as files

    target = tmp_path / "Account setup.json"
    previous = b"existing file must survive"
    target.write_bytes(previous)
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls == 2

    with pytest.raises(ValueError, match="cancelled"):
        write_setup_file(target, document(), cancelled=cancelled)
    assert target.read_bytes() == previous
    assert list(tmp_path.iterdir()) == [target]

    def refused(*_args):
        raise PermissionError("Synthetic publication failure")

    monkeypatch.setattr(files.os, "replace", refused)
    with pytest.raises(PermissionError, match="Synthetic"):
        write_setup_file(target, document())
    assert target.read_bytes() == previous
    assert list(tmp_path.iterdir()) == [target]


def test_invalid_documents_and_non_json_destinations_are_unchanged(tmp_path):
    target = tmp_path / "Account setup.json"
    previous = b"existing local data"
    target.write_bytes(previous)
    invalid = json.dumps(
        {"format": "parsetrail.account-setup", "version": 999, "institutions": [], "accounts": []}
    ).encode()
    with pytest.raises(ValueError):
        write_setup_file(target, invalid)
    assert target.read_bytes() == previous
    database = tmp_path / "profile.db"
    database.write_bytes(previous)
    with pytest.raises(ValueError, match="requires_json"):
        write_setup_file(database, document())
    assert database.read_bytes() == previous
    assert set(tmp_path.iterdir()) == {target, database}


def test_oversized_or_empty_files_refuse_before_schema_processing(tmp_path):
    from parsetrail.core.v2_account_setup import MAX_SETUP_BYTES

    path = tmp_path / "Setup.json"
    for content in (b"", b" " * (MAX_SETUP_BYTES + 1)):
        path.write_bytes(content)
        with pytest.raises(ValueError, match="file_size"):
            read_setup_file(path)
        assert path.read_bytes() == content


def test_external_commands_roundtrip_without_a_profile_connection(tmp_path):
    path = tmp_path / "Setup.json"
    content = document()
    write = ExternalCommand("export_account_setup", (path, content))
    read = ExternalCommand("read_account_setup", (path,))
    assert command_operation(write) == command_operation(read) == "external"
    assert execute_external(write, lambda: False) == path.resolve()
    assert execute_external(read, lambda: False) == content
    assert command_operation(CompoundCommand("account_setup_export")) == "compound.read"
    assert command_operation(CompoundCommand("account_setup_preview", (content,))) == "compound.read"
    assert command_operation(CompoundCommand("account_setup_apply", (None, ())), write=True) == "compound.write"
    assert len(tuple(tmp_path.iterdir())) == 1


def test_external_commands_reject_unexpected_arguments(tmp_path):
    from parsetrail.core.v2_profile_service import ProfileServiceError

    for command in (
        ExternalCommand("read_account_setup", (Path(tmp_path), "extra")),
        ExternalCommand("export_account_setup", (Path(tmp_path),)),
        ExternalCommand("read_account_setup", (Path(tmp_path),), {"unexpected": True}),
    ):
        with pytest.raises(ProfileServiceError, match="external_command_invalid"):
            execute_external(command, lambda: False)

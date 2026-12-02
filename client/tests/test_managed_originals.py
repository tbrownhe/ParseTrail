"""Public synthetic byte files only; no database or owner paths are accessed."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import pytest
from parsetrail.core import managed_originals as managed
from parsetrail.core.managed_originals_io import filesystem_path
from parsetrail.core.source_evidence import SourceEvidence


@pytest.fixture
def work():
    base = Path(__file__).resolve().parents[2] / ".tmp"
    base.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="managed-originals-", dir=base) as directory:
        try:
            yield Path(directory)
        finally:
            target = Path(directory)
            assert target.parent == base and target.name.startswith("managed-originals-")
            shutil.rmtree(filesystem_path(target))


def evidence(content=b"public synthetic original", *, accounts=("12345678",), unknown=False):
    def day(iso):
        if unknown:
            return {"raw": None, "iso": None, "provenance": "unknown", "locations": ()}
        return {
            "raw": iso,
            "iso": iso,
            "provenance": "observed",
            "locations": ({"kind": "pdf_line", "page": 1, "line": 1},),
        }

    payload = {
        "kind": "statement",
        "start": day("2026-10-01"),
        "end": day("2026-10-31"),
        "accounts": tuple(
            {
                "source_identity": account,
                "source_identity_form": "full",
                "balance_scope": "account_total",
                "identity_locations": ({"kind": "pdf_line", "page": 1, "line": 1},),
                "opening": None,
                "closing": None,
                "rows": (),
            }
            for account in accounts
        ),
        "dispositions": (),
        "capture_verified": False,
        "independent_balance_verified": False,
    }
    # A statement requires a known end; test unknown naming using an assumed end.
    if unknown:
        payload["end"] = {
            "raw": None,
            "iso": "2026-10-31",
            "provenance": "assumed",
            "locations": ({"kind": "pdf_line", "page": 1, "line": 1},),
        }
    return SourceEvidence.model_validate(
        {
            "schema_version": 3,
            "source_sha256": hashlib.sha256(content).hexdigest(),
            "definition_sha256": "b" * 64,
            "parser_id": "synthetic",
            "definition_revision": "1",
            "engine_version": "1",
            "extractor_version": "1",
            "payload": payload,
        }
    )


def intake(work, name="intake.csv", content=b"public synthetic original"):
    path = work / name
    filesystem_path(path.parent).mkdir(parents=True, exist_ok=True)
    filesystem_path(path).write_bytes(content)
    return path


def organize(archive, path, source_evidence=None):
    source_evidence = source_evidence or evidence(filesystem_path(path).read_bytes())
    return archive.organize(
        path, source_evidence.source_sha256, managed.capture_intake(path), source_evidence, institution="Synthetic Bank"
    )


@pytest.mark.skipif(os.name != "nt", reason="Windows identity-bound removal")
def test_new_duplicate_same_canonical_and_old_archive_drain(work):
    archive = managed.ManagedOriginals(work / "Originals")
    source = intake(work)
    result = organize(archive, source)
    assert result.status == "moved" and not source.exists(), result
    assert result.destination.read_bytes() == b"public synthetic original"
    assert result.destination.parent == archive.root / "Synthetic Bank" / "2026"
    assert "2026-10-01_to_2026-10-31_account-5678-" in result.destination.name
    assert organize(archive, result.destination).status == "already_in_place"
    duplicate = intake(work, "other.csv")
    retry = organize(archive, duplicate)
    assert retry.status == "duplicate_removed" and retry.destination == result.destination
    assert not duplicate.exists()
    new_archive = managed.ManagedOriginals(work / "new-Originals")
    drained = organize(new_archive, result.destination)
    assert drained.status == "moved" and not result.destination.exists()
    assert drained.destination.exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows identity-bound removal")
def test_missing_archive_recreated_and_corrupt_collision_never_overwritten(work):
    archive = managed.ManagedOriginals(work / "Originals")
    first = organize(archive, intake(work))
    first.destination.write_bytes(b"corrupt archived bytes")
    second = organize(archive, intake(work))
    assert second.status == "moved", second
    assert first.destination.read_bytes() == b"corrupt archived bytes"
    assert second.destination != first.destination
    assert second.destination.name.endswith("-2.csv")
    second.destination.unlink()
    third = organize(archive, intake(work))
    assert third.status == "moved" and third.destination.exists()


@pytest.mark.parametrize("replacement", [False, True])
def test_changed_or_replaced_input_is_retained(work, replacement):
    source = intake(work)
    identity = managed.capture_intake(source)
    if replacement:
        source.unlink()
    source.write_bytes(b"changed input")
    result = managed.ManagedOriginals(work / "Originals").organize(
        source, evidence().source_sha256, identity, evidence()
    )
    assert result.status == "pending" and "intake_changed" in result.reason
    assert source.read_bytes() == b"changed input"
    assert not (work / "Originals").exists()


def test_expected_saved_hash_is_authority(work):
    source = intake(work)
    source_evidence = evidence()
    result = managed.ManagedOriginals(work / "Originals").organize(
        source, "a" * 64, managed.capture_intake(source), source_evidence
    )
    assert result.status == "pending" and result.reason == "saved_source_hash_mismatch"
    assert source.exists()


def test_same_identity_but_wrong_bytes_refused(work):
    source = intake(work, content=b"other bytes")
    result = managed.ManagedOriginals(work / "Originals").organize(
        source, evidence().source_sha256, managed.capture_intake(source), evidence()
    )
    assert result.status == "pending" and source.exists()


def test_publish_failure_keeps_intake_and_cleans_stage(work, monkeypatch):
    def fail(*_args):
        raise OSError("simulated publication failure")

    monkeypatch.setattr(managed, "publish", fail)
    source = intake(work)
    result = organize(managed.ManagedOriginals(work / "Originals"), source)
    assert result.status == "pending" and source.exists()
    assert not tuple((work / "Originals").rglob("*.tmp"))
    assert not tuple((work / "Originals").rglob("*.csv"))


def test_cleanup_failure_retry_reuses_verified_archive(work, monkeypatch):
    source = intake(work)
    archive = managed.ManagedOriginals(work / "Originals")
    original = managed.remove_locked

    def fail(_stream):
        raise OSError("simulated cleanup failure")

    monkeypatch.setattr(managed, "remove_locked", fail)
    first = organize(archive, source)
    assert first.status == "pending" and first.destination.exists() and source.exists()
    assert first.destination.read_bytes() == source.read_bytes()
    monkeypatch.setattr(managed, "remove_locked", original)
    retry = organize(managed.ManagedOriginals(archive.root), source)
    assert retry.destination == first.destination
    assert retry.status == ("duplicate_removed" if os.name == "nt" else "pending")
    assert len(tuple(archive.root.rglob("*.csv"))) == 1


def test_interrupted_after_publish_retry_without_journal(work, monkeypatch):
    archive = managed.ManagedOriginals(work / "Originals")
    source = intake(work)

    def interrupt(_stream):
        raise KeyboardInterrupt

    original = managed.remove_locked
    monkeypatch.setattr(managed, "remove_locked", interrupt)
    with pytest.raises(KeyboardInterrupt):
        organize(archive, source)
    assert source.exists() and len(tuple(archive.root.rglob("*.csv"))) == 1
    monkeypatch.setattr(managed, "remove_locked", original)
    retry = organize(managed.ManagedOriginals(archive.root), source)
    assert retry.status == ("duplicate_removed" if os.name == "nt" else "pending")
    assert len(tuple(archive.root.rglob("*.csv"))) == 1


def test_one_inventory_for_many_files_and_full_hash_before_duplicate_trust(work, monkeypatch):
    calls = 0
    discover = managed.discover_imports

    def counted(*args, **kwargs):
        nonlocal calls
        calls += 1
        return discover(*args, **kwargs)

    monkeypatch.setattr(managed, "discover_imports", counted)
    archive = managed.ManagedOriginals(work / "Originals")
    for index in range(12):
        content = f"public synthetic original {index}".encode()
        result = organize(archive, intake(work, f"input-{index}.csv", content), evidence(content))
        assert result.destination is not None, result.reason
        assert result.destination.read_bytes() == content
    assert calls == 1


def test_copy_strategy_never_links_intake_and_is_cross_volume_compatible(work, monkeypatch):
    source = intake(work)
    source_id = source.stat().st_ino
    original = managed.publish
    stages = []

    def publish_stage(stage, destination):
        assert stage.parent == destination.parent
        assert stage.stat().st_ino != source_id
        assert stage.read_bytes() == b"public synthetic original"
        stages.append(stage)
        original(stage, destination)

    monkeypatch.setattr(managed, "publish", publish_stage)
    result = organize(managed.ManagedOriginals(work / "Originals"), source)
    assert result.destination is not None, result
    assert result.destination.exists() and len(stages) == 1


@pytest.mark.skipif(os.name != "nt", reason="Windows exclusive sharing")
def test_intake_and_destination_protected_until_delete(work, monkeypatch):
    archive = managed.ManagedOriginals(work / "Originals")
    source = intake(work)
    original = managed.remove_locked

    def verify(stream):
        destination = next(archive.root.rglob("*.csv"))
        for path in (source, destination):
            with pytest.raises(PermissionError):
                path.write_bytes(b"replacement")
            with pytest.raises(PermissionError):
                path.unlink()
        original(stream)

    monkeypatch.setattr(managed, "remove_locked", verify)
    result = organize(archive, source)
    assert result.status == "moved", result


def test_unknown_period_combined_document_and_windows_safe_names(work):
    source = intake(work)
    source_evidence = evidence(accounts=("1234", "5678"), unknown=True)
    result = managed.ManagedOriginals(work / "Originals").organize(
        source, source_evidence.source_sha256, managed.capture_intake(source), source_evidence, institution="CON"
    )
    assert result.destination.parent.parts[-2:] == ("_CON", "Unknown year")
    assert "unknown-period_combined" in result.destination.name
    assert len(tuple((work / "Originals").rglob("*.csv"))) == 1


def test_folder_snapshot_deep_shallow_unsupported_empty_pruning_and_root_protection(work):
    root = work / "inputs"
    intake(root, "one.CSV")
    intake(root, "nested/two.PDF")
    intake(root, "nested/unsupported.txt")
    (root / "empty/deep").mkdir(parents=True)
    archive = root / "Originals"
    archive.mkdir()
    shallow = managed.discover_imports(root, include_subfolders=False)
    assert [path.name for path in shallow.paths] == ["one.CSV"]
    snapshot = managed.discover_imports(root)
    assert {path.name for path in snapshot.paths} == {"one.CSV", "two.PDF"}
    intake(root, "later.csv")
    assert "later.csv" not in {path.name for path in snapshot.paths}
    pruning = managed.prune_empty_inputs(snapshot, archive)
    if os.name == "nt":
        assert pruning == ()
        assert not (root / "empty").exists()
    else:
        assert any("safe_directory_pruning_unavailable" in issue.reason for issue in pruning)
    assert root.exists() and archive.exists() and (root / "nested/unsupported.txt").exists()


def test_folder_limit_refuses_entire_snapshot_and_scan_errors_reported(work):
    for index in range(3):
        intake(work, f"{index}.csv")
    result = managed.discover_imports(work, max_files=2)
    assert result.paths == () and result.issues[-1].reason == "source_batch_limit"
    missing = managed.discover_imports(work / "missing")
    assert missing.paths == () and len(missing.issues) == 1


def test_discovery_cancellation_is_explicit(work):
    intake(work)
    result = managed.discover_imports(work, cancelled=lambda: True)
    assert result.cancelled and result.paths == ()


def test_discovery_does_not_follow_directory_links(work):
    root = work / "root"
    root.mkdir()
    target = work / "outside-selected-tree"
    intake(target)
    try:
        (root / "link").symlink_to(target, target_is_directory=True)
    except OSError:
        pytest.skip("Creating symbolic links unavailable for this Windows account")
    result = managed.discover_imports(root)
    assert result.paths == () and result.issues[0].reason == "link_skipped"
    assert managed.prune_empty_inputs(result, root / "Originals") == ()
    assert target.exists()


def test_conservative_platform_fallback_keeps_input(work, monkeypatch):
    def unsupported(_stream):
        raise OSError("safe_intake_removal_unavailable_on_this_platform")

    monkeypatch.setattr(managed, "remove_locked", unsupported)
    source = intake(work)
    result = organize(managed.ManagedOriginals(work / "Originals"), source)
    assert result.status == "pending" and source.exists()
    assert result.destination.read_bytes() == source.read_bytes()
    assert "safe_intake_removal_unavailable" in result.reason


@pytest.mark.skipif(os.name != "nt", reason="Windows junction behavior")
def test_junctions_never_followed_or_pruned(work):
    import _winapi

    root = work / "root"
    root.mkdir()
    target = work / "outside-selected-tree"
    intake(target)
    junction = root / "junction"
    _winapi.CreateJunction(str(target), str(junction))
    try:
        snapshot = managed.discover_imports(root)
        assert snapshot.paths == () and snapshot.issues[0].reason == "link_skipped"
        assert managed.prune_empty_inputs(snapshot, root / "Originals") == ()
        assert target.exists() and junction.exists()
    finally:
        junction.rmdir()


def test_scandir_failure_is_reported_without_claiming_complete_scope(work, monkeypatch):
    root = work / "root"
    root.mkdir()

    def denied(_path):
        raise PermissionError("synthetic unreadable directory")

    with monkeypatch.context() as scoped:
        scoped.setattr(managed.os, "scandir", denied)
        snapshot = managed.discover_imports(root)
    assert snapshot.paths == ()
    assert len(snapshot.issues) == 1 and "synthetic unreadable" in snapshot.issues[0].reason


@pytest.mark.skipif(os.name != "nt", reason="Windows identity-bound removal")
def test_hardlink_intake_alias_removed_and_retained_canonical_survives(work):
    archive = managed.ManagedOriginals(work / "Originals")
    result = organize(archive, intake(work))
    alias = work / "alias.csv"
    os.link(result.destination, alias)
    retry = organize(archive, alias)
    assert retry.status == "duplicate_removed", retry
    assert not alias.exists() and result.destination.exists()
    assert result.destination.read_bytes() == b"public synthetic original"


@pytest.mark.skipif(os.name != "nt", reason="Windows identity-bound removal")
def test_concurrent_same_filename_publication_reuses_full_verified_bytes(work, monkeypatch):
    original = managed.publish
    calls = 0

    def competitor(stage, destination):
        nonlocal calls
        calls += 1
        destination.write_bytes(stage.read_bytes())
        original(stage, destination)

    monkeypatch.setattr(managed, "publish", competitor)
    source = intake(work)
    result = organize(managed.ManagedOriginals(work / "Originals"), source)
    assert result.status == "duplicate_removed" and not source.exists()
    assert result.destination.read_bytes() == b"public synthetic original"
    assert calls == 1
    assert not tuple((work / "Originals").rglob("*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="Windows directory exclusion")
def test_scandir_directory_swap_to_junction_is_blocked_and_reported(work, monkeypatch):
    import _winapi

    root = work / "inputs"
    nested = root / "nested"
    intake(nested, "inside.csv")
    outside = work / "outside"
    intake(outside, "outside.csv")
    original = managed.os.scandir
    attempts = []

    def swap(path):
        if Path(path) == filesystem_path(nested):
            attempts.append(path)
            nested.rename(root / "moved")
            _winapi.CreateJunction(str(outside), str(nested))
        return original(path)

    with monkeypatch.context() as scoped:
        scoped.setattr(managed.os, "scandir", swap)
        snapshot = managed.discover_imports(root)
    assert attempts and snapshot.paths == ()
    assert snapshot.issues and "WinError 32" in snapshot.issues[0].reason
    assert (nested / "inside.csv").exists() and (outside / "outside.csv").exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows directory exclusion")
def test_directory_replaced_with_junction_after_discovery_refused_before_capture(work):
    import _winapi

    root = work / "inputs"
    source = intake(root, "nested/inside.csv")
    outside = work / "outside"
    outside_source = intake(outside, "inside.csv", b"outside scope bytes")
    snapshot = managed.discover_imports(root)
    nested = source.parent
    original = root / "moved"
    nested.rename(original)
    _winapi.CreateJunction(str(outside), str(nested))
    try:
        with pytest.raises(OSError, match="directory_link"):
            with managed.scoped_discovery(snapshot):
                pytest.fail("Must refuse scope before starting any import work")
        with pytest.raises(OSError, match="directory_link"):
            with managed.scoped_intake(snapshot, source):
                pytest.fail("Must refuse scope before capture")
        assert outside_source.read_bytes() == b"outside scope bytes"
    finally:
        nested.rmdir()
        original.rename(nested)


@pytest.mark.skipif(os.name != "nt", reason="Windows directory exclusion")
def test_batch_scope_pins_all_parents_and_blocks_ancestor_rename(work):
    root = work / "parent" / "inputs"
    first = intake(root, "one/first.csv")
    second = intake(root, "two/second.csv")
    snapshot = managed.discover_imports(root)
    assert {path for path, _identity in snapshot.directory_identities} == {root, first.parent, second.parent}
    with managed.scoped_discovery(snapshot):
        for directory in (first.parent, second.parent, root, root.parent):
            with pytest.raises(PermissionError):
                directory.rename(directory.with_name(directory.name + "-moved"))
        assert managed.capture_intake(first).size == first.stat().st_size
    # Closing the scope releases every guard, including shared ancestors.
    root.parent.rename(work / "parent-released")


@pytest.mark.skipif(os.name != "nt", reason="Windows identity guarded pruning")
def test_directory_identity_replacement_refused_by_import_and_pruning(work):
    root = work / "inputs"
    source = intake(root, "nested/inside.csv")
    empty = root / "empty"
    empty.mkdir()
    snapshot = managed.discover_imports(root)
    source.parent.rename(root / "old-nested")
    source.parent.mkdir()
    intake(source.parent, "inside.csv", b"replacement directory")
    with pytest.raises(OSError, match="directory_changed_since_discovery"):
        with managed.scoped_discovery(snapshot):
            pytest.fail("replaced directory cannot receive scope authority")
    empty.rename(root / "old-empty")
    empty.mkdir()
    issues = managed.prune_empty_inputs(snapshot, work / "Originals")
    assert empty.exists()
    assert any("directory_changed_since_discovery" in issue.reason for issue in issues)


def test_candidate_size_checked_before_hashing_and_read_budget_is_bounded(work, monkeypatch):
    archive = managed.ManagedOriginals(work / "Originals")
    source = intake(work)
    expected = evidence()
    archive.root.mkdir()
    candidate = archive.root / f"untrusted-{expected.source_sha256[:16]}.csv"
    with candidate.open("wb") as stream:
        stream.truncate(100 * 1024 * 1024)
    original = managed._hash

    def bounded(stream, expected_size):
        assert os.fstat(stream.fileno()).st_size == expected_size
        assert expected_size == len(b"public synthetic original")
        return original(stream, expected_size)

    monkeypatch.setattr(managed, "_hash", bounded)
    result = organize(archive, source, expected)
    assert result.destination is not None and result.destination != candidate
    assert candidate.stat().st_size == 100 * 1024 * 1024


def test_hash_cannot_follow_growing_input_past_expected_size_plus_one(work):
    path = intake(work, content=b"1234567")
    requests = []
    with path.open("rb") as actual:

        class GrowingStream:
            def fileno(self):
                return actual.fileno()

            def seek(self, offset):
                return actual.seek(offset)

            def read(self, count):
                requests.append(count)
                return b"X" * count  # Simulates a stream that never reaches EOF.

        with pytest.raises(OSError, match="file_size_changed_during_read"):
            managed._hash(GrowingStream(), 7)
    assert sum(requests) == 8


@pytest.mark.skipif(os.name != "nt", reason="Windows managed-directory exclusion")
@pytest.mark.parametrize("component", ["institution", "year"])
def test_destination_directory_swap_immediately_before_stage_is_blocked(work, monkeypatch, component):
    import _winapi

    archive = managed.ManagedOriginals(work / "Originals")
    source = intake(work)
    outside = work / "outside"
    outside.mkdir()
    marker = intake(outside, "keep.txt", b"outside destination scope")
    original_stage = archive._stage
    attempts = []

    def swap(stream, directory, expected, expected_size):
        selected = directory.parent if component == "institution" else directory
        attempts.append(selected)
        selected.rename(selected.with_name(selected.name + "-old"))
        _winapi.CreateJunction(str(outside), str(selected))
        return original_stage(stream, directory, expected, expected_size)

    monkeypatch.setattr(archive, "_stage", swap)
    result = organize(archive, source)
    assert attempts and result.status == "pending"
    assert source.read_bytes() == b"public synthetic original"
    assert marker.read_bytes() == b"outside destination scope"
    assert {path.name for path in outside.iterdir()} == {"keep.txt"}


@pytest.mark.skipif(os.name != "nt", reason="Windows managed-directory exclusion")
def test_destination_substitution_before_child_acquisition_refused_before_outside_mkdir(work, monkeypatch):
    import _winapi

    archive = managed.ManagedOriginals(work / "Originals")
    institution = archive.root / "Synthetic Bank"
    institution.mkdir(parents=True)
    outside = work / "outside"
    outside.mkdir()
    marker = intake(outside, "keep.txt", b"outside scope")
    original_name = managed._name
    original_institution = archive.root / "old-institution"

    def substitute(*args):
        value = original_name(*args)
        institution.rename(original_institution)
        _winapi.CreateJunction(str(outside), str(institution))
        return value

    monkeypatch.setattr(managed, "_name", substitute)
    source = intake(work)
    try:
        result = organize(archive, source)
        assert result.status == "pending" and "directory_link" in result.reason
        assert source.exists() and marker.read_bytes() == b"outside scope"
        assert {path.name for path in outside.iterdir()} == {"keep.txt"}
    finally:
        institution.rmdir()
        original_institution.rename(institution)


@pytest.mark.skipif(os.name != "nt", reason="Windows managed-directory exclusion")
def test_existing_candidate_parent_substitution_refused_before_duplicate_removal(work, monkeypatch):
    import _winapi

    archive = managed.ManagedOriginals(work / "Originals")
    saved = organize(archive, intake(work))
    source = intake(work)
    archive = managed.ManagedOriginals(archive.root)
    outside = work / "outside"
    outside.mkdir()
    outside_candidate = outside / saved.destination.name
    outside_candidate.write_bytes(b"public synthetic original")
    original_inventory = archive._load_inventory
    year = saved.destination.parent
    old_year = year.with_name("old-year")

    def substitute():
        original_inventory()
        year.rename(old_year)
        _winapi.CreateJunction(str(outside), str(year))

    monkeypatch.setattr(archive, "_load_inventory", substitute)
    try:
        result = organize(archive, source)
        assert result.status == "pending" and "directory_link" in result.reason
        assert source.exists() and outside_candidate.read_bytes() == b"public synthetic original"
    finally:
        year.rmdir()
        old_year.rename(year)


@pytest.mark.skipif(os.name != "nt", reason="Windows managed-directory exclusion")
def test_destination_directory_guards_retained_through_intake_deletion(work, monkeypatch):
    archive = managed.ManagedOriginals(work / "Originals")
    source = intake(work)
    original_remove = managed.remove_locked

    def inspect(stream):
        destination = next(archive.root.rglob("*.csv"))
        for directory in (archive.root, destination.parent.parent, destination.parent):
            with pytest.raises(PermissionError):
                directory.rename(directory.with_name(directory.name + "-moved"))
        original_remove(stream)

    monkeypatch.setattr(managed, "remove_locked", inspect)
    result = organize(archive, source)
    assert result.status == "moved", result


@pytest.mark.parametrize(
    ("ordinary", "expected"),
    [
        ("C:/Synthetic/intake/../Originals/source.csv", "\\\\?\\C:\\Synthetic\\Originals\\source.csv"),
        ("\\\\server\\share\\intake\\..\\Originals\\source.csv", "\\\\?\\UNC\\server\\share\\Originals\\source.csv"),
        ("\\\\?\\C:\\Synthetic\\Originals\\source.csv", "\\\\?\\C:\\Synthetic\\Originals\\source.csv"),
        ("\\\\?\\UNC\\server\\share\\Originals\\source.csv", "\\\\?\\UNC\\server\\share\\Originals\\source.csv"),
    ],
)
def test_native_extended_path_normalization_is_lexical_and_idempotent(ordinary, expected):
    from pathlib import PureWindowsPath

    from parsetrail.core.managed_originals_io import native_path

    actual = native_path(PureWindowsPath(ordinary))
    assert actual == expected
    assert native_path(PureWindowsPath(actual)) == actual


@pytest.mark.skipif(os.name != "nt", reason="Actual Win32 long-path calls")
def test_native_long_source_and_archive_paths_move_duplicate_discover_and_prune(work):
    intake_root = work / ("input-tree-" + "i" * 65) / ("selected-folder-" + "s" * 65)
    source_directory = intake_root / ("nested-statements-" + "n" * 65)
    source = intake(source_directory, "synthetic-original.csv")
    archive_root = work / ("managed-files-" + "m" * 65) / ("archive-location-" + "a" * 65) / "Originals"
    assert len(str(source)) > 260
    assert len(str(source_directory)) > 260
    snapshot = managed.discover_imports(intake_root)
    assert snapshot.paths == (source,) and not snapshot.issues
    archive = managed.ManagedOriginals(archive_root)
    with managed.scoped_discovery(snapshot):
        first = organize(archive, source)
    assert first.status == "moved", first
    assert not filesystem_path(source).exists()
    assert len(str(first.destination)) > 260
    assert filesystem_path(first.destination).read_bytes() == b"public synthetic original"
    assert not str(first.destination).startswith("\\\\?\\")
    assert managed.prune_empty_inputs(snapshot, archive_root) == ()
    assert filesystem_path(intake_root).exists() and not filesystem_path(source_directory).exists()

    duplicate = intake(source_directory, "same-exact-bytes.csv")
    assert len(str(duplicate)) > 260
    retry_snapshot = managed.discover_imports(intake_root)
    with managed.scoped_discovery(retry_snapshot):
        # Fresh inventory verifies the long archived candidate's full bytes.
        retry = organize(managed.ManagedOriginals(archive_root), duplicate)
    assert retry.status == "duplicate_removed", retry
    assert retry.destination == first.destination and not filesystem_path(duplicate).exists()
    assert managed.prune_empty_inputs(retry_snapshot, archive_root) == ()
    assert not filesystem_path(source_directory).exists()
    archive_snapshot = managed.discover_imports(archive_root)
    assert archive_snapshot.paths == (first.destination,) and not archive_snapshot.issues
    assert organize(managed.ManagedOriginals(archive_root), first.destination).status == "already_in_place"
    assert len(tuple(filesystem_path(archive_root).rglob("*.csv"))) == 1


@pytest.mark.skipif(os.name != "nt", reason="Actual Win32 long-path publication")
def test_native_290_character_destination_publishes_from_stage_below_260(work, monkeypatch):
    source_evidence = evidence()
    institution, year, stem = managed._name(source_evidence, "Synthetic Bank")
    filename = f"{stem}-{source_evidence.source_sha256[:16]}.csv"
    archive_base = work / "Originals"
    padding = 290 - len(str(archive_base / institution / year / filename)) - 1
    assert 1 <= padding <= 255
    archive_root = archive_base / ("r" * padding)
    original_publish = managed.publish
    lengths = []

    def inspect(stage, destination):
        lengths.append((len(str(stage)), len(str(destination))))
        assert len(str(stage)) < 260
        assert len(str(destination)) == 290
        original_publish(stage, destination)

    monkeypatch.setattr(managed, "publish", inspect)
    source = intake(work)
    result = organize(managed.ManagedOriginals(archive_root), source, source_evidence)
    assert result.status == "moved", result
    assert not source.exists() and filesystem_path(result.destination).read_bytes() == b"public synthetic original"
    assert lengths and lengths[0][1] == 290

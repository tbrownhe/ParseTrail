"""Managed filing runs only after confirmed imports of public synthetic bytes."""

import hashlib
import sqlite3
from dataclasses import replace

import pytest
from parsetrail.core import v2_managed_originals as managed
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_import_settings import ManagedImportSettings, load_import_settings, save_import_settings
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_imports import profile_import_operations
from parsetrail.core.v2_profile_service import ProfileService, ProfileServiceError
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_workspace import WorkspaceError

from .test_v2_workspace import SOURCE, _workspace

pytestmark = pytest.mark.skipif(not managed.supports_intake_removal(), reason="native Windows managed-import protocol")


def test_recursive_old_tree_drains_only_successes_and_uses_one_archive_inventory(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    intake = tmp_path / "previous-test" / "Originals"
    child = intake / "Bank" / "2026"
    child.mkdir(parents=True)
    (intake / "first.csv").write_bytes(SOURCE)
    (child / "duplicate.csv").write_bytes(SOURCE)
    other = SOURCE.replace(b"Coffee", b"Tea")
    (child / "other.csv").write_bytes(other)
    (intake / "bad.csv").write_bytes(b"unsupported original")
    (intake / "keep.txt").write_text("not an importable document")
    discovery = managed.discover_imports(intake)
    inventories = []
    discover = managed.discover_imports

    def counted(root, *args, **kwargs):
        if root == workspace.managed_originals_path():
            inventories.append(root)
        return discover(root, *args, **kwargs)

    monkeypatch.setattr(managed, "discover_imports", counted)
    result = workspace.import_files(discovery.paths, discovery=discovery)
    assert sum(item.status == "imported" for item in result.files) == 2
    assert sum(item.status == "already_imported" for item in result.files) == 1
    assert sum(item.status == "failed" for item in result.files) == 1
    assert len(inventories) == 1
    assert (intake / "bad.csv").read_bytes() == b"unsupported original"
    assert (intake / "keep.txt").read_text() == "not an importable document"
    saved = [item for item in result.files if item.organization is not None]
    assert {item.organization.destination.read_bytes() for item in saved} == {SOURCE, other}
    if managed.supports_intake_removal():
        assert {item.organization.status for item in saved} == {"moved", "duplicate_removed"}
        assert not child.exists()
        assert intake.is_dir()
    else:
        assert all(item.organization.status == "pending" and item.path.exists() for item in saved)
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.source_ids()) == 2
        assert store.connection.execute("SELECT COUNT(*) FROM JournalEntries").fetchone() == (0,)


def test_actual_database_commit_precedes_any_filing(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    source = tmp_path / "selected.csv"
    source.write_bytes(SOURCE)
    expected = hashlib.sha256(SOURCE).hexdigest()
    organize = managed.ManagedOriginals.organize
    seen = []

    def observed(organizer, path, digest, *args, **kwargs):
        with sqlite3.connect(workspace.profile_path.as_uri() + "?mode=ro", uri=True) as connection:
            assert connection.execute("SELECT sha256 FROM Sources").fetchall() == [(bytes.fromhex(expected),)]
        assert path.read_bytes() == SOURCE
        seen.append(digest)
        return organize(organizer, path, digest, *args, **kwargs)

    monkeypatch.setattr(managed.ManagedOriginals, "organize", observed)
    result = workspace.import_file(source)
    assert result.status == "imported" and seen == [expected]
    assert result.organization.destination.read_bytes() == SOURCE


def test_sql_failure_after_insert_never_files_or_removes_input(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    source = tmp_path / "selected.csv"
    source.write_bytes(SOURCE)
    operations = profile_import_operations()
    original = operations["import.commit"]

    def refuse(store, arguments, cancelled):
        original.handler(store, arguments, cancelled)
        raise ProfileServiceError("synthetic refusal after insert before commit")

    operations["import.commit"] = replace(original, handler=refuse)
    monkeypatch.setattr(managed.ManagedOriginals, "organize", lambda *_a, **_k: pytest.fail("premature filing"))
    service = ProfileService(workspace.profile_path, operations, preferences_path=workspace.preferences_path)
    try:
        result = workspace.import_files((source,), service=service)
        assert result.files[0].status == "failed"
    finally:
        assert service.close(10)
    assert source.read_bytes() == SOURCE
    assert workspace.source_ids() == ()
    assert not workspace.managed_originals_path().exists()


def test_filing_failure_stays_saved_and_exact_retry_finishes_without_reimport(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    source = tmp_path / "selected.csv"
    source.write_bytes(SOURCE)
    with monkeypatch.context() as patch:
        patch.setattr(managed.ManagedOriginals, "organize", lambda *_a, **_k: (_ for _ in ()).throw(OSError("busy")))
        first = workspace.import_file(source)
    assert first.status == "imported" and first.organization.status == "pending"
    assert source.read_bytes() == SOURCE
    second = workspace.import_file(source)
    assert second.status == "already_imported"
    assert second.organization.destination.read_bytes() == SOURCE
    assert workspace.source_ids() == (first.source_sha256,)


@pytest.mark.parametrize("committed", (False, True))
def test_lost_commit_acknowledgment_reconciles_source_before_filing(tmp_path, committed):
    workspace = _workspace(tmp_path)
    source = tmp_path / "selected.csv"
    source.write_bytes(SOURCE)
    fired, armed = [], [False]

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT" if committed else "ROLLBACK")
                raise sqlite3.OperationalError("synthetic lost source acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(path):
        store = V2ProfileStore.open(path, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(
        workspace.profile_path,
        profile_import_operations(),
        preferences_path=workspace.preferences_path,
        store_factory=factory,
    )
    try:
        service.ready.result(10)
        armed[0] = True
        result = workspace.import_file(source, service=service)
        assert fired and result.status == ("already_imported" if committed else "imported")
        assert result.organization.destination.read_bytes() == SOURCE
    finally:
        assert service.close(10)
    assert len(workspace.source_ids()) == 1


def test_current_original_and_previous_original_are_ordinary_import_inputs(tmp_path):
    first_root, second_root = tmp_path / "first", tmp_path / "second"
    first_root.mkdir()
    second_root.mkdir()
    first = _workspace(first_root)
    source = first_root / "selected.csv"
    source.write_bytes(SOURCE)
    saved = first.import_file(source)
    canonical = saved.organization.destination
    again = first.import_file(canonical)
    assert again.status == "already_imported" and again.organization.status == "already_in_place"
    second = _workspace(second_root)
    moved = second.import_file(canonical)
    assert moved.status == "imported" and moved.organization.destination.read_bytes() == SOURCE
    if managed.supports_intake_removal():
        assert not canonical.exists() and moved.organization.status == "moved"
    assert first.saved_import(saved.source_sha256).source == SOURCE


@pytest.mark.parametrize("failure", ("changed_destination", "missing_catalog"))
def test_lost_ack_then_restart_refusal_never_claims_no_source_was_saved(tmp_path, monkeypatch, failure):
    workspace = _workspace(tmp_path)
    source = tmp_path / "selected.csv"
    source.write_bytes(SOURCE)
    remaining = tmp_path / "remaining.csv"
    remaining.write_bytes(SOURCE.replace(b"Coffee", b"Tea"))
    fired, armed = [], [False]
    load_catalog = workspace.catalog_cache.load_current
    monkeypatch.setattr(
        workspace.catalog_cache,
        "load_current",
        lambda: None if fired and failure == "missing_catalog" else load_catalog(),
    )

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT")
                if failure == "changed_destination":
                    save_import_settings(
                        workspace.import_settings_path, ManagedImportSettings(str(tmp_path / "changed destination"))
                    )
                raise sqlite3.OperationalError("synthetic lost ack with changed destination")
            return self.connection.execute(sql, *args)

    def factory(path):
        store = V2ProfileStore.open(path, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(
        workspace.profile_path,
        profile_import_operations(),
        preferences_path=workspace.preferences_path,
        store_factory=factory,
    )
    try:
        service.ready.result(10)
        armed[0] = True
        result = workspace.import_files((source, remaining), service=service)
        assert result.files[0].error_code == "import_outcome_unconfirmed"
        assert result.files[1].status == "not_attempted"
    finally:
        assert service.close(10)
    assert len(workspace.source_ids()) == 1 and source.read_bytes() == SOURCE
    assert remaining.read_bytes() == SOURCE.replace(b"Coffee", b"Tea")
    assert not workspace.managed_originals_path().exists()


def test_custom_destination_and_recursive_preference_roundtrip_without_database_paths(tmp_path):
    workspace = _workspace(tmp_path)
    preferred = tmp_path / "chosen originals"
    selected = ManagedImportSettings(str(preferred), False)
    save_import_settings(workspace.import_settings_path, selected)
    assert load_import_settings(workspace.import_settings_path).settings == selected
    assert workspace.managed_originals_path() == preferred
    with V2ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert not any(
            "managed" in row[0].lower() for row in store.connection.execute("SELECT name FROM sqlite_master")
        )
    source = tmp_path / "selected.csv"
    source.write_bytes(SOURCE)
    with pytest.raises(WorkspaceError, match="originals_folder_changed_before_import"):
        workspace.import_file(source, expected_originals_root=tmp_path / "other")
    assert workspace.source_ids() == () and source.read_bytes() == SOURCE


def test_destination_change_after_commit_retains_saved_source_and_input(tmp_path, monkeypatch):
    workspace = _workspace(tmp_path)
    source = tmp_path / "selected.csv"
    source.write_bytes(SOURCE)
    from parsetrail.core import v2_profile_imports

    file_saved = v2_profile_imports._file_saved_original

    def changed(*args, **kwargs):
        save_import_settings(
            workspace.import_settings_path,
            replace(workspace.import_settings(), managed_originals_directory=str(tmp_path / "elsewhere")),
        )
        return file_saved(*args, **kwargs)

    monkeypatch.setattr(v2_profile_imports, "_file_saved_original", changed)
    result = workspace.import_file(source)
    assert result.status == "imported" and result.organization.status == "pending"
    assert result.organization.reason == "originals_folder_changed"
    assert source.read_bytes() == SOURCE and workspace.source_ids() == (result.source_sha256,)


def test_import_only_settings_never_enter_financial_preferences_or_database_receipts(tmp_path):
    from parsetrail.core.v2_ordinary_changes import OrdinaryChangeSelection

    from .test_v2_ordinary_batch import _profile

    workspace = _workspace(tmp_path)
    chosen = tmp_path / "private archive folder"
    save_import_settings(workspace.import_settings_path, ManagedImportSettings(str(chosen), False))
    assert workspace.preferences() == V2Preferences()
    # Use a separate synthetic financial profile to exercise the actual saved
    # receipt format, not just SQL column names or a mocked serializer.
    financial = tmp_path / "financial.db"
    evidence = _profile(financial)
    with V2ProfileStore.open(financial) as store:
        row = evidence.payload.rows[0]
        snapshot = store.ordinary_change_snapshot(preferences=workspace.preferences())
        preview = store.preview_ordinary_changes(
            (
                OrdinaryChangeSelection(
                    source_observation_reference(evidence, row.row_id), "classify", "expense", "expense:food"
                ),
            ),
            reason="Initial Review",
            expected_basis_sha256=snapshot.basis_sha256,
            expected_profile_sha256=snapshot.profile_sha256,
            preferences=workspace.preferences(),
        )
        store.post_ordinary_changes(preview)
        receipt = store.connection.execute("SELECT request_payload FROM PostingRequestReceipts").fetchone()[0]
        assert "managed_originals_directory" not in receipt and str(chosen) not in receipt


def test_import_settings_compare_and_save_refuses_stale_or_invalid_values(tmp_path):
    path = tmp_path / "profile.import-settings.json"
    initial = load_import_settings(path)
    changed = save_import_settings(
        path, ManagedImportSettings(str(tmp_path / "first")), expected_fingerprint=initial.file_fingerprint
    )
    with pytest.raises(ValueError, match="import_settings_changed"):
        save_import_settings(
            path, ManagedImportSettings(str(tmp_path / "other")), expected_fingerprint=initial.file_fingerprint
        )
    assert load_import_settings(path) == changed
    with pytest.raises(ValueError, match="import_settings_invalid"):
        save_import_settings(path, ManagedImportSettings("relative"))


def test_changed_discovered_directory_refuses_before_any_speculative_source_read(tmp_path, monkeypatch):
    from parsetrail.core import v2_workspace

    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    child = root / "nested"
    child.mkdir(parents=True)
    selected = child / "selected.csv"
    selected.write_bytes(SOURCE)
    discovery = managed.discover_imports(root)
    child.rename(root / "old")
    child.mkdir()
    selected.write_bytes(SOURCE.replace(b"Coffee", b"Unselected replacement"))
    reads = []
    original = v2_workspace._read_source

    def read(path):
        reads.append(path)
        return original(path)

    monkeypatch.setattr(v2_workspace, "_read_source", read)
    with pytest.raises(WorkspaceError, match="source_folder_scope_unavailable"):
        workspace.import_files(discovery.paths, discovery=discovery)
    assert reads == [] and workspace.source_ids() == ()
    assert selected.exists() and (root / "old" / "selected.csv").read_bytes() == SOURCE


def test_discovered_scope_is_pinned_before_parallel_preparation_starts(tmp_path, monkeypatch):
    from parsetrail.core import v2_profile_imports

    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    child = root / "nested"
    child.mkdir(parents=True)
    (root / "first.csv").write_bytes(SOURCE)
    (child / "second.csv").write_bytes(SOURCE.replace(b"Coffee", b"Tea"))
    discovery = managed.discover_imports(root)
    prepare = v2_profile_imports._prepare
    blocked = []

    def guarded(path, **kwargs):
        if path.parent == child:
            with pytest.raises(OSError):
                child.rename(root / "unselected")
            blocked.append(path)
        return prepare(path, **kwargs)

    monkeypatch.setattr(v2_profile_imports, "_prepare", guarded)
    result = workspace.import_files(discovery.paths, discovery=discovery, preparation_workers=2)
    assert len(blocked) == 1 and all(item.status == "imported" for item in result.files)
    assert all(item.organization.status == "moved" for item in result.files)
    assert len(workspace.source_ids()) == 2


def test_concurrent_settings_threads_cannot_both_save_the_same_version(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from time import sleep

    from parsetrail.core import v2_import_settings

    path = tmp_path / "profile.import-settings.json"
    first = save_import_settings(path, ManagedImportSettings())
    barrier = Barrier(2)
    replace_file = v2_import_settings.os.replace

    def slow_replace(source, destination):
        if destination == path:
            sleep(0.05)
        return replace_file(source, destination)

    monkeypatch.setattr(v2_import_settings.os, "replace", slow_replace)

    def save(name):
        barrier.wait(5)
        try:
            save_import_settings(
                path, ManagedImportSettings(str(tmp_path / name)), expected_fingerprint=first.file_fingerprint
            )
            return "saved"
        except ValueError as error:
            assert str(error) == "import_settings_changed"
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ("one", "two")))
    assert sorted(results) == ["saved", "stale"]


def test_concurrent_settings_processes_cannot_both_save_the_same_version(tmp_path):
    import subprocess
    import sys
    from pathlib import Path
    from time import monotonic, sleep

    path = tmp_path / "profile.import-settings.json"
    initial = save_import_settings(path, ManagedImportSettings())
    gate = tmp_path / "go"
    script = """
import sys,time
from pathlib import Path
from parsetrail.core.v2_import_settings import ManagedImportSettings,save_import_settings
path,expected,name,gate=Path(sys.argv[1]),sys.argv[2],sys.argv[3],Path(sys.argv[4])
gate.with_name(name+'.ready').touch()
deadline=time.monotonic()+10
while not gate.exists():
    if time.monotonic()>deadline: raise TimeoutError('test gate')
    time.sleep(.01)
try:
    save_import_settings(path,ManagedImportSettings(str(path.parent/name)),expected_fingerprint=expected)
    print('saved')
except ValueError as error:
    assert str(error)=='import_settings_changed'
    print('stale')
"""
    children = [
        subprocess.Popen(
            [sys.executable, "-c", script, str(path), initial.file_fingerprint, name, str(gate)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=Path(__file__).resolve().parents[1],
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        for name in ("one", "two")
    ]
    try:
        deadline = monotonic() + 10
        while not all((tmp_path / f"{name}.ready").exists() for name in ("one", "two")):
            assert monotonic() < deadline, "Settings test children did not become ready"
            sleep(0.01)
        gate.touch()
        results = []
        for child in children:
            output, error = child.communicate(timeout=10)
            assert child.returncode == 0, error
            results.append(output.strip())
        assert sorted(results) == ["saved", "stale"]
    finally:
        for child in children:
            if child.poll() is None:
                child.kill()
                child.wait(5)


def test_duplicate_intake_copies_reuse_batch_knowledge_without_reparsing_every_file(tmp_path, monkeypatch):
    from parsetrail.core import v2_profile_imports

    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    root.mkdir()
    for index in range(40):
        (root / f"{index:02}.csv").write_bytes(SOURCE)
    discovery = managed.discover_imports(root)
    constructor = v2_profile_imports.PreparedImportSession
    prepared = []

    def counted(*args, **kwargs):
        prepared.append(True)
        return constructor(*args, **kwargs)

    monkeypatch.setattr(v2_profile_imports, "PreparedImportSession", counted)
    result = workspace.import_files(discovery.paths, discovery=discovery, preparation_workers=2)
    assert 1 <= len(prepared) <= 2  # Only the already-running initial lookahead.
    assert sum(item.status == "imported" for item in result.files) == 1
    assert sum(item.status == "already_imported" for item in result.files) == 39
    assert all(item.organization.status != "pending" for item in result.files)
    assert len(workspace.source_ids()) == 1 and not list(root.iterdir())


def test_borrowed_actor_releases_preparation_before_scope_even_when_preferences_become_invalid(tmp_path, monkeypatch):
    from parsetrail.core import v2_profile_imports

    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    root.mkdir()
    for index in range(2):
        (root / f"{index}.csv").write_bytes(SOURCE.replace(b"Coffee", f"Coffee {index}".encode()))
    discovery = managed.discover_imports(root)
    batches = []
    construct = v2_profile_imports._Batch.__init__

    def counted(batch, *args):
        construct(batch, *args)
        batches.append(batch)

    monkeypatch.setattr(v2_profile_imports._Batch, "__init__", counted)
    completed = []

    def progress(_count, item):
        completed.append(item)
        workspace.preferences_path.write_text("invalid synthetic preferences", encoding="utf-8")

    service = ProfileService(
        workspace.profile_path, profile_import_operations(), preferences_path=workspace.preferences_path
    )
    try:
        result = workspace.import_files(
            discovery.paths,
            discovery=discovery,
            service=service,
            progress=progress,
            cancelled=lambda: bool(completed),
            preparation_workers=2,
        )
        assert [item.status for item in result.files] == ["imported", "not_attempted"]
        assert batches and all(batch.queue._closed and batch.queue._executor is None for batch in batches)
        assert service._store._import_batch is None
        root.rename(tmp_path / "released intake")
        assert len(workspace.source_ids()) == 1
    finally:
        assert service.close(10)


def test_batch_created_before_failed_begin_delivery_is_still_released_by_its_owned_id(tmp_path):
    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    root.mkdir()
    (root / "selected.csv").write_bytes(SOURCE)
    discovery = managed.discover_imports(root)
    operations = profile_import_operations()
    original = operations["import.begin"]
    batches = []

    def corrupt_after_begin(store, arguments, cancelled):
        result = original.handler(store, arguments, cancelled)
        batches.append(store._import_batch)
        workspace.preferences_path.write_text("invalid synthetic preferences", encoding="utf-8")
        return result

    operations["import.begin"] = replace(original, handler=corrupt_after_begin)
    service = ProfileService(workspace.profile_path, operations, preferences_path=workspace.preferences_path)
    try:
        with pytest.raises(ValueError, match="v2_preferences_shape"):
            workspace.import_files(discovery.paths, discovery=discovery, service=service)
        assert batches and all(batch.queue._closed and batch.queue._executor is None for batch in batches)
        assert service._store._import_batch is None
        root.rename(tmp_path / "released intake")
        assert workspace.source_ids() == ()
    finally:
        assert service.close(10)


def test_actor_closed_during_cancel_is_joined_before_directory_scope_release(tmp_path):
    workspace = _workspace(tmp_path)
    root = tmp_path / "intake"
    root.mkdir()
    for index in range(2):
        (root / f"{index}.csv").write_bytes(SOURCE.replace(b"Coffee", f"Coffee {index}".encode()))
    discovery = managed.discover_imports(root)
    completed = []
    service = ProfileService(
        workspace.profile_path, profile_import_operations(), preferences_path=workspace.preferences_path
    )

    def progress(_count, item):
        completed.append(item)
        assert service.close(10)

    try:
        result = workspace.import_files(
            discovery.paths,
            discovery=discovery,
            service=service,
            progress=progress,
            cancelled=lambda: bool(completed),
        )
        assert [item.status for item in result.files] == ["imported", "not_attempted"]
        root.rename(tmp_path / "released intake")
        assert len(workspace.source_ids()) == 1
    finally:
        assert service.close(10)


def test_actual_import_supports_deep_intake_and_managed_paths_beyond_windows_max_path(tmp_path):
    from parsetrail.core.v2_managed_originals_io import filesystem_path

    workspace = _workspace(tmp_path)
    intake = tmp_path / ("deep intake " * 8).strip() / ("nested source " * 8).strip()
    destination = tmp_path / ("deep originals " * 7).strip() / ("nested archive " * 7).strip()
    filesystem_path(intake).mkdir(parents=True)
    source = intake / "selected.csv"
    assert len(str(source)) > 260
    filesystem_path(source).write_bytes(SOURCE)
    save_import_settings(workspace.import_settings_path, ManagedImportSettings(str(destination)))
    discovery = managed.discover_imports(intake)
    assert discovery.paths == (source,) and discovery.issues == ()
    result = workspace.import_files(discovery.paths, discovery=discovery)
    selected = result.files[0]
    assert selected.status == "imported" and selected.organization.status == "moved"
    canonical = selected.organization.destination
    assert len(str(canonical)) > 260 and not str(canonical).startswith("\\\\?\\")
    assert filesystem_path(canonical).read_bytes() == SOURCE
    assert not filesystem_path(source).exists()
    assert workspace.saved_import(selected.source_sha256).source == SOURCE
    assert workspace.import_file(canonical).organization.status == "already_in_place"

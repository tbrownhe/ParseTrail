"""Independent, retryable organization of already committed source bytes.

Call only after a confirmed database commit. The database hash is authority;
evidence supplies naming hints, never deletion authority. No paths or operation
journal are persisted. One instance owns one batch's lazy filename inventory.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import tempfile
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from parsetrail.core.managed_originals_io import (
    filesystem_path,
    locked_directories,
    locked_file,
    publish,
    remove_empty_directory,
    remove_locked,
)
from parsetrail.core.source_evidence import SourceEvidence

_SUFFIXES = {".csv", ".pdf", ".ofx", ".qfx"}
_HASH_NAME = re.compile(r"-([0-9a-f]{16})(?:-\d+)?\.(?:csv|pdf|ofx|qfx)$", re.IGNORECASE)


def supports_intake_removal() -> bool:
    """Whether this platform implements identity-bound, exclusion-held removal."""
    return os.name == "nt"


@dataclass(frozen=True, slots=True)
class IntakeIdentity:
    device: int
    inode: int
    size: int
    modified_ns: int
    changed_ns: int


def _identity(value: os.stat_result) -> IntakeIdentity:
    # Windows path-stat and CRT descriptor-stat expose different ctime semantics
    # (creation versus change time). Object ID, size, mtime and the full hash
    # remain comparable; do not mistake this API difference for an input edit.
    changed = 0 if os.name == "nt" else value.st_ctime_ns
    return IntakeIdentity(value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, changed)


def _is_link(value: os.stat_result) -> bool:
    return stat.S_ISLNK(value.st_mode) or bool(getattr(value, "st_file_attributes", 0) & 0x400)


def capture_intake(path: Path) -> IntakeIdentity:
    value = filesystem_path(path).lstat()
    if _is_link(value) or not stat.S_ISREG(value.st_mode):
        raise OSError("intake_must_be_regular_file_without_link")
    return _identity(value)


@dataclass(frozen=True, slots=True)
class ManagedOriginalOutcome:
    status: Literal["moved", "duplicate_removed", "already_in_place", "pending"]
    destination: Path | None = None
    reason: str = ""


@dataclass(frozen=True, slots=True)
class DiscoveryIssue:
    path: Path
    reason: str


@dataclass(frozen=True, slots=True)
class DirectoryIdentity:
    device: int
    inode: int


@dataclass(frozen=True, slots=True)
class Discovery:
    root: Path
    paths: tuple[Path, ...]
    issues: tuple[DiscoveryIssue, ...]
    directories: tuple[Path, ...]
    cancelled: bool = False
    directory_identities: tuple[tuple[Path, DirectoryIdentity], ...] = ()


def _ancestry(path: Path, root: Path) -> tuple[Path, ...]:
    components = [root]
    for part in path.relative_to(root).parts:
        components.append(components[-1] / part)
    return tuple(components)


def _directory_ids(discovery: Discovery) -> dict[Path, tuple[int, int]]:
    return {path: (identity.device, identity.inode) for path, identity in discovery.directory_identities}


@contextmanager
def scoped_discovery(discovery: Discovery, selected_paths=None):
    """Pin every selected ancestry before starting any batch preparation worker.

    Keep the context through queue discard and worker termination, including
    cancellation. It grants no authority to import paths outside the snapshot.
    """
    paths = discovery.paths if selected_paths is None else tuple(Path(path).absolute() for path in selected_paths)
    admitted = set(discovery.paths)
    if any(path not in admitted or not path.is_relative_to(discovery.root) for path in paths):
        raise OSError("input_not_in_discovered_scope")
    if os.name != "nt":
        raise OSError("safe_scope_guard_unavailable_on_this_platform")
    expected = _directory_ids(discovery)
    directories = {discovery.root}
    for path in paths:
        directories.update(_ancestry(path.parent, discovery.root))
    if len(directories) > 8192:
        raise OSError("source_directory_scope_limit")
    if any(directory not in expected for directory in directories if directory.is_relative_to(discovery.root)):
        raise OSError("input_directory_identity_unavailable")
    with locked_directories(tuple(sorted(directories, key=lambda path: (len(path.parts), str(path)))), expected):
        yield


@contextmanager
def scoped_intake(discovery: Discovery, path: Path):
    """Per-file equivalent; batch users must pin before starting prefetch."""
    with scoped_discovery(discovery, (path,)):
        yield


@contextmanager
def _managed_directory_scope(root: Path, directory: Path, expected):
    """Create each component under its pinned parent, then pin the child.

    The caller retains this context through publish, verification and intake
    deletion. Refuse platforms without exclusion rather than copying through an
    ancestry that can be substituted while the operation is in progress.
    """
    if os.name != "nt":
        raise OSError("safe_managed_directory_guard_unavailable_on_this_platform")
    directory.relative_to(root)
    existing = root
    missing = []
    while True:
        try:
            filesystem_path(existing).lstat()
            break
        except FileNotFoundError:
            missing.append(existing)
            existing = existing.parent
    with ExitStack() as guards:
        guards.enter_context(locked_directories((existing,), expected))
        for child in (*reversed(missing), *_ancestry(directory, root)[1:]):
            filesystem_path(child).mkdir(exist_ok=True)
            guards.enter_context(locked_directories((child,), expected))
        yield


def discover_imports(
    root: Path,
    include_subfolders: bool = True,
    cancelled: Callable[[], bool] | None = None,
    *,
    max_files: int | None = 2000,
) -> Discovery:
    """Snapshot supported files, never following reparse points/directory links."""
    root = Path(root).absolute()
    paths, issues, directories = [], [], []
    identities: dict[Path, DirectoryIdentity] = {}
    expected: dict[Path, tuple[int, int]] = {}
    stopped = False
    scanned = 0
    pending = [root]

    def result(*, refused=False):
        return Discovery(
            root,
            () if refused else tuple(sorted(paths)),
            tuple(issues),
            tuple(directories),
            stopped,
            tuple(identities.items()),
        )

    while pending:
        if cancelled is not None and cancelled():
            stopped = True
            break
        directory = pending.pop()
        try:
            with (
                locked_directories(_ancestry(directory, root), expected) as pin,
                os.scandir(pin.scan_target) as iterator,
            ):
                for pinned_path, pair in pin.identities:
                    if pinned_path.is_relative_to(root):
                        identities[pinned_path] = DirectoryIdentity(*pair)
                        expected[pinned_path] = pair
                for entry in iterator:
                    if cancelled is not None and cancelled():
                        stopped = True
                        break
                    scanned += 1
                    if scanned > 100_000:
                        issues.append(DiscoveryIssue(root, "source_scan_limit"))
                        return result(refused=True)
                    path = directory / entry.name
                    try:
                        value = entry.stat(follow_symlinks=False)
                        if _is_link(value):
                            issues.append(DiscoveryIssue(path, "link_skipped"))
                        elif stat.S_ISDIR(value.st_mode):
                            if include_subfolders:
                                directories.append(path)
                                # Windows DirEntry.stat may expose zero IDs;
                                # path-stat under the pinned parent has real IDs.
                                child = filesystem_path(path).lstat() if os.name == "nt" else value
                                if _is_link(child):
                                    issues.append(DiscoveryIssue(path, "link_skipped"))
                                    continue
                                identities[path] = DirectoryIdentity(child.st_dev, child.st_ino)
                                expected[path] = (child.st_dev, child.st_ino)
                                pending.append(path)
                        elif stat.S_ISREG(value.st_mode) and path.suffix.lower() in _SUFFIXES:
                            paths.append(path)
                            if max_files is not None and len(paths) > max_files:
                                issues.append(DiscoveryIssue(root, "source_batch_limit"))
                                return result(refused=True)
                    except OSError as error:
                        issues.append(DiscoveryIssue(path, str(error)))
            if stopped:
                break
        except OSError as error:
            issues.append(DiscoveryIssue(directory, str(error)))
    return result()


def prune_empty_inputs(discovery: Discovery, managed_root: Path) -> tuple[DiscoveryIssue, ...]:
    """Remove only discovered empty subdirectories; keep both selected roots."""
    issues = []
    protected = {filesystem_path(discovery.root).resolve(), filesystem_path(managed_root).resolve()}
    expected = _directory_ids(discovery)
    for directory in sorted(discovery.directories, key=lambda path: len(path.parts), reverse=True):
        try:
            if filesystem_path(directory).resolve() in protected or _is_link(filesystem_path(directory).lstat()):
                continue
            if not directory.is_relative_to(discovery.root):
                continue
            if directory not in expected or discovery.root not in expected:
                raise OSError("input_directory_identity_unavailable")
            remove_empty_directory(directory, discovery.root, expected=expected)
        except FileNotFoundError:
            pass
        except OSError as error:
            # Nonempty directories are an expected consequence of failed or
            # unsupported inputs. Report actual errors on otherwise empty scope.
            if error.errno not in {39, 41, 66} and getattr(error, "winerror", None) != 145:
                issues.append(DiscoveryIssue(directory, str(error)))
    return tuple(issues)


def _safe(value: str, limit: int = 64) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")[:limit].rstrip(" .")
    if not value:
        return "Unknown"
    if value.split(".", 1)[0].upper() in {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)),
    }:
        value = "_" + value
    return value


def _name(evidence: SourceEvidence, institution: str | None) -> tuple[str, str, str]:
    payload = evidence.payload
    if payload.kind == "statement":
        start, end = payload.start, payload.end
        identities = [(account.source_identity, account.source_identity_form) for account in payload.accounts]
    else:
        start, end = payload.activity_start, payload.activity_end
        identities = list({(row.source_account, row.source_account_form) for row in payload.rows})
    # Assumed dates must not become an asserted source period in a filename.
    first = start.iso if start.provenance in {"observed", "derived"} else None
    last = end.iso if end.provenance in {"observed", "derived"} else None
    period = f"{first or 'unknown-start'}_to_{last}" if last else "unknown-period"
    account = "combined" if len(identities) > 1 else "unknown-account"
    if len(identities) == 1:
        identity, form = identities[0]
        if form in {"full", "last_four"} and identity:
            digits = "".join(character for character in identity if character.isascii() and character.isdigit())
            if len(digits) >= 4:
                account = "account-" + digits[-4:]
    institution = _safe(institution or "Unknown institution")
    return institution, last[:4] if last else "Unknown year", f"{institution}_{period}_{account}"


def _hash(stream, expected_size: int) -> str:
    if expected_size < 0 or os.fstat(stream.fileno()).st_size != expected_size:
        raise OSError("file_size_mismatch")
    stream.seek(0)
    digest = hashlib.sha256()
    remaining = expected_size
    while remaining:
        block = stream.read(min(1024 * 1024, remaining))
        if not block:
            raise OSError("file_size_changed_during_read")
        digest.update(block)
        remaining -= len(block)
    if stream.read(1):
        raise OSError("file_size_changed_during_read")
    return digest.hexdigest()


class ManagedOriginals:
    def __init__(self, root: Path):
        self.root = Path(root).absolute()
        self._inventory: dict[str, list[Path]] | None = None
        self._archive_ids: dict[Path, tuple[int, int]] = {}

    def _load_inventory(self) -> None:
        if self._inventory is not None:
            return
        if _is_link(filesystem_path(self.root).lstat()):
            raise OSError("managed_root_is_link")
        discovery = discover_imports(self.root, max_files=None)
        if any(issue.reason != "link_skipped" for issue in discovery.issues):
            raise OSError("managed_inventory_incomplete")
        inventory: dict[str, list[Path]] = {}
        for path in discovery.paths:
            match = _HASH_NAME.search(path.name)
            if match:
                inventory.setdefault(match[1].lower(), []).append(path)
        self._inventory = inventory
        self._archive_ids = _directory_ids(discovery)

    def _stage(self, source, directory: Path, expected: str, expected_size: int) -> Path:
        # The owning operation holds _managed_directory_scope across this call
        # and all subsequent publication/verification/removal work.
        descriptor, name = tempfile.mkstemp(
            prefix=".parsetrail-original-", suffix=".tmp", dir=filesystem_path(directory)
        )
        stage = directory / Path(name).name
        try:
            with os.fdopen(descriptor, "wb") as target:
                source.seek(0)
                remaining = expected_size
                while remaining:
                    block = source.read(min(1024 * 1024, remaining))
                    if not block:
                        raise OSError("intake_size_changed_during_copy")
                    target.write(block)
                    remaining -= len(block)
                if source.read(1):
                    raise OSError("intake_size_changed_during_copy")
                target.flush()
                os.fsync(target.fileno())
            with locked_file(stage) as target:
                if _hash(target, expected_size) != expected:
                    raise OSError("staged_hash_mismatch")
            return stage
        except BaseException:
            filesystem_path(stage).unlink(missing_ok=True)
            raise

    def organize(
        self,
        path: Path,
        expected_sha256: str,
        identity: IntakeIdentity,
        evidence: SourceEvidence,
        *,
        institution: str | None = None,
    ) -> ManagedOriginalOutcome:
        path = Path(path).absolute()
        destination = None
        stage = None
        try:
            if not re.fullmatch(r"[0-9a-f]{64}", expected_sha256) or evidence.source_sha256 != expected_sha256:
                raise OSError("saved_source_hash_mismatch")
            if path.suffix.lower() not in _SUFFIXES:
                raise OSError("unsupported_intake_suffix")
            if capture_intake(path) != identity:
                raise OSError("intake_changed_since_import_started")
            with locked_file(path, deleting=True) as source, ExitStack() as archive_scope:
                held_identity = _identity(os.fstat(source.fileno()))
                if held_identity != identity or _hash(source, identity.size) != expected_sha256:
                    raise OSError("intake_changed_since_import_started")
                archive_scope.enter_context(_managed_directory_scope(self.root, self.root, self._archive_ids))
                self._load_inventory()
                prefix = expected_sha256[:16]
                for candidate in self._inventory.get(prefix, ()):
                    try:
                        with locked_directories(_ancestry(candidate.parent, self.root), self._archive_ids):
                            candidate_stat = filesystem_path(candidate).lstat()
                            if _is_link(candidate_stat):
                                continue
                            # Opening another share-read handle conflicts with
                            # our own DELETE access for this same object.
                            if os.path.samestat(os.fstat(source.fileno()), candidate_stat):
                                if os.path.normcase(str(filesystem_path(path).resolve())) == os.path.normcase(
                                    str(filesystem_path(candidate).resolve())
                                ):
                                    return ManagedOriginalOutcome("already_in_place", candidate)
                                destination = candidate
                                remove_locked(source)
                                return ManagedOriginalOutcome("duplicate_removed", candidate)
                            with locked_file(candidate) as target:
                                if os.fstat(target.fileno()).st_size != identity.size:
                                    continue
                                if _hash(target, identity.size) != expected_sha256:
                                    continue
                                destination = candidate
                                remove_locked(source)
                                return ManagedOriginalOutcome("duplicate_removed", candidate)
                    except FileNotFoundError:
                        continue
                institution_name, year, stem = _name(evidence, institution)
                directory = self.root / institution_name / year
                archive_scope.enter_context(_managed_directory_scope(self.root, directory, self._archive_ids))
                # Include newly created directories in this batch's admitted IDs.
                for admitted in _ancestry(directory, self.root):
                    value = filesystem_path(admitted).lstat()
                    self._archive_ids[admitted] = (value.st_dev, value.st_ino)
                stage = self._stage(source, directory, expected_sha256, identity.size)

                def cleanup_stage():
                    # Registered after the guards, so cleanup runs while the
                    # admitted destination ancestry is still pinned.
                    if stage is not None:
                        try:
                            filesystem_path(stage).unlink(missing_ok=True)
                        except OSError:
                            pass

                archive_scope.callback(cleanup_stage)
                for ordinal in range(1, 10001):
                    collision = "" if ordinal == 1 else f"-{ordinal}"
                    candidate = directory / f"{stem}-{prefix}{collision}{path.suffix.lower()}"
                    try:
                        publish(stage, candidate)
                    except FileExistsError:
                        # Another batch may have published after our inventory.
                        # Trust its bytes only under the same exclusion protocol.
                        try:
                            if _is_link(filesystem_path(candidate).lstat()):
                                continue
                            with locked_file(candidate) as target:
                                if os.fstat(target.fileno()).st_size != identity.size:
                                    continue
                                if _hash(target, identity.size) == expected_sha256:
                                    destination = candidate
                                    self._inventory.setdefault(prefix, []).append(candidate)
                                    remove_locked(source)
                                    return ManagedOriginalOutcome("duplicate_removed", candidate)
                        except FileNotFoundError:
                            pass
                        continue
                    destination = candidate
                    stage = None
                    self._inventory.setdefault(prefix, []).append(candidate)
                    break
                if destination is None:
                    raise OSError("managed_filename_collision_limit")
                with locked_file(destination) as target:
                    if _hash(target, identity.size) != expected_sha256:
                        raise OSError("published_hash_mismatch")
                    # Non-Windows platforms cannot exclude concurrent intake
                    # edits with this handle, so recheck before reporting filing.
                    if (
                        _identity(os.fstat(source.fileno())) != identity
                        or _hash(source, identity.size) != expected_sha256
                    ):
                        raise OSError("intake_changed_during_filing")
                    remove_locked(source)
                return ManagedOriginalOutcome("moved", destination)
        except (OSError, ValueError) as error:
            return ManagedOriginalOutcome("pending", destination, str(error))

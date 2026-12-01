"""Explicit one-time checkout maintenance, outside the application runtime.

Partition the previous flat preferences and relocate a selected signed catalog.
This tool never discovers an old workspace or copies/migrates a database. Run
with ParseTrail closed; a failed partial publication can be retried while the
unchanged sources remain available. Conflicting destination bytes are refused.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
from contextlib import closing
from dataclasses import dataclass, fields, replace
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from parsetrail.core.catalog_admission import admit_pilot_definition
from parsetrail.core.data_catalog import CatalogCache, load_trusted_catalog_keys
from parsetrail.core.preferences import (
    Preferences,
    PreferencesPaths,
    default_preferences_paths,
    load_preferences,
    preferences_bytes,
    preferences_scope_bytes,
)
from parsetrail.core.settings_io import settings_guard

PRESENTATION_NAMES = (
    "documents-browser.json",
    "account-documents-browser.json",
    "import-presentation.json",
    "review-descriptions.json",
)


@dataclass(frozen=True)
class Publication:
    path: Path
    content: bytes


@dataclass(frozen=True)
class AdoptionPlan:
    profile: Path
    profile_id: str
    profile_signature: tuple
    originals_manifests: tuple
    preferences: Preferences
    preferences_paths: PreferencesPaths
    source_catalog: Path
    catalog_destination: Path
    catalog_manifest: tuple
    trust_destination: Path
    publications: tuple[Publication, ...]
    source_files: tuple[Publication, ...]


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def _signature(path: Path) -> tuple:
    before = path.stat()
    digest = _digest(path)
    after = path.stat()

    def identity(item):
        return item.st_dev, item.st_ino, item.st_size, item.st_mtime_ns

    if identity(before) != identity(after):
        raise ValueError("adoption_source_changed")
    return (*identity(after), digest)


def _manifest(root: Path) -> tuple:
    if root.is_symlink() or root.is_junction() or root.resolve() != root:
        raise ValueError("adoption_link_refused")
    if not root.exists():
        return ()
    result = []
    for directory, directories, files in os.walk(root, followlinks=False):
        parent = Path(directory)
        for name in directories + files:
            candidate = parent / name
            if candidate.is_symlink() or candidate.is_junction():
                raise ValueError("adoption_link_refused")
        for name in files:
            path = parent / name
            result.append((path.relative_to(root).as_posix(), path.stat().st_size, _digest(path)))
    return tuple(sorted(result))


def _read_source(path: Path) -> Publication:
    if path.is_symlink() or path.resolve() != path or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("adoption_source_shape")
    return Publication(path, path.read_bytes())


def _catalog(root: Path, trust: Path):
    result = CatalogCache(root, load_trusted_catalog_keys(trust), admit_pilot_definition).load_current()
    if result is None:
        raise ValueError("adoption_catalog_missing")
    return result


def _overlap(first: Path, second: Path) -> bool:
    return first == second or first in second.parents or second in first.parents


def _archive_root(profile: Path) -> Path:
    root = profile.parent / "Backups"
    if root.is_symlink() or root.is_junction() or root.resolve() != root:
        raise ValueError("adoption_archive_path_refused")
    if root.exists() and not root.is_dir():
        raise ValueError("adoption_archive_path_refused")
    return root


def _check_boundaries(profile, paths, source_catalog, catalog_destination, publications, sources, originals_roots):
    archive = _archive_root(profile)
    protected = (profile, *(profile.with_name(profile.name + suffix) for suffix in ("-wal", "-shm", "-journal")))
    if paths.profile.parent != profile.parent or any(
        profile.parent == path.parent or profile.parent in path.parents for path in (paths.application, paths.local)
    ):
        raise ValueError("adoption_scope_ownership_refused")
    targets = (
        source_catalog,
        catalog_destination,
        archive,
        *(item.path for item in publications),
        *(item.path for item in sources),
    )
    if any(path.resolve() != path or path.is_symlink() or path.is_junction() for path in (*targets, profile)):
        raise ValueError("adoption_path_redirected")
    if any(_overlap(target, root) for target in targets for root in originals_roots):
        raise ValueError("adoption_originals_overlap_refused")
    if any(_overlap(target, database) for target in targets for database in protected):
        raise ValueError("adoption_database_overlap_refused")
    if (
        _overlap(source_catalog, catalog_destination)
        or _overlap(source_catalog, archive)
        or _overlap(catalog_destination, archive)
    ):
        raise ValueError("adoption_catalog_overlap_refused")
    for item in publications:
        if item.path.suffix != ".json" or any(
            _overlap(item.path, root) for root in (source_catalog, catalog_destination, archive)
        ):
            raise ValueError("adoption_configuration_overlap_refused")
    if any(
        _overlap(source.path, root) for source in sources for root in (source_catalog, catalog_destination, archive)
    ):
        raise ValueError("adoption_configuration_overlap_refused")


def plan_adoption(
    profile: Path,
    source_preferences: Path,
    source_catalog: Path,
    source_trust: Path,
    *,
    preferences_paths: PreferencesPaths,
    catalog_destination: Path,
    trust_destination: Path,
    presentation_directory: Path | None = None,
) -> AdoptionPlan:
    if profile.is_symlink():
        raise ValueError("adoption_link_refused")
    profile = profile.resolve(strict=True)
    if any(profile.with_name(profile.name + suffix).exists() for suffix in ("-wal", "-journal")):
        raise ValueError("adoption_close_application_first")
    if any(
        Path(value).is_symlink() or Path(value).is_junction()
        for value in (source_preferences, source_catalog, source_trust)
    ):
        raise ValueError("adoption_link_refused")
    inputs = tuple(Path(value).resolve(strict=True) for value in (source_preferences, source_catalog, source_trust))
    if any(path.parent != profile.parent for path in inputs):
        raise ValueError("adoption_sources_must_be_in_selected_profile_folder")
    source_preferences, source_catalog, source_trust = inputs
    signature = _signature(profile)
    with closing(sqlite3.connect(profile.as_uri() + "?mode=ro", uri=True)) as connection:
        identity = connection.execute("SELECT profile_id FROM ProfileState WHERE singleton=1").fetchone()[0]
    if str(UUID(identity)) != identity:
        raise ValueError("adoption_profile_identity_invalid")
    original = _read_source(source_preferences)
    value = json.loads(original.content)
    if type(value) is not dict or set(value) != {field.name for field in fields(Preferences)}:
        raise ValueError("adoption_preferences_shape")
    if type(value["import_intro_profiles"]) is not list:
        raise ValueError("adoption_preferences_shape")
    value["import_intro_profiles"] = tuple(value["import_intro_profiles"])
    preferences = Preferences(**value)
    preferences_bytes(preferences)
    old_identity = hashlib.sha256(f"{profile}:{signature[0]}:{signature[1]}".encode()).hexdigest()
    preferences = replace(
        preferences,
        import_intro_profiles=(hashlib.sha256(identity.encode()).hexdigest(),)
        if old_identity in preferences.import_intro_profiles
        else (),
    )
    paths = preferences_paths.resolved()
    catalog_destination = catalog_destination.resolve()
    trust_destination = trust_destination.resolve()
    if trust_destination.parent != paths.application.parent:
        raise ValueError("adoption_scope_ownership_refused")
    if catalog_destination == source_catalog or source_catalog in catalog_destination.parents:
        raise ValueError("adoption_catalog_destination_overlaps_source")
    if profile.parent in catalog_destination.parents:
        raise ValueError("adoption_catalog_must_be_application_owned")
    publications = [
        Publication(getattr(paths, scope), preferences_scope_bytes(scope, preferences))
        for scope in ("profile", "application", "local")
    ]
    sources = [original, _read_source(source_trust)]
    publications.append(Publication(trust_destination, sources[-1].content))
    old_import = profile.with_suffix(".import-settings.json")
    originals_roots = [profile.parent / "Originals"]
    if old_import.exists():
        source = _read_source(old_import)
        importing = json.loads(source.content)
        if type(importing) is not dict or set(importing) != {
            "managed_originals_directory",
            "include_import_subfolders",
        }:
            raise ValueError("adoption_import_settings_shape")
        from parsetrail.core.import_settings import ManagedImportSettings, _validate

        _validate(ManagedImportSettings(**importing))
        if importing["managed_originals_directory"] is not None:
            custom = Path(importing["managed_originals_directory"])
            custom = (profile.parent / custom).resolve() if not custom.is_absolute() else custom.resolve()
            if custom not in originals_roots:
                originals_roots.append(custom)
        document = json.loads(publications[0].content)
        document["importing"] = importing
        publications[0] = Publication(paths.profile, (json.dumps(document, sort_keys=True) + "\n").encode())
        sources.append(source)
    if presentation_directory is not None:
        presentation_directory = presentation_directory.resolve(strict=True)
        if any(_overlap(presentation_directory, root) for root in originals_roots):
            raise ValueError("adoption_originals_overlap_refused")
        for name in PRESENTATION_NAMES:
            old = presentation_directory / ("v2-" + name)
            if old.exists():
                source = _read_source(old)
                if type(json.loads(source.content)) is not dict:
                    raise ValueError("adoption_presentation_shape")
                destination = profile.parent / (name if profile.stem == "profile" else f"{profile.stem}-{name}")
                publications.append(Publication(destination, source.content))
                sources.append(source)
    destinations = [item.path for item in publications]
    if len(set(destinations)) != len(destinations):
        raise ValueError("adoption_destinations_overlap")
    _check_boundaries(profile, paths, source_catalog, catalog_destination, publications, sources, originals_roots)
    for item in publications:
        if item.path == profile or item.path.suffix != ".json" or profile.parent / "Originals" in item.path.parents:
            raise ValueError("adoption_financial_destination_refused")
        if item.path.is_symlink() or (item.path.exists() and item.path.read_bytes() != item.content):
            raise ValueError("adoption_destination_conflict")
    _catalog(source_catalog, source_trust)
    catalog_manifest = _manifest(source_catalog)
    if catalog_destination.exists() and _manifest(catalog_destination) != catalog_manifest:
        raise ValueError("adoption_catalog_destination_conflict")
    return AdoptionPlan(
        profile,
        identity,
        signature,
        tuple((root, _manifest(root)) for root in originals_roots),
        preferences,
        paths,
        source_catalog,
        catalog_destination,
        catalog_manifest,
        trust_destination,
        tuple(publications),
        tuple(sources),
    )


def _unchanged(plan: AdoptionPlan) -> None:
    if _signature(plan.profile) != plan.profile_signature:
        raise ValueError("adoption_profile_changed")
    if any(_manifest(root) != manifest for root, manifest in plan.originals_manifests):
        raise ValueError("adoption_originals_changed")


def _publish(item: Publication) -> None:
    if item.path.resolve() != item.path:
        raise ValueError("adoption_path_redirected")
    item.path.parent.mkdir(parents=True, exist_ok=True)
    with settings_guard(item.path):
        if item.path.is_symlink():
            raise ValueError("adoption_destination_conflict")
        expected = item.path.read_bytes() if item.path.exists() else None
        if expected is not None and expected != item.content:
            raise ValueError("adoption_destination_conflict")
        if expected == item.content:
            return
        temporary = item.path.with_name(".adopt-" + uuid4().hex + ".tmp")
        try:
            with temporary.open("xb") as stream:
                stream.write(item.content)
                stream.flush()
                os.fsync(stream.fileno())
            if item.path.exists():
                raise ValueError("adoption_destination_changed")
            os.replace(temporary, item.path)
        finally:
            temporary.unlink(missing_ok=True)


def apply_adoption(plan: AdoptionPlan) -> Path:
    _check_boundaries(
        plan.profile,
        plan.preferences_paths,
        plan.source_catalog,
        plan.catalog_destination,
        plan.publications,
        plan.source_files,
        tuple(root for root, _ in plan.originals_manifests),
    )
    _unchanged(plan)
    if _manifest(plan.source_catalog) != plan.catalog_manifest:
        raise ValueError("adoption_catalog_changed")
    for item in plan.source_files:
        if _read_source(item.path).content != item.content:
            raise ValueError("adoption_configuration_changed")
    for item in plan.publications:
        if item.path.is_symlink() or (item.path.exists() and item.path.read_bytes() != item.content):
            raise ValueError("adoption_destination_conflict")
    if plan.catalog_destination.exists() and _manifest(plan.catalog_destination) != plan.catalog_manifest:
        raise ValueError("adoption_catalog_destination_conflict")
    name = datetime.now(UTC).strftime("configuration-before-%Y%m%dT%H%M%SZ-") + uuid4().hex[:8]
    backup = _archive_root(plan.profile) / name
    backup.mkdir(parents=True, exist_ok=False)
    for index, source in enumerate(plan.source_files):
        (backup / f"{index:02d}-{source.path.name}").write_bytes(source.content)
    readme = plan.profile.parent / "README.txt"
    if readme.is_file() and not readme.is_symlink():
        shutil.copy2(readme, backup / "README-before.txt")
    for item in plan.publications:
        _publish(item)
    if not plan.catalog_destination.exists():
        plan.catalog_destination.parent.mkdir(parents=True, exist_ok=True)
        staging = plan.catalog_destination.with_name(".catalog-adoption-" + uuid4().hex)
        shutil.copytree(plan.source_catalog, staging)
        if _manifest(staging) != plan.catalog_manifest:
            raise ValueError("adoption_catalog_copy_mismatch")
        staging.rename(plan.catalog_destination)
    if load_preferences(plan.preferences_paths) != plan.preferences:
        raise ValueError("adoption_preferences_verification_failed")
    from parsetrail.core.import_settings import load_import_settings

    load_import_settings(plan.preferences_paths.profile)
    _catalog(plan.catalog_destination, plan.trust_destination)
    if _manifest(plan.catalog_destination) != plan.catalog_manifest:
        raise ValueError("adoption_catalog_copy_mismatch")
    for item in plan.publications:
        if item.path.read_bytes() != item.content:
            raise ValueError("adoption_configuration_verification_failed")
    _unchanged(plan)
    # Archive only the explicit, verified configuration inputs. Never move the
    # database or Originals. Sources live in the named profile/presentation roots.
    _check_boundaries(
        plan.profile,
        plan.preferences_paths,
        plan.source_catalog,
        plan.catalog_destination,
        plan.publications,
        plan.source_files,
        tuple(root for root, _ in plan.originals_manifests),
    )
    archived = backup / "archived"
    archived.mkdir()
    source_root = plan.source_catalog.resolve(strict=True)
    destination = (backup / "catalog").resolve()
    if (
        source_root.parent != plan.profile.parent
        or _archive_root(plan.profile) not in destination.parents
        or backup.resolve() != backup
    ):
        raise ValueError("adoption_archive_path_refused")
    moved = []
    catalog_moved = False
    try:
        for index, source in enumerate(plan.source_files):
            if source.path not in {item.path for item in plan.publications}:
                if _read_source(source.path).content != source.content:
                    raise ValueError("adoption_configuration_changed")
                target = archived / f"{index:02d}-{source.path.name}"
                source.path.rename(target)
                moved.append((source, target))
        if _manifest(plan.source_catalog) != plan.catalog_manifest:
            raise ValueError("adoption_catalog_changed")
        source_root.rename(destination)
        catalog_moved = True
        _unchanged(plan)
    except Exception as failure:
        # Restore only the exact inputs we moved. Never overwrite an outside
        # writer; both the archival copy and original-byte backups remain.
        if catalog_moved:
            if not source_root.exists() and _manifest(destination) == plan.catalog_manifest:
                destination.rename(source_root)
            else:
                failure.add_note(f"Catalog recovery is available in {backup}")
        for source, target in reversed(moved):
            if not source.path.exists() and _read_source(target).content == source.content:
                target.rename(source.path)
            else:
                failure.add_note(f"Configuration recovery is available in {backup}")
        raise
    return backup


def main() -> int:
    from parsetrail.core.application_paths import default_catalog_path, default_public_trust_path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--source-preferences", type=Path, required=True)
    parser.add_argument("--source-catalog", type=Path, required=True)
    parser.add_argument("--source-trust", type=Path, required=True)
    parser.add_argument("--presentation-directory", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    plan = plan_adoption(
        args.profile,
        args.source_preferences,
        args.source_catalog,
        args.source_trust,
        preferences_paths=default_preferences_paths(args.profile),
        catalog_destination=default_catalog_path(),
        trust_destination=default_public_trust_path(),
        presentation_directory=args.presentation_directory,
    )
    result = {"publications": len(plan.publications), "catalog_files": len(plan.catalog_manifest), "apply": args.apply}
    if args.apply:
        result["configuration_backup"] = str(apply_adoption(plan))
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

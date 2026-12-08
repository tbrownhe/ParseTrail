"""Explicit 2.0 profile and verified-catalog boundary for local source imports."""

from __future__ import annotations

import hashlib
import os
import sqlite3
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from parsetrail.core.managed_originals import Discovery, ManagedOriginalOutcome

from parsetrail.core.account_matching import contextual_account_candidates, match_verified_account_facts
from parsetrail.core.catalog_admission import admit_pilot_definition
from parsetrail.core.data_catalog import CatalogCache, VerifiedCatalog, load_trusted_catalog_keys
from parsetrail.core.format_recognition import FormatRecognition, FormatSelection
from parsetrail.core.import_accounts import (
    ImportAccountPlan,
    ImportAccountReview,
)
from parsetrail.core.institutions import Institution, catalog_institutions, merge_institutions
from parsetrail.core.loan_automation import LoanAutomationResult
from parsetrail.core.parallel_preparation import (
    DEFAULT_PREPARATION_WORKERS,
    PreparationCancelled,
)
from parsetrail.core.parallel_preparation import (
    preparation_workers as validate_preparation_workers,
)
from parsetrail.core.preferences import (
    Preferences,
    PreferencesPaths,
    default_preferences_paths,
    load_preferences,
    save_preferences,
)
from parsetrail.core.profile_store import (
    MAX_SOURCE_BYTES,
    AccountBinding,
    ProfileFormatError,
    ProfileStore,
    SavedImport,
)
from parsetrail.core.source_import import (
    CatalogImportError,
    ImportCancelled,
    SourceImportResult,
)
from parsetrail.core.source_pipeline import SourcePipelineError
from parsetrail.core.statement_value_automation import (
    StatementValueAutomationResult,
)


class WorkspaceError(ValueError):
    """A 2.0 workspace cannot import this local source."""


class ImportSkipped(WorkspaceError):
    """An explicit preview decision left this file unimported."""


FormatReview = Callable[[Path, FormatRecognition], FormatSelection | None]
ImportReview = Callable[[Path, ImportAccountReview], ImportAccountPlan | None]


@dataclass(frozen=True)
class CatalogInstallResult:
    """Activation and profile retention have separate, truthful outcomes."""

    catalog: VerifiedCatalog
    institution_error_code: str | None = None


MAX_BATCH_FILES = 2_000


def normalize_import_paths(paths) -> tuple[Path, ...]:
    """One selected pathname is one operation, even when selected repeatedly."""
    if not paths or any(not isinstance(path, Path) for path in paths):
        raise WorkspaceError("source_batch_selection_invalid")
    unique = {}
    for path in paths:
        key = os.path.normcase(os.path.abspath(path.expanduser()))
        unique.setdefault(key, path)
    if len(unique) > MAX_BATCH_FILES:
        raise WorkspaceError("source_batch_limit")
    return tuple(unique.values())


@dataclass(frozen=True)
class BatchFileResult:
    path: Path
    status: Literal["imported", "already_imported", "failed", "skipped", "cancelled", "not_attempted"]
    source_sha256: str | None = None
    error_code: str | None = None
    loan_automation: LoanAutomationResult | None = None
    statement_value_automation: StatementValueAutomationResult | None = None
    organization: ManagedOriginalOutcome | None = None


@dataclass(frozen=True)
class BatchImportResult:
    files: tuple[BatchFileResult, ...]
    cancelled: bool
    organization_issues: tuple = ()


def folder_source_files(folder: Path, *, include_subfolders=True) -> tuple[Path, ...]:
    """Snapshot supported descendants; richer callers retain discovery issues."""
    from parsetrail.core.managed_originals import discover_imports

    discovery = discover_imports(folder, include_subfolders=include_subfolders)
    if discovery.issues:
        raise WorkspaceError("source_folder_scan_incomplete")
    paths = discovery.paths
    if not paths:
        raise WorkspaceError("source_folder_has_no_supported_files")
    if len(paths) > MAX_BATCH_FILES:
        raise WorkspaceError("source_batch_limit")
    return paths


def _read_source(path: Path) -> tuple[bytes, str]:
    from parsetrail.core.managed_originals_io import filesystem_path

    path = filesystem_path(path.expanduser())
    suffix = path.suffix.lower()
    if suffix not in {".csv", ".pdf", ".ofx", ".qfx"}:
        raise WorkspaceError("unsupported_source_type")
    try:
        if path.is_symlink() or not path.is_file():
            raise WorkspaceError("source_unavailable")
        with path.open("rb") as stream:
            before = path.stat()
            if not 0 < before.st_size <= MAX_SOURCE_BYTES:
                raise WorkspaceError("source_size")
            content = stream.read(MAX_SOURCE_BYTES + 1)
            after = path.stat()
    except OSError:
        raise WorkspaceError("source_unavailable") from None
    if (
        not 0 < len(content) <= MAX_SOURCE_BYTES
        or len(content) != before.st_size
        or after.st_size != before.st_size
        or after.st_mtime_ns != before.st_mtime_ns
    ):
        raise WorkspaceError("source_changed_or_too_large")
    return content, suffix


class Workspace:
    """Keep profile creation and source selection away from the 1.x runtime."""

    def __init__(
        self,
        profile_path: Path,
        catalog_cache_path: Path,
        *,
        trusted_keys: Mapping[str, bytes] | None = None,
        preferences_paths: PreferencesPaths | None = None,
    ):
        self.profile_path = profile_path.expanduser().resolve()
        self.preferences_paths = (preferences_paths or default_preferences_paths(self.profile_path)).resolved()
        self.catalog_cache = CatalogCache(
            catalog_cache_path,
            trusted_keys if trusted_keys is not None else load_trusted_catalog_keys(),
            admit_pilot_definition,
        )

    @classmethod
    def create(
        cls,
        profile_path: Path,
        catalog_cache_path: Path,
        *,
        trusted_keys: Mapping[str, bytes] | None = None,
        preferences_paths: PreferencesPaths | None = None,
    ) -> Workspace:
        workspace = cls(
            profile_path, catalog_cache_path, trusted_keys=trusted_keys, preferences_paths=preferences_paths
        )
        with ProfileStore.create(workspace.profile_path):
            pass
        return workspace

    @classmethod
    def open(
        cls,
        profile_path: Path,
        catalog_cache_path: Path,
        *,
        trusted_keys: Mapping[str, bytes] | None = None,
        preferences_paths: PreferencesPaths | None = None,
    ) -> Workspace:
        workspace = cls(
            profile_path, catalog_cache_path, trusted_keys=trusted_keys, preferences_paths=preferences_paths
        )
        with ProfileStore.open(workspace.profile_path, read_only=True):
            pass
        return workspace

    @property
    def preferences_path(self) -> Path:
        """The portable profile settings file, for path display and filing options."""
        return self.preferences_paths.profile

    def presentation_path(self, name: str) -> Path:
        if Path(name).name != name or not name.endswith(".json"):
            raise ValueError("presentation_name_invalid")
        prefix = "" if self.profile_path.name == "profile.db" else self.profile_path.stem + "-"
        return self.profile_path.parent / (prefix + name)

    def source_ids(self) -> tuple[str, ...]:
        with ProfileStore.open(self.profile_path, read_only=True) as store:
            return store.source_ids()

    def saved_import(self, source_sha256: str) -> SavedImport:
        with ProfileStore.open(self.profile_path, read_only=True) as store:
            return store.load_import(source_sha256)

    def preview_loan_setup_funding(self, setup_id, bank_row_id, *, expected_basis_sha256, reason):
        with ProfileStore.open(self.profile_path, read_only=True) as store:
            return store.preview_loan_setup_funding(
                setup_id, bank_row_id, expected_basis_sha256=expected_basis_sha256, reason=reason
            )

    def post_loan_setup_funding(self, preview):
        with ProfileStore.open(self.profile_path) as store:
            return store.post_loan_setup_funding(preview)

    def withdraw_loan_setup_funding(self, event_id, *, expected_version, reason):
        with ProfileStore.open(self.profile_path) as store:
            return store.withdraw_loan_setup_funding(event_id, expected_version=expected_version, reason=reason)

    def recover_source_original(self, source_sha256: str, destination: Path) -> Path:
        """Save verified original bytes from this profile at a new destination."""
        from parsetrail.core.source_recovery import recover_source_original

        return recover_source_original(self.profile_path, source_sha256, destination)

    def overlapping_statement_sources(self, source_sha256: str) -> tuple[str, ...]:
        with ProfileStore.open(self.profile_path, read_only=True) as store:
            return store.overlapping_statement_sources(source_sha256)

    def preferences(self) -> Preferences:
        return load_preferences(self.preferences_paths)

    @property
    def import_settings_path(self) -> Path:
        return self.preferences_path

    def import_settings(self):
        from parsetrail.core.import_settings import load_import_settings

        return load_import_settings(self.import_settings_path).settings

    def managed_originals_path(self, settings=None) -> Path:
        settings = self.import_settings() if settings is None else settings
        selected = settings.managed_originals_directory
        return (
            (self.profile_path.parent / Path(selected).expanduser()).absolute()
            if selected is not None
            else self.profile_path.parent / "Originals"
        )

    def _introduction_identity(self) -> str:
        with ProfileStore.open(self.profile_path, read_only=True) as store:
            return hashlib.sha256(store.profile_identity().encode()).hexdigest()

    def import_introduction_needed(self) -> bool:
        if self._introduction_identity() in self.preferences().import_intro_profiles:
            return False
        with ProfileStore.open(self.profile_path, read_only=True) as store:
            return not store.source_ids()

    def save_import_options(self, *, loan_payments, statement_values, expected_preferences, introduce=False):
        """Synchronous headless configuration; desktop confirmation uses its actor."""
        if any(type(value) is not bool for value in (loan_payments, statement_values, introduce)):
            raise ValueError("invalid_import_options")
        current = self.preferences()
        if current != expected_preferences:
            raise ValueError("import_options_changed")
        introduced = current.import_intro_profiles
        if introduce:
            identity = self._introduction_identity()
            introduced = (*tuple(value for value in introduced if value != identity), identity)[-32:]
        save_preferences(
            self.preferences_paths,
            replace(
                current,
                auto_post_loan_payments=loan_payments,
                auto_record_statement_values=statement_values,
                import_intro_profiles=introduced,
            ),
        )

    def verify_local_configuration(self) -> None:
        """Validate separate preferences/catalog reads before activating a workspace."""
        self.preferences()
        self.import_settings()
        self.catalog_cache.load_current()

    def set_allow_abbreviated_account_matching(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError("invalid_abbreviated_matching_preference")
        save_preferences(
            self.preferences_paths, replace(self.preferences(), allow_abbreviated_account_matching=enabled)
        )

    def set_allow_assumed_posting_dates(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError("invalid_assumed_posting_date_preference")
        save_preferences(self.preferences_paths, replace(self.preferences(), allow_assumed_posting_dates=enabled))

    def set_import_preview_mode(self, mode: str) -> None:
        if type(mode) is not str or mode not in {"always", "when_needed"}:
            raise ValueError("invalid_import_preview_preference")
        save_preferences(self.preferences_paths, replace(self.preferences(), import_preview_mode=mode))

    def set_show_original_for_new_accounts(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError("invalid_original_preview_preference")
        save_preferences(self.preferences_paths, replace(self.preferences(), show_original_for_new_accounts=enabled))

    def set_preparation_workers(self, workers: int | None) -> None:
        validate_preparation_workers(workers)
        save_preferences(self.preferences_paths, replace(self.preferences(), preparation_workers=workers))

    def set_auto_post_loan_payments(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError("invalid_loan_automation_preference")
        save_preferences(self.preferences_paths, replace(self.preferences(), auto_post_loan_payments=enabled))

    def set_auto_record_statement_values(self, enabled: bool) -> None:
        if type(enabled) is not bool:
            raise ValueError("invalid_statement_value_automation_preference")
        save_preferences(self.preferences_paths, replace(self.preferences(), auto_record_statement_values=enabled))

    def account_bindings(self, source_sha256: str) -> tuple[AccountBinding, ...]:
        """Resolve automatic suggestions at read time; explicit decisions win."""
        from parsetrail.core.transactions import transaction_scope

        catalog = self.catalog_cache.load_current()
        preferences = self.preferences()
        with ProfileStore.open(self.profile_path, read_only=True) as store, transaction_scope(store):
            from parsetrail.core.source_facts import (
                read_source_dispositions,
                read_source_facts,
                read_source_observations,
                read_source_sections,
            )

            facts = read_source_facts(store.connection, source_sha256)
            sections = read_source_sections(store.connection, source_sha256)
            rows = read_source_observations(store.connection, source_sha256)
            dispositions = read_source_dispositions(store.connection, source_sha256)
            bindings = store.account_bindings(source_sha256)
            from parsetrail.core.account_continuity import continuity_aliases

            candidates = contextual_account_candidates(store, catalog=catalog)
            approved_aliases = continuity_aliases(store)
        matches = {}
        resolved = []
        for row, binding in zip(rows, bindings, strict=True):
            if binding.ledger_account_id is not None or row.source_account is None:
                resolved.append(binding)
                continue
            key = (row.source_account, row.source_account_form)
            if key not in matches:
                matches[key] = match_verified_account_facts(
                    facts,
                    sections,
                    rows,
                    dispositions,
                    row.source_account,
                    row.source_account_form,
                    catalog=catalog,
                    candidates=candidates,
                    preferences=preferences,
                    continuity_aliases=approved_aliases,
                )
            match = matches[key]
            resolved.append(
                AccountBinding(row.row_id, match.ledger_account_id, "automatic")
                if match.status == "automatic"
                else binding
            )
        return tuple(resolved)

    def install_catalog_release(self, release_dir: Path, *, service=None) -> CatalogInstallResult:
        """Install with one transaction owner; standalone callers own its lifetime."""
        from parsetrail.core.profile_commands import CompoundCommand, StoreCommand, profile_operations
        from parsetrail.core.profile_service import ProfileService

        owns = service is None
        if owns:
            service = ProfileService(self.profile_path, profile_operations(), preferences_paths=self.preferences_paths)
        elif service.profile != self.profile_path or service.preferences_paths != self.preferences_paths:
            raise WorkspaceError("profile_service_workspace_mismatch")
        try:
            token = service.submit("store.read", StoreCommand("institutions")).result().token
            command = CompoundCommand(
                "catalog_install",
                (release_dir,),
                {
                    "profile_path": self.profile_path,
                    "catalog_cache_path": self.catalog_cache.root,
                    "trusted_keys": self.catalog_cache.trusted_keys,
                    "preferences_paths": self.preferences_paths,
                },
            )
            return service.submit("compound.write", command, expected=token).result().value
        finally:
            if owns:
                service.close()

    def install_catalog_release_from_store(self, store, release_dir: Path) -> CatalogInstallResult:
        """Inspect, preflight and retain identities on the admitted actor only."""
        database = next((row[2] for row in store.connection.execute("PRAGMA database_list") if row[1] == "main"), None)
        if not database or Path(database).resolve() != self.profile_path:
            raise WorkspaceError("profile_service_workspace_mismatch")
        candidate = self.catalog_cache.inspect_directory(release_dir)
        # Refuse predictable identity conflicts before activating formats. The
        # later profile write and filesystem pointer are separate resources:
        # report retention failure honestly instead of claiming install failed.
        registered = store.institutions()
        try:
            merge_institutions(registered, catalog_institutions(candidate))
        except ValueError as exc:
            raise ProfileFormatError(str(exc)) from None
        catalog = self.catalog_cache.activate(candidate.snapshot, candidate.signature)
        try:
            store.register_catalog_institutions(catalog)
        except (ProfileFormatError, sqlite3.Error, OSError) as exc:
            return CatalogInstallResult(catalog, str(exc))
        return CatalogInstallResult(catalog)

    def institutions(self) -> tuple[Institution, ...]:
        """Offer managed names without writing merely to populate a selector."""
        with ProfileStore.open(self.profile_path, read_only=True) as store:
            registered = store.institutions()
        catalog = self.catalog_cache.load_current()
        try:
            return merge_institutions(registered, catalog_institutions(catalog) if catalog is not None else ())
        except ValueError as exc:
            raise ProfileFormatError(str(exc)) from None

    def sync_catalog_institutions(self, catalog: VerifiedCatalog | None = None) -> tuple[Institution, ...]:
        """Explicitly retain verified catalog identities independently of formats."""
        selected = catalog if catalog is not None else self.catalog_cache.load_current()
        if selected is None:
            return ()
        with ProfileStore.open(self.profile_path) as store:
            return store.register_catalog_institutions(selected)

    def import_file(
        self,
        source_path: Path,
        *,
        cancelled=None,
        review_format=None,
        review_import=None,
        service=None,
        expected_originals_root: Path | None = None,
    ) -> SourceImportResult:
        from parsetrail.core.profile_imports import import_paths

        if cancelled is not None and cancelled():
            raise ImportCancelled("cancelled")
        with_results = import_paths(
            self,
            (source_path,),
            service=service,
            cancelled=cancelled,
            review_format=review_format,
            review_import=review_import,
            workers=1,
            expected_originals_root=expected_originals_root,
        )
        try:
            _path, result = next(with_results)
            if isinstance(result, BaseException):
                raise result
            return result
        finally:
            with_results.close()

    def import_files(
        self,
        paths: tuple[Path, ...],
        *,
        cancelled=None,
        progress=None,
        review_format=None,
        review_import=None,
        preparation_workers=DEFAULT_PREPARATION_WORKERS,
        service=None,
        discovery: Discovery | None = None,
        expected_originals_root: Path | None = None,
    ) -> BatchImportResult:
        from parsetrail.core.profile_imports import import_paths

        workers = validate_preparation_workers(
            self.preferences().preparation_workers if preparation_workers is None else preparation_workers
        )
        paths = normalize_import_paths(paths)
        if discovery is not None and (
            discovery.cancelled or any(issue.reason == "source_batch_limit" for issue in discovery.issues)
        ):
            raise WorkspaceError("source_folder_scan_cancelled" if discovery.cancelled else "source_batch_limit")
        files, was_cancelled = [], False
        outcomes = import_paths(
            self,
            paths,
            service=service,
            cancelled=cancelled,
            review_import=review_import,
            review_format=review_format,
            workers=workers,
            expected_originals_root=expected_originals_root,
            discovery=discovery,
        )
        try:
            for index, (path, outcome) in enumerate(outcomes):
                if isinstance(outcome, ImportSkipped):
                    result = BatchFileResult(path, "skipped")
                elif isinstance(outcome, (ImportCancelled, PreparationCancelled)):
                    result, was_cancelled = BatchFileResult(path, "cancelled"), True
                elif isinstance(outcome, Exception):
                    code = (
                        str(outcome)
                        if isinstance(
                            outcome, (WorkspaceError, CatalogImportError, ProfileFormatError, SourcePipelineError)
                        )
                        else type(outcome).__name__
                    )
                    result = BatchFileResult(path, "failed", error_code=code)
                else:
                    result = BatchFileResult(
                        path,
                        outcome.status,
                        outcome.source_sha256,
                        loan_automation=outcome.loan_automation,
                        statement_value_automation=outcome.statement_value_automation,
                        organization=outcome.organization,
                    )
                files.append(result)
                if progress is not None:
                    progress(index + 1, result)
                if was_cancelled:
                    break
        finally:
            outcomes.close()
        files.extend(BatchFileResult(path, "not_attempted") for path in paths[len(files) :])
        organization_issues = ()
        if discovery is not None:
            from parsetrail.core.managed_originals import DiscoveryIssue, prune_empty_inputs

            try:
                originals_root = self.managed_originals_path()
            except (OSError, ValueError):
                # A late external settings failure must not hide already-saved
                # outcomes or perform cleanup against an uncertain archive root.
                organization_issues = discovery.issues + (
                    DiscoveryIssue(self.profile_path.parent, "originals_settings_unavailable"),
                )
            else:
                organization_issues = discovery.issues + prune_empty_inputs(discovery, originals_root)
        return BatchImportResult(
            tuple(files), was_cancelled or bool(cancelled is not None and cancelled()), organization_issues
        )

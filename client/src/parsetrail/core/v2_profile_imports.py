"""Bounded parser preparations and ordered imports owned by one profile actor."""

from contextlib import nullcontext
from dataclasses import dataclass, replace
from functools import partial
from threading import Lock
from uuid import uuid4

from parsetrail.core.v2_format_recognition import ImportCancelled
from parsetrail.core.v2_import_accounts import _profile_identity, commit_import_accounts
from parsetrail.core.v2_parallel_preparation import OrderedPreparation
from parsetrail.core.v2_prepared_import import PreparedImportSession
from parsetrail.core.v2_profile_service import (
    AuthorizationState,
    ProfileCheckpointRefused,
    ProfileOperation,
    ProfileServiceError,
    _assert_authorization_preferences,
)
from parsetrail.core.v2_source_import import SourceImportResult, import_prepared_catalog_source


@dataclass(frozen=True)
class ImportBatchRequest:
    paths: tuple
    catalog: object
    workers: int
    account_mode: bool
    catalog_root: object
    trusted_keys: object
    operation_id: str


@dataclass(frozen=True)
class ImportStep:
    batch_id: str
    index: int
    path: object
    review: object = None
    result: SourceImportResult | None = None


@dataclass
class _Prepared:
    path: object
    source: bytes
    suffix: str
    session: PreparedImportSession | None
    error: Exception | None = None

    def close(self):
        if self.session is not None:
            self.session.close()
        self.session = None
        self.error = None
        self.source = b""


def _prepare(path, *, catalog, known, cancelled):
    import hashlib

    from parsetrail.core.v2_workspace import _read_source

    source, suffix = _read_source(path)
    session = None
    error = None
    if hashlib.sha256(source).hexdigest() not in known:
        try:
            session = PreparedImportSession(source, catalog=catalog, suffix=suffix, cancelled=cancelled)
        except Exception as failure:
            from parsetrail.core.v2_parallel_preparation import detached_error

            error = detached_error(failure)
    return _Prepared(path, source, suffix, session, error)


def _dispose(value):
    value.close()


class _KnownSources:
    """Batch-only speculative-work hint; current SQL still decides duplicates."""

    def __init__(self, values):
        self._values = set(values)
        self._lock = Lock()

    def __contains__(self, digest):
        with self._lock:
            return digest in self._values

    def add(self, digest):
        with self._lock:
            self._values.add(digest)


class _Batch:
    def __init__(self, request, known):
        self.id = request.operation_id
        self.request = request
        self.index = 0
        self.active = self.context = self.result = None
        self.initial_preferences = None
        self.automation_attempted = False
        self.established = frozenset()
        self.cancelled = lambda: False
        self.known = _KnownSources(known)
        self.queue = OrderedPreparation(
            request.paths,
            partial(_prepare, catalog=request.catalog, known=self.known),
            dispose=_dispose,
            workers=request.workers,
            cancelled=lambda: self.cancelled(),
        )
        self.queue.__enter__()

    def release(self):
        if self.context is not None:
            context, self.context = self.context, None
            self.active = None
            context.__exit__(None, None, None)
            self.index += 1
        self.result = None
        self.initial_preferences = None
        self.automation_attempted = False

    def close(self):
        try:
            self.release()
        finally:
            self.queue.close()


def close_imports(store):
    batch = getattr(store, "_import_batch", None)
    store._import_batch = None
    if batch is not None:
        batch.close()


def _batch(store, identity):
    batch = getattr(store, "_import_batch", None)
    if batch is None or batch.id != identity:
        raise ProfileServiceError("import_batch_unavailable")
    return batch


def begin(store, request, cancelled):
    if type(request) is not ImportBatchRequest or not request.paths:
        raise ProfileServiceError("import_batch_request_invalid")
    if (
        type(request.operation_id) is not str
        or len(request.operation_id) != 32
        or any(character not in "0123456789abcdef" for character in request.operation_id)
    ):
        raise ProfileServiceError("import_batch_request_invalid")
    if cancelled():
        raise ImportCancelled("cancelled")
    close_imports(store)
    batch = _Batch(request, frozenset(store.source_ids()))
    store._import_batch = batch
    return batch.id


def next_import(store, arguments, cancelled):
    import hashlib

    from parsetrail.core.v2_workspace import _read_source

    identity, catalog, preferences = arguments
    from parsetrail.core.v2_transactions import authorization_generation

    _assert_authorization_preferences(preferences, authorization_generation(store.connection))
    batch = _batch(store, identity)
    batch.release()
    if cancelled():
        raise ImportCancelled("cancelled")
    if batch.index >= len(batch.request.paths):
        raise ProfileServiceError("import_batch_exhausted")
    batch.cancelled = cancelled
    context = batch.queue.take_next()
    try:
        prepared = context.__enter__()
    except BaseException:
        batch.index += 1
        raise
    finally:
        batch.cancelled = lambda: False
    batch.context, batch.active = context, prepared
    # Speculative preparation never outranks current selected bytes/catalog.
    source, suffix = _read_source(prepared.path)
    if source != prepared.source or suffix != prepared.suffix or catalog != batch.request.catalog:
        prepared.close()
        prepared.source, prepared.suffix = source, suffix
        prepared.session = PreparedImportSession(source, catalog=catalog, suffix=suffix, cancelled=cancelled)
    batch.catalog = catalog
    if prepared.error is not None:
        raise prepared.error
    digest = hashlib.sha256(source).hexdigest()
    if store.source_imported(source):
        batch.known.add(digest)
        saved = store.load_import(digest)
        return ImportStep(
            batch.id, batch.index, prepared.path, result=SourceImportResult("already_imported", digest, saved.evidence)
        )
    if prepared.session is None:
        prepared.session = PreparedImportSession(source, catalog=catalog, suffix=suffix, cancelled=cancelled)
    batch.established = frozenset(account.id for account in store.financial_accounts())
    batch.profile = _profile_identity(store)
    batch.initial_preferences = preferences
    review = (
        prepared.session.review(store, preferences=preferences)
        if batch.request.account_mode
        else prepared.session.format_review(store)
    )
    return ImportStep(batch.id, batch.index, prepared.path, review)


def materialize(store, identity, cancelled):
    batch = _batch(store, identity)
    return batch.active.session.materialize_review_rows(cancelled=cancelled)


def _current_catalog(batch):
    from parsetrail.core.v2_catalog_admission import admit_pilot_definition
    from parsetrail.core.v2_data_catalog import CatalogCache

    request = batch.request
    return CatalogCache(request.catalog_root, request.trusted_keys, admit_pilot_definition).load_current()


def commit(store, arguments, cancelled):
    from parsetrail.core.v2_profile_store import ProfileFormatError
    from parsetrail.core.v2_workspace import _read_source

    identity, decision, catalog, preferences, automatic = arguments
    batch = _batch(store, identity)
    prepared = batch.active
    if prepared is None or batch.result is not None:
        raise ProfileServiceError("import_preparation_unavailable")

    def check_current_inputs():
        if _read_source(prepared.path) != (prepared.source, prepared.suffix):
            raise ProfileFormatError("import_source_changed_during_validation")
        if catalog != batch.catalog or _current_catalog(batch) != catalog:
            raise ProfileFormatError("import_catalog_changed_during_validation")

    check_current_inputs()
    if batch.request.account_mode:
        prepared.session.select(decision, cancelled=cancelled)
        result = commit_import_accounts(
            store,
            prepared.session,
            catalog,
            decision,
            cancelled=cancelled,
            automatic_preferences=(lambda: preferences) if automatic else None,
            before_write=check_current_inputs,
        )
    else:
        prepared.session.select_format(decision, cancelled=cancelled)
        result = import_prepared_catalog_source(
            store,
            prepared.session,
            catalog=catalog,
            selection=decision,
            cancelled=cancelled,
            before_write=check_current_inputs,
        )
    batch.result = result
    # This can precede COMMIT: it grants no saved-source authority. next_import
    # always checks SQL and constructs preparation if a hinted source is absent.
    batch.known.add(result.source_sha256)
    return result


def automation_refusal(result, preferences, reason):
    from parsetrail.core.v2_loan_automation import LoanAutomationResult
    from parsetrail.core.v2_loan_payments import LOAN_PARSERS
    from parsetrail.core.v2_statement_summary_review import SUMMARY_VALUE_PARSERS
    from parsetrail.core.v2_statement_value_automation import StatementValueAutomationResult

    status = "cancelled" if reason == "cancelled" else "needs_review"
    parser = result.evidence.parser_id
    return replace(
        result,
        loan_automation=(
            LoanAutomationResult(status, reason_code="loan_auto_" + reason)
            if preferences.auto_post_loan_payments and parser in LOAN_PARSERS
            else None
        ),
        statement_value_automation=(
            StatementValueAutomationResult(status, reason_code="statement_value_auto_" + reason)
            if preferences.auto_record_statement_values and parser in SUMMARY_VALUE_PARSERS
            else None
        ),
    )


def _automate_current_import(store, identity, control):
    """Standing policy applies only to this actor's just-imported source."""
    from parsetrail.core.v2_loan_automation import LoanAutomationResult, post_imported_loan_payment
    from parsetrail.core.v2_profile_store import ProfileFormatError
    from parsetrail.core.v2_statement_value_automation import (
        StatementValueAutomationResult,
        record_imported_statement_value,
    )

    batch = _batch(store, identity)
    result = batch.result
    preferences = batch.initial_preferences
    if result is None or result.status != "imported" or preferences is None or batch.automation_attempted:
        raise ProfileServiceError("import_automation_fresh_source_required")
    batch.automation_attempted = True
    control.configure(
        preferences,
        changed=automation_refusal(result, preferences, "changed"),
        cancelled=automation_refusal(result, preferences, "cancelled"),
    )
    loan = value = None
    for enabled, label, run in (
        (
            preferences.auto_post_loan_payments,
            "loan",
            lambda: post_imported_loan_payment(
                store,
                result.source_sha256,
                preferences=preferences,
                established_accounts=batch.established,
                expected_profile=batch.profile,
                authorize=control.checkpoint,
            ),
        ),
        (
            preferences.auto_record_statement_values,
            "value",
            lambda: record_imported_statement_value(
                store,
                result.source_sha256,
                preferences=preferences,
                expected_profile=batch.profile,
                authorize=control.checkpoint,
            ),
        ),
    ):
        if not enabled:
            continue
        store.connection.execute("SAVEPOINT import_automation")
        try:
            outcome = run()
        except ProfileCheckpointRefused:
            if store.connection.in_transaction:
                store.connection.execute("ROLLBACK TO import_automation")
                store._invalidate_rollback_caches()
            raise
        except Exception as error:
            # An interrupted SQLite write can roll back the entire transaction,
            # removing its savepoints. Preserve that original error for the
            # actor's cancellation/authority handling instead of masking it.
            if not store.connection.in_transaction:
                raise
            store.connection.execute("ROLLBACK TO import_automation")
            store._invalidate_rollback_caches()
            code = str(error) if isinstance(error, ProfileFormatError) else label + "_auto_failed"
            outcome = (
                LoanAutomationResult("needs_review", reason_code=code)
                if label == "loan"
                else StatementValueAutomationResult("needs_review", reason_code=code)
            )
        finally:
            if store.connection.in_transaction:
                store.connection.execute("RELEASE import_automation")
        if label == "loan":
            loan = outcome
        else:
            value = outcome
    result = replace(result, loan_automation=loan, statement_value_automation=value)
    return result


def automate(store, identity, control):
    """Own one current-fact lifetime across optional policy and financial checks.

    The actor already owns the write transaction. Nested summary/value services
    share this scope, while each local DML epoch invalidates derived inventories.
    Source persistence was committed by the separate confirmed import command.
    """
    with store._verified_source_operation(retained_sources=frozenset()):
        return _automate_current_import(store, identity, control)


def authorize_manual_import(store, identity, _cancelled):
    # Explicit account choices are separate from automatic matching policy.
    # Outside database changes have already disposed the private preparation.
    batch = _batch(store, identity)
    if batch.active is None or batch.result is not None:
        raise ProfileServiceError("import_preparation_unavailable")


def discard(store, identity, _cancelled):
    _batch(store, identity)
    close_imports(store)


def profile_import_operations():
    return {
        "import.begin": ProfileOperation(begin, evidence_access=True, evidence_input=True),
        "import.next": ProfileOperation(next_import, evidence_access=True, evidence_input=True),
        "import.materialize": ProfileOperation(materialize, evidence_access=True),
        "import.commit": ProfileOperation(commit, write=True, evidence_access=True, evidence_input=True),
        "import.automate": ProfileOperation(automate, write=True, evidence_access=True, supports_checkpoints=True),
        "import.discard": ProfileOperation(discard),
        "import.authorize": ProfileOperation(authorize_manual_import),
    }


def import_paths(
    workspace,
    paths,
    *,
    service,
    cancelled=None,
    review_import=None,
    review_format=None,
    workers=1,
    expected_originals_root=None,
    discovery=None,
):
    """Yield each ordered outcome; GUI review never runs on the database thread."""
    from concurrent.futures import TimeoutError

    from parsetrail.core.v2_import_accounts import automatic_import_plan
    from parsetrail.core.v2_managed_originals import ManagedOriginals, capture_intake, scoped_discovery
    from parsetrail.core.v2_profile_service import ProfileCommitUncertain, ProfileService
    from parsetrail.core.v2_workspace import ImportSkipped, WorkspaceError, normalize_import_paths

    paths = normalize_import_paths(paths)
    batch_originals_root = (
        workspace.managed_originals_path() if expected_originals_root is None else expected_originals_root
    )
    if workspace.managed_originals_path() != batch_originals_root:
        raise WorkspaceError("originals_folder_changed_before_import")
    if review_import is not None and review_format is not None:
        raise WorkspaceError("import_review_conflict")
    owns = service is None
    if owns:
        service = ProfileService(
            workspace.profile_path, profile_import_operations(), preferences_path=workspace.preferences_path
        )
    batch_id = None
    organizers = {}
    owned_batches = set()
    input_scope = nullcontext() if discovery is None else scoped_discovery(discovery, paths)
    scope_entered = False

    def request(name, arguments=None, *, expected=None):
        options = {"expected": expected}
        if name == "import.automate":
            options["checkpoint_monitor"] = True
        future = service.submit(name, arguments, **options)
        try:
            while True:
                if future.control is not None:
                    # Checkpoints ask the caller for current policy, but long
                    # validation between them must receive cancellation too.
                    # Only optional automation futures accept cancellation once
                    # running; a confirmed source commit remains uncancellable.
                    if cancelled is not None and cancelled():
                        future.request_cancel()
                    future.control.activity.wait(0.05)
                    future.control.activity.clear()
                    while (probe := future.control.take_probe()) is not None:
                        try:
                            state = AuthorizationState(
                                bool(cancelled is not None and cancelled()),
                                workspace.preferences(),
                                workspace.profile_path.resolve(),
                            )
                        except Exception:
                            state = AuthorizationState(False, None, None)
                        future.control.respond(probe, state)
                    if future.done():
                        return future.result()
                    continue
                try:
                    return future.result(0.05)
                except TimeoutError:
                    if cancelled is not None and cancelled():
                        future.request_cancel()
        finally:
            if future.control is not None:
                future.control.stop()

    def begin_at(index):
        catalog = workspace.catalog_cache.load_current()
        if catalog is None:
            raise WorkspaceError("verified_catalog_missing")
        operation_id = uuid4().hex
        owned_batches.add(operation_id)
        return request(
            "import.begin",
            ImportBatchRequest(
                tuple(paths[index:]),
                catalog,
                workers,
                review_import is not None,
                workspace.catalog_cache.root,
                workspace.catalog_cache.trusted_keys,
                operation_id,
            ),
        ).value

    try:
        try:
            input_scope.__enter__()
            scope_entered = True
        except OSError as error:
            raise WorkspaceError("source_folder_scope_unavailable:" + str(error)) from None
        service.ready.result()
        batch_id = begin_at(0)
        for index, path in enumerate(paths):
            if cancelled is not None and cancelled():
                break
            retries = 0
            notice = ""
            source_uncertain = False
            while True:
                try:
                    try:
                        intake_identity = capture_intake(path)
                    except OSError:
                        intake_identity = None
                    preferences = workspace.preferences()
                    initial_preferences = preferences
                    originals_root = workspace.managed_originals_path()
                    if originals_root != batch_originals_root:
                        raise WorkspaceError("originals_folder_changed_before_import")
                    if originals_root not in organizers:
                        organizers[originals_root] = ManagedOriginals(originals_root)
                    organizer = organizers[originals_root]
                    catalog = workspace.catalog_cache.load_current()
                    step = request("import.next", (batch_id, catalog, preferences))
                    source_outcome = step
                    if step.value.result is not None:
                        result = step.value.result
                    else:
                        review = step.value.review
                        if review_import is not None and notice:
                            review = replace(review, recovery_notice=notice)
                        automatic = False
                        if review_import is not None:
                            decision = automatic_import_plan(review)
                            automatic = decision is not None
                            if not automatic:
                                review = request("import.materialize", batch_id, expected=step.token).value
                                if notice:
                                    review = replace(review, recovery_notice=notice)
                                decision = review_import(path, review)
                        elif review_format is not None and path.suffix.lower() == ".csv":
                            decision = review_format(path, review)
                        else:
                            if len(review.candidates) != 1:
                                raise WorkspaceError("catalog_ambiguous_match")
                            decision = review.selection(review.candidates[0].parser_id)
                        if cancelled is not None and cancelled():
                            raise ImportCancelled("cancelled")
                        if decision is None:
                            raise ImportSkipped("import_skipped")
                        current_catalog = workspace.catalog_cache.load_current()
                        confirmation_token = step.token
                        current_preferences = workspace.preferences()
                        if not automatic and current_preferences != preferences:
                            confirmation_token = request("import.authorize", batch_id).token
                            preferences = current_preferences
                        source_outcome = request(
                            "import.commit",
                            (batch_id, decision, current_catalog, preferences, automatic),
                            expected=confirmation_token,
                        )
                        result = source_outcome.value
                        # Admission persists independently of optional standing policy.
                        if result.status == "imported" and (
                            initial_preferences.auto_post_loan_payments
                            or initial_preferences.auto_record_statement_values
                        ):
                            try:
                                result = request("import.automate", batch_id).value
                            except Exception:
                                # The import was confirmed. Never label its saved
                                # outcome failed because optional automation refused.
                                result = automation_refusal(
                                    result,
                                    initial_preferences,
                                    "cancelled" if cancelled is not None and cancelled() else "changed",
                                )
                    # The actor has returned a confirmed committed source (or a
                    # verified already-imported result). Filesystem work cannot
                    # run inside its handler, which precedes the actual COMMIT.
                    result = _file_saved_original(
                        workspace,
                        service,
                        source_outcome,
                        organizer,
                        path,
                        result,
                        intake_identity,
                        originals_root,
                        catalog,
                    )
                    yield path, result
                    break
                except Exception as error:
                    code = str(error)
                    if isinstance(error, ProfileCommitUncertain) and retries < 3:
                        # No filesystem action has run. Re-admit and let the
                        # existing exact-source fast path distinguish a saved
                        # commit from a rollback before any retry or cleanup.
                        retries += 1
                        source_uncertain = True
                        notice = (
                            "The save acknowledgment was interrupted. ParseTrail is checking the saved "
                            "document before retrying; an existing source will not be imported twice."
                        )
                        try:
                            batch_id = begin_at(index)
                        except Exception:
                            yield path, WorkspaceError("import_outcome_unconfirmed")
                            return
                        continue
                    if isinstance(error, ProfileCommitUncertain) or source_uncertain:
                        error = WorkspaceError("import_outcome_unconfirmed")
                        code = str(error)
                    if review_import is None and code == "import_source_changed_during_validation":
                        error = WorkspaceError("source_changed_since_preview")
                    elif review_import is None and code == "import_catalog_changed_during_validation":
                        from parsetrail.core.v2_format_recognition import CatalogImportError

                        error = CatalogImportError("catalog_selection_catalog_changed")
                    if (
                        code
                        in {
                            "import_batch_unavailable",
                            "profile_command_stale",
                            "import_account_review_stale",
                            "import_source_changed_during_validation",
                            "import_catalog_changed_during_validation",
                            "import_automatic_review_required",
                            "profile_authorization_preferences_stale",
                        }
                        and retries < 3
                        and (
                            review_import is not None
                            or code
                            not in {
                                "import_source_changed_during_validation",
                                "import_catalog_changed_during_validation",
                            }
                        )
                    ):
                        retries += 1
                        notice = "The document, accounts, formats or preferences changed while the import was being checked. Review the refreshed choices before confirming again. Nothing from the earlier preview was saved."
                        batch_id = begin_at(index)
                        continue
                    yield path, error
                    if code in {"originals_folder_changed_before_import", "import_outcome_unconfirmed"}:
                        return
                    # A failed write invalidates the session and its bounded
                    # preparations. Start the remaining selection on new authority.
                    if index + 1 < len(paths):
                        batch_id = begin_at(index + 1)
                    break
    finally:
        try:
            if owned_batches:
                service.release_imports(tuple(owned_batches))
        finally:
            try:
                if owns:
                    service.close()
            finally:
                if scope_entered:
                    input_scope.__exit__(None, None, None)


def _file_saved_original(workspace, service, source_outcome, organizer, path, result, identity, expected_root, catalog):
    """Filing failure must never turn a confirmed import into an import failure."""
    from parsetrail.core.v2_institutions import institution_label
    from parsetrail.core.v2_managed_originals import ManagedOriginalOutcome
    from parsetrail.core.v2_profile_service import _file_instance

    try:
        if (
            not source_outcome.current
            or workspace.profile_path.resolve() != service.profile
            or _file_instance(service.profile) != source_outcome.token.file_instance
        ):
            outcome = ManagedOriginalOutcome("pending", reason="profile_changed_after_import")
        elif identity is None:
            outcome = ManagedOriginalOutcome("pending", reason="intake_identity_unavailable")
        elif workspace.managed_originals_path() != expected_root:
            outcome = ManagedOriginalOutcome("pending", reason="originals_folder_changed")
        else:
            keys = set()
            for definition in catalog.definitions:
                if definition.identity.parser_id == result.evidence.parser_id:
                    if definition.account_context is not None:
                        keys.add(definition.account_context.institution_key)
                    keys.update(
                        profile.institution_key
                        for profile in definition.account_profiles
                        if profile.institution_key is not None
                    )
            institution = institution_label(next(iter(keys))) if len(keys) == 1 else None
            outcome = organizer.organize(path, result.source_sha256, identity, result.evidence, institution=institution)
    except Exception as error:
        # Keep details bounded and free of source contents. The caller already
        # owns the selected path and can display it beside this recoverable code.
        outcome = ManagedOriginalOutcome("pending", reason="original_filing_failed:" + type(error).__name__)
    return replace(result, organization=outcome)

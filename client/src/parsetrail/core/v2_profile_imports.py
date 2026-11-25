"""Bounded parser preparations and ordered imports owned by one profile actor."""

from dataclasses import dataclass, replace
from functools import partial
from uuid import uuid4

from parsetrail.core.v2_format_recognition import ImportCancelled
from parsetrail.core.v2_import_accounts import _profile_identity, commit_import_accounts
from parsetrail.core.v2_parallel_preparation import OrderedPreparation
from parsetrail.core.v2_prepared_import import PreparedImportSession
from parsetrail.core.v2_profile_service import ProfileOperation, ProfileServiceError
from parsetrail.core.v2_source_import import SourceImportResult, import_prepared_catalog_source


@dataclass(frozen=True)
class ImportBatchRequest:
    paths: tuple
    catalog: object
    workers: int
    account_mode: bool
    catalog_root: object
    trusted_keys: object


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


class _Batch:
    def __init__(self, request, known):
        self.id = uuid4().hex
        self.request = request
        self.index = 0
        self.active = self.context = self.result = None
        self.established = frozenset()
        self.cancelled = lambda: False
        self.queue = OrderedPreparation(
            request.paths,
            partial(_prepare, catalog=request.catalog, known=known),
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
        saved = store.load_import(digest)
        return ImportStep(
            batch.id, batch.index, prepared.path, result=SourceImportResult("already_imported", digest, saved.evidence)
        )
    if prepared.session is None:
        prepared.session = PreparedImportSession(source, catalog=catalog, suffix=suffix, cancelled=cancelled)
    batch.established = frozenset(account.id for account in store.financial_accounts())
    batch.profile = _profile_identity(store)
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
    return result


def automate(store, arguments, _cancelled):
    """Standing policy applies only to this actor's just-imported source."""
    from parsetrail.core.v2_loan_automation import LoanAutomationResult, post_imported_loan_payment
    from parsetrail.core.v2_profile_store import ProfileFormatError
    from parsetrail.core.v2_statement_value_automation import (
        StatementValueAutomationResult,
        record_imported_statement_value,
    )

    identity, preferences = arguments
    batch = _batch(store, identity)
    result = batch.result
    if result is None or result.status != "imported":
        raise ProfileServiceError("import_automation_fresh_source_required")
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
                authorize=lambda: None,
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
                authorize=lambda: None,
            ),
        ),
    ):
        if not enabled:
            continue
        store.connection.execute("SAVEPOINT import_automation")
        try:
            outcome = run()
        except Exception as error:
            store.connection.execute("ROLLBACK TO import_automation")
            store._invalidate_rollback_caches()
            code = str(error) if isinstance(error, ProfileFormatError) else label + "_auto_failed"
            outcome = (
                LoanAutomationResult("needs_review", reason_code=code)
                if label == "loan"
                else StatementValueAutomationResult("needs_review", reason_code=code)
            )
        finally:
            store.connection.execute("RELEASE import_automation")
        if label == "loan":
            loan = outcome
        else:
            value = outcome
    result = replace(result, loan_automation=loan, statement_value_automation=value)
    batch.result = result
    return result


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
        "import.automate": ProfileOperation(automate, write=True, evidence_access=True),
        "import.discard": ProfileOperation(discard),
        "import.authorize": ProfileOperation(authorize_manual_import),
    }


def import_paths(workspace, paths, *, service, cancelled=None, review_import=None, review_format=None, workers=1):
    """Yield each ordered outcome; GUI review never runs on the database thread."""
    from concurrent.futures import TimeoutError

    from parsetrail.core.v2_import_accounts import automatic_import_plan
    from parsetrail.core.v2_profile_service import ProfileService
    from parsetrail.core.v2_workspace import ImportSkipped, WorkspaceError

    if review_import is not None and review_format is not None:
        raise WorkspaceError("import_review_conflict")
    owns = service is None
    if owns:
        service = ProfileService(
            workspace.profile_path, profile_import_operations(), preferences_path=workspace.preferences_path
        )
    batch_id = None

    def request(name, arguments=None, *, expected=None):
        future = service.submit(name, arguments, expected=expected)
        while True:
            try:
                return future.result(0.05)
            except TimeoutError:
                if cancelled is not None and cancelled():
                    future.request_cancel()

    def begin_at(index):
        catalog = workspace.catalog_cache.load_current()
        if catalog is None:
            raise WorkspaceError("verified_catalog_missing")
        return request(
            "import.begin",
            ImportBatchRequest(
                tuple(paths[index:]),
                catalog,
                workers,
                review_import is not None,
                workspace.catalog_cache.root,
                workspace.catalog_cache.trusted_keys,
            ),
        ).value

    try:
        service.ready.result()
        batch_id = begin_at(0)
        for index, path in enumerate(paths):
            if cancelled is not None and cancelled():
                break
            retries = 0
            notice = ""
            while True:
                try:
                    preferences = workspace.preferences()
                    catalog = workspace.catalog_cache.load_current()
                    step = request("import.next", (batch_id, catalog, preferences))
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
                        result = request(
                            "import.commit",
                            (batch_id, decision, current_catalog, preferences, automatic),
                            expected=confirmation_token,
                        ).value
                        # Admission persists independently of optional standing policy.
                        if result.status == "imported" and (
                            preferences.auto_post_loan_payments or preferences.auto_record_statement_values
                        ):
                            try:
                                result = request("import.automate", (batch_id, preferences)).value
                            except Exception:
                                # The import was confirmed. Never label its saved
                                # outcome failed because optional automation refused.
                                from parsetrail.core.v2_loan_automation import LoanAutomationResult

                                result = replace(
                                    result,
                                    loan_automation=LoanAutomationResult(
                                        "needs_review", reason_code="import_automation_changed"
                                    ),
                                )
                    yield path, result
                    break
                except Exception as error:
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
                    # A failed write invalidates the session and its bounded
                    # preparations. Start the remaining selection on new authority.
                    if index + 1 < len(paths):
                        batch_id = begin_at(index + 1)
                    break
    finally:
        if batch_id is not None:
            try:
                request("import.discard", batch_id)
            except ProfileServiceError:
                pass  # Outside changes already disposed this preparation.
        if owns:
            service.close()

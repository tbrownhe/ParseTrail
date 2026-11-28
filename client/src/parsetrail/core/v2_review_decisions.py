"""Nonposting row decisions and immutable PDF-import account identity provenance."""

from __future__ import annotations

from dataclasses import dataclass

from parsetrail.core.v2_loan_payments import digest
from parsetrail.core.v2_read_indexes import snapshot_read
from parsetrail.core.v2_resolution import error, now, observation_write_ids, reason_text, source_reference_sql
from parsetrail.core.v2_source_facts import read_source_facts
from parsetrail.core.v2_storage_ids import digest_bytes, digest_hex
from parsetrail.core.v2_transactions import owns_transaction, transaction_scope


@dataclass(frozen=True)
class AccountIdentityLock:
    account_id: str
    source_sha256: str
    institution_key: str | None
    product_type: str | None
    extraction_sha256: str = ""


@dataclass(frozen=True)
class ZeroReview:
    revision_id: int
    row_id: str
    source_sha256: str
    account_id: str
    category_id: str
    purpose: str
    prior_revision_id: int | None
    action: str
    reason: str
    request_basis: str
    version: str
    created_at: str


@dataclass(frozen=True)
class ZeroReviewDraft:
    row_id: str
    source_sha256: str
    account_id: str
    category_id: str
    purpose: str
    prior_revision_id: int | None = None
    action: str = "reviewed"


def identity_locks(store):
    result = []
    query = (
        "SELECT a.key,lower(hex(s.sha256)),oi.key,o.product_type,o.record_sha256,lower(hex(x.canonical_sha256)),"
        "s.suffix,a.role,ai.key,a.product_type,"
        "EXISTS(SELECT 1 FROM SourceAccountBindings b WHERE b.extraction_id=o.extraction_id AND b.ledger_account_id=a.id),"
        "EXISTS(SELECT 1 FROM BindingCorrections c WHERE c.extraction_id=o.extraction_id) "
        "FROM AccountImportOrigins o LEFT JOIN Accounts a ON a.id=o.account_id "
        "LEFT JOIN SourceExtractions x ON x.id=o.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN Institutions oi ON oi.id=o.institution_id LEFT JOIN Institutions ai ON ai.id=a.institution_id ORDER BY a.key"
    )
    try:
        for (
            account,
            source,
            institution,
            product,
            checksum,
            extraction,
            suffix,
            role,
            current_institution,
            current_product,
            bound,
            corrected,
        ) in store.connection.execute(query):
            if (
                digest_hex(checksum)
                != digest(["account-import-origin-v2", account, source, extraction, institution, product])
                or suffix != ".pdf"
                or role != "financial"
                or (current_institution, current_product) != (institution, product)
                or not (bound or corrected)
            ):
                raise ValueError
            result.append(AccountIdentityLock(account, source, institution, product, extraction))
    except (ValueError, TypeError):
        raise error("account_identity_origin_integrity") from None
    return tuple(result)


def lock_pdf_account(store, account_id, source_sha256):
    store._require_writable()
    if not store.connection.in_transaction:
        raise error("account_identity_origin_transaction_required")
    imported = read_source_facts(store.connection, source_sha256)
    values = store.connection.execute(
        "SELECT i.key,a.product_type,a.id,a.institution_id FROM Accounts a LEFT JOIN Institutions i ON i.id=a.institution_id WHERE a.key=? AND a.role='financial'",
        (account_id,),
    ).fetchone()
    if (
        imported.suffix != ".pdf"
        or values is None
        or not (
            # A statement section remains valid evidence when it has balances
            # but no activity rows. Resolve only identities in the saved PDF,
            # rather than requiring that section to supply a row binding.
            any(binding.ledger_account_id == account_id for binding in store.source_account_bindings(source_sha256))
            or any(binding.ledger_account_id == account_id for binding in store.account_bindings(source_sha256))
        )
    ):
        raise error("account_identity_origin_requires_bound_pdf")
    record = (account_id, source_sha256, values[0], values[1], imported.evidence_sha256)
    checksum = digest(
        ["account-import-origin-v2", account_id, source_sha256, imported.evidence_sha256, values[0], values[1]]
    )
    prior = store.connection.execute(
        "SELECT extraction_id,institution_id,product_type,record_sha256 FROM AccountImportOrigins WHERE account_id=?",
        (values[2],),
    ).fetchone()
    if prior is not None:
        if prior != (imported.extraction_id, values[3], values[1], digest_bytes(checksum)):
            raise error("account_identity_origin_conflict")
        return AccountIdentityLock(*record)
    store.connection.execute(
        "INSERT INTO AccountImportOrigins VALUES (?,?,?,?,?)",
        (values[2], imported.extraction_id, values[3], values[1], digest_bytes(checksum)),
    )
    return AccountIdentityLock(*record)


def zero_source(store, row_id, *, active=True, _source_context=None):
    from parsetrail.core.v2_cash_source_policy import cash_tracking_scope
    from parsetrail.core.v2_profile_store import ProfileFormatError

    if _source_context is not None:
        _source_context.check(store)
    try:
        claim_reader = getattr(_source_context, "claim", None)
        claim = claim_reader(store, row_id) if callable(claim_reader) else store.transaction_source_row(row_id)
    except ProfileFormatError as exc:
        if str(exc) == "source_observation_missing":
            raise error("zero_review_source_unavailable") from None
        raise
    source = claim.source_sha256, claim.row_role, claim.date_role, claim.date.iso, claim.amount.minor
    header, rows, bindings, cash, card, register = (
        store.transaction_source_context(source[0])
        if _source_context is None
        else _source_context.source(store, source[0])
    )
    row = rows.get(row_id)
    card = {**card, **register}
    if (
        row is None
        or row.row_role != "activity"
        or row.amount.minor != 0
        or row.amount.provenance != "observed"
        or row.components
        or not (cash.get(row_id, False) or card.get(row_id, False))
        or source[1:] != (row.row_role, row.date_role, row.date.iso, 0)
    ):
        raise error("zero_review_source_unavailable")
    account = bindings.get(row_id)
    if active and account is None:
        raise error("zero_review_account_required")
    if active:
        metadata = store._financial_account_index().get(account)
        financial = (
            (metadata.kind, "financial", metadata.tracking_scope, metadata.product_type)
            if metadata is not None
            else None
        )
        expected = (
            ("asset", "financial", cash_tracking_scope(header.parser_id))
            if cash.get(row_id, False)
            else ("liability", "financial", "account_total")
        )
        if financial is None or financial[:3] != expected or financial[3] == "tangible_asset":
            raise error("zero_review_account_scope_unsupported")
    return source[0], row, account


def zero_history(store, row_id=None):
    return tuple(review for review in _all_zero_history(store) if row_id is None or review.row_id == row_id)


@snapshot_read
def _all_zero_history(store):
    from parsetrail.core.v2_profile_store import CATEGORY_PURPOSE_KINDS

    result, latest = [], {}
    categories = store._read_snapshot_cached(
        "zero_review_account_kind_role",
        lambda: {
            account: (kind, role)
            for account, kind, role in store.connection.execute("SELECT key,kind,role FROM Accounts")
        },
    )
    query = (
        "SELECT v.revision_id,"
        + source_reference_sql()
        + ",lower(hex(s.sha256)),a.key,c.key,v.purpose,v.prior_revision_id,v.action,v.reason,v.request_basis,v.record_sha256,v.created_at "
        "FROM ZeroAmountReviews v LEFT JOIN SourceFactNodes n ON n.node_id=v.row_id AND n.extraction_id=v.extraction_id "
        "LEFT JOIN SourceExtractions x ON x.id=v.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN Accounts a ON a.id=v.account_id LEFT JOIN Accounts c ON c.id=v.category_id ORDER BY v.revision_id"
    )
    for physical in store.connection.execute(query):
        try:
            saved = (*physical[:10], digest_hex(physical[10]), physical[11])
        except ValueError:
            raise error("zero_review_history_integrity") from None
        number, row, source, account, category, purpose, prior, action, reason, basis, version, created = saved
        if (
            type(number) is not int
            or number <= 0
            or reason != reason_text(reason)
            or purpose not in CATEGORY_PURPOSE_KINDS
            or action not in {"reviewed", "withdrawn"}
            or version != digest(list(saved[:-2]) + [created])
            or prior != (latest[row].revision_id if row in latest else None)
            or (action == "withdrawn" and (row not in latest or latest[row].action != "reviewed"))
            or categories.get(category) != (CATEGORY_PURPOSE_KINDS[purpose], "category")
        ):
            raise error("zero_review_history_integrity")
        actual_source, _evidence, _binding = zero_source(store, row, active=False)
        if actual_source != source or account not in store._financial_account_index():
            raise error("zero_review_history_integrity")
        review = ZeroReview(*saved)
        if action == "withdrawn" and (source, account, category, purpose) != (
            latest[row].source_sha256,
            latest[row].account_id,
            latest[row].category_id,
            latest[row].purpose,
        ):
            raise error("zero_review_history_integrity")
        latest[row] = review
        result.append(review)
    for review in latest.values():
        if review.action == "reviewed" and zero_source(store, review.row_id)[2] != review.account_id:
            raise error("zero_review_history_integrity")
    return tuple(result)


def zero_draft(
    store, row_id, category_id, purpose, *, expected_revision_id=None, action="reviewed", _source_context=None
):
    from parsetrail.core.v2_profile_store import CATEGORY_PURPOSE_KINDS

    source, _row, account = zero_source(store, row_id, _source_context=_source_context)
    if _source_context is None:
        history = zero_history(store, row_id)
        prior = history[-1] if history else None
    else:
        prior = _source_context.zero_reviews(store).get(row_id)
    if expected_revision_id != (prior.revision_id if prior else None) or (
        action == "withdrawn" and (prior is None or prior.action != "reviewed")
    ):
        raise error("zero_review_changed_since_selection")
    if action == "withdrawn":
        category_id, purpose = prior.category_id, prior.purpose
    if purpose not in CATEGORY_PURPOSE_KINDS:
        raise error("zero_review_category_invalid")
    from parsetrail.core.v2_builtin_categories import builtin_category

    metadata = (
        store.connection.execute("SELECT kind,role FROM Accounts WHERE key=?", (category_id,)).fetchone()
        if _source_context is None
        else _source_context.financial_account(store, category_id)
    )
    category = metadata[:2] if metadata is not None else None
    builtin = builtin_category(category_id)
    if category is None and builtin:
        category = (builtin.kind, "category")
    if category != (CATEGORY_PURPOSE_KINDS[purpose], "category"):
        raise error("zero_review_category_invalid")
    return ZeroReviewDraft(row_id, source, account, category_id, purpose, expected_revision_id, action)


def insert_zero(store, draft, *, reason, basis):
    if not store.connection.in_transaction:
        raise error("zero_review_transaction_required")
    reason = reason_text(reason)
    store._category_for_posting(draft.category_id)
    row_storage, extraction_storage, accounts = observation_write_ids(
        store, draft.row_id, draft.source_sha256, (draft.account_id, draft.category_id)
    )
    number = store.connection.execute("SELECT COALESCE(MAX(revision_id),0)+1 FROM ZeroAmountReviews").fetchone()[0]
    created = now(store)
    values = (
        number,
        draft.row_id,
        draft.source_sha256,
        draft.account_id,
        draft.category_id,
        draft.purpose,
        draft.prior_revision_id,
        draft.action,
        reason,
        basis,
    )
    store.connection.execute(
        "INSERT INTO ZeroAmountReviews VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            number,
            row_storage,
            extraction_storage,
            accounts[draft.account_id],
            accounts[draft.category_id],
            draft.purpose,
            draft.prior_revision_id,
            draft.action,
            reason,
            basis,
            digest_bytes(digest([*values, created])),
            created,
        ),
    )
    return number


def write_zero(
    store, row_id, category_id, purpose, *, reason, expected_basis_sha256, expected_revision_id=None, action="reviewed"
):
    reason = reason_text(reason)
    store._require_writable()
    if store.connection.in_transaction and not owns_transaction(store.connection):
        raise error("zero_review_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        history = zero_history(store, row_id)
        latest = history[-1] if history else None
        if (
            latest
            and latest.prior_revision_id == expected_revision_id
            and latest.request_basis == expected_basis_sha256
            and latest.reason == reason
            and latest.action == action
            and (action == "withdrawn" or (latest.category_id, latest.purpose) == (category_id, purpose))
        ):
            return latest
        store._require_source_interpretation_basis(expected_basis_sha256, required=True)
        draft = zero_draft(
            store, row_id, category_id, purpose, expected_revision_id=expected_revision_id, action=action
        )
        insert_zero(store, draft, reason=reason, basis=expected_basis_sha256)
        result = zero_history(store, row_id)[-1]
        return result

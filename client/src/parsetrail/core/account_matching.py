"""Truthful source-account suggestions before a 2.0 ledger binding is saved."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from parsetrail.core.data_catalog import VerifiedCatalog
from parsetrail.core.source_account_context import verified_source_account_context
from parsetrail.core.source_evidence import SourceEvidence, StatementPayload

AccountForm = Literal["full", "last_four", "opaque"]
FinancialKind = Literal["asset", "liability"]


def requires_full_source_identity(parser_id: str) -> bool:
    """The Wells principal register prints full identities with shared suffixes."""
    return parser_id == "pdf_wfloanper_202306"


def valid_full_source_identity(identity: str, form: AccountForm) -> bool:
    """Accept only the complete numeric identity printed by the loan register."""
    return form == "full" and identity.isascii() and identity.isdigit() and 8 <= len(identity) <= 20


class MatchPreferences(Protocol):
    allow_abbreviated_account_matching: bool


@dataclass(frozen=True)
class LedgerAccountCandidate:
    ledger_account_id: str
    institution_key: str | None
    kind: FinancialKind
    full_account_number: str | None
    product_type: str | None = None
    tracking_scope: str | None = None


@dataclass(frozen=True)
class AccountMatch:
    status: Literal["automatic", "review", "ambiguous", "no_candidate"]
    ledger_account_id: str | None
    suggestions: tuple[str, ...]
    offer_enable_abbreviated_matching: bool


@dataclass(frozen=True)
class SourceAccountAssignmentOption:
    account_id: str
    continuity_authority: object | None = None


def source_account_assignment_options(
    facts,
    sections,
    rows,
    dispositions,
    source_identity,
    source_form,
    *,
    catalog,
    accounts,
    continuity_aliases=(),
    structured_accounts=None,
):
    """Scope explicit statement choices without changing generic export assertions.

    The caller supplies one current snapshot of admitted facts and active accounts.
    A worker must rebuild these options before saving the selected association.
    """
    from parsetrail.core.account_creation import suggest_account_from_facts

    if facts.kind == "statement":
        import hashlib

        if not isinstance(catalog, VerifiedCatalog):
            return ()
        entries = tuple(
            entry
            for entry in catalog.definitions
            if (entry.identity.parser_id, entry.identity.revision, entry.sha256, entry.identity.suffix)
            == (facts.parser_id, facts.definition_revision, facts.definition_sha256, ".pdf")
        )
        if len(entries) != 1 or hashlib.sha256(entries[0].content).hexdigest() != facts.definition_sha256:
            return ()
        if entries[0].account_context is None:
            return tuple(SourceAccountAssignmentOption(account.id) for account in accounts)
    draft = suggest_account_from_facts(
        facts,
        sections,
        rows,
        dispositions,
        catalog=catalog,
        source_identity=source_identity,
        source_form=source_form,
        structured_accounts=structured_accounts,
    )
    if facts.kind != "statement":
        if facts.kind == "structured_export":
            return tuple(
                SourceAccountAssignmentOption(account.id)
                for account in accounts
                if (draft.kind is None or account.kind == draft.kind)
                and (draft.product_type is None or account.product_type in {None, draft.product_type})
                and (draft.tracking_scope is None or account.tracking_scope == draft.tracking_scope)
                and account.product_type != "tangible_asset"
            )
        return tuple(SourceAccountAssignmentOption(account.id) for account in accounts)
    if not draft.verified_context or draft.institution_key is None:
        return ()
    candidates = tuple(
        LedgerAccountCandidate(
            account.id,
            account.institution_key,
            account.kind,
            None,
            account.product_type,
            account.tracking_scope,
        )
        for account in accounts
    )
    approved = matching_continuity_aliases(
        continuity_aliases,
        source_identity,
        source_form,
        institution_key=draft.institution_key,
        kind=draft.kind,
        product_type=draft.product_type,
        tracking_scope=draft.tracking_scope,
        candidates=candidates,
    )
    approved_ids = {alias.canonical_account_id for alias in approved}
    if len(approved_ids) != 1 or (
        requires_full_source_identity(facts.parser_id) and not valid_full_source_identity(source_identity, source_form)
    ):
        approved = ()
    result = []
    for account in accounts:
        compatible = (
            account.kind == draft.kind
            and account.tracking_scope == draft.tracking_scope
            and account.product_type != "tangible_asset"
            and (draft.product_type is None or account.product_type in {None, draft.product_type})
        )
        if not compatible:
            continue
        if account.institution_key == draft.institution_key:
            result.append(SourceAccountAssignmentOption(account.id))
        else:
            authority = next((alias for alias in approved if alias.canonical_account_id == account.id), None)
            if authority is not None:
                result.append(SourceAccountAssignmentOption(account.id, authority))
    return tuple(result)


def match_source_account(
    source_identity: str,
    source_form: AccountForm,
    *,
    institution_key: str | None,
    kind: FinancialKind,
    candidates: tuple[LedgerAccountCandidate, ...],
    preferences: MatchPreferences,
    require_full_identity: bool = False,
    product_type: str | None = None,
    tracking_scope: str | None = None,
) -> AccountMatch:
    """Auto-select only one eligible account; otherwise leave a review decision."""
    if not source_identity or source_form not in {"full", "last_four", "opaque"} or kind not in {"asset", "liability"}:
        raise ValueError("invalid_source_account_identity")
    if type(require_full_identity) is not bool:
        raise ValueError("invalid_full_identity_policy")
    if require_full_identity and not valid_full_source_identity(source_identity, source_form):
        return AccountMatch("review", None, (), False)
    if institution_key is None:
        return AccountMatch("review", None, (), False)
    if not institution_key:
        raise ValueError("invalid_source_account_identity")
    if source_form == "opaque":
        return AccountMatch("review", None, (), False)
    if source_form == "last_four" and (len(source_identity) != 4 or not source_identity.isdigit()):
        raise ValueError("invalid_abbreviated_account_identity")
    eligible = tuple(
        candidate
        for candidate in candidates
        if candidate.institution_key is not None
        and candidate.institution_key == institution_key
        and candidate.kind == kind
        and (product_type is None or candidate.product_type in {None, product_type})
        and (tracking_scope is None or candidate.tracking_scope in {None, tracking_scope})
        and candidate.full_account_number is not None
        and (
            candidate.full_account_number == source_identity
            if source_form == "full"
            else candidate.full_account_number.isdigit()
            and len(candidate.full_account_number) > 4
            and candidate.full_account_number.endswith(source_identity)
        )
    )
    ids = tuple(dict.fromkeys(candidate.ledger_account_id for candidate in eligible))
    if not ids:
        return AccountMatch("no_candidate", None, (), False)
    if len(ids) > 1:
        return AccountMatch("ambiguous", None, ids, False)
    if source_form == "last_four" and not preferences.allow_abbreviated_account_matching:
        return AccountMatch("review", None, ids, True)
    return AccountMatch("automatic", ids[0], ids, False)


def matching_continuity_aliases(
    aliases, source_identity, source_form, *, institution_key, kind, product_type, tracking_scope, candidates
):
    """Select only exact approved source contexts; compatible products are not proof."""
    if not all((institution_key, source_identity, source_form, kind, product_type, tracking_scope)):
        return ()
    targets = {
        candidate.ledger_account_id
        for candidate in candidates
        if (candidate.kind, candidate.product_type, candidate.tracking_scope) == (kind, product_type, tracking_scope)
    }
    expected = (institution_key, source_identity, source_form, kind, "USD", product_type, tracking_scope)
    return tuple(
        alias
        for alias in aliases
        if alias.canonical_account_id in targets
        and (
            alias.institution_key,
            alias.source_identity,
            alias.source_identity_form,
            alias.kind,
            alias.currency,
            alias.product_type,
            alias.tracking_scope,
        )
        == expected
    )


def match_with_continuity(
    source_identity,
    source_form,
    *,
    institution_key,
    kind,
    candidates,
    preferences,
    continuity_aliases=(),
    product_type=None,
    tracking_scope=None,
    require_full_identity=False,
):
    """Combine scoped approvals with ordinary suggestions without weakening collisions."""
    match = match_source_account(
        source_identity,
        source_form,
        institution_key=institution_key,
        kind=kind,
        candidates=candidates,
        preferences=preferences,
        require_full_identity=require_full_identity,
        product_type=product_type,
        tracking_scope=tracking_scope,
    )
    if require_full_identity and not valid_full_source_identity(source_identity, source_form):
        return match
    approved = matching_continuity_aliases(
        continuity_aliases,
        source_identity,
        source_form,
        institution_key=institution_key,
        kind=kind,
        product_type=product_type,
        tracking_scope=tracking_scope,
        candidates=candidates,
    )
    ids = tuple(sorted(set(match.suggestions) | {alias.canonical_account_id for alias in approved}))
    if not approved:
        return match
    if len(ids) > 1:
        return AccountMatch("ambiguous", None, ids, False)
    if source_form == "last_four" and not preferences.allow_abbreviated_account_matching:
        return AccountMatch("review", None, ids, True)
    return AccountMatch("automatic", ids[0], ids, False)


def contextual_account_candidates(store, *, catalog=None):
    """Project numbers in their own bank/product context, never all-member numbers.

    Consolidated numbers remain useful for display, but cannot acquire the kept
    account's institution. Retained bindings contribute only verified source facts.
    """
    from parsetrail.core.account_consolidation import account_lookup, identity_map
    from parsetrail.core.account_creation import suggest_account_from_facts
    from parsetrail.core.account_setup import matching_identities
    from parsetrail.core.source_facts import (
        read_source_dispositions,
        read_source_facts,
        read_source_observations,
        read_source_sections,
    )

    def build():
        accounts = {account.id: account for account in store.financial_accounts()}
        active = {account.id: account for account in store.active_financial_accounts()}
        mapping = identity_map(store)
        numbers = {key: set() for key in active}

        def context(account):
            return account.institution_key, account.kind, account.product_type, account.tracking_scope

        for account in accounts.values():
            target = active.get(mapping.get(account.id, account.id))
            if target is not None and context(account) == context(target) and account.full_account_number:
                numbers[target.id].add(account.full_account_number)
        for target, identities in matching_identities(store).items():
            if target in numbers:
                numbers[target].update(alias.value for alias in identities if alias.form == "full")
        drafts = {}
        untrusted_structured_sources = set()
        bindings = (
            (source, identity, form, bound, canonical)
            for (identity, form), values in account_lookup(store).physical_bindings.items()
            for source, bound, canonical in values
        )
        for source, identity, form, bound, canonical in bindings:
            if source in untrusted_structured_sources:
                continue
            target = active.get(canonical)
            owner = accounts.get(bound)
            if target is None or owner is None or context(owner) != context(target) or form != "full" or not identity:
                continue
            key = source, identity, form
            if key not in drafts:
                facts = read_source_facts(store.connection, source)
                if facts.kind == "structured_export":
                    # Generic provider/account claims have no signed managed
                    # institution authority, even after explicit association.
                    untrusted_structured_sources.add(source)
                    continue
                drafts[key] = suggest_account_from_facts(
                    facts,
                    read_source_sections(store.connection, source),
                    read_source_observations(store.connection, source),
                    read_source_dispositions(store.connection, source),
                    catalog=catalog,
                    source_identity=identity,
                    source_form=form,
                )
            draft = drafts[key]
            if draft.verified_context and (
                draft.institution_key,
                draft.kind,
                draft.product_type,
                draft.tracking_scope,
            ) == context(target):
                numbers[target.id].add(identity)
        return tuple(
            LedgerAccountCandidate(
                account.id,
                account.institution_key,
                account.kind,
                number,
                account.product_type,
                account.tracking_scope,
            )
            for account in active.values()
            for number in sorted(numbers[account.id]) or (None,)
        )

    import hashlib

    authority = hashlib.sha256(catalog.snapshot + catalog.signature).hexdigest() if catalog is not None else "none"
    from parsetrail.core.transactions import transaction_scope

    with transaction_scope(store):
        return store._read_snapshot_cached(("contextual_account_candidates", authority), build)


def match_verified_source_account(
    evidence: SourceEvidence,
    source_identity: str,
    source_form: AccountForm,
    *,
    catalog: VerifiedCatalog | None,
    candidates: tuple[LedgerAccountCandidate, ...],
    preferences: MatchPreferences,
    continuity_aliases=(),
) -> AccountMatch:
    """Use context only from the exact signed declaration that made the evidence."""
    payload = evidence.payload
    printed = (
        {(account.source_identity, account.source_identity_form) for account in payload.accounts}
        if isinstance(payload, StatementPayload)
        else {(row.source_account, row.source_account_form) for row in payload.rows if row.source_account is not None}
    )
    if (source_identity, source_form) not in printed:
        return AccountMatch("review", None, (), False)
    context = verified_source_account_context(evidence, catalog)
    if context is None:
        return AccountMatch("review", None, (), False)
    from parsetrail.core.source_account_context import source_account_product_type

    product = source_account_product_type(evidence, catalog, source_identity, source_form)
    if product is None:
        return AccountMatch("review", None, (), False)
    scopes = (
        {
            account.balance_scope
            for account in payload.accounts
            if (account.source_identity, account.source_identity_form) == (source_identity, source_form)
        }
        if isinstance(payload, StatementPayload)
        else set()
    )
    return match_with_continuity(
        source_identity,
        source_form,
        institution_key=context.institution_key,
        kind=context.kind,
        candidates=candidates,
        preferences=preferences,
        require_full_identity=requires_full_source_identity(evidence.parser_id),
        product_type=product,
        tracking_scope=next(iter(scopes)) if len(scopes) == 1 else None,
        continuity_aliases=continuity_aliases,
    )


def match_verified_account_facts(
    facts,
    sections,
    rows,
    dispositions,
    source_identity,
    source_form,
    *,
    catalog,
    candidates,
    preferences,
    continuity_aliases=(),
) -> AccountMatch:
    """Match admitted SQL identities under the same signed family policy as import."""
    from parsetrail.core.source_account_context import (
        account_product_type_from_facts,
        verified_account_context_from_facts,
    )

    printed = (
        {(section.source_identity, section.source_identity_form) for section in sections}
        if facts.kind == "statement"
        else {(row.source_account, row.source_account_form) for row in rows if row.source_account is not None}
    )
    if (source_identity, source_form) not in printed:
        return AccountMatch("review", None, (), False)
    context = verified_account_context_from_facts(facts, sections, rows, dispositions, catalog)
    if context is None:
        return AccountMatch("review", None, (), False)
    product = account_product_type_from_facts(
        facts, sections, rows, dispositions, catalog, source_identity, source_form
    )
    if product is None:
        return AccountMatch("review", None, (), False)
    scopes = {
        section.balance_scope
        for section in sections
        if (section.source_identity, section.source_identity_form) == (source_identity, source_form)
    }
    return match_with_continuity(
        source_identity,
        source_form,
        institution_key=context.institution_key,
        kind=context.kind,
        candidates=candidates,
        preferences=preferences,
        require_full_identity=requires_full_source_identity(facts.parser_id),
        product_type=product,
        tracking_scope=next(iter(scopes)) if len(scopes) == 1 else None,
        continuity_aliases=continuity_aliases,
    )

"""Owner-confirmed same-account identity with exact, local source-context grants.

This never changes a physical account's institution, a source binding or a journal.
Aliases are approval claims. A future source must independently establish its
signed institution/product context before an alias can authorize its binding.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from datetime import date

from parsetrail.core import account_consolidation as consolidation
from parsetrail.core.storage_ids import digest_bytes, entity_ids

PRODUCTS = frozenset({"checking", "savings", "credit_card", "cash"})


@dataclass(frozen=True, order=True)
class AccountContinuityAlias:
    continuity_id: int
    member_account_id: str
    canonical_account_id: str
    institution_key: str
    source_identity: str
    source_identity_form: str
    kind: str
    currency: str
    product_type: str
    tracking_scope: str
    provenance_kind: str
    source_sha256: str | None = None
    extraction_sha256: str | None = None


@dataclass(frozen=True)
class AccountContinuitySource:
    source_sha256: str
    source_identity: str
    source_identity_form: str
    period_start: date | None
    period_end: date | None
    opening_minor: int | None
    closing_minor: int | None
    tracking_scope: str
    currency: str | None


@dataclass(frozen=True)
class AccountContinuityBoundary:
    account_id: str
    first_source_date: date | None
    last_source_date: date | None
    first_sources: tuple[AccountContinuitySource, ...]
    last_sources: tuple[AccountContinuitySource, ...]
    undated_source_count: int


@dataclass(frozen=True)
class AccountContinuitySnapshot(consolidation.AccountConsolidationSnapshot):
    retained_aliases: tuple[AccountContinuityAlias, ...] = ()
    boundaries: tuple[AccountContinuityBoundary, ...] = ()


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _context(account):
    return (
        account.institution_key,
        account.kind,
        "USD",  # Accounts.currency is constrained to USD by the admitted schema.
        account.product_type,
        account.tracking_scope,
    )


def _alias_context(alias):
    return alias.institution_key, alias.kind, alias.currency, alias.product_type, alias.tracking_scope


def _alias_value(alias):
    # Public stable identities, rather than database-local foreign keys, are hashed.
    return (
        alias.member_account_id,
        *_alias_context(alias),
        alias.source_identity_form,
        alias.source_identity,
        alias.provenance_kind,
        alias.source_sha256,
        alias.extraction_sha256,
    )


def _valid_identity(form, value):
    from parsetrail.core.account_setup import AccountMatchingIdentity, _validate_identity

    _validate_identity(AccountMatchingIdentity(form, value))


def _configured(store, kept, members, aliases):
    if type(aliases) is not tuple:
        raise _error("account_continuity_configuration_invalid")
    accounts = {account.id: account for account in store.financial_accounts()}
    result = set()
    for alias in aliases:
        if (
            type(alias) is not AccountContinuityAlias
            or alias.member_account_id not in members
            or alias.canonical_account_id != kept
            or alias.continuity_id != 0
            or alias.source_sha256 is not None
            or alias.extraction_sha256 is not None
            or alias.provenance_kind != "imported_configuration"
            or _alias_context(alias) != _context(accounts[alias.member_account_id])
        ):
            raise _error("account_continuity_configuration_invalid")
        _valid_identity(alias.source_identity_form, alias.source_identity)
        result.add(alias)
    return tuple(sorted(result, key=_alias_value))


def _configuration_digest(aliases):
    return consolidation._digest(tuple(_alias_value(alias) for alias in aliases))


def _scoped_key(alias):
    return alias.member_account_id, _alias_context(alias), alias.source_identity_form, alias.source_identity


def _boundaries(store, members):
    grouped = {member: [] for member in members}
    for member, source, identity, form, start, end, opening, closing, scope, currency in store.connection.execute(
        "SELECT a.key,lower(hex(s.sha256)),b.source_identity,b.source_identity_form,f.start_iso,f.end_iso,"
        "section.opening_minor,section.closing_minor,section.balance_scope,f.currency "
        "FROM SourceAccountBindings b JOIN Accounts a ON a.id=b.ledger_account_id "
        "JOIN SourceExtractions x ON x.id=b.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id "
        "JOIN SourceFacts f ON f.extraction_id=x.id JOIN SourceSections section ON section.extraction_id=x.id "
        "AND section.source_identity=b.source_identity AND section.source_identity_form=b.source_identity_form "
        "ORDER BY a.key,s.sha256,section.ordinal"
    ):
        if member in grouped:
            grouped[member].append(
                AccountContinuitySource(
                    source,
                    identity,
                    form,
                    date.fromisoformat(start) if start else None,
                    date.fromisoformat(end) if end else None,
                    opening,
                    closing,
                    scope,
                    currency,
                )
            )
    result = []
    for member, sources in grouped.items():
        first = min((item.period_start for item in sources if item.period_start is not None), default=None)
        last = max((item.period_end for item in sources if item.period_end is not None), default=None)
        result.append(
            AccountContinuityBoundary(
                member,
                first,
                last,
                tuple(item for item in sources if first is not None and item.period_start == first),
                tuple(item for item in sources if last is not None and item.period_end == last),
                sum(item.period_start is None or item.period_end is None for item in sources),
            )
        )
    return tuple(result)


def _source_draft(store, source, identity, form, catalog):
    from parsetrail.core.account_creation import suggest_account_from_facts
    from parsetrail.core.source_facts import (
        read_source_dispositions,
        read_source_facts,
        read_source_observations,
        read_source_sections,
    )

    facts = read_source_facts(store.connection, source)
    draft = suggest_account_from_facts(
        facts,
        read_source_sections(store.connection, source),
        read_source_observations(store.connection, source),
        read_source_dispositions(store.connection, source),
        catalog=catalog,
        source_identity=identity,
        source_form=form,
    )
    return facts, draft


def _retained_aliases(store, kept, members, catalog):
    from parsetrail.core.account_setup import _validated_alias_rows

    accounts = {account.id: account for account in store.financial_accounts()}
    aliases = set()

    def add(member, form, value, provenance, source=None, extraction=None):
        try:
            _valid_identity(form, value)
        except ValueError:
            return
        account = accounts[member]
        if account.institution_key is not None and account.product_type in PRODUCTS:
            aliases.add(
                AccountContinuityAlias(
                    0,
                    member,
                    kept,
                    account.institution_key,
                    value,
                    form,
                    account.kind,
                    "USD",
                    account.product_type,
                    account.tracking_scope,
                    provenance,
                    source,
                    extraction,
                )
            )

    for member in members:
        account = accounts[member]
        if account.full_account_number:
            add(member, "full", account.full_account_number, "authored_full")
    for member, form, value, institution, kind, scope, product in _validated_alias_rows(store, accounts):
        if (
            member in members
            and form in {"full", "opaque"}
            and (institution, kind, scope, product)
            == (
                accounts[member].institution_key,
                accounts[member].kind,
                accounts[member].tracking_scope,
                accounts[member].product_type,
            )
        ):
            add(member, form, value, "authored_alias")
    # Earlier explicit approvals remain exact claims, including imported config.
    for alias in continuity_aliases(store):
        if alias.member_account_id in members:
            aliases.add(replace(alias, continuity_id=0, canonical_account_id=kept))
    if catalog is not None:
        for member, source, identity, form in store.connection.execute(
            "SELECT a.key,lower(hex(s.sha256)),b.source_identity,b.source_identity_form "
            "FROM SourceAccountBindings b JOIN Accounts a ON a.id=b.ledger_account_id "
            "JOIN SourceExtractions x ON x.id=b.extraction_id JOIN Sources s ON s.id=x.source_id "
            "JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id"
        ):
            if member not in members:
                continue
            facts, draft = _source_draft(store, source, identity, form, catalog)
            account = accounts[member]
            if draft.verified_context and (
                draft.institution_key,
                draft.kind,
                "USD",
                draft.product_type,
                draft.tracking_scope,
            ) == _context(account):
                add(member, form, identity, "retained_source", source, facts.evidence_sha256)
    return tuple(sorted(aliases, key=_alias_value))


def snapshot(store, kept_account_id, absorbed_account_id, *, catalog=None, configured_aliases=(), cancelled=None):
    preview = consolidation._snapshot(store, kept_account_id, absorbed_account_id, cancelled=cancelled, continuity=True)
    configured = _configured(store, kept_account_id, preview.member_account_ids, configured_aliases)
    scoped = {}
    # A configuration declaration grants exactly its reviewed identity scope.
    # Other physical metadata must not silently broaden that declaration.
    if not configured_aliases:
        for alias in _retained_aliases(store, kept_account_id, preview.member_account_ids, catalog):
            scoped[_scoped_key(alias)] = alias
    for alias in configured:
        scoped[_scoped_key(alias)] = alias
    aliases = tuple(sorted(scoped.values(), key=_alias_value))
    blockers = list(preview.blockers)
    if any(account.product_type not in PRODUCTS for account in (preview.kept_account, preview.absorbed_account)):
        blockers.append("Continuity supports known checking, savings, cash and credit card products only")
    admitted = {alias.member_account_id for alias in aliases}
    if set(preview.member_account_ids) - admitted:
        blockers.append(
            "Each physical account needs a specific admitted source identity or an authored full or opaque identity in its exact institution and product context"
        )
    basis = consolidation._digest(
        (
            "account-continuity-1",
            preview.basis_sha256,
            tuple(_alias_value(alias) for alias in aliases),
            _configuration_digest(configured),
        )
    )
    return AccountContinuitySnapshot(
        **{**preview.__dict__, "basis_sha256": basis, "blockers": tuple(dict.fromkeys(blockers))},
        retained_aliases=aliases,
        boundaries=_boundaries(store, preview.member_account_ids),
    )


def validated_approvals(store):
    """Validate typed authority without recursively asking for canonical identity."""
    accounts = {account.id: account for account in store.financial_accounts()}
    relations = {
        row[0]: row[1:]
        for row in store.connection.execute(
            "SELECT c.consolidation_id,k.key,a.key,c.members_payload,lower(hex(c.record_sha256)) "
            "FROM AccountConsolidations c JOIN Accounts k ON k.id=c.kept_account_id "
            "JOIN Accounts a ON a.id=c.absorbed_account_id"
        )
    }
    children = {}
    try:
        for row in store.connection.execute(
            "SELECT alias.consolidation_id,alias.ordinal,a.key,i.key,alias.identity,alias.identity_form,"
            "alias.kind,alias.currency,alias.product_type,alias.tracking_scope,alias.provenance_kind,"
            "CASE WHEN x.id IS NOT NULL THEN lower(hex(s.sha256)) END,"
            "CASE WHEN x.id IS NOT NULL THEN lower(hex(x.canonical_sha256)) END,alias.extraction_id "
            "FROM AccountContinuityAliases alias LEFT JOIN Accounts a ON a.id=alias.member_account_id "
            "LEFT JOIN Institutions i ON i.id=alias.institution_id "
            "LEFT JOIN SourceExtractions x ON x.id=alias.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
            "ORDER BY alias.consolidation_id,alias.ordinal"
        ):
            (
                relation,
                ordinal,
                member,
                institution,
                identity,
                form,
                kind,
                currency,
                product,
                scope,
                provenance,
                source,
                extraction,
                extraction_id,
            ) = row
            kept, _absorbed, raw_members, _record = relations[relation]
            members = tuple(json.loads(raw_members))
            alias = AccountContinuityAlias(
                relation,
                member,
                kept,
                institution,
                identity,
                form,
                kind,
                currency,
                product,
                scope,
                provenance,
                source,
                extraction,
            )
            _valid_identity(form, identity)
            if (
                member not in members
                or member not in accounts
                or _alias_context(alias) != _context(accounts[member])
                or institution is None
                or product not in PRODUCTS
                or currency != "USD"
                or scope != "account_total"
                or provenance not in {"authored_full", "authored_alias", "retained_source", "imported_configuration"}
                or ordinal != len(children.get(relation, ()))
            ):
                raise ValueError
            if provenance == "retained_source":
                if (
                    extraction_id is None
                    or store.connection.execute(
                        "SELECT 1 FROM SourceSections section JOIN SourceFacts f ON f.extraction_id=section.extraction_id "
                        "JOIN SourceExtractions x ON x.id=f.extraction_id JOIN Sources s ON s.id=x.source_id "
                        "WHERE section.extraction_id=? AND section.source_identity=? AND section.source_identity_form=? "
                        "AND section.balance_scope=? AND f.currency IS NULL AND f.kind='statement' AND s.suffix='.pdf'",
                        (extraction_id, identity, form, scope),
                    ).fetchone()
                    is None
                ):
                    raise ValueError
            elif extraction_id is not None:
                raise ValueError
            elif provenance == "authored_full" and (form != "full" or accounts[member].full_account_number != identity):
                raise ValueError
            elif (
                provenance == "authored_alias"
                and store.connection.execute(
                    "SELECT 1 FROM AccountMatchingIdentities m JOIN Accounts a ON a.id=m.account_id "
                    "JOIN Institutions i ON i.id=m.institution_id WHERE a.key=? AND i.key=? AND m.kind=? "
                    "AND m.tracking_scope=? AND m.product_type=? AND m.identity_form=? AND m.identity=?",
                    (member, institution, kind, scope, product, form, identity),
                ).fetchone()
                is None
            ):
                raise ValueError
            if provenance == "authored_alias" and form not in {"full", "opaque"}:
                raise ValueError
            children.setdefault(relation, []).append(alias)
        result = {}
        for relation, attested, config_hash, record in store.connection.execute(
            "SELECT consolidation_id,attested_same_account,configured_aliases_sha256,record_sha256 "
            "FROM AccountContinuityApprovals ORDER BY consolidation_id"
        ):
            kept, absorbed, raw_members, consolidation_hash = relations[relation]
            members = tuple(json.loads(raw_members))
            aliases = tuple(children.get(relation, ()))
            signatures = {_context(accounts[member])[1:] for member in members}
            if (
                attested != 1
                or len(signatures) != 1
                or not aliases
                or {alias.member_account_id for alias in aliases} != set(members)
                or len({_scoped_key(alias) for alias in aliases}) != len(aliases)
                or tuple(sorted(aliases, key=_alias_value)) != aliases
                or any(accounts[member].institution_key is None for member in members)
                or kept not in members
                or absorbed not in members
                or type(config_hash) is not bytes
                or len(config_hash) != 32
                or record
                != digest_bytes(
                    consolidation._digest(
                        (
                            "account-continuity-1",
                            consolidation_hash,
                            attested,
                            config_hash.hex(),
                            tuple(_alias_value(alias) for alias in aliases),
                        )
                    )
                )
            ):
                raise ValueError
            result[relation] = aliases
        if set(children) - set(result):
            raise ValueError
        return result
    except (KeyError, TypeError, ValueError):
        raise _error("account_continuity_history_integrity") from None


def continuity_aliases(store):
    def build():
        approvals = validated_approvals(store)
        mapping = consolidation.identity_map(store)
        return tuple(
            replace(alias, canonical_account_id=mapping[alias.member_account_id])
            for aliases in approvals.values()
            for alias in aliases
        )

    return store._read_snapshot_cached("account_continuity_aliases", build)


def approve(
    store,
    kept_account_id,
    absorbed_account_id,
    *,
    expected_basis_sha256,
    expected_profile_sha256,
    reason,
    reference,
    attest_same_underlying_account,
    catalog=None,
    configured_aliases=(),
    cancelled=None,
    before_write=None,
    before_commit=None,
):
    from parsetrail.core.transactions import transaction_scope

    store._require_writable()
    if attest_same_underlying_account is not True:
        raise _error("account_continuity_explicit_attestation_required")
    if any(type(value) is not str or not 0 < len(value.strip()) <= 500 for value in (reason, reference)):
        raise _error("account_consolidation_reason_and_reference_required")
    try:
        with transaction_scope(store, write=True):
            consolidation._cancel(cancelled)
            from parsetrail.core.import_accounts import _profile_identity

            if _profile_identity(store) != expected_profile_sha256:
                raise _error("account_consolidation_profile_changed")
            existing = next(
                (item for item in consolidation.history(store) if item.absorbed_account_id == absorbed_account_id), None
            )
            if existing is not None:
                configured = _configured(store, kept_account_id, existing.member_account_ids, configured_aliases)
                stored = store.connection.execute(
                    "SELECT configured_aliases_sha256 FROM AccountContinuityApprovals WHERE consolidation_id=?",
                    (existing.consolidation_id,),
                ).fetchone()
                if stored != (digest_bytes(_configuration_digest(configured)),) or (
                    existing.kept_account_id,
                    existing.basis_sha256,
                    existing.reason,
                    existing.reference,
                ) != (kept_account_id, expected_basis_sha256, reason.strip(), reference.strip()):
                    raise _error("account_consolidation_conflicts_with_prior_decision")
                return existing
            preview = snapshot(
                store,
                kept_account_id,
                absorbed_account_id,
                catalog=catalog,
                configured_aliases=configured_aliases,
                cancelled=cancelled,
            )
            if preview.profile_sha256 != expected_profile_sha256:
                raise _error("account_consolidation_profile_changed")
            if preview.basis_sha256 != expected_basis_sha256:
                raise _error("account_consolidation_changed_since_selection")
            if preview.blockers:
                raise _error("account_continuity_blocked: " + "; ".join(preview.blockers))
            if before_write is not None:
                before_write()
            consolidation._cancel(cancelled)
            result = consolidation._insert(store, kept_account_id, absorbed_account_id, preview, reason, reference)
            configured = _configured(store, kept_account_id, preview.member_account_ids, configured_aliases)
            configuration_hash = _configuration_digest(configured)
            record = consolidation._digest(
                (
                    "account-continuity-1",
                    result.record_sha256,
                    1,
                    configuration_hash,
                    tuple(_alias_value(alias) for alias in preview.retained_aliases),
                )
            )
            store.connection.execute(
                "INSERT INTO AccountContinuityApprovals VALUES (?,?,?,?)",
                (result.consolidation_id, 1, digest_bytes(configuration_hash), digest_bytes(record)),
            )
            account_ids = entity_ids(store.connection, "account", preview.member_account_ids)
            institutions = dict(store.connection.execute("SELECT key,id FROM Institutions"))
            for ordinal, alias in enumerate(preview.retained_aliases):
                extraction = None
                if alias.source_sha256 is not None:
                    extraction = store.connection.execute(
                        "SELECT x.id FROM SourceExtractions x JOIN Sources s ON s.id=x.source_id "
                        "WHERE s.sha256=? AND x.canonical_sha256=?",
                        (digest_bytes(alias.source_sha256), digest_bytes(alias.extraction_sha256)),
                    ).fetchone()[0]
                store.connection.execute(
                    "INSERT INTO AccountContinuityAliases VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        result.consolidation_id,
                        ordinal,
                        account_ids[alias.member_account_id],
                        institutions[alias.institution_key],
                        alias.kind,
                        alias.currency,
                        alias.product_type,
                        alias.tracking_scope,
                        alias.source_identity_form,
                        alias.source_identity,
                        alias.provenance_kind,
                        extraction,
                    ),
                )
            consolidation._cancel(cancelled)
            result = consolidation.history(store)[-1]
            store._validate_common_journal_read()
            store._source_overlap_index(_with_locations=False)
            if before_commit is not None:
                before_commit()
            consolidation._cancel(cancelled)
            return result
    except BaseException:
        store._consolidation_identity_cache = None
        raise


def validate_source_continuity_authority(
    store, source_sha256, source_identity, source_identity_form, account_id, authority, *, catalog
):
    if (
        type(authority) is not AccountContinuityAlias
        or authority not in continuity_aliases(store)
        or authority.canonical_account_id != account_id
        or (authority.source_identity, authority.source_identity_form) != (source_identity, source_identity_form)
    ):
        raise _error("account_continuity_source_authority_invalid")
    facts, draft = _source_draft(store, source_sha256, source_identity, source_identity_form, catalog)
    if not draft.verified_context or (
        # Source schema v3 deliberately leaves currency undeclared. The admitted
        # client accounting/format contract is USD; this is not an observed FX claim.
        draft.institution_key,
        draft.kind,
        "USD",
        draft.product_type,
        draft.tracking_scope,
    ) != _alias_context(authority):
        raise _error("account_continuity_source_context_changed")
    return authority

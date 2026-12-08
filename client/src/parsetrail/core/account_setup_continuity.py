"""Bounded portable continuity declarations, separate from retained source proof."""

from dataclasses import dataclass

from parsetrail.core.profile_store import ProfileFormatError


@dataclass(frozen=True, order=True)
class SetupContinuityIdentity:
    member_account_id: str
    institution_key: str
    kind: str
    currency: str
    product_type: str
    tracking_scope: str
    form: str
    value: str


@dataclass(frozen=True)
class SetupContinuity:
    kept_account_id: str
    absorbed_account_id: str
    mode: str
    reason: str
    reference: str
    identities: tuple[SetupContinuityIdentity, ...] = ()


def decode(raw):
    if type(raw) is not list or len(raw) > 5000:
        raise ProfileFormatError("account_setup_continuity_invalid")
    result = []
    for row in raw:
        if (
            type(row) is not dict
            or set(row) != {"kept_account_id", "absorbed_account_id", "mode", "reason", "reference", "identities"}
            or type(row["identities"]) is not list
        ):
            raise ProfileFormatError("account_setup_continuity_invalid")
        identities = []
        keys = {
            "member_account_id",
            "institution_key",
            "kind",
            "currency",
            "product_type",
            "tracking_scope",
            "form",
            "value",
        }
        for item in row["identities"]:
            if type(item) is not dict or set(item) != keys:
                raise ProfileFormatError("account_setup_continuity_invalid")
            identities.append(SetupContinuityIdentity(**item))
        result.append(
            SetupContinuity(
                row["kept_account_id"],
                row["absorbed_account_id"],
                row["mode"],
                row["reason"],
                row["reference"],
                tuple(sorted(identities)),
            )
        )
    return tuple(result)


def encode(links):
    from dataclasses import asdict

    return [asdict(link) for link in links]


def mapping(document):
    """Validate the ordered join forest and exact member identity contexts."""
    from parsetrail.core.account_setup import AccountMatchingIdentity, _text, _validate_identity

    accounts = {item.account.id: item.account for item in document.accounts}
    parents = {}
    signatures = {
        key: (account.kind, account.tracking_scope, account.product_type) for key, account in accounts.items()
    }
    institutions = {key: account.institution_key for key, account in accounts.items()}
    unknown_institutions = {key: account.institution_key is None for key, account in accounts.items()}
    sizes = dict.fromkeys(accounts, 1)
    identity_count = 0

    def canonical(key):
        root = key
        while root in parents:
            root = parents[root]
        while key in parents:
            following = parents[key]
            parents[key] = root
            key = following
        return root

    for link in document.continuities:
        if type(link) is not SetupContinuity or any(
            type(key) is not str or key not in accounts for key in (link.kept_account_id, link.absorbed_account_id)
        ):
            raise ProfileFormatError("account_setup_continuity_invalid")
        kept, absorbed = link.kept_account_id, link.absorbed_account_id
        if (
            kept == absorbed
            or canonical(kept) != kept
            or canonical(absorbed) != absorbed
            or link.mode not in {"consolidation", "continuity"}
            or not _text(link.reason, maximum=500)
            or not _text(link.reference, maximum=500)
        ):
            raise ProfileFormatError("account_setup_continuity_invalid")
        signature = signatures[kept]
        if signature != signatures[absorbed] or unknown_institutions[kept] or unknown_institutions[absorbed]:
            raise ProfileFormatError("account_setup_continuity_context")
        if link.mode == "consolidation":
            if link.identities or institutions[kept] is None or institutions[kept] != institutions[absorbed]:
                raise ProfileFormatError("account_setup_continuity_context")
        else:
            if (
                signature[1] != "account_total"
                or signature[2] not in {"checking", "savings", "credit_card", "cash"}
                or type(link.identities) is not tuple
                or not link.identities
                or len(set(link.identities)) != len(link.identities)
            ):
                raise ProfileFormatError("account_setup_continuity_context")
            represented = set()
            for identity in link.identities:
                if (
                    type(identity) is not SetupContinuityIdentity
                    or identity.member_account_id not in accounts
                    or canonical(identity.member_account_id) not in {kept, absorbed}
                ):
                    raise ProfileFormatError("account_setup_continuity_context")
                account = accounts[identity.member_account_id]
                if (
                    identity.institution_key,
                    identity.kind,
                    identity.currency,
                    identity.product_type,
                    identity.tracking_scope,
                ) != (account.institution_key, account.kind, "USD", account.product_type, account.tracking_scope):
                    raise ProfileFormatError("account_setup_continuity_context")
                _validate_identity(AccountMatchingIdentity(identity.form, identity.value))
                represented.add(identity.member_account_id)
            if len(represented) != sizes[kept] + sizes[absorbed]:
                raise ProfileFormatError("account_setup_continuity_context")
        identity_count += len(link.identities)
        if identity_count > 20000:
            raise ProfileFormatError("account_setup_continuity_invalid")
        parents[absorbed] = kept
        sizes[kept] += sizes.pop(absorbed)
        if institutions[kept] != institutions[absorbed]:
            institutions[kept] = None
    return {key: canonical(key) for key in accounts}


def configured_aliases(link):
    from parsetrail.core.account_continuity import AccountContinuityAlias

    return tuple(
        AccountContinuityAlias(
            0,
            identity.member_account_id,
            link.kept_account_id,
            identity.institution_key,
            identity.value,
            identity.form,
            identity.kind,
            identity.currency,
            identity.product_type,
            identity.tracking_scope,
            "imported_configuration",
            None,
        )
        for identity in link.identities
    )


def current_links(store):
    """Portable metadata only: physical owners and exact identity claims, never source proof."""
    from parsetrail.core.account_continuity import continuity_aliases

    aliases = continuity_aliases(store)
    continuity_ids = {alias.continuity_id for alias in aliases}
    if not continuity_ids:
        return ()
    result = []
    for row in store.account_consolidation_history():
        identities = tuple(
            sorted(
                {
                    SetupContinuityIdentity(
                        alias.member_account_id,
                        alias.institution_key,
                        alias.kind,
                        alias.currency,
                        alias.product_type,
                        alias.tracking_scope,
                        alias.source_identity_form,
                        alias.source_identity,
                    )
                    for alias in aliases
                    if alias.continuity_id == row.consolidation_id
                }
            )
        )
        result.append(
            SetupContinuity(
                row.kept_account_id,
                row.absorbed_account_id,
                "continuity" if row.consolidation_id in continuity_ids else "consolidation",
                row.reason,
                row.reference,
                identities,
            )
        )
    return tuple(result)


def link_conflicts(store, document):
    """Existing joins must match; existing financial history still gets preflight."""
    final_mapping = mapping(document)
    accounts = {account.id for account in store.financial_accounts()}
    history = {(row.kept_account_id, row.absorbed_account_id): row for row in store.account_consolidation_history()}
    saved_links = {(link.kept_account_id, link.absorbed_account_id): link for link in current_links(store)}
    conflicts = {}
    pending_groups = set()
    for link in document.continuities:
        key = (link.kept_account_id, link.absorbed_account_id)
        reasons = []
        previous = history.get(key)
        if previous is None:
            pending_groups.add(final_mapping[link.kept_account_id])
        if previous is not None:
            saved = saved_links.get(key)
            if saved is None:
                saved = SetupContinuity(
                    previous.kept_account_id,
                    previous.absorbed_account_id,
                    "consolidation",
                    previous.reason,
                    previous.reference,
                )
            if saved != link:
                reasons.append("Existing retained identity decision differs from the configuration")
        elif {link.kept_account_id, link.absorbed_account_id} <= accounts:
            # Earlier configured joins may not exist in this target yet. Their
            # complete combined history is rechecked atomically after those
            # joins, before the sole metadata-import commit.
            current_members = set(store.account_members(link.kept_account_id)) | set(
                store.account_members(link.absorbed_account_id)
            )
            if (
                link.mode == "continuity"
                and {identity.member_account_id for identity in link.identities} != current_members
            ):
                continue
            if link.mode == "continuity":
                preview = store.account_continuity_snapshot(
                    link.kept_account_id, link.absorbed_account_id, configured_aliases=configured_aliases(link)
                )
            else:
                preview = store.account_consolidation_snapshot(link.kept_account_id, link.absorbed_account_id)
            reasons.extend(preview.blockers)
        if reasons:
            conflicts.setdefault(final_mapping[link.kept_account_id], []).extend(reasons)
    # Reuse the ordinary financial safeguards over each complete existing part
    # of a proposed group, including history introduced by earlier planned joins.
    # This is readonly preflight only; approval always rebuilds actual membership.
    from parsetrail.core.account_consolidation import _snapshot

    groups = {}
    group_sizes = {}
    continuity_groups = {
        final_mapping[link.kept_account_id] for link in document.continuities if link.mode == "continuity"
    }
    for key, group in final_mapping.items():
        group_sizes[group] = group_sizes.get(group, 0) + 1
        if key in accounts:
            groups.setdefault(group, set()).add(key)
    for group, members in groups.items():
        if group not in pending_groups or group_sizes[group] < 2:
            continue
        roots = sorted({store.canonical_account_id(key) for key in members})
        if not roots:
            continue
        try:
            preflight = _snapshot(
                store,
                roots[0],
                roots[-1],
                continuity=group in continuity_groups,
                _preview_members=tuple(sorted(members)),
            )
            if preflight.blockers:
                conflicts.setdefault(group, []).extend(preflight.blockers)
        except ProfileFormatError:
            conflicts.setdefault(group, []).append("Existing account membership differs from the configured group")
    return conflicts


def apply_links(store, document, skipped):
    existing = {(row.kept_account_id, row.absorbed_account_id): row for row in store.account_consolidation_history()}
    for link in document.continuities:
        if link.kept_account_id in skipped or link.absorbed_account_id in skipped:
            continue
        if (link.kept_account_id, link.absorbed_account_id) in existing:
            continue
        if link.mode == "continuity":
            aliases = configured_aliases(link)
            preview = store.account_continuity_snapshot(
                link.kept_account_id, link.absorbed_account_id, configured_aliases=aliases
            )
            store.approve_account_continuity(
                link.kept_account_id,
                link.absorbed_account_id,
                expected_basis_sha256=preview.basis_sha256,
                expected_profile_sha256=preview.profile_sha256,
                reason=link.reason,
                reference=link.reference,
                attest_same_underlying_account=True,
                configured_aliases=aliases,
            )
        else:
            preview = store.account_consolidation_snapshot(link.kept_account_id, link.absorbed_account_id)
            store.consolidate_accounts(
                link.kept_account_id,
                link.absorbed_account_id,
                expected_basis_sha256=preview.basis_sha256,
                expected_profile_sha256=preview.profile_sha256,
                reason=link.reason,
                reference=link.reference,
            )

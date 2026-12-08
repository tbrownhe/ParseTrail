"""Fixed-schema local account metadata exchange; no financial history transfer."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from types import MappingProxyType

from parsetrail.core.account_products import ACCOUNT_PRODUCTS
from parsetrail.core.account_setup_continuity import SetupContinuity
from parsetrail.core.institutions import Institution, merge_institutions, validate_institution
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.transactions import transaction_scope

FORMAT = "parsetrail.account-setup"
VERSION = 1
MAX_SETUP_BYTES = 2 * 1024 * 1024
MAX_ACCOUNTS = 5000
MAX_INSTITUTIONS = 1000
MAX_IDENTITIES = 20000


@dataclass(frozen=True, order=True)
class AccountMatchingIdentity:
    form: str
    value: str


@dataclass(frozen=True)
class AccountSetupAccount:
    account: FinancialAccount
    matching_identities: tuple[AccountMatchingIdentity, ...] = ()


@dataclass(frozen=True)
class AccountSetupDocument:
    institutions: tuple[Institution, ...]
    accounts: tuple[AccountSetupAccount, ...]
    continuities: tuple[SetupContinuity, ...] = ()


@dataclass(frozen=True)
class AccountSetupPreviewAccount:
    account: FinancialAccount
    matching_identities: tuple[AccountMatchingIdentity, ...]
    status: str
    reasons: tuple[str, ...]
    masked_identity: str
    existing_account: FinancialAccount | None = None
    matching_identity_additions: tuple[AccountMatchingIdentity, ...] = ()


@dataclass(frozen=True)
class AccountSetupPreview:
    document: AccountSetupDocument
    institutions: tuple[Institution, ...]
    accounts: tuple[AccountSetupPreviewAccount, ...]
    document_sha256: str
    basis_sha256: str
    profile_identity: str
    institution_conflicts: tuple[str, ...] = ()


@dataclass(frozen=True)
class AccountSetupImportResult:
    added_account_ids: tuple[str, ...]
    already_present_account_ids: tuple[str, ...]
    skipped_account_ids: tuple[str, ...]
    added_matching_identity_count: int
    added_institution_ids: tuple[str, ...]


def _error(code="account_setup_invalid"):
    return ProfileFormatError(code)


def _text(value, *, maximum=200):
    return (
        type(value) is str
        and 0 < len(value) <= maximum
        and value == value.strip()
        and not any(ord(character) < 32 or ord(character) == 127 for character in value)
    )


def _validate_identity(identity):
    if (
        type(identity) is not AccountMatchingIdentity
        or identity.form not in {"full", "last_four", "opaque"}
        or not _text(identity.value)
        or identity.form == "full"
        and (len(identity.value) > 80 or re.search(r"[*xX•●#…]", identity.value))
        or identity.form == "last_four"
        and re.fullmatch(r"[0-9]{4}", identity.value) is None
    ):
        raise _error("account_setup_matching_identity_invalid")


def _validate_account(account):
    ProfileStore._financial_account_values(account)
    if account.name != account.name.strip() or not _text(account.name):
        raise _error()
    if account.full_account_number is not None and not _text(account.full_account_number, maximum=80):
        raise _error()


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate JSON member")
        value[key] = item
    return value


def parse_setup(content: bytes) -> AccountSetupDocument:
    """Validate bounded metadata; continuity declarations are explicit local claims."""
    if type(content) is not bytes or not 0 < len(content) <= MAX_SETUP_BYTES:
        raise _error("account_setup_size")
    try:
        value = json.loads(
            content.decode("utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=lambda _constant: (_ for _ in ()).throw(ValueError("nonfinite JSON")),
        )
        if type(value) is not dict:
            raise ValueError
        if value.get("format") != FORMAT or type(value.get("version")) is not int or value["version"] not in {1, 2}:
            raise _error("account_setup_version_unsupported")
        if set(value) != {"format", "version", "institutions", "accounts"} | (
            {"continuities"} if value["version"] == 2 else set()
        ):
            raise ValueError
        if (
            type(value["institutions"]) is not list
            or len(value["institutions"]) > MAX_INSTITUTIONS
            or type(value["accounts"]) is not list
            or len(value["accounts"]) > MAX_ACCOUNTS
        ):
            raise ValueError
        institutions = []
        for raw in value["institutions"]:
            if type(raw) is not dict or set(raw) != {"id", "name"}:
                raise ValueError
            institutions.append(validate_institution(Institution(raw["id"], raw["name"])))
        if len({item.id for item in institutions}) != len(institutions):
            raise ValueError
        institutions = merge_institutions(institutions)
        institution_ids = {item.id for item in institutions}
        accounts, identity_count = [], 0
        keys = {
            "id",
            "name",
            "kind",
            "currency",
            "institution_key",
            "full_account_number",
            "tracking_scope",
            "product_type",
            "matching_identities",
        }
        for raw in value["accounts"]:
            if type(raw) is not dict or set(raw) != keys or raw["currency"] != "USD":
                raise ValueError
            account = FinancialAccount(
                raw["id"],
                raw["name"],
                raw["kind"],
                raw["institution_key"],
                raw["full_account_number"],
                raw["tracking_scope"],
                raw["product_type"],
            )
            _validate_account(account)
            if account.institution_key is not None and account.institution_key not in institution_ids:
                raise ValueError
            if type(raw["matching_identities"]) is not list:
                raise ValueError
            identities = []
            for item in raw["matching_identities"]:
                if type(item) is not dict or set(item) != {"form", "value"}:
                    raise ValueError
                identity = AccountMatchingIdentity(item["form"], item["value"])
                _validate_identity(identity)
                identities.append(identity)
            identity_count += len(identities)
            if identity_count > MAX_IDENTITIES or len(set(identities)) != len(identities):
                raise ValueError
            if identities and (account.institution_key is None or account.product_type == "tangible_asset"):
                raise ValueError
            accounts.append(AccountSetupAccount(account, tuple(sorted(identities))))
        if len({item.account.id for item in accounts}) != len(accounts):
            raise ValueError
        from parsetrail.core.account_setup_continuity import decode, mapping

        links = decode(value["continuities"]) if value["version"] == 2 else ()
        if value["version"] == 2 and not links:
            raise ValueError
        document = AccountSetupDocument(
            tuple(institutions), tuple(sorted(accounts, key=lambda item: item.account.id)), links
        )
        mapping(document)
        return document
    except ProfileFormatError:
        raise
    except (UnicodeError, ValueError, TypeError, KeyError, RecursionError):
        raise _error() from None


def setup_bytes(document: AccountSetupDocument) -> bytes:
    """Canonical fixed-schema bytes; revalidation also rejects forged DTO fields."""
    if type(document) is not AccountSetupDocument:
        raise _error()
    value = {
        "format": FORMAT,
        "version": 2 if document.continuities else VERSION,
        "institutions": [{"id": item.id, "name": item.name} for item in document.institutions],
        "accounts": [
            {
                "id": item.account.id,
                "name": item.account.name,
                "kind": item.account.kind,
                "currency": "USD",
                "institution_key": item.account.institution_key,
                "full_account_number": item.account.full_account_number,
                "tracking_scope": item.account.tracking_scope,
                "product_type": item.account.product_type,
                "matching_identities": [
                    {"form": alias.form, "value": alias.value} for alias in item.matching_identities
                ],
            }
            for item in document.accounts
        ],
    }
    if document.continuities:
        from parsetrail.core.account_setup_continuity import encode

        value["continuities"] = encode(document.continuities)
    try:
        encoded = (json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")
        checked = parse_setup(encoded)
    except (AttributeError, TypeError, ValueError):
        raise _error() from None
    if checked != document:
        raise _error("account_setup_noncanonical_document")
    return encoded


def _alias_rows(store):
    return tuple(
        store.connection.execute(
            "SELECT a.key,m.identity_form,m.identity,i.key,m.kind,m.tracking_scope,m.product_type "
            "FROM AccountMatchingIdentities m LEFT JOIN Accounts a ON a.id=m.account_id "
            "LEFT JOIN Institutions i ON i.id=m.institution_id ORDER BY a.key,m.identity_form,m.identity"
        )
    )


def validate_matching_identities(store):
    """Admission/audit validates authored metadata without creating source locks."""
    accounts = {account.id: account for account in store.financial_accounts()}
    _validated_alias_rows(store, accounts)


def _validated_alias_rows(store, accounts):
    products = {item.id for item in ACCOUNT_PRODUCTS if item.id != "tangible_asset"}
    rows = _alias_rows(store)
    for account_id, form, value, institution, kind, scope, product in rows:
        try:
            _validate_identity(AccountMatchingIdentity(form, value))
            if (
                account_id not in accounts
                or type(institution) is not str
                or re.fullmatch(r"[a-z][a-z0-9_-]{2,79}", institution) is None
                or kind not in {"asset", "liability"}
                or scope not in {"account_total", "principal_component", "cash_component"}
                or product is not None
                and product not in products
            ):
                raise ValueError
            # Old contexts stay inactive after deliberate metadata edits; they
            # never acquire the new institution/product/scope automatically.
            if product is not None:
                from parsetrail.core.account_products import validate_product_type

                validate_product_type(product, kind, scope)
        except (ValueError, ProfileFormatError):
            raise _error("account_matching_identity_integrity") from None
    return rows


def matching_identities(store):
    """Current explicitly authored aliases, grouped by canonical public account."""
    return store._read_snapshot_cached("authored_account_matching_identities", lambda: _matching_identities(store))


def _matching_identities(store):
    from parsetrail.core.account_consolidation import identity_map

    accounts = {account.id: account for account in store.financial_accounts()}
    mapping = identity_map(store)
    result = {}
    for account_id, form, value, institution, kind, scope, product in _validated_alias_rows(store, accounts):
        target = mapping.get(account_id, account_id)
        account = accounts.get(target)
        if account is not None and (institution, kind, scope, product) == (
            account.institution_key,
            account.kind,
            account.tracking_scope,
            account.product_type,
        ):
            result.setdefault(target, set()).add(AccountMatchingIdentity(form, value))
    return MappingProxyType({key: tuple(sorted(values)) for key, values in result.items()})


def _export_aliases(store, accounts, *, physical=False):
    """Project existing configuration, never promote a generic CSV association."""
    from parsetrail.core.account_consolidation import identity_map

    mapping = {} if physical else identity_map(store)
    result = {key: set(value) for key, value in matching_identities(store).items()} if not physical else {}
    if physical:
        for key, form, value, institution, kind, scope, product in _validated_alias_rows(store, accounts):
            account = accounts[key]
            if (institution, kind, scope, product) == (
                account.institution_key,
                account.kind,
                account.tracking_scope,
                account.product_type,
            ):
                result.setdefault(key, set()).add(AccountMatchingIdentity(form, value))
    # Full numbers on consolidated member accounts are authored account metadata.
    for member in store.financial_accounts():
        target = mapping.get(member.id, member.id)
        account = accounts.get(target)
        if account is not None and member.full_account_number and member.institution_key == account.institution_key:
            alias = AccountMatchingIdentity("full", member.full_account_number)
            try:
                _validate_identity(alias)
            except ProfileFormatError:
                continue
            result.setdefault(target, set()).add(alias)
    # Retained PDF identities are exported only in their already-established
    # imported institution/product/parser context, not generic table context.
    for bound, form, value, institution, kind, scope, product in store.connection.execute(
        "SELECT a.key,b.source_identity_form,b.source_identity,i.key,a.kind,a.tracking_scope,a.product_type "
        "FROM SourceAccountBindings b JOIN Accounts a ON a.id=b.ledger_account_id "
        "LEFT JOIN Institutions i ON i.id=a.institution_id "
        "JOIN SourceExtractions x ON x.id=b.extraction_id "
        "JOIN Sources source ON source.id=x.source_id "
        "JOIN CurrentExtractions h ON h.source_id=x.source_id AND h.extraction_id=x.id "
        "JOIN SourceFacts f ON f.extraction_id=x.id "
        "JOIN SourceSections section ON section.extraction_id=x.id "
        "AND section.source_identity=b.source_identity AND section.source_identity_form=b.source_identity_form "
        "AND section.balance_scope=a.tracking_scope "
        "JOIN AccountImportOrigins origin ON origin.account_id=a.id "
        "JOIN SourceExtractions original ON original.id=origin.extraction_id "
        "WHERE source.suffix='.pdf' AND f.kind='statement' AND x.parser_id=original.parser_id "
        "AND origin.institution_id=a.institution_id AND origin.product_type IS a.product_type"
    ):
        target = mapping.get(bound, bound)
        account = accounts.get(target)
        if (
            account is None
            or account.institution_key is None
            or account.product_type == "tangible_asset"
            or (institution, kind, scope, product)
            != (account.institution_key, account.kind, account.tracking_scope, account.product_type)
        ):
            continue
        alias = AccountMatchingIdentity(form, value)
        try:
            _validate_identity(alias)
        except ProfileFormatError:
            # Export the actual authored account unchanged, without upgrading
            # an unsuitable printed label into an authoritative matching rule.
            continue
        result.setdefault(target, set()).add(alias)
    return result


def export_setup(store) -> bytes:
    with transaction_scope(store):
        validate_matching_identities(store)
        from parsetrail.core.account_setup_continuity import current_links

        links = current_links(store)
        accounts = {
            account.id: account
            for account in (store.financial_accounts() if links else store.active_financial_accounts())
        }
        aliases = _export_aliases(store, accounts, physical=bool(links))
        document = AccountSetupDocument(
            tuple(sorted(store.institutions(), key=lambda item: (item.name.casefold(), item.id))),
            tuple(
                AccountSetupAccount(account, tuple(sorted(aliases.get(key, ()))))
                for key, account in sorted(accounts.items())
            ),
            links,
        )
        return setup_bytes(document)


def _basis(store):
    from parsetrail.core.import_accounts import _profile_identity

    values = ["account-setup-1", store.profile_identity(), _profile_identity(store), store.profile_revision()]
    return hashlib.sha256(json.dumps(values, separators=(",", ":")).encode()).hexdigest()


def _masked(account):
    number = account.full_account_number
    return "Not supplied" if number is None else "•••• " + number[-4:]


def _preview(store, document):
    from parsetrail.core.account_setup_continuity import mapping

    configured_mapping = mapping(document)
    existing = {account.id: account for account in store.financial_accounts()}
    occupied_keys = dict(store.connection.execute("SELECT key,role FROM Accounts"))
    canonical = {account.id for account in store.active_financial_accounts()}
    registered = {item.id: item for item in store.institutions()}
    institution_conflicts = set()
    conflict_keys = set()
    for institution in document.institutions:
        try:
            merge_institutions(registered.values(), (institution,))
        except ValueError as exc:
            institution_conflicts.add(f"{institution.name}: {exc}")
            conflict_keys.add(institution.id)
    current_aliases = matching_identities(store)
    stored_aliases = {
        (account, form, value): (institution, kind, scope, product)
        for account, form, value, institution, kind, scope, product in _alias_rows(store)
    }
    entries = []
    imported_numbers = {}
    for item in document.accounts:
        account = item.account
        context = (account.institution_key, account.kind, account.tracking_scope, account.product_type)
        numbers = {alias.value for alias in item.matching_identities if alias.form == "full"}
        if account.full_account_number is not None:
            numbers.add(account.full_account_number)
        for number in numbers:
            imported_numbers.setdefault((context, number), set()).add(account.id)
    for item in document.accounts:
        account, reasons = item.account, []
        context = (account.institution_key, account.kind, account.tracking_scope, account.product_type)
        previous = existing.get(account.id)
        if account.id in occupied_keys and previous is None:
            reasons.append("Account key already belongs to a nonfinancial account")
        if account.institution_key in conflict_keys:
            reasons.append("Institution conflicts with existing account setup")
        if previous is not None and previous != account:
            reasons.append(
                "Account key already exists with different metadata; existing account will not be overwritten"
            )
        if (
            previous is not None
            and account.id not in canonical
            and (not document.continuities or configured_mapping[account.id] != store.canonical_account_id(account.id))
        ):
            reasons.append("Account key belongs to an absorbed account")
        additions = tuple(
            alias
            for alias in item.matching_identities
            if (
                stored_aliases.get((account.id, alias.form, alias.value)) != context
                if document.continuities
                else alias not in current_aliases.get(account.id, ())
            )
        )
        for alias in additions:
            previous_context = stored_aliases.get((account.id, alias.form, alias.value))
            if previous_context is not None and previous_context != (
                account.institution_key,
                account.kind,
                account.tracking_scope,
                account.product_type,
            ):
                reasons.append("A matching identity was authored under a different account context")
        # Distinct public keys with the same compatible full identity are a
        # conflict, not an implicit duplicate account or nickname-based merge.
        incoming_numbers = {alias.value for alias in item.matching_identities if alias.form == "full"}
        if account.full_account_number is not None:
            incoming_numbers.add(account.full_account_number)
        context = (account.institution_key, account.kind, account.tracking_scope, account.product_type)
        if account.institution_key is not None and any(
            len({configured_mapping[key] for key in imported_numbers[(context, number)]}) > 1
            for number in incoming_numbers
        ):
            reasons.append("File assigns the same full account identity to different account keys")
        for other in existing.values():
            if (
                other.id == account.id
                or other.id not in canonical
                or (
                    document.continuities
                    and other.id in configured_mapping
                    and configured_mapping[other.id] == configured_mapping[account.id]
                )
            ):
                continue
            if account.institution_key is None:
                continue
            if (other.institution_key, other.kind, other.tracking_scope, other.product_type) != (
                account.institution_key,
                account.kind,
                account.tracking_scope,
                account.product_type,
            ):
                continue
            other_numbers = {alias.value for alias in current_aliases.get(other.id, ()) if alias.form == "full"}
            if other.full_account_number is not None:
                other_numbers.add(other.full_account_number)
            if incoming_numbers & other_numbers:
                reasons.append("Matching account identity already belongs to a different account key")
                break
        status = "conflict" if reasons else "add" if previous is None or additions else "already_present"
        if status == "add" and previous is not None:
            reasons.append("Only new matching identities will be added; account metadata stays unchanged")
        entries.append(
            AccountSetupPreviewAccount(
                account,
                item.matching_identities,
                status,
                tuple(dict.fromkeys(reasons)),
                _masked(account),
                previous,
                additions,
            )
        )
    if document.continuities:
        from dataclasses import replace

        from parsetrail.core.account_setup_continuity import link_conflicts

        conflicts = link_conflicts(store, document)
        for entry in entries:
            if entry.status == "conflict":
                conflicts.setdefault(configured_mapping[entry.account.id], []).append(
                    "A linked account has conflicting metadata; the whole continuity group must be skipped"
                )
        entries = [
            replace(
                entry,
                status="conflict",
                reasons=tuple(dict.fromkeys(entry.reasons + tuple(conflicts[configured_mapping[entry.account.id]]))),
            )
            if configured_mapping[entry.account.id] in conflicts
            else entry
            for entry in entries
        ]
    encoded = setup_bytes(document)
    return AccountSetupPreview(
        document,
        document.institutions,
        tuple(entries),
        hashlib.sha256(encoded).hexdigest(),
        _basis(store),
        store.profile_identity(),
        tuple(sorted(institution_conflicts)),
    )


def preview_setup_import(store, content: bytes) -> AccountSetupPreview:
    document = parse_setup(content)
    with transaction_scope(store):
        validate_matching_identities(store)
        return _preview(store, document)


def apply_setup_import(
    store, preview: AccountSetupPreview, *, skip_account_ids=(), confirm_continuities=False
) -> AccountSetupImportResult:
    if type(preview) is not AccountSetupPreview or type(skip_account_ids) is not tuple:
        raise _error("account_setup_preview_invalid")
    if any(type(value) is not str for value in skip_account_ids) or len(set(skip_account_ids)) != len(skip_account_ids):
        raise _error("account_setup_skip_invalid")
    if type(confirm_continuities) is not bool or preview.document.continuities and not confirm_continuities:
        raise _error("account_setup_continuity_confirmation_required")
    store._require_writable()
    with transaction_scope(store, write=True):
        fresh = _preview(store, parse_setup(setup_bytes(preview.document)))
        if fresh != preview:
            raise _error("account_setup_changed")
        incoming = {item.account.id for item in fresh.accounts}
        if not set(skip_account_ids) <= incoming:
            raise _error("account_setup_skip_invalid")
        selected = tuple(item for item in fresh.accounts if item.account.id not in skip_account_ids)
        if fresh.document.continuities:
            from parsetrail.core.account_setup_continuity import mapping

            groups = mapping(fresh.document)
            skipped_groups = {groups[key] for key in skip_account_ids}
            if any(groups[item.account.id] in skipped_groups for item in selected):
                raise _error("account_setup_continuity_skip_group")
        if any(item.status == "conflict" for item in selected):
            raise _error("account_setup_conflicts")
        registered = {item.id: item for item in store.institutions()}
        needed = {item.account.institution_key for item in selected if item.account.institution_key is not None}
        # Unreferenced institutions are harmless metadata, but conflicting ones
        # are never imported implicitly by skipping their associated accounts.
        institutions = tuple(item for item in fresh.institutions if item.id not in registered and item.id in needed)
        merge_institutions(registered.values(), institutions)
        store.connection.executemany(
            "INSERT INTO Institutions(key,name) VALUES (?,?)", ((item.id, item.name) for item in institutions)
        )
        added = []
        for item in selected:
            if item.existing_account is None:
                store.add_financial_account(item.account)
                added.append(item.account.id)
        account_ids = dict(store.connection.execute("SELECT key,id FROM Accounts WHERE role='financial'"))
        institution_ids = dict(store.connection.execute("SELECT key,id FROM Institutions"))
        aliases = [
            (
                account_ids[item.account.id],
                alias.form,
                alias.value,
                institution_ids[item.account.institution_key],
                item.account.kind,
                item.account.tracking_scope,
                item.account.product_type,
            )
            for item in selected
            for alias in item.matching_identity_additions
        ]
        store.connection.executemany(
            "INSERT INTO AccountMatchingIdentities(account_id,identity_form,identity,institution_id,kind,tracking_scope,product_type) "
            "VALUES (?,?,?,?,?,?,?)",
            aliases,
        )
        validate_matching_identities(store)
        if fresh.document.continuities:
            from parsetrail.core.account_setup_continuity import apply_links

            apply_links(store, fresh.document, set(skip_account_ids))
        return AccountSetupImportResult(
            tuple(added),
            tuple(item.account.id for item in selected if item.status == "already_present"),
            tuple(item.account.id for item in fresh.accounts if item.account.id in skip_account_ids),
            len(aliases),
            tuple(item.id for item in institutions),
        )

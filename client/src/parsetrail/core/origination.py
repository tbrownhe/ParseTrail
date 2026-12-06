"""Exact borrowing, optional financed asset allocation and independent value estimates."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import ClassVar

from parsetrail.core import financial_bindings as financial_bindings
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.ledger import Allocation, JournalEntry, Observation, Posting, validate_entry
from parsetrail.core.loan_payments import CLEARING, digest
from parsetrail.core.preferences import Preferences
from parsetrail.core.resolution import error, now, reason_text
from parsetrail.core.settlements import TransferMovement
from parsetrail.core.source_facts import read_source_facts, read_source_headers, read_source_observations
from parsetrail.core.storage_ids import digest_bytes, entity_ids, observation_ids
from parsetrail.core.storage_journals import read_source_uses
from parsetrail.core.transactions import require_transaction_start, transaction_scope

MOHELA_PARSERS = frozenset({"mohela_account_history_export", "mohela_detailed_export"})
ORIGINATION_PARSERS = frozenset({"pdf_capitaloneauto_202402", *MOHELA_PARSERS})


@dataclass(frozen=True)
class TangibleAssetValue:
    revision_id: int
    account_id: str
    account_name: str
    value_date: date
    amount_minor: int
    estimated_minor: int | None
    as_of: date
    annual_rate_basis_points: int | None
    reason: str
    version: str


@dataclass(frozen=True)
class OriginationRow:
    row_id: str
    source_sha256: str
    account_id: str | None
    account_name: str | None
    activity_date: str | None
    principal_minor: int | None
    status: str
    blockers: tuple[str, ...]
    event_id: str | None = None


@dataclass(frozen=True)
class OriginationSnapshot:
    rows: tuple[OriginationRow, ...]
    basis_sha256: str
    events: tuple
    bank_movements: tuple = ()
    candidates_prepared: bool = True


@dataclass(frozen=True)
class OriginationPreview:
    __command_optional_defaults__: ClassVar = (("destination_reference", None),)
    row_id: str
    source_sha256: str
    account_id: str
    destination_account_id: str | None
    acquisition_value_minor: int | None
    acquisition_date: date | None
    bank_downpayment_row_id: str | None
    principal_minor: int
    entries: tuple[JournalEntry, ...]
    reason: str
    basis_sha256: str
    preferences: object
    proof: str
    preview_sha256: str
    profile_sha256: str
    mode: str = "acquisition"
    destination_reference: str | None = None


@dataclass(frozen=True)
class OriginationEvent:
    __command_optional_defaults__: ClassVar = (("destination_reference", None), ("withdrawal_reason", None))
    event_id: str
    row_id: str
    source_sha256: str
    account_id: str
    destination_account_id: str | None
    acquisition_value_minor: int | None
    acquisition_date: date | None
    principal_minor: int
    entry_keys: tuple[str, ...]
    reason: str
    version: str
    status: str
    bank_downpayment_row_id: str | None = None
    mode: str = "acquisition"
    effective_date: date | None = None
    date_provenance: str = "assumed"
    destination_reference: str | None = None
    withdrawal_reason: str | None = None

    @property
    def tangible_allocation_date(self):
        return self.acquisition_date if self.mode == "funding" else None

    @property
    def total_acquisition_cost_minor(self):
        return self.acquisition_value_minor if self.mode == "acquisition" else None


def _tangible(store, account_id):
    if type(account_id) is not str:
        raise error("origination_tangible_destination_required")
    account = store.connection.execute(
        "SELECT name,kind,role,tracking_scope,product_type FROM Accounts WHERE key=?", (account_id,)
    ).fetchone()
    if account is None or account[1:] != ("asset", "financial", "account_total", "tangible_asset"):
        raise error("origination_tangible_destination_required")
    return account[0]


def _destination(store, account_id, source_account_id):
    if account_id is None:
        return None
    if type(account_id) is not str:
        raise error("origination_destination_unsupported")
    account = store.connection.execute(
        "SELECT kind,role,tracking_scope,product_type FROM Accounts WHERE key=?", (account_id,)
    ).fetchone()
    if (
        account is None
        or account_id == source_account_id
        or account[1] != "financial"
        or account[0] not in {"asset", "liability"}
        or (
            account[2] not in {"account_total", "cash_component"}
            and not (account[0] == "liability" and account[2] == "principal_component")
        )
    ):
        raise error("origination_destination_unsupported")
    return account


def _expense_category(store, account_id):
    if type(account_id) is not str or store.connection.execute(
        "SELECT kind,role,currency FROM Accounts WHERE key=?", (account_id,)
    ).fetchone() != ("expense", "category", "USD"):
        raise error("origination_expense_category_required")


def _destination_reference(value):
    if type(value) is not str or not 0 < len(value.strip()) <= 500:
        raise error("origination_destination_reference_required")
    return value.strip()


def _bank_destination(store, account_id, source_account_id):
    destination = _destination(store, account_id, source_account_id)
    if (
        destination is None
        or destination[0] != "asset"
        or destination[2] not in {"account_total", "cash_component"}
        or destination[3] in {"tangible_asset", "investment"}
    ):
        raise error("origination_bank_destination_required")
    return destination


def _validate_manifest(store, data, principal):
    expected = {
        "proof",
        "destination_account_id",
        "acquisition_value_minor",
        "acquisition_date",
        "bank",
        "mode",
    }
    if type(data) is dict and data.get("mode") == "expense":
        expected.add("destination_reference")
    if type(data) is dict and "resolution_rule" in data:
        expected.add("resolution_rule")
    if type(data) is not dict or set(data) != expected:
        raise ValueError("origination_manifest_shape")
    if type(data["proof"]) is not dict or type(data["proof"].get("account_id")) is not str:
        raise ValueError("origination_manifest_proof")
    mohela = data["proof"].get("parser_id") in MOHELA_PARSERS
    guided = "resolution_rule" in data
    if guided and (
        data["resolution_rule"] != "guided-mohela-1"
        or not mohela
        or data["mode"] != "funding"
        or any(
            data[name] is not None
            for name in ("destination_account_id", "acquisition_value_minor", "acquisition_date", "bank")
        )
    ):
        raise ValueError("origination_guided_funding_invalid")
    if data["mode"] == "expense":
        if (
            not mohela
            or any(data[name] is not None for name in ("acquisition_value_minor", "acquisition_date", "bank"))
            or _destination_reference(data["destination_reference"]) != data["destination_reference"]
        ):
            raise ValueError("origination_expense_invalid")
        _expense_category(store, data["destination_account_id"])
        return
    if mohela and data["mode"] != "funding":
        raise ValueError("origination_mode_invalid")
    destination = _destination(store, data["destination_account_id"], data["proof"]["account_id"])
    if data["mode"] == "funding":
        if mohela and not guided:
            _bank_destination(store, data["destination_account_id"], data["proof"]["account_id"])
        if data["acquisition_value_minor"] is not None or data["bank"] is not None:
            raise ValueError("origination_funding_has_acquisition")
        if destination is not None and destination[3] == "tangible_asset":
            _tangible(store, data["destination_account_id"])
            if date.fromisoformat(data["acquisition_date"]).isoformat() != data["acquisition_date"]:
                raise ValueError("origination_allocation_date_invalid")
        elif data["acquisition_date"] is not None:
            raise ValueError("origination_unconfirmed_allocation")
        return
    if data["mode"] != "acquisition":
        raise ValueError("origination_mode_invalid")
    _tangible(store, data["destination_account_id"])
    value = data["acquisition_value_minor"]
    bank = TransferMovement(**data["bank"]) if data["bank"] is not None else None
    if (
        type(value) is not int
        or not principal <= value < 2**63
        or (value == principal and bank is not None)
        or (value > principal and (bank is None or bank.amount_minor != principal - value))
        or (bank is not None and (bank.account_kind != "asset" or not bank.date_allowed))
        or date.fromisoformat(data["acquisition_date"]).isoformat() != data["acquisition_date"]
    ):
        raise ValueError("origination_acquisition_invalid")


def _value_request(store, account_id, value_date, amount_minor, annual_rate_basis_points, reason):
    reason = reason_text(reason)
    _tangible(store, account_id)
    return _value_request_values(value_date, amount_minor, annual_rate_basis_points, reason)


def _value_request_values(value_date, amount_minor, annual_rate_basis_points, reason):
    """Validate an independent value, including before its new account is saved."""
    reason = reason_text(reason)
    if (
        type(value_date) is not date
        or type(amount_minor) is not int
        or not 0 <= amount_minor < 2**63
        or (
            annual_rate_basis_points is not None
            and (type(annual_rate_basis_points) is not int or not -10000 <= annual_rate_basis_points <= 100000)
        )
    ):
        raise error("tangible_asset_value_invalid")
    return reason


def value_history(store):
    result = []
    tangible = {
        key
        for key, kind, role, scope, product in store.connection.execute(
            "SELECT key,kind,role,tracking_scope,product_type FROM Accounts "
            "WHERE id IN (SELECT account_id FROM TangibleAssetValues)"
        )
        if (kind, role, scope, product) == ("asset", "financial", "account_total", "tangible_asset")
    }
    for saved in store.connection.execute(
        "SELECT v.revision_id,a.key,v.value_date,v.amount_minor,v.annual_rate_basis_points,v.reason,lower(hex(v.record_sha256)),v.created_at FROM TangibleAssetValues v JOIN Accounts a ON a.id=v.account_id ORDER BY v.revision_id"
    ):
        number, account, day, amount, rate, reason, checksum, created = saved
        try:
            point_date = date.fromisoformat(day)
            if type(account) is not str or account not in tangible:
                raise ValueError
            _value_request_values(point_date, amount, rate, reason)
            if type(number) is not int or number <= 0 or checksum != digest([*saved[:-2], created]):
                raise ValueError
        except (ValueError, TypeError):
            raise error("tangible_asset_value_integrity") from None
        result.append(saved)
    return tuple(result)


def project_tangible_value(amount_minor, annual_rate_basis_points, value_date, as_of):
    """Project an admitted independent point; ownership is the caller's separate scope."""
    if as_of < value_date:
        return None
    if as_of == value_date:
        return amount_minor
    if annual_rate_basis_points is None:
        return None
    with localcontext() as ctx:
        ctx.prec = 40
        fraction = Decimal(10000 + annual_rate_basis_points) / Decimal(10000)
        elapsed = Decimal((as_of - value_date).days) / Decimal("365.2425")
        estimate = Decimal(amount_minor) * (fraction**elapsed)
        return int(estimate.quantize(Decimal(1), rounding=ROUND_HALF_UP)) if estimate < 2**63 else None


def values(store, *, as_of=None):
    target = date.today() if as_of is None else as_of
    if type(target) is not date:
        raise error("tangible_asset_value_date_invalid")
    from parsetrail.core.asset_dispositions import eligible_value_revisions, holding_allowed

    excluded = eligible_value_revisions(store)
    latest = {}
    from parsetrail.core.asset_values import active_value_history

    for saved in active_value_history(store):
        number, account, day, amount, rate, reason, version, created = saved
        if number in excluded or not holding_allowed(store, account, target):
            continue
        if day <= target.isoformat() and (
            account not in latest or (day, number) > (latest[account][2], latest[account][0])
        ):
            latest[account] = saved
    result = []
    for saved in latest.values():
        number, account, day, amount, rate, reason, version, _created = saved
        point_date = date.fromisoformat(day)
        projected = project_tangible_value(amount, rate, point_date, target)
        result.append(
            TangibleAssetValue(
                number, account, _tangible(store, account), point_date, amount, projected, target, rate, reason, version
            )
        )
    return tuple(sorted(result, key=lambda item: (item.account_name, item.account_id)))


def set_value(
    store, account_id, *, value_date, amount_minor, annual_rate_basis_points=None, reason, expected_basis_sha256=None
):
    from parsetrail.core.asset_dispositions import dispositions

    if not getattr(store, "_asset_event_mutating", False):
        disposition = dispositions(store).get(account_id)
        if disposition is not None and value_date >= disposition.effective_date:
            raise error("asset_disposition_requires_reconsideration")
    reason = _value_request(store, account_id, value_date, amount_minor, annual_rate_basis_points, reason)
    store._require_writable()
    with store._atomic_write("tangible_asset_value"):
        from parsetrail.core.asset_dispositions import eligible_value_revisions
        from parsetrail.core.asset_values import active_value_history

        excluded = eligible_value_revisions(store)
        history = tuple(row for row in active_value_history(store) if row[0] not in excluded)
        if expected_basis_sha256 is not None:
            store._require_source_interpretation_basis(expected_basis_sha256, required=True)
        latest = next((r for r in reversed(history) if r[1:3] == (account_id, value_date.isoformat())), None)
        if latest is None or latest[1:6] != (
            account_id,
            value_date.isoformat(),
            amount_minor,
            annual_rate_basis_points,
            reason,
        ):
            number = store.connection.execute(
                "SELECT COALESCE(MAX(revision_id),0)+1 FROM TangibleAssetValues"
            ).fetchone()[0]
            created = now(store)
            record = (number, account_id, value_date.isoformat(), amount_minor, annual_rate_basis_points, reason)
            store.connection.execute(
                "INSERT INTO TangibleAssetValues VALUES (?,?,?,?,?,?,?,?)",
                (
                    number,
                    entity_ids(store.connection, "account", (account_id,))[account_id],
                    *record[2:],
                    digest_bytes(digest([*record, created])),
                    created,
                ),
            )
        else:
            number = latest[0]
        from parsetrail.core.asset_acquisitions import acknowledge_value

        acknowledge_value(store, number)
        return next(value for value in values(store, as_of=value_date) if value.account_id == account_id)


def create_asset(store, account, *, value_date, amount_minor, annual_rate_basis_points=None, reason):
    store._require_writable()
    if account.product_type != "tangible_asset" or account.kind != "asset" or account.tracking_scope != "account_total":
        raise error("origination_tangible_destination_required")
    with store._atomic_write("create_tangible_asset"):
        store.add_financial_account(account)
        return set_value(
            store,
            account.id,
            value_date=value_date,
            amount_minor=amount_minor,
            annual_rate_basis_points=annual_rate_basis_points,
            reason=reason,
        )


def _source_proof_context(store, source_sha256=None):
    sources = source_sha256
    if sources is None:
        sources = tuple(
            source
            for (source,) in store.connection.execute(
                "SELECT lower(hex(s.sha256)) FROM Sources s "
                "JOIN CurrentExtractions h ON h.source_id=s.id "
                "JOIN SourceExtractions x ON x.id=h.extraction_id "
                "WHERE x.parser_id IN ('pdf_capitaloneauto_202402','mohela_account_history_export',"
                "'mohela_detailed_export') ORDER BY s.sha256"
            )
        )
    headers = (
        read_source_headers(store.connection, _source_sha256s=sources)
        if source_sha256 is None
        else (read_source_facts(store.connection, source_sha256),)
    )
    bindings = store.current_account_bindings() if source_sha256 is None else store.account_bindings(source_sha256)
    return (
        {header.source_sha256: header for header in headers},
        {row.row_id: row for row in read_source_observations(store.connection, sources)},
        {binding.row_id: binding.ledger_account_id for binding in bindings},
        {
            account: (kind, role, scope)
            for account, kind, role, scope in store.connection.execute(
                "SELECT key,kind,role,tracking_scope FROM Accounts"
            )
        },
    )


def _source_proof(store, row_id, *, account_id=None, active=True, _context=None):
    if _context is None:
        reference = decode_source_allocation(row_id)
        _context = _source_proof_context(store, reference.source_sha256)
    headers, rows, bindings, accounts = _context
    row = rows.get(row_id)
    if row is None:
        raise error("origination_source_unavailable")
    facts = headers[row.source_sha256]
    binding = bindings.get(row_id)
    account = binding if account_id is None else account_id
    parts = {} if row is None else {part.role: part.amount for part in row.components}
    capital = facts.parser_id == "pdf_capitaloneauto_202402"
    mohela = facts.parser_id in MOHELA_PARSERS
    if (
        not (capital or mohela)
        or row is None
        or (row.description.text or "").casefold() != ("amount financed" if capital else "disbursement")
        or row.row_role != "activity"
        or row.date_role != "activity_date"
        or row.date.provenance != "observed"
        or row.amount.provenance != "observed"
        or type(row.amount.minor) is not int
        or row.amount.minor <= 0
        or len(parts) != len(row.components)
        or set(parts) != ({"principal"} if capital else {"principal", "interest", "fee"})
        or any(part.provenance != "observed" for part in parts.values())
        or parts["principal"].minor != row.amount.minor
        or (mohela and any(parts[name].minor != 0 for name in ("interest", "fee")))
        or accounts.get(account) != ("liability", "financial", "principal_component")
        or (active and binding != account)
    ):
        raise error("origination_source_or_account_unsupported")
    proof = {
        "source_sha256": row.source_sha256,
        "parser_id": facts.parser_id,
        "account_id": account,
        "row_id": row.row_id,
        "section_id": row.section_id,
        "evidence_sha256": facts.evidence_sha256,
        "activity_date": row.date.iso,
        "principal_minor": row.amount.minor,
    }
    return proof, row


def _entries(data, event_id, reason):
    if data.get("mode") == "bank_funding":
        from parsetrail.core.loan_setup import entries

        return entries(data, event_id, reason)
    if data.get("mode") == "expense":
        principal = data["proof"]["principal_minor"]
        return (
            JournalEntry(
                event_id + ":financing",
                event_id,
                date.fromisoformat(data["proof"]["activity_date"]),
                "Reviewed loan disbursement paid directly for an expense",
                (
                    Posting(data["proof"]["account_id"], -principal),
                    Posting(data["destination_account_id"], principal),
                ),
                origin="manual",
                reviewed=True,
                reason=reason,
            ),
        )
    principal, value = data["proof"]["principal_minor"], data["acquisition_value_minor"]
    result = [
        JournalEntry(
            event_id + ":financing",
            event_id,
            date.fromisoformat(data["proof"]["activity_date"]),
            "Reviewed loan origination financing",
            (Posting(data["proof"]["account_id"], -principal), Posting(CLEARING, principal)),
            origin="manual",
            reviewed=True,
            reason=reason,
        ),
    ]
    if data["mode"] == "acquisition" or data["acquisition_date"] is not None:
        result.append(
            JournalEntry(
                event_id + ":asset",
                event_id,
                date.fromisoformat(data["acquisition_date"]),
                "Reviewed asset acquisition"
                if data["mode"] == "acquisition"
                else "Confirmed financed asset allocation",
                (
                    Posting(data["destination_account_id"], value if value is not None else principal),
                    Posting(CLEARING, -(value if value is not None else principal)),
                ),
                origin="manual",
                reviewed=True,
                reason=reason,
            )
        )
    if data["bank"] is not None:
        bank = TransferMovement(**data["bank"])
        result.append(
            JournalEntry(
                event_id + ":downpayment",
                event_id,
                date.fromisoformat(bank.posting_date),
                "Reviewed acquisition down payment",
                (
                    Posting(bank.account_id, bank.amount_minor, (Allocation(bank.row_id, bank.amount_minor),)),
                    Posting(CLEARING, -bank.amount_minor),
                ),
                reviewed=True,
                reason=reason,
            )
        )
    return tuple(result)


def stored_actions(store):
    return tuple(
        store.connection.execute(
            "SELECT a.action_id,e.key,a.expected_version,a.reason,a.request_basis,lower(hex(a.record_sha256)),a.created_at "
            "FROM LoanOriginationActions a JOIN LoanOriginationEvents e ON e.event_id=a.event_id ORDER BY a.action_id"
        )
    )


def stored_events(store):
    records = []
    for saved in store.connection.execute(
        "SELECT e.key," + financial_bindings.REFERENCE_SQL + ",lower(hex(context_source.sha256)),a.key,d.key,"
        "CASE WHEN bo.row_id IS NULL THEN NULL ELSE 'source:v1:'||lower(hex(bs.sha256))||':'||lower(hex(bx.canonical_sha256))||':'||lower(hex(bn.logical_id)) END,"
        "e.manifest,e.entry_versions,e.reason,e.request_basis,lower(hex(e.record_sha256)),e.created_at,lower(hex(context.canonical_sha256)) "
        "FROM LoanOriginationEvents e JOIN SourceObservations o ON o.row_id=e.row_id "
        "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN SourceExtractions context ON context.id=e.extraction_id JOIN Sources context_source ON context_source.id=context.source_id "
        "JOIN Accounts a ON a.id=e.account_id LEFT JOIN Accounts d ON d.id=e.destination_account_id "
        "LEFT JOIN SourceObservations bo ON bo.row_id=e.bank_row_id LEFT JOIN SourceFactNodes bn ON bn.node_id=bo.row_id "
        "LEFT JOIN SourceExtractions bx ON bx.id=bo.extraction_id LEFT JOIN Sources bs ON bs.id=bx.source_id ORDER BY e.created_at,e.event_id"
    ):
        record, context_fingerprint = saved[:-1], saved[-1]
        try:
            matches_context = json.loads(record[6])["proof"]["evidence_sha256"] == context_fingerprint
        except (KeyError, TypeError, ValueError):
            matches_context = False
        if not matches_context:
            raise error("origination_history_integrity")
        records.append(record)
    return tuple(records)


def _insert_event_record(store, record, created):
    """Store logical proof/context separately from its integer relationships."""
    event, row, source, account, destination, bank_row, manifest, versions, reason, basis = record
    if not store.connection.in_transaction:
        raise error("origination_requires_transaction")
    context = read_source_facts(store.connection, source)
    data = json.loads(manifest)
    if data["proof"]["evidence_sha256"] != context.evidence_sha256:
        raise error("origination_source_changed")
    reference = decode_source_allocation(row)
    if data.get("mode") != "bank_funding" and (
        reference.source_sha256 != source or reference.extraction_sha256 != context.evidence_sha256
    ):
        raise error("origination_source_changed")
    references = {value: decode_source_allocation(value) for value in (row, bank_row) if value is not None}
    nodes = observation_ids(store.connection, references.values())
    accounts = entity_ids(store.connection, "account", (key for key in (account, destination) if key is not None))
    physical_event = store.connection.execute(
        "INSERT INTO LoanOriginationEvents(key,row_id,extraction_id,account_id,destination_account_id,bank_row_id,"
        "manifest,entry_versions,reason,request_basis,record_sha256,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
        "RETURNING event_id",
        (
            event,
            nodes[references[row]],
            context.extraction_id,
            accounts[account],
            accounts[destination] if destination is not None else None,
            nodes[references[bank_row]] if bank_row is not None else None,
            manifest,
            versions,
            reason,
            basis,
            digest_bytes(digest([*record, created])),
            created,
        ),
    ).fetchone()[0]
    from parsetrail.core.storage_event_sides import materialize_origination_event

    materialize_origination_event(store.connection, physical_event)
    from parsetrail.core.asset_acquisitions import backfill_financed

    backfill_financed(store)
    return physical_event


def stored_source_uses(store):
    return tuple(
        store.connection.execute(
            "SELECT e.key,j.key,"
            + financial_bindings.REFERENCE_SQL
            + ",u.amount_minor FROM LoanOriginationSourceUses u "
            "JOIN LoanOriginationEvents e ON e.event_id=u.event_id JOIN JournalEntries j ON j.entry_id=u.entry_id "
            "JOIN SourceObservations o ON o.row_id=u.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
            "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id"
        )
    )


def history(store):
    if not store.connection.in_transaction:
        with transaction_scope(store):
            return history(store)
    return store._read_snapshot_cached("validated_origination_history", lambda: _history(store))


def _history(store):
    from parsetrail.core.journal_reads import selected_journal_entries

    # All origination history is still verified, including off-period and
    # retired events. Only unrelated monetary detail is omitted.
    keys = tuple(
        key
        for (key,) in store.connection.execute(
            "SELECT j.key FROM JournalEntryFacts f JOIN JournalEntries j ON j.entry_id=f.entry_id JOIN JournalEvents ev ON ev.event_id=f.event_id WHERE ev.key IN (SELECT key FROM LoanOriginationEvents)"
        )
    )
    entries_by_key = selected_journal_entries(store, keys)
    from parsetrail.core.profile_store import _journal_payload

    actions = {}
    for saved in stored_actions(store):
        number, event, version, reason, basis, checksum, created = saved
        if (
            number <= 0
            or reason != reason_text(reason)
            or checksum != digest([*saved[:-2], created])
            or event in actions
        ):
            raise error("origination_history_integrity")
        actions[event] = saved
    inactive = store._inactive_journal_keys()
    result, expected_uses, expected_keys, active_rows = [], set(), set(), set()
    receipt_legs = None
    proof_contexts = {}
    setup_context = None
    for saved in stored_events(store):
        (
            event_id,
            row_id,
            source,
            account,
            destination,
            bank_row,
            manifest,
            versions,
            reason,
            basis,
            version,
            created,
        ) = saved
        try:
            data = json.loads(manifest)
            active = event_id not in actions
            if data.get("mode") == "bank_funding":
                from parsetrail.core.loan_setup import _setup_proof_context, validate_saved
                from parsetrail.core.resolution import transfer_legs

                if receipt_legs is None:
                    receipt_legs = transfer_legs(store)
                if setup_context is None:
                    setup_context = _setup_proof_context(store)
                event = validate_saved(store, saved, active=active, receipt_legs=receipt_legs, _context=setup_context)
                if active:
                    if row_id in active_rows or any(
                        other.status == "active" and other.account_id == account for other in result
                    ):
                        raise ValueError
                    active_rows.add(row_id)
                elif actions[event_id][2] != version:
                    raise ValueError
                if not active and any(
                    store.connection.execute(
                        "SELECT reason FROM JournalRetirements WHERE original_id=(SELECT entry_id FROM JournalEntries WHERE key=?)",
                        (key,),
                    ).fetchone()
                    != (actions[event_id][3],)
                    for key in event.entry_keys
                ):
                    raise ValueError
                expected_keys.update(event.entry_keys)
                result.append(event)
                continue
            # A saved event must prove its own claimed source. Unrelated imports
            # cannot contribute rows to that proof; keep contexts local to this
            # history read, including withdrawn events from the same source.
            if source not in proof_contexts:
                proof_contexts[source] = _source_proof_context(store, source)
            proof, row = _source_proof(
                store, row_id, account_id=account, active=active, _context=proof_contexts[source]
            )
            _validate_manifest(store, data, row.amount.minor)
            bank = TransferMovement(**data["bank"]) if data["bank"] is not None else None
            if (
                proof != data["proof"]
                or destination != data["destination_account_id"]
                or source != proof["source_sha256"]
                or bank_row != (bank.row_id if bank else None)
                or (
                    bank is not None
                    and (bank.account_kind != "asset" or not bank.date_allowed or bank.account_id == destination)
                )
                or event_id != "review:origination:" + digest([manifest, basis, reason])
                or reason != reason_text(reason)
                or version != digest([*saved[:-2], created])
            ):
                raise ValueError
            if bank:
                store._validate_transfer_movements_source((bank,))
                if (
                    active
                    and next(
                        (
                            b.ledger_account_id
                            for b in store.account_bindings(bank.source_sha256)
                            if b.row_id == bank.row_id
                        ),
                        None,
                    )
                    != bank.account_id
                ):
                    raise ValueError
            entries = _entries(data, event_id, reason)
            actual_versions = json.dumps(
                [[entry.key, digest(_journal_payload(entry))] for entry in entries], separators=(",", ":")
            )
            if versions != actual_versions:
                raise ValueError
            observations = (
                {}
                if bank is None
                else {
                    bank.row_id: Observation(
                        bank.row_id, bank.account_id, bank.amount_minor, date.fromisoformat(bank.posting_date)
                    )
                }
            )
            for entry in entries:
                validate_entry(entry, store._ledger_accounts(), observations, {})
                allocations = [
                    (a.observation_id, a.amount_minor) for posting in entry.postings for a in posting.allocations
                ]
                if (
                    entries_by_key.get(entry.key) != entry
                    or [
                        (reference, amount)
                        for _key, reference, amount in read_source_uses(store.connection, entry_keys=(entry.key,))
                    ]
                    != allocations
                    or (entry.key in inactive) == active
                ):
                    raise ValueError
                expected_keys.add(entry.key)
                if not active and store.connection.execute(
                    "SELECT reason FROM JournalRetirements WHERE original_id=(SELECT entry_id FROM JournalEntries WHERE key=?)",
                    (entry.key,),
                ).fetchone() != (actions[event_id][3],):
                    raise ValueError
            expected_uses.add((event_id, entries[0].key, row_id, row.amount.minor))
            if active:
                used = {row_id, *((bank.row_id,) if bank else ())}
                if active_rows & used:
                    raise ValueError
                active_rows.update(used)
            elif actions[event_id][2] != version:
                raise ValueError
            result.append(
                OriginationEvent(
                    event_id,
                    row_id,
                    source,
                    account,
                    destination,
                    data["acquisition_value_minor"],
                    date.fromisoformat(data["acquisition_date"]) if data["acquisition_date"] else None,
                    row.amount.minor,
                    tuple(entry.key for entry in entries),
                    reason,
                    version,
                    "active" if active else "withdrawn",
                    bank_row,
                    data["mode"],
                    date.fromisoformat(row.date.iso),
                    "assumed",
                    data.get("destination_reference"),
                )
            )
        except (ValueError, TypeError, KeyError):
            raise error("origination_history_integrity") from None
    if expected_uses != set(stored_source_uses(store)) or set(actions) - {item.event_id for item in result}:
        raise error("origination_history_integrity")
    for event in result:
        if (
            event.status == "active"
            and event.mode == "bank_funding"
            and sum(
                other.status == "active"
                and store.canonical_account_id(other.account_id) == store.canonical_account_id(event.account_id)
                for other in result
            )
            != 1
        ):
            raise error("origination_history_integrity")
    for key, origin in store.connection.execute(
        "SELECT j.key,f.origin FROM JournalEntryFacts f JOIN JournalEntries j ON j.entry_id=f.entry_id WHERE j.key LIKE 'review:origination:%'"
    ):
        if key not in expected_keys and origin != "reversal":
            raise error("origination_history_integrity")
    return tuple(
        replace(event, withdrawal_reason=actions[event.event_id][3]) if event.event_id in actions else event
        for event in result
    )


def snapshot(store, source_sha256=None, *, include_bank=True, _basis_sha256=None):
    events = history(store)
    active = {event.row_id: event for event in events if event.status == "active"}
    rows = []
    context = _source_proof_context(store, source_sha256)
    headers, facts, bindings, _accounts = context
    names = dict(store.connection.execute("SELECT key,name FROM Accounts"))
    for row in facts.values():
        source = row.source_sha256
        parser = headers[source].parser_id
        if parser not in ORIGINATION_PARSERS:
            continue
        if (row.description.text or "").casefold() != (
            "disbursement" if parser in MOHELA_PARSERS else "amount financed"
        ):
            continue
        account_id = bindings.get(row.row_id)
        blockers = []
        try:
            _source_proof(store, row.row_id, _context=context)
        except Exception as exc:
            from parsetrail.core.profile_store import ProfileFormatError

            if not isinstance(exc, ProfileFormatError):
                raise
            blockers.append(str(exc))
        event = active.get(row.row_id)
        rows.append(
            OriginationRow(
                row.row_id,
                source,
                account_id,
                names.get(account_id),
                row.date.iso,
                row.amount.minor,
                "Reviewed origination" if event else "Review borrowing and optional destination",
                tuple(blockers),
                event.event_id if event else None,
            )
        )
    bank = (
        tuple(
            m
            for m in store._transfer_movements(Preferences(allow_assumed_posting_dates=True))
            if m.account_kind == "asset" and m.amount_minor < 0
        )
        if include_bank
        else ()
    )
    return OriginationSnapshot(
        tuple(rows),
        store._source_overlap_basis() if _basis_sha256 is None else _basis_sha256,
        events,
        bank,
        include_bank,
    )


def build_preview(
    store,
    row_id,
    *,
    destination_account_id,
    acquisition_value_minor,
    acquisition_date,
    bank_downpayment_row_id=None,
    preferences,
    expected_basis_sha256,
    reason,
):
    reason = reason_text(reason)
    if type(preferences) is not Preferences or not preferences.allow_assumed_posting_dates:
        raise error("origination_assumed_date_permission_required")
    if (
        type(acquisition_value_minor) is not int
        or not 0 < acquisition_value_minor < 2**63
        or type(acquisition_date) is not date
    ):
        raise error("origination_acquisition_value_required")
    store._require_source_interpretation_basis(expected_basis_sha256, required=True)
    _tangible(store, destination_account_id)
    proof, row = _source_proof(store, row_id)
    if proof["parser_id"] in MOHELA_PARSERS:
        raise error("origination_mode_invalid")
    if store._active_consumed().get(row_id, 0):
        raise error("origination_source_already_used")
    delta = acquisition_value_minor - row.amount.minor
    bank = (
        next((m for m in store._transfer_movements(preferences) if m.row_id == bank_downpayment_row_id), None)
        if bank_downpayment_row_id is not None
        else None
    )
    if (
        delta < 0
        or (delta == 0 and bank_downpayment_row_id is not None)
        or (
            delta > 0
            and (bank is None or bank.account_kind != "asset" or bank.amount_minor != -delta or not bank.date_allowed)
        )
    ):
        raise error("origination_exact_downpayment_evidence_required")
    store._require_source_overlap_postable((row_id, *((bank.row_id,) if bank else ())))
    data = {
        "mode": "acquisition",
        "proof": proof,
        "destination_account_id": destination_account_id,
        "acquisition_value_minor": acquisition_value_minor,
        "acquisition_date": acquisition_date.isoformat(),
        "bank": asdict(bank) if bank else None,
    }
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
    event_id = "review:origination:" + digest([encoded, expected_basis_sha256, reason])
    entries = _entries(data, event_id, reason)
    accounts = store._loan_accounts(interest=False, materialize=False)
    observations = (
        {}
        if bank is None
        else {
            bank.row_id: Observation(
                bank.row_id, bank.account_id, bank.amount_minor, date.fromisoformat(bank.posting_date)
            )
        }
    )
    consumed = store._active_consumed()
    for entry in entries:
        validate_entry(entry, accounts, observations, consumed)
    from parsetrail.core.transfer_batch import profile_identity

    profile = profile_identity(store)
    checksum = digest([encoded, expected_basis_sha256, reason, profile, asdict(preferences)])
    return OriginationPreview(
        row_id,
        proof["source_sha256"],
        proof["account_id"],
        destination_account_id,
        acquisition_value_minor,
        acquisition_date,
        bank_downpayment_row_id,
        row.amount.minor,
        entries,
        reason,
        expected_basis_sha256,
        preferences,
        encoded,
        checksum,
        profile,
    )


def build_funding_preview(
    store,
    row_id,
    *,
    destination_account_id=None,
    tangible_allocation_date=None,
    confirm_tangible_allocation=False,
    preferences,
    expected_basis_sha256,
    reason,
):
    """Review exactly evidenced borrowing; a destination alone never posts a receipt."""
    from parsetrail.core.transfer_batch import profile_identity

    reason = reason_text(reason)
    if type(preferences) is not Preferences or not preferences.allow_assumed_posting_dates:
        raise error("origination_assumed_date_permission_required")
    if type(confirm_tangible_allocation) is not bool:
        raise error("origination_tangible_confirmation_required")
    store._require_source_interpretation_basis(expected_basis_sha256, required=True)
    proof, row = _source_proof(store, row_id)
    from parsetrail.core.asset_dispositions import require_account_change

    if destination_account_id is not None:
        require_account_change(store, (destination_account_id,))
    destination = _destination(store, destination_account_id, proof["account_id"])
    if proof["parser_id"] in MOHELA_PARSERS:
        destination = _bank_destination(store, destination_account_id, proof["account_id"])
    is_tangible = destination is not None and destination[3] == "tangible_asset"
    if is_tangible:
        if not confirm_tangible_allocation or type(tangible_allocation_date) is not date:
            raise error("origination_tangible_confirmation_required")
    elif confirm_tangible_allocation or tangible_allocation_date is not None:
        raise error("origination_tangible_confirmation_without_asset")
    if store._active_consumed().get(row_id, 0):
        raise error("origination_source_already_used")
    store._require_source_overlap_postable((row_id,))
    data = {
        "mode": "funding",
        "proof": proof,
        "destination_account_id": destination_account_id,
        "acquisition_value_minor": None,
        "acquisition_date": tangible_allocation_date.isoformat() if is_tangible else None,
        "bank": None,
    }
    _validate_manifest(store, data, row.amount.minor)
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
    identity = "review:origination:" + digest([encoded, expected_basis_sha256, reason])
    entries = _entries(data, identity, reason)
    accounts = store._loan_accounts(interest=False, materialize=False)
    for entry in entries:
        validate_entry(entry, accounts, {}, store._active_consumed())
    profile = profile_identity(store)
    checksum = digest([encoded, expected_basis_sha256, reason, profile, asdict(preferences)])
    return OriginationPreview(
        row_id,
        proof["source_sha256"],
        proof["account_id"],
        destination_account_id,
        None,
        tangible_allocation_date,
        None,
        row.amount.minor,
        entries,
        reason,
        expected_basis_sha256,
        preferences,
        encoded,
        checksum,
        profile,
        "funding",
    )


def build_expense_preview(
    store,
    row_id,
    category_id,
    destination_reference,
    *,
    preferences,
    expected_basis_sha256,
    reason,
):
    """Explicitly reviewed direct expense use; no destination receipt is invented."""
    from parsetrail.core.transfer_batch import profile_identity

    reason = reason_text(reason)
    reference = _destination_reference(destination_reference)
    if type(preferences) is not Preferences or not preferences.allow_assumed_posting_dates:
        raise error("origination_assumed_date_permission_required")
    store._require_source_interpretation_basis(expected_basis_sha256, required=True)
    proof, row = _source_proof(store, row_id)
    if proof["parser_id"] not in MOHELA_PARSERS:
        raise error("origination_source_or_account_unsupported")
    _expense_category(store, category_id)
    if store._active_consumed().get(row_id, 0):
        raise error("origination_source_already_used")
    store._require_source_overlap_postable((row_id,))
    data = {
        "mode": "expense",
        "proof": proof,
        "destination_account_id": category_id,
        "acquisition_value_minor": None,
        "acquisition_date": None,
        "bank": None,
        "destination_reference": reference,
    }
    _validate_manifest(store, data, row.amount.minor)
    encoded = json.dumps(data, sort_keys=True, separators=(",", ":"))
    identity = "review:origination:" + digest([encoded, expected_basis_sha256, reason])
    entries = _entries(data, identity, reason)
    for entry in entries:
        validate_entry(entry, store._ledger_accounts(), {}, store._active_consumed())
    profile = profile_identity(store)
    checksum = digest([encoded, expected_basis_sha256, reason, profile, asdict(preferences)])
    return OriginationPreview(
        row_id,
        proof["source_sha256"],
        proof["account_id"],
        category_id,
        None,
        None,
        None,
        row.amount.minor,
        entries,
        reason,
        expected_basis_sha256,
        preferences,
        encoded,
        checksum,
        profile,
        "expense",
        reference,
    )


def post(store, preview):
    from parsetrail.core.profile_store import _journal_payload

    if type(preview) is not OriginationPreview:
        raise error("origination_preview_invalid")
    from parsetrail.core.transfer_batch import profile_identity

    if preview.profile_sha256 != profile_identity(store):
        raise error("origination_profile_changed")
    try:
        data = json.loads(preview.proof)
        identity = "review:origination:" + digest([preview.proof, preview.basis_sha256, preview.reason])
        if (
            preview.preview_sha256
            != digest(
                [
                    preview.proof,
                    preview.basis_sha256,
                    preview.reason,
                    preview.profile_sha256,
                    asdict(preview.preferences),
                ]
            )
            or (preview.row_id, preview.source_sha256, preview.account_id, preview.principal_minor)
            != (
                data["proof"]["row_id"],
                data["proof"]["source_sha256"],
                data["proof"]["account_id"],
                data["proof"]["principal_minor"],
            )
            or (
                preview.destination_account_id,
                preview.acquisition_value_minor,
                preview.acquisition_date.isoformat() if preview.acquisition_date is not None else None,
            )
            != (data["destination_account_id"], data["acquisition_value_minor"], data["acquisition_date"])
            or preview.mode != data["mode"]
            or preview.destination_reference != data.get("destination_reference")
            or preview.bank_downpayment_row_id != (data["bank"]["row_id"] if data["bank"] else None)
            or preview.entries != _entries(data, identity, preview.reason)
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError):
        raise error("origination_preview_invalid") from None
    store._require_writable()
    require_transaction_start(store, "origination_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        for event in history(store):
            record = store.connection.execute(
                "SELECT manifest,request_basis FROM LoanOriginationEvents WHERE key=?", (event.event_id,)
            ).fetchone()
            if record == (preview.proof, preview.basis_sha256) and event.reason == preview.reason:
                if event.status != "active":
                    raise error("origination_event_retired")
                return event
        if preview.mode == "expense":
            preview_builder = build_expense_preview
            selection = {
                "category_id": preview.destination_account_id,
                "destination_reference": preview.destination_reference,
            }
        elif preview.mode == "funding":
            preview_builder = build_funding_preview
            selection = {
                "destination_account_id": preview.destination_account_id,
                "tangible_allocation_date": preview.acquisition_date,
                "confirm_tangible_allocation": preview.acquisition_date is not None,
            }
        else:
            preview_builder = build_preview
            selection = {
                "destination_account_id": preview.destination_account_id,
                "acquisition_value_minor": preview.acquisition_value_minor,
                "acquisition_date": preview.acquisition_date,
                "bank_downpayment_row_id": preview.bank_downpayment_row_id,
            }
        fresh = preview_builder(
            store,
            preview.row_id,
            **selection,
            preferences=preview.preferences,
            expected_basis_sha256=preview.basis_sha256,
            reason=preview.reason,
        )
        if fresh != preview:
            raise error("origination_preview_changed")
        if preview.mode != "expense":
            store._ensure_transfer_clearing()
        created = now(store)
        for entry in preview.entries:
            store._insert_source_journal(entry)
        event_id = preview.entries[0].event_id
        versions = json.dumps(
            [[entry.key, digest(_journal_payload(entry))] for entry in preview.entries], separators=(",", ":")
        )
        record = (
            event_id,
            preview.row_id,
            preview.source_sha256,
            preview.account_id,
            preview.destination_account_id,
            preview.bank_downpayment_row_id,
            preview.proof,
            versions,
            preview.reason,
            preview.basis_sha256,
        )
        physical_event = _insert_event_record(store, record, created)
        reference = decode_source_allocation(preview.row_id)
        physical_row = observation_ids(store.connection, (reference,))[reference]
        physical_entry = entity_ids(store.connection, "journal", (preview.entries[0].key,))[preview.entries[0].key]
        store.connection.execute(
            "INSERT INTO LoanOriginationSourceUses VALUES (?,?,?,?)",
            (physical_event, physical_entry, physical_row, preview.principal_minor),
        )
        result = next(event for event in history(store) if event.event_id == event_id)
        return result


def withdraw(store, event_id, *, expected_version, reason):
    from parsetrail.core.journal_reads import journal_index

    reason = reason_text(reason)
    store._require_writable()
    require_transaction_start(store, "origination_requires_committed_snapshot")
    if any(event.event_id == event_id and event.mode == "bank_funding" for event in history(store)):
        from parsetrail.core.loan_setup import withdraw as withdraw_setup

        return withdraw_setup(store, event_id, expected_version=expected_version, reason=reason)
    with transaction_scope(store, write=True):
        try:
            event = next((item for item in history(store) if item.event_id == event_id), None)
            if event is None or event.version != expected_version:
                raise error("origination_event_changed")
            prior = store.connection.execute(
                "SELECT a.reason FROM LoanOriginationActions a JOIN LoanOriginationEvents e ON e.event_id=a.event_id WHERE e.key=?",
                (event_id,),
            ).fetchone()
            if prior:
                if prior != (reason,):
                    raise error("origination_event_changed")
            else:
                from parsetrail.core.resolution import require_unmatched

                require_unmatched(store, event_id)
                basis = store._source_overlap_basis()
                store._origination_mutating = True
                for key in event.entry_keys:
                    entry = journal_index(store).entries[key]
                    store._retire_journal_entry(entry, reason=reason)
                number = store.connection.execute(
                    "SELECT COALESCE(MAX(action_id),0)+1 FROM LoanOriginationActions"
                ).fetchone()[0]
                created = now(store)
                record = (number, event_id, expected_version, reason, basis)
                store.connection.execute(
                    "INSERT INTO LoanOriginationActions VALUES (?,?,?,?,?,?,?)",
                    (
                        number,
                        entity_ids(store.connection, "origination", (event_id,))[event_id],
                        expected_version,
                        reason,
                        basis,
                        digest_bytes(digest([*record, created])),
                        created,
                    ),
                )
                store._origination_mutating = False
            history(store)
        finally:
            store._origination_mutating = False

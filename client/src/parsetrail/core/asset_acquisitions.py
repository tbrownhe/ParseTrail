"""Typed, exact acquisition costs, separate from financing and estimated value.

The journal owns money. These immutable links retain the reviewed destination,
source occurrence and return relationship; common reads require the links rather
than inferring an acquisition from an arbitrary asset posting.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import date

from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.financial_bindings import REFERENCE_SQL
from parsetrail.core.storage_ids import digest_bytes, entity_ids, observation_ids
from parsetrail.core.transactions import transaction_scope

PURPOSES = ("asset_purchase", "asset_purchase_return")
BUDGET_GROUP = "group:asset_purchases"


def _error(code):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def acquisition_key(entry_key):
    return "acquisition:" + hashlib.sha256(entry_key.encode()).hexdigest()


def _digest(fields):
    return hashlib.sha256(json.dumps(fields, separators=(",", ":"), ensure_ascii=True).encode()).hexdigest()


@dataclass(frozen=True)
class AssetAcquisition:
    acquisition_id: str
    entry_key: str
    asset_account_id: str
    asset_name: str
    source_row_id: str | None
    source_account_id: str | None
    accounting_date: date
    amount_minor: int
    remaining_minor: int
    kind: str
    status: str
    return_acquisition_id: str | None
    cost_qualification: str
    source_sha256: str | None = None


@dataclass(frozen=True)
class AssetCostTotal:
    asset_account_id: str
    asset_name: str
    recorded_cost_minor: int
    partial_cost: bool
    valuation_review_required: bool


@dataclass(frozen=True)
class AssetAcquisitionSnapshot:
    assets: tuple
    acquisitions: tuple[AssetAcquisition, ...]
    totals: tuple[AssetCostTotal, ...]
    valuation_review_required: tuple[str, ...] = ()
    as_of: date | None = None


def _fields(connection, entry_key, asset_key, kind, source_row, parent_key, origin_key, qualification):
    journal = connection.execute(
        "SELECT f.posting_date,p.amount_minor,p.posting_ordinal "
        "FROM JournalEntries j JOIN JournalEntryFacts f ON f.entry_id=j.entry_id "
        "JOIN JournalPostings p ON p.entry_id=j.entry_id JOIN Accounts a ON a.id=p.account_id "
        "WHERE j.key=? AND a.key=?",
        (entry_key, asset_key),
    ).fetchall()
    if len(journal) != 1:
        raise _error("asset_acquisition_journal_invalid")
    day, amount, ordinal = journal[0]
    if ordinal != (0 if kind == "financed" else 1):
        raise _error("asset_acquisition_journal_invalid")
    return [
        acquisition_key(entry_key),
        entry_key,
        asset_key,
        kind,
        source_row,
        parent_key,
        origin_key,
        qualification,
        day,
        amount,
    ]


def insert_record(
    store,
    *,
    entry_key,
    asset_account_id,
    kind,
    source_row_id=None,
    return_acquisition_id=None,
    origination_event_id=None,
    cost_qualification="recorded",
):
    connection = store.connection
    fields = _fields(
        connection,
        entry_key,
        asset_account_id,
        kind,
        source_row_id,
        return_acquisition_id,
        origination_event_id,
        cost_qualification,
    )
    entry = entity_ids(connection, "journal", (entry_key,))[entry_key]
    asset = entity_ids(connection, "account", (asset_account_id,))[asset_account_id]
    row = None
    if source_row_id is not None:
        ref = decode_source_allocation(source_row_id)
        row = observation_ids(connection, (ref,))[ref]
    parent = connection.execute("SELECT id FROM AssetAcquisitions WHERE key=?", (return_acquisition_id,)).fetchone()
    origin = connection.execute(
        "SELECT event_id FROM LoanOriginationEvents WHERE key=?", (origination_event_id,)
    ).fetchone()
    connection.execute(
        "INSERT INTO AssetAcquisitions(key,entry_id,asset_account_id,kind,source_row_id,return_acquisition_id,"
        "origination_event_id,cost_qualification,record_sha256) VALUES (?,?,?,?,?,?,?,?,?)",
        (
            fields[0],
            entry,
            asset,
            kind,
            row,
            parent[0] if parent else None,
            origin[0] if origin else None,
            cost_qualification,
            digest_bytes(_digest(fields)),
        ),
    )
    return fields[0]


def backfill_financed(store):
    """Add links only; used once by migration and after a new origination save."""
    connection = store.connection
    pending = []
    for event, mode, asset, entry, event_id, asset_id, entry_id, day, amount in connection.execute(
        "SELECT e.key,json_extract(e.manifest,'$.mode'),a.key,j.key,e.event_id,a.id,j.entry_id,f.posting_date,p.amount_minor FROM LoanOriginationEvents e "
        "JOIN Accounts a ON a.id=e.destination_account_id AND a.product_type='tangible_asset' "
        "JOIN JournalEntries j ON j.key=e.key||':asset' JOIN JournalEntryFacts f ON f.entry_id=j.entry_id "
        "JOIN JournalPostings p ON p.entry_id=j.entry_id AND p.account_id=a.id AND p.posting_ordinal=0 "
        "WHERE NOT EXISTS(SELECT 1 FROM AssetAcquisitions q WHERE q.entry_id=j.entry_id) ORDER BY e.event_id"
    ).fetchall():
        qualification = "complete" if mode == "acquisition" else "partial"
        fields = [acquisition_key(entry), entry, asset, "financed", None, None, event, qualification, day, amount]
        pending.append(
            (
                fields[0],
                entry_id,
                asset_id,
                "financed",
                None,
                None,
                event_id,
                qualification,
                digest_bytes(_digest(fields)),
            )
        )
    connection.executemany(
        "INSERT INTO AssetAcquisitions(key,entry_id,asset_account_id,kind,source_row_id,return_acquisition_id,origination_event_id,cost_qualification,record_sha256) VALUES (?,?,?,?,?,?,?,?,?)",
        pending,
    )


def insert_ordinary_records(store, effects, journal_ids, source_ids):
    selected = tuple(effect for effect in effects if effect.after_purpose in PURPOSES)
    if not selected:
        return
    connection = store.connection
    asset_ids = entity_ids(
        connection, "account", tuple(dict.fromkeys(effect.after_asset_account_id for effect in selected))
    )
    parent_keys = tuple(
        dict.fromkeys(
            effect.selection.return_acquisition_id for effect in selected if effect.selection.return_acquisition_id
        )
    )
    parents = dict(
        connection.execute(
            "SELECT key,id FROM AssetAcquisitions WHERE key IN (SELECT value FROM json_each(?))",
            (json.dumps(parent_keys),),
        )
    )
    pending = []
    for effect in selected:
        entry = effect.entries[-1]
        parent = effect.selection.return_acquisition_id
        kind = "return" if effect.after_purpose == "asset_purchase_return" else "purchase"
        fields = [
            acquisition_key(entry.key),
            entry.key,
            effect.after_asset_account_id,
            kind,
            effect.selection.row_id,
            parent,
            None,
            "recorded",
            entry.posting_date.isoformat(),
            -entry.postings[0].amount_minor,
        ]
        pending.append(
            (
                fields[0],
                journal_ids[entry.key],
                asset_ids[effect.after_asset_account_id],
                kind,
                source_ids[effect.selection.row_id],
                parents[parent] if parent else None,
                None,
                "recorded",
                digest_bytes(_digest(fields)),
            )
        )
    connection.executemany(
        "INSERT INTO AssetAcquisitions(key,entry_id,asset_account_id,kind,source_row_id,return_acquisition_id,origination_event_id,cost_qualification,record_sha256) VALUES (?,?,?,?,?,?,?,?,?)",
        pending,
    )


def records(store):
    return store._read_snapshot_cached("asset_acquisition_records", lambda: _records(store))


def _records(store):
    connection = store.connection
    source = "CASE WHEN o.row_id IS NULL THEN NULL ELSE " + REFERENCE_SQL + " END"
    query = (
        "SELECT q.key,j.key,a.key,a.name,q.kind," + source + ",f.posting_date,p.amount_minor,"
        "parent.key,e.key,q.cost_qualification,lower(hex(q.record_sha256)),c.active,fa.key,p.posting_ordinal,"
        "CASE WHEN q.kind='financed' THEN lower(hex(os.sha256)) ELSE lower(hex(s.sha256)) END "
        "FROM AssetAcquisitions q JOIN JournalEntries j ON j.entry_id=q.entry_id "
        "JOIN JournalEntryFacts f ON f.entry_id=j.entry_id JOIN CurrentJournalEntries c ON c.entry_id=j.entry_id "
        "JOIN Accounts a ON a.id=q.asset_account_id AND a.role='financial' AND a.kind='asset' AND a.product_type='tangible_asset' "
        "JOIN JournalPostings p ON p.entry_id=j.entry_id AND p.account_id=a.id "
        "LEFT JOIN AssetAcquisitions parent ON parent.id=q.return_acquisition_id "
        "LEFT JOIN LoanOriginationEvents e ON e.event_id=q.origination_event_id "
        "LEFT JOIN SourceExtractions ox ON ox.id=e.extraction_id LEFT JOIN Sources os ON os.id=ox.source_id "
        "LEFT JOIN SourceObservations o ON o.row_id=q.source_row_id "
        "LEFT JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
        "LEFT JOIN SourceExtractions x ON x.id=o.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN JournalPostings fp ON fp.entry_id=j.entry_id AND fp.posting_ordinal=0 "
        "LEFT JOIN Accounts fa ON fa.id=fp.account_id ORDER BY q.id"
    )
    physical = connection.execute(query).fetchall()
    if len(physical) != connection.execute("SELECT count(*) FROM AssetAcquisitions").fetchone()[0]:
        raise _error("asset_acquisition_integrity")
    results = []
    for (
        key,
        entry,
        asset,
        name,
        kind,
        row,
        day,
        amount,
        parent,
        origin,
        qualification,
        checksum,
        active,
        source_account,
        ordinal,
        source_sha256,
    ) in physical:
        fields = [acquisition_key(entry), entry, asset, kind, row, parent, origin, qualification, day, amount]
        if (
            ordinal != (0 if kind == "financed" else 1)
            or key != fields[0]
            or checksum != _digest(fields)
            or type(amount) is not int
            or amount == 0
            or (amount > 0) != (kind != "return")
            or qualification not in {"recorded", "partial", "complete"}
        ):
            raise _error("asset_acquisition_integrity")
        results.append(
            AssetAcquisition(
                key,
                entry,
                asset,
                name,
                row,
                None if kind == "financed" else source_account,
                date.fromisoformat(day),
                amount,
                max(0, amount),
                kind,
                "active" if active else "retired",
                parent,
                qualification,
                source_sha256,
            )
        )
    returned = {}
    for item in results:
        if item.kind == "return" and item.status == "active":
            returned[item.return_acquisition_id] = returned.get(item.return_acquisition_id, 0) - item.amount_minor
    from dataclasses import replace

    return tuple(
        replace(item, remaining_minor=item.amount_minor - returned.get(item.acquisition_id, 0))
        if item.kind != "return"
        else item
        for item in results
    )


def validate_records(store):
    """Require complete typed acquisition inventory, including retired history."""
    return store._read_snapshot_cached("validated_asset_acquisition_inventory", lambda: _validate_records(store))


def _validate_records(store):
    connection = store.connection
    rows = records(store)
    by_key = {row.acquisition_id: row for row in rows}
    by_entry = {row.entry_key: row for row in rows}
    expected = {
        key
        for (key,) in connection.execute(
            "SELECT DISTINCT j.key FROM JournalEntries j JOIN JournalPostings p ON p.entry_id=j.entry_id "
            "JOIN Accounts a ON a.id=p.account_id AND a.product_type='tangible_asset' "
            "WHERE p.posting_ordinal=1 AND (j.key LIKE 'review:cash:%' OR j.key LIKE 'review:card:%' OR j.key LIKE 'review:register:%')"
        )
    }
    expected_financed = {
        entry: (event, asset, json.loads(manifest))
        for event, asset, entry, manifest in connection.execute(
            "SELECT e.key,a.key,j.key,e.manifest FROM LoanOriginationEvents e "
            "JOIN Accounts a ON a.id=e.destination_account_id AND a.product_type='tangible_asset' "
            "JOIN JournalEntries j ON j.key=e.key||':asset'"
        )
    }
    monetary_assets = {
        entry
        for (entry,) in connection.execute(
            "SELECT DISTINCT j.key FROM JournalEntries j JOIN JournalEntryFacts f ON f.entry_id=j.entry_id "
            "JOIN JournalPostings p ON p.entry_id=j.entry_id JOIN Accounts a ON a.id=p.account_id "
            "WHERE a.product_type='tangible_asset' AND f.origin NOT IN ('opening','reversal')"
        )
    }
    disposition_entries = {
        key
        for (key,) in connection.execute(
            "SELECT DISTINCT j.key FROM AssetEventJournalLinks l JOIN JournalEntries j ON j.entry_id=l.entry_id "
            "WHERE l.purpose IN ('sale_cost','asset_loss','gift_disposition','asset_retirement')"
        )
    }
    if set(by_entry) != expected | set(expected_financed) or monetary_assets != set(by_entry) | disposition_entries:
        raise _error("asset_acquisition_projection_missing")
    if connection.execute(
        "SELECT 1 FROM AssetAcquisitions q JOIN JournalEntries j ON j.entry_id=q.entry_id "
        "JOIN JournalEntryFacts f ON f.entry_id=q.entry_id "
        "LEFT JOIN JournalPostings p ON p.entry_id=q.entry_id AND p.posting_ordinal=0 "
        "LEFT JOIN JournalPostings d ON d.entry_id=q.entry_id AND d.posting_ordinal=1 "
        "LEFT JOIN Accounts a ON a.id=p.account_id LEFT JOIN SourceObservations o ON o.row_id=q.source_row_id "
        "WHERE q.kind IN ('purchase','return') AND (f.origin<>'imported' OR f.reviewed<>1 "
        "OR p.amount_minor<>-d.amount_minor OR d.account_id<>q.asset_account_id "
        "OR a.role<>'financial' OR a.tracking_scope<>'account_total' OR a.product_type='tangible_asset' "
        "OR o.amount_minor<>p.amount_minor OR o.row_role<>'activity' OR o.amount_provenance<>'observed' "
        "OR (SELECT count(*) FROM JournalPostings x WHERE x.entry_id=q.entry_id)<>2 "
        "OR (SELECT count(*) FROM JournalAllocations x WHERE x.entry_id=q.entry_id)<>1 "
        "OR NOT EXISTS(SELECT 1 FROM JournalAllocations x WHERE x.entry_id=q.entry_id "
        "AND x.row_id=q.source_row_id AND x.amount_minor=p.amount_minor)) LIMIT 1"
    ).fetchone():
        raise _error("asset_acquisition_journal_invalid")
    for item in rows:
        if item.kind != "financed" and item.cost_qualification != "recorded":
            raise _error("asset_acquisition_integrity")
        if item.kind == "return":
            parent = by_key.get(item.return_acquisition_id)
            if (
                parent is None
                or parent.kind == "return"
                or parent.asset_account_id != item.asset_account_id
                or parent.accounting_date > item.accounting_date
                or item.amount_minor != -parent.amount_minor
                or item.status == "active"
                and parent.status != "active"
            ):
                raise _error("asset_purchase_return_integrity")
        elif item.remaining_minor < 0:
            raise _error("asset_purchase_return_overallocated")
        if item.kind == "financed":
            event, asset, data = expected_financed[item.entry_key]
            expected_qualification = "complete" if data["mode"] == "acquisition" else "partial"
            origin = connection.execute(
                "SELECT e.key FROM AssetAcquisitions q JOIN LoanOriginationEvents e ON e.event_id=q.origination_event_id WHERE q.key=?",
                (item.acquisition_id,),
            ).fetchone()
            if (
                origin != (event,)
                or asset != item.asset_account_id
                or item.cost_qualification != expected_qualification
            ):
                raise _error("asset_acquisition_integrity")
    _value_acknowledgements(store)
    return rows


def _value_acknowledgements(store):
    """Explicit value review is ordered by durable journal identity, not clocks."""
    connection = store.connection
    rows = connection.execute(
        "SELECT k.value_revision_id,k.through_return_entry_id,lower(hex(k.record_sha256)),"
        "lower(hex(v.record_sha256)),j.key,a.key,v.value_date,f.posting_date,f.sequence "
        "FROM AssetValueAcknowledgements k JOIN TangibleAssetValues v ON v.revision_id=k.value_revision_id "
        "JOIN Accounts a ON a.id=v.account_id AND a.product_type='tangible_asset' "
        "JOIN JournalEntries j ON j.entry_id=k.through_return_entry_id "
        "JOIN JournalEntryFacts f ON f.entry_id=j.entry_id "
        "JOIN AssetAcquisitions q ON q.entry_id=j.entry_id AND q.kind='return' AND q.asset_account_id=v.account_id"
    ).fetchall()
    if len(rows) != connection.execute("SELECT count(*) FROM AssetValueAcknowledgements").fetchone()[0]:
        raise _error("asset_value_acknowledgement_integrity")
    acknowledged = {}
    for revision, _entry, checksum, value_version, entry_key, asset, value_date, return_date, sequence in rows:
        if value_date < return_date or checksum != _digest([value_version, entry_key, asset]):
            raise _error("asset_value_acknowledgement_integrity")
        acknowledged[revision] = max(acknowledged.get(revision, 0), sequence)
    return acknowledged


def acknowledge_value(store, value_revision_id):
    """Append the return history explicitly covered by this saved/reconfirmed value."""
    if not store.connection.in_transaction:
        raise _error("asset_value_acknowledgement_transaction_required")
    validate_records(store)
    from parsetrail.core.asset_values import active_value_history

    if value_revision_id not in {point[0] for point in active_value_history(store)}:
        raise _error("asset_value_acknowledgement_integrity")
    connection = store.connection
    point = connection.execute(
        "SELECT v.account_id,v.value_date,lower(hex(v.record_sha256)),a.key FROM TangibleAssetValues v "
        "JOIN Accounts a ON a.id=v.account_id AND a.product_type='tangible_asset' WHERE v.revision_id=?",
        (value_revision_id,),
    ).fetchone()
    if point is None:
        raise _error("asset_value_acknowledgement_integrity")
    asset_id, value_day, value_version, asset = point
    latest = connection.execute(
        "SELECT q.entry_id,j.key FROM AssetAcquisitions q "
        "JOIN CurrentJournalEntries c ON c.entry_id=q.entry_id AND c.active=1 "
        "JOIN JournalEntries j ON j.entry_id=q.entry_id JOIN JournalEntryFacts f ON f.entry_id=q.entry_id "
        "WHERE q.kind='return' AND q.asset_account_id=? AND f.posting_date<=? ORDER BY f.sequence DESC LIMIT 1",
        (asset_id, value_day),
    ).fetchone()
    if (
        latest is not None
        and connection.execute(
            "SELECT 1 FROM AssetValueAcknowledgements WHERE value_revision_id=? AND through_return_entry_id=?",
            (value_revision_id, latest[0]),
        ).fetchone()
        is None
    ):
        connection.execute(
            "INSERT INTO AssetValueAcknowledgements(value_revision_id,through_return_entry_id,record_sha256) VALUES (?,?,?)",
            (value_revision_id, latest[0], digest_bytes(_digest([value_version, latest[1], asset]))),
        )


def snapshot(store, *, asset_account_id=None, start=None, end=None, as_of=None):
    if as_of is None:
        as_of = date.today()
    if (
        type(as_of) is not date
        or (start is not None and type(start) is not date)
        or (end is not None and type(end) is not date)
    ):
        raise _error("asset_acquisition_period_invalid")
    with transaction_scope(store):
        all_rows = validate_records(store)
        assets = tuple(
            account for account in store.active_financial_accounts() if account.product_type == "tangible_asset"
        )
        selected = tuple(
            item
            for item in all_rows
            if (asset_account_id is None or item.asset_account_id == asset_account_id)
            and (start is None or item.accounting_date >= start)
            and (end is None or item.accounting_date < end)
        )
        from parsetrail.core.asset_dispositions import eligible_value_revisions
        from parsetrail.core.asset_values import active_value_history

        excluded = eligible_value_revisions(store)
        values = {}
        for point in active_value_history(store):
            revision, asset, day = point[:3]
            if (
                revision not in excluded
                and day <= as_of.isoformat()
                and (asset not in values or (day, revision) > (values[asset][1], values[asset][0]))
            ):
                values[asset] = (revision, day)
        acknowledged = _value_acknowledgements(store)
        sequences = dict(
            store.connection.execute(
                "SELECT j.key,f.sequence FROM JournalEntries j JOIN JournalEntryFacts f ON f.entry_id=j.entry_id"
            )
        )
        review = {
            item.asset_account_id
            for item in all_rows
            if item.kind == "return"
            and item.status == "active"
            and item.accounting_date <= as_of
            and (
                item.asset_account_id not in values
                or item.accounting_date.isoformat() > values[item.asset_account_id][1]
                or acknowledged.get(values[item.asset_account_id][0], 0) < sequences[item.entry_key]
            )
        }
        totals = tuple(
            AssetCostTotal(
                account.id,
                account.name,
                sum(
                    item.amount_minor
                    for item in selected
                    if item.asset_account_id == account.id and item.status == "active" and item.accounting_date <= as_of
                ),
                any(
                    item.cost_qualification != "complete"
                    for item in selected
                    if item.asset_account_id == account.id and item.status == "active" and item.accounting_date <= as_of
                ),
                account.id in review,
            )
            for account in assets
            if asset_account_id is None or account.id == asset_account_id
        )
        return AssetAcquisitionSnapshot(assets, selected, totals, tuple(sorted(review)), as_of)


def budget_rate(store, month):
    key = store._budget_month(month)
    row = store.connection.execute(
        "SELECT effective_month,amount_minor FROM AssetPurchaseBudgetRates WHERE effective_month<=? ORDER BY effective_month DESC LIMIT 1",
        (key,),
    ).fetchone()
    return (date.fromisoformat(row[0] + "-01"), row[1]) if row else (None, None)


def set_budget_rate(store, effective_month, amount_minor):
    store._require_writable()
    key = store._budget_month(effective_month)
    if amount_minor is not None and (type(amount_minor) is not int or not 0 <= amount_minor < 2**63):
        raise _error("budget_amount_invalid")
    with transaction_scope(store, write=True):
        store.connection.execute(
            "INSERT INTO AssetPurchaseBudgetRates VALUES (?,?) ON CONFLICT(effective_month) DO UPDATE SET amount_minor=excluded.amount_minor",
            (key, amount_minor),
        )

"""Shared exact remaining clearing capacity, including historical whole owners.

Amount relationships never add journal money or consume the raw source again.
All callers use this same capacity for proposal, confirmation and correction.
"""

from __future__ import annotations

from datetime import date

from parsetrail.core.ledger import JournalEntry, Posting, validate_entry
from parsetrail.core.loan_payments import CLEARING
from parsetrail.core.loan_resolution_types import ClearingCapacity, LoanClearingAllocation, LoanDirectSchoolUse


def _error(code="loan_allocation_integrity"):
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _reference(node="n", extraction="x", source="s"):
    return f"'source:v1:'||lower(hex({source}.sha256))||':'||lower(hex({extraction}.canonical_sha256))||':'||lower(hex({node}.logical_id))"


def endpoint_keys(connection):
    return dict(
        connection.execute(
            "SELECT p.id,COALESCE(u.key,l.key,o.key) FROM ResolutionEndpoints p "
            "LEFT JOIN UnresolvedTransferLegs u ON u.event_id=p.unresolved_event_id "
            "LEFT JOIN LoanEvents l ON l.event_id=p.loan_event_id "
            "LEFT JOIN LoanOriginationEvents o ON o.event_id=p.origination_event_id"
        )
    )


def allocation_details(store, *, active_only=True):
    keys = endpoint_keys(store.connection)
    result = []
    for review, outgoing, incoming, loan, bank, amount, active in store.connection.execute(
        "SELECT r.key,a.outgoing_id,a.incoming_id,"
        + _reference("ln", "lx", "ls")
        + ","
        + _reference("bn", "bx", "bs")
        + ",a.amount_minor,z.set_id IS NULL "
        "FROM ClearingAllocations a JOIN ClearingAllocationSets t ON t.set_id=a.set_id "
        "JOIN LoanResolutionReviews r ON r.review_id=t.review_id "
        "LEFT JOIN ClearingAllocationSetActions z ON z.set_id=t.set_id "
        "JOIN SourceObservations lo ON lo.row_id=a.loan_row_id JOIN SourceFactNodes ln ON ln.node_id=lo.row_id "
        "JOIN SourceExtractions lx ON lx.id=lo.extraction_id JOIN Sources ls ON ls.id=lx.source_id "
        "JOIN SourceObservations bo ON bo.row_id=a.bank_row_id JOIN SourceFactNodes bn ON bn.node_id=bo.row_id "
        "JOIN SourceExtractions bx ON bx.id=bo.extraction_id JOIN Sources bs ON bs.id=bx.source_id "
        "ORDER BY t.set_id,a.ordinal"
    ):
        if not active_only or active:
            result.append(
                LoanClearingAllocation(review, keys[outgoing], keys[incoming], loan, bank, amount, bool(active))
            )
    return tuple(result)


def direct_school_uses(store, *, active_only=True):
    keys = endpoint_keys(store.connection)
    result = []
    for row in store.connection.execute(
        "SELECT r.key,d.endpoint_id," + _reference() + ",c.key,d.amount_minor,d.accounting_date,"
        "d.date_provenance,d.reference,d.note,j.key,z.review_id IS NULL "
        "FROM LoanDirectSchoolUses d JOIN LoanResolutionReviews r ON r.review_id=d.review_id "
        "JOIN Accounts c ON c.id=d.category_id JOIN JournalEntries j ON j.entry_id=d.entry_id "
        "JOIN SourceObservations o ON o.row_id=d.loan_row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
        "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN LoanResolutionRetirements z ON z.review_id=d.review_id ORDER BY d.review_id,d.ordinal"
    ):
        review, endpoint, source, category, amount, day, provenance, reference, note, entry, active = row
        if not active_only or active:
            result.append(
                LoanDirectSchoolUse(
                    review,
                    keys[endpoint],
                    source,
                    category,
                    amount,
                    date.fromisoformat(day),
                    provenance,
                    reference,
                    note,
                    entry,
                    bool(active),
                )
            )
    return tuple(result)


def school_entry(selection, review_id, ordinal, reason):
    return JournalEntry(
        f"{review_id}:school:{ordinal}",
        review_id,
        selection.accounting_date,
        "Authored direct-school loan allocation",
        (Posting(selection.category_id, selection.amount_minor), Posting(CLEARING, -selection.amount_minor)),
        origin="manual",
        reviewed=True,
        reason=reason,
    )


def _read(store, *, excluding_review_ids=(), validate_school=True):
    from parsetrail.core.resolution import validate_history

    items, links = validate_history(store)
    by_key = {item.id: item for item in items}
    keys = endpoint_keys(store.connection)
    if any(value is None or value not in by_key for value in keys.values()):
        # Embedded-bank loan events have no externally available endpoint.
        # An endpoint can nevertheless have been created for a retired record.
        known = {
            r[0]
            for r in store.connection.execute(
                "SELECT key FROM LoanEvents UNION SELECT key FROM LoanOriginationEvents UNION SELECT key FROM UnresolvedTransferLegs"
            )
        }
        if any(value not in known for value in keys.values()):
            raise _error()
    used = {}
    for link in links:
        if link.status == "active":
            for key in (link.outgoing_id, link.incoming_id):
                used[key] = used.get(key, 0) + by_key[key].gross_minor
    for endpoint, amount in store.connection.execute(
        "SELECT r.endpoint_id,r.amount_minor FROM AssetEventReceipts r "
        "JOIN AssetEventRevisions v ON v.revision_id=r.revision_id WHERE r.kind='loan' AND v.status='active' "
        "AND NOT EXISTS(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=v.revision_id)"
    ):
        key = keys.get(endpoint)
        item = by_key.get(key)
        if item is None or item.kind != "loan" or item.status == "withdrawn" or amount != item.gross_minor:
            raise _error("asset_insurer_payment_integrity")
        used[key] = used.get(key, 0) + amount
    excluded = set(excluding_review_ids)
    retired = dict(store.connection.execute("SELECT review_id,by_review_id FROM LoanResolutionRetirements"))
    set_owners = dict(store.connection.execute("SELECT set_id,review_id FROM ClearingAllocationSets"))
    review_keys = dict(store.connection.execute("SELECT review_id,key FROM LoanResolutionReviews"))
    review_actions = dict(store.connection.execute("SELECT review_id,action FROM LoanResolutionReviews"))
    actions = dict(store.connection.execute("SELECT set_id,by_review_id FROM ClearingAllocationSetActions"))
    for set_id, by_review in actions.items():
        if set_id not in set_owners or retired.get(set_owners[set_id]) != by_review:
            raise _error()
    for set_id, owner in set_owners.items():
        if (set_id in actions) != (owner in retired):
            raise _error()
        if review_actions.get(owner) != "save":
            raise _error()
    rows = store.connection.execute(
        "SELECT a.set_id,a.ordinal,a.outgoing_id,a.incoming_id,a.amount_minor,a.currency,"
        "a.outgoing_version,a.incoming_version,a.loan_row_id,a.bank_row_id,"
        + _reference("ln", "lx", "ls")
        + ","
        + _reference("bn", "bx", "bs")
        + ",lx.parser_id "
        "FROM ClearingAllocations a JOIN SourceObservations lo ON lo.row_id=a.loan_row_id "
        "JOIN SourceFactNodes ln ON ln.node_id=lo.row_id JOIN SourceExtractions lx ON lx.id=lo.extraction_id "
        "JOIN Sources ls ON ls.id=lx.source_id JOIN SourceFacts f ON f.extraction_id=lx.id "
        "JOIN SourceObservations bo ON bo.row_id=a.bank_row_id JOIN SourceFactNodes bn ON bn.node_id=bo.row_id "
        "JOIN SourceExtractions bx ON bx.id=bo.extraction_id JOIN Sources bs ON bs.id=bx.source_id "
        "ORDER BY a.set_id,a.ordinal"
    ).fetchall()
    ordinals = {}
    from parsetrail.core.loan_activity import MOHELA_PARSERS

    for (
        set_id,
        ordinal,
        outgoing,
        incoming,
        amount,
        currency,
        out_version,
        in_version,
        _loan,
        _bank,
        loan,
        bank,
        parser,
    ) in rows:
        owner = set_owners.get(set_id)
        out_item, in_item = by_key.get(keys.get(outgoing)), by_key.get(keys.get(incoming))
        is_active = set_id not in actions
        if (
            owner is None
            or ordinal != ordinals.get(set_id, 0)
            or type(amount) is not int
            or not 0 < amount < 2**63 - 1
            or currency != "USD"
            or out_item is None
            or in_item is None
            or out_item.version != out_version
            or in_item.version != in_version
            or out_item.direction != "outgoing"
            or in_item.direction != "incoming"
            or out_item.account_id == in_item.account_id
            or parser not in MOHELA_PARSERS
            or not (
                (loan in out_item.row_ids and bank in in_item.row_ids and out_item.kind == "origination")
                or (loan in in_item.row_ids and bank in out_item.row_ids and in_item.kind == "loan")
            )
            or (is_active and (out_item.status == "withdrawn" or in_item.status == "withdrawn"))
        ):
            raise _error()
        ordinals[set_id] = ordinal + 1
        if is_active and review_keys[owner] not in excluded:
            for item in (out_item, in_item):
                used[item.id] = used.get(item.id, 0) + amount
    if set(ordinals) != set(set_owners):
        raise _error()
    if validate_school:
        _validate_school(store, by_key, keys)
    for endpoint, amount, owner in store.connection.execute(
        "SELECT d.endpoint_id,d.amount_minor,r.key FROM LoanDirectSchoolUses d "
        "JOIN LoanResolutionReviews r ON r.review_id=d.review_id "
        "WHERE NOT EXISTS(SELECT 1 FROM LoanResolutionRetirements z WHERE z.review_id=d.review_id)"
    ):
        if owner not in excluded:
            key = keys[endpoint]
            used[key] = used.get(key, 0) + amount
    result = []
    for item in items:
        allocated = used.get(item.id, 0)
        if allocated < 0 or allocated > item.gross_minor or (allocated and item.status == "withdrawn"):
            raise _error("loan_clearing_overallocated")
        result.append(
            ClearingCapacity(
                item.id,
                item.row_ids,
                item.account_id,
                item.direction,
                item.gross_minor,
                allocated,
                item.gross_minor - allocated,
                item.version,
                item.status,
            )
        )
    return tuple(result)


def _validate_school(store, by_key, keys):
    from parsetrail.core.loan_activity import MOHELA_PARSERS
    from parsetrail.core.loan_resolution_types import LoanDirectSchoolSelection
    from parsetrail.core.storage_journals import read_journals

    rows = store.connection.execute(
        "SELECT r.key,r.reason,d.ordinal,d.endpoint_id,d.endpoint_version," + _reference() + ","
        "c.key,c.kind,c.role,c.currency,d.amount_minor,d.currency,d.accounting_date,d.date_provenance,"
        "d.reference,d.note,j.key,z.review_id IS NULL,q.active,x.parser_id "
        "FROM LoanDirectSchoolUses d JOIN LoanResolutionReviews r ON r.review_id=d.review_id "
        "JOIN Accounts c ON c.id=d.category_id JOIN JournalEntries j ON j.entry_id=d.entry_id "
        "JOIN CurrentJournalEntries q ON q.entry_id=d.entry_id "
        "JOIN SourceObservations o ON o.row_id=d.loan_row_id JOIN SourceFactNodes n ON n.node_id=o.row_id "
        "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
        "JOIN SourceFacts f ON f.extraction_id=x.id LEFT JOIN LoanResolutionRetirements z ON z.review_id=d.review_id "
        "ORDER BY d.review_id,d.ordinal"
    ).fetchall()
    entries = (
        {entry.key: entry for entry in read_journals(store.connection, entry_keys=tuple(r[16] for r in rows))}
        if rows
        else {}
    )
    if set(entries) != {
        row[0]
        for row in store.connection.execute(
            "SELECT key FROM JournalEntries WHERE key LIKE 'review:loan-resolution:%:school:%'"
        )
    }:
        raise _error("loan_school_use_integrity")
    accounts = store._ledger_accounts() if rows else {}
    school_links = set(
        store.connection.execute(
            "SELECT r.key,j.key FROM LoanResolutionEntryLinks l JOIN LoanResolutionReviews r ON r.review_id=l.review_id "
            "JOIN JournalEntries j ON j.entry_id=l.entry_id WHERE l.role='direct_school'"
        )
    )
    ordinals = {}
    for (
        review,
        reason,
        ordinal,
        endpoint,
        version,
        row,
        category,
        kind,
        role,
        account_currency,
        amount,
        currency,
        day,
        provenance,
        reference,
        note,
        entry_key,
        active,
        journal_active,
        parser,
    ) in rows:
        item = by_key.get(keys.get(endpoint))
        try:
            selected = LoanDirectSchoolSelection(row, category, amount, reference, note, date.fromisoformat(day))
            expected = school_entry(selected, review, ordinal, reason)
            valid = (
                item is not None
                and item.kind == "origination"
                and row in item.row_ids
                and item.version == version
                and parser in MOHELA_PARSERS
                and ordinal == ordinals.get(review, 0)
                and type(amount) is int
                and 0 < amount < 2**63 - 1
                and currency == account_currency == "USD"
                and (kind, role) == ("expense", "category")
                and selected.accounting_date.isoformat() == day
                and day == item.posting_date
                and provenance == "assumed"
                and 0 < len(reference.strip()) <= 500
                and 0 < len(note.strip()) <= 500
                and reference == reference.strip()
                and note == note.strip()
                and bool(active) == bool(journal_active)
                and (not active or item.status != "withdrawn")
                and entries.get(entry_key) == expected
                and (review, entry_key) in school_links
            )
            if not valid:
                raise ValueError
            validate_entry(expected, accounts, {}, {})
        except (ValueError, TypeError, KeyError):
            raise _error("loan_school_use_integrity") from None
        ordinals[review] = ordinal + 1


def capacities(store, *, excluding_review_ids=()):
    """Current available endpoints; embedded/full-expense owners remain unavailable."""
    from parsetrail.core.transactions import transaction_scope

    with transaction_scope(store):
        if excluding_review_ids:
            return _read(store, excluding_review_ids=excluding_review_ids)
        return store._read_snapshot_cached("guided_loan_capacities", lambda: _read(store))


def capacity_map(store, *, excluding_review_ids=()):
    return {item.endpoint_id: item for item in capacities(store, excluding_review_ids=excluding_review_ids)}


def has_amount_relationships(store):
    """Revision-scoped admission for optional projections on legacy consumers."""
    return store._read_snapshot_cached(
        "guided_loan_has_amount_relationships",
        lambda: (
            store.connection.execute(
                "SELECT 1 FROM ClearingAllocationSets UNION ALL SELECT 1 FROM LoanDirectSchoolUses "
                "UNION ALL SELECT 1 FROM AssetEventReceipts r JOIN AssetEventRevisions v ON v.revision_id=r.revision_id "
                "WHERE r.kind='loan' AND v.status='active' AND NOT EXISTS "
                "(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=v.revision_id) LIMIT 1"
            ).fetchone()
            is not None
        ),
    )


def require_unallocated(store, event_id):
    # Full legacy links retain their existing guard and error semantics.
    # This checks the additional partial/direct-school dependency explicitly.
    endpoints = tuple(
        row[0]
        for row in store.connection.execute(
            "SELECT p.id FROM ResolutionEndpoints p LEFT JOIN UnresolvedTransferLegs u ON u.event_id=p.unresolved_event_id "
            "LEFT JOIN LoanEvents l ON l.event_id=p.loan_event_id LEFT JOIN LoanOriginationEvents o ON o.event_id=p.origination_event_id "
            "WHERE u.key=? OR l.key=? OR o.key=?",
            (event_id, event_id, event_id),
        )
    )
    require_unallocated_ids(store, endpoints)


def require_unallocated_ids(store, endpoints):
    """Indexed guard for callers that already resolved typed endpoint IDs."""
    if not endpoints:
        return
    import json

    selected = json.dumps(endpoints)
    found = store.connection.execute(
        "SELECT 1 FROM ClearingAllocations a WHERE (a.outgoing_id IN (SELECT value FROM json_each(?)) "
        "OR a.incoming_id IN (SELECT value FROM json_each(?))) "
        "AND NOT EXISTS(SELECT 1 FROM ClearingAllocationSetActions z WHERE z.set_id=a.set_id) "
        "UNION ALL SELECT 1 FROM LoanDirectSchoolUses d WHERE d.endpoint_id IN (SELECT value FROM json_each(?)) "
        "AND NOT EXISTS(SELECT 1 FROM LoanResolutionRetirements z WHERE z.review_id=d.review_id) "
        "UNION ALL SELECT 1 FROM AssetEventReceipts r JOIN AssetEventRevisions v ON v.revision_id=r.revision_id "
        "WHERE r.endpoint_id IN (SELECT value FROM json_each(?)) AND v.status='active' AND NOT EXISTS "
        "(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=v.revision_id) LIMIT 1",
        (selected, selected, selected, selected),
    ).fetchone()
    if found:
        raise _error("loan_resolution_withdraw_allocation_before_correction")


def validate_allocation_history(store, *, deep=False):
    """Validate historical exact shapes as well as current combined capacities."""
    capacities(store)
    if deep:
        from parsetrail.core.loan_resolution import validate_review_history

        validate_review_history(store)

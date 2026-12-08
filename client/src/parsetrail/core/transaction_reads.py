"""Set-based ordinary transaction read model over admitted current SQL records."""

import json
from datetime import date

from parsetrail.core.cash_source_policy import (
    HSA_CASH_PARSER,
    cash_accounting_description,
    cash_tracking_scope,
    transfer_review_scope,
)
from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.financial_bindings import OBSERVATION_JOINS, REFERENCE_SQL
from parsetrail.core.journal_reads import ROW_ENTRY_SUPPORT_SQL, journal_index, selected_journal_entries
from parsetrail.core.ledger import Allocation
from parsetrail.core.liability_register import REGISTER_PARSER, RegisterActivityReviewRow
from parsetrail.core.loan_activity import MOHELA_PARSERS, unreviewed_status
from parsetrail.core.storage_ids import digest_bytes, observation_ids


def selected_current_bindings(connection, row_ids, *, _storage_ids=None):
    """Exact row/source/file binding precedence, projected for selected IDs."""
    identifiers = (
        observation_ids(connection, tuple(map(decode_source_allocation, row_ids)))
        if _storage_ids is None
        else _storage_ids
    )
    return dict(
        connection.execute(
            "SELECT "
            + REFERENCE_SQL
            + ",a.key FROM SourceObservations o"
            + OBSERVATION_JOINS
            + "LEFT JOIN RowAccountAssignments r ON r.row_id=o.row_id "
            "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id "
            "AND b.source_identity=o.source_account AND b.source_identity_form=o.source_account_form "
            "LEFT JOIN FileAccountAssertions f ON f.extraction_id=x.id "
            "LEFT JOIN Accounts a ON a.id=COALESCE(r.ledger_account_id,b.ledger_account_id,CASE WHEN o.source_account IS NULL THEN f.ledger_account_id END) "
            "WHERE o.row_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(identifiers.values()), separators=(",", ":")),),
        )
    )


def ordinary_review_rows(store, *, preferences, source_sha256=None, overlap_blocks=None, kind=None, row_ids=None):
    from parsetrail.core.profile_store import (
        BANK_CASH_STATEMENT_PARSERS,
        CARD_STATEMENT_PARSERS,
        CardPurchaseReviewRow,
        CashActivityReviewRow,
        ProfileFormatError,
        SourceInterpretationOwner,
        _category_purpose,
        _category_purposes,
    )

    connection = store.connection
    if row_ids is not None and (
        type(row_ids) is not frozenset or any(type(row_id) is not str or not row_id for row_id in row_ids)
    ):
        raise ProfileFormatError("ordinary_review_scope_invalid")
    if row_ids == frozenset():
        return (), 0
    clauses, arguments = [], []
    if source_sha256 is not None:
        clauses.append("s.sha256=?")
        try:
            arguments.append(digest_bytes(source_sha256))
        except ValueError:
            raise ProfileFormatError("ordinary_review_scope_invalid") from None
    selected_ids = None
    if row_ids is not None:
        try:
            selected_ids = observation_ids(connection, tuple(map(decode_source_allocation, row_ids)))
        except ValueError:
            raise ProfileFormatError("ordinary_review_scope_invalid") from None
        clauses.append("o.row_id IN (SELECT value FROM json_each(?))")
        arguments.append(json.dumps(sorted(selected_ids.values()), separators=(",", ":")))
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    args = tuple(arguments)
    accounts = {row[0]: row[1:] for row in connection.execute("SELECT key,name,kind,role,tracking_scope FROM Accounts")}
    from parsetrail.core.asset_acquisitions import records as acquisition_records

    acquisitions = {item.entry_key: item for item in acquisition_records(store) if item.kind != "financed"}
    if row_ids is None:
        bindings = {
            binding.row_id: binding.ledger_account_id for binding in store.current_account_bindings(source_sha256)
        }
        entries_by_row = journal_index(store).by_row
    else:
        bindings = selected_current_bindings(connection, row_ids, _storage_ids=selected_ids)
        uses = connection.execute(
            "SELECT " + REFERENCE_SQL + ",j.key FROM (" + ROW_ENTRY_SUPPORT_SQL + ") a "
            "JOIN CurrentJournalEntries c ON c.entry_id=a.entry_id AND c.active=1 JOIN JournalEntries j ON j.entry_id=a.entry_id "
            "JOIN SourceObservations o ON o.row_id=a.row_id"
            + OBSERVATION_JOINS
            + "WHERE a.row_id IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(selected_ids.values()), separators=(",", ":")),),
        ).fetchall()
        entries = selected_journal_entries(store, tuple(key for _row, key in uses))
        entries_by_row = {}
        for row, key in uses:
            entries_by_row.setdefault(row, []).append(entries[key])
    canonical = {account.id: store.canonical_account_id(account.id) for account in store.financial_accounts()}
    rows = connection.execute(
        "SELECT " + REFERENCE_SQL + ",lower(hex(s.sha256)),f.kind,x.parser_id,z.balance_scope,o.row_role,"
        "o.date_role,o.observed_date,o.date_provenance,o.amount_minor,o.amount_provenance,"
        "o.description_text,o.transaction_date_present,o.transaction_date_iso,o.transaction_date_provenance,"
        "o.posting_date_guess_present,o.posting_date_guess_iso,o.posting_date_guess_provenance,"
        "(SELECT count(*) FROM SourceObservationComponents c WHERE c.row_id=o.row_id) "
        "FROM SourceObservations o"
        + OBSERVATION_JOINS
        + "JOIN CurrentEffectiveOccurrences ea ON ea.row_id=o.row_id AND ea.authority_role='effective' "
        "JOIN SourceFacts f ON f.extraction_id=x.id "
        "JOIN SourceSections z ON z.section_id=o.section_id" + where + " ORDER BY s.sha256,z.ordinal,o.ordinal",
        args,
    ).fetchall()
    row_ids = {row[0] for row in rows}
    blocks = (
        overlap_blocks if overlap_blocks is not None else store.source_overlap_posting_blocks(tuple(sorted(row_ids)))
    )
    zeros = {
        row[0]: row[1:]
        for row in connection.execute(
            "SELECT " + REFERENCE_SQL + ",z.action,a.key,z.purpose FROM ZeroAmountReviews z "
            "JOIN (SELECT row_id,max(revision_id) revision_id FROM ZeroAmountReviews GROUP BY row_id) latest "
            "ON latest.revision_id=z.revision_id JOIN SourceObservations o ON o.row_id=z.row_id"
            + OBSERVATION_JOINS
            + "JOIN Accounts a ON a.id=z.category_id"
        )
    }
    from parsetrail.core.loan_notice_reviews import current_review_map

    notices = current_review_map(store)
    pending = dict(
        connection.execute(
            "SELECT " + REFERENCE_SQL + ",p.revision_id FROM PendingTransferReviews p "
            "JOIN (SELECT row_id,max(revision_id) revision_id FROM PendingTransferReviews GROUP BY row_id) latest "
            "ON latest.revision_id=p.revision_id JOIN SourceObservations o ON o.row_id=p.row_id"
            + OBSERVATION_JOINS
            + "WHERE p.action='pending'"
        )
    )
    origination_events = {
        event
        for (event,) in connection.execute(
            "SELECT e.key FROM LoanOriginationEvents e WHERE NOT EXISTS "
            "(SELECT 1 FROM LoanOriginationActions a WHERE a.event_id=e.event_id)"
        )
    }
    origination_expenses = dict(
        connection.execute(
            "SELECT e.key,c.key FROM LoanOriginationEvents e "
            "JOIN OriginationTransferFacts f ON f.event_id=e.event_id AND f.mode='expense' "
            "JOIN Accounts c ON c.id=e.destination_account_id "
            "WHERE NOT EXISTS(SELECT 1 FROM LoanOriginationActions a WHERE a.event_id=e.event_id)"
        )
    )
    loan_events = dict(
        connection.execute(
            "SELECT e.key,json_type(e.manifest,'$.bank')='null' FROM LoanEvents e WHERE NOT EXISTS "
            "(SELECT 1 FROM LoanEventActions a WHERE a.event_id=e.event_id)"
        )
    )
    transfer_events = dict(
        connection.execute(
            "SELECT e.key,CASE WHEN json_extract(e.pair_payload,'$.format')='settlement-2' "
            "THEN 'settlement' ELSE 'transfer' END FROM TransferEvents e WHERE NOT EXISTS "
            "(SELECT 1 FROM TransferEventActions a WHERE a.event_id=e.event_id)"
        )
    )
    leg_events = {
        event
        for (event,) in connection.execute(
            "SELECT e.key FROM UnresolvedTransferLegs e WHERE NOT EXISTS "
            "(SELECT 1 FROM UnresolvedTransferActions a WHERE a.event_id=e.event_id)"
        )
    }
    asset_events = {
        key: (kind, name)
        for key, kind, name in connection.execute(
            "SELECT DISTINCT ev.key,v.kind,v.name FROM AssetEventRevisions v "
            "JOIN AssetEventJournalLinks l ON l.revision_id=v.revision_id "
            "JOIN JournalEntryFacts f ON f.entry_id=l.entry_id JOIN JournalEvents ev ON ev.event_id=f.event_id "
            "WHERE v.status='active' AND NOT EXISTS(SELECT 1 FROM AssetEventRevisions n WHERE n.prior_revision_id=v.revision_id) "
            "AND l.purpose IN ('sale_proceeds','insurance_recovery','reused_loan')"
        )
    }
    matched = {
        identity
        for pair in connection.execute(
            "SELECT COALESCE(ou.key,ol.key,oo.key),COALESCE(iu.key,il.key,io.key) FROM TransferResolutionLinks l "
            "JOIN ResolutionEndpoints oe ON oe.id=l.outgoing_id LEFT JOIN UnresolvedTransferLegs ou ON ou.event_id=oe.unresolved_event_id "
            "LEFT JOIN LoanEvents ol ON ol.event_id=oe.loan_event_id LEFT JOIN LoanOriginationEvents oo ON oo.event_id=oe.origination_event_id "
            "JOIN ResolutionEndpoints ie ON ie.id=l.incoming_id LEFT JOIN UnresolvedTransferLegs iu ON iu.event_id=ie.unresolved_event_id "
            "LEFT JOIN LoanEvents il ON il.event_id=ie.loan_event_id LEFT JOIN LoanOriginationEvents io ON io.event_id=ie.origination_event_id "
            "WHERE NOT EXISTS(SELECT 1 FROM TransferResolutionActions a WHERE a.link_id=l.link_id)"
        )
        for identity in pair
    }
    from parsetrail.core.clearing_allocations import capacities, direct_school_uses, has_amount_relationships

    has_guided = has_amount_relationships(store)
    guided_capacities = {item.endpoint_id: item for item in capacities(store)} if has_guided else {}
    matched.update(
        item.endpoint_id for item in guided_capacities.values() if item.allocated_minor and item.remaining_minor == 0
    )
    school_by_row = {}
    for use in direct_school_uses(store) if has_guided else ():
        school_by_row.setdefault(use.loan_row_id, []).append(use)
    category_names = {key: item[0] for key, item in accounts.items()}
    result = []
    excluded = 0
    from parsetrail.core.evidence_authority_reads import structured_financial_scopes

    structured_scopes = structured_financial_scopes(store) if any(r[2] == "structured_export" for r in rows) else {}
    for raw in rows:
        (
            row_id,
            source,
            source_kind,
            parser,
            scope,
            role,
            date_role,
            source_day,
            source_provenance,
            amount,
            amount_provenance,
            description,
            has_transaction_day,
            transaction_day,
            transaction_provenance,
            has_guess,
            guessed_day,
            guessed_provenance,
            components,
        ) = raw
        row_kind = (
            structured_scopes.get(row_id)
            if source_kind == "structured_export"
            else "cash"
            if source_kind == "activity_export" or parser in BANK_CASH_STATEMENT_PARSERS | {HSA_CASH_PARSER}
            else "card"
            if parser in CARD_STATEMENT_PARSERS
            else "register"
            if parser == REGISTER_PARSER
            else None
        )
        supported_scope = source_kind in {"activity_export", "structured_export"} or scope == (
            cash_tracking_scope(parser) if row_kind == "cash" else "account_total"
        )
        if role != "activity" or row_kind is None or not supported_scope or kind is not None and row_kind != kind:
            excluded += int(role == "activity")
            continue
        bound_account_id = bindings.get(row_id)
        account_id = canonical.get(bound_account_id, bound_account_id)
        financial = accounts.get(account_id)
        account_name, financial_kind, account_role, tracking_scope = financial or (None, None, None, None)
        entries = entries_by_row.get(row_id, ())
        entry_key = category_id = purpose = effective_day = None
        allowed = ()
        candidate_day = source_day if date_role == "posting_date" else guessed_day if has_guess else None
        candidate_provenance = (
            source_provenance if date_role == "posting_date" else guessed_provenance if has_guess else None
        )
        if candidate_provenance == "unknown":
            candidate_day = None
        if row_kind == "register" and (
            date_role != "posting_date" or source_provenance not in {"observed", "derived"} or components
        ):
            candidate_day = None
        accounting_description = (
            cash_accounting_description(parser, cash_tracking_scope(parser), description)
            if row_kind == "cash"
            else description
        )
        if entries:
            status = "Already posted to the ledger"
            if len(entries) == 1:
                entry = entries[0]
                category = accounts.get(entry.postings[1].account_id) if len(entry.postings) == 2 else None
                if (
                    entry.origin == "imported"
                    and entry.reviewed
                    and len(entry.postings) == 2
                    and entry.postings[0].account_id == bound_account_id
                    and entry.postings[0].allocations == (Allocation(row_id, amount),)
                    and category is not None
                    and category[1:3] in {("expense", "category"), ("income", "category")}
                    and (
                        row_kind == "cash"
                        or entry.key.startswith("review:register:" if row_kind == "register" else "review:card:")
                    )
                ):
                    entry_key, category_id = entry.key, entry.postings[1].account_id
                    purpose = _category_purpose(amount, category[1])
                    allowed, effective_day = (purpose,), entry.posting_date.isoformat()
                    status = "Posted: " + category[0]
                elif entry.key in acquisitions:
                    acquisition = acquisitions[entry.key]
                    if (
                        acquisition.source_row_id == row_id
                        and acquisition.status == "active"
                        and entry.postings[0].account_id == bound_account_id
                    ):
                        entry_key = entry.key
                        purpose = "asset_purchase_return" if acquisition.kind == "return" else "asset_purchase"
                        allowed, effective_day = (purpose,), entry.posting_date.isoformat()
                        status = "Posted: " + acquisition.asset_name
        elif row_id in blocks:
            status = blocks[row_id]
        elif components:
            status = (
                "Outside cash activity scope"
                if row_kind == "cash"
                else "Header or summary charge needs separate review"
            )
        elif not amount:
            status = "Amount unavailable or zero"
        elif amount_provenance != "observed":
            status = "Source amount not observed"
        elif row_kind == "cash" and (date_role != "posting_date" or source_day is None):
            status = "Posting date needs review"
        elif row_kind != "cash" and candidate_day is None:
            status = "Posting date unavailable"
        elif account_id is None:
            status = "Assign a financial account first"
        elif tracking_scope != (cash_tracking_scope(parser) if row_kind == "cash" else "account_total"):
            status = "Tracking scope needs a supported source interpretation"
        elif account_role != "financial" or financial_kind != ("asset" if row_kind == "cash" else "liability"):
            status = (
                "Requires a bound asset account"
                if row_kind == "cash"
                else "Requires a bound account-total liability register"
                if row_kind == "register"
                else "Requires a bound card liability account"
            )
        elif accounting_description is None or row_kind != "cash" and not description:
            status = "Description needs review"
        elif row_kind == "card" and candidate_provenance == "assumed" and not preferences.allow_assumed_posting_dates:
            status, allowed = "Enable assumed dates or enter a corrected date", _category_purposes(amount)
        else:
            status, allowed = "Ready for purpose review", _category_purposes(amount)
        if amount == 0 and not components and amount_provenance == "observed":
            saved = zeros.get(row_id)
            if saved is not None and saved[0] == "reviewed":
                status, category_id, purpose = "Reviewed zero amount", saved[1], saved[2]
            else:
                status = "Ready for purpose review"
            allowed = ("expense", "expense_refund", "income", "income_adjustment")
        if parser in MOHELA_PARSERS and not entries:
            status, allowed = unreviewed_status(parser, description), ()
            if row_id in notices:
                status = "Zero activity acknowledged · no posting"
        owner = None
        if entry_key is None and entries:
            entry = entries[0]
            owner_kind, owner_event, label = "other", entry.event_id, "Reviewed in another activity workflow"
            if owner_event in asset_events:
                asset_event_kind, asset_event_name = asset_events[owner_event]
                purpose = "sale_proceeds" if asset_event_kind == "sale" else "insurance_recovery"
                owner_kind = "asset_event"
                label = (
                    ("Sale proceeds" if asset_event_kind == "sale" else "Insurance recovery") + " · " + asset_event_name
                )
                status = label
            elif owner_event in origination_events:
                owner_kind, label = "origination", "Reviewed loan origination"
                if owner_event in origination_expenses:
                    category_id, purpose = origination_expenses[owner_event], "expense"
                    label = "Reviewed loan-funded expense"
            elif owner_event in leg_events or loan_events.get(owner_event) is True or loan_events.get(owner_event) == 1:
                owner_kind = "resolution"
                capacity = guided_capacities.get(owner_event)
                label = (
                    "Posted loan/transfer · fully allocated"
                    if capacity and capacity.allocated_minor and not capacity.remaining_minor
                    else "Posted loan/transfer · partially allocated"
                    if capacity and capacity.allocated_minor
                    else "Posted transfer · matched"
                    if owner_event in matched
                    else "Posted transfer · awaiting match"
                )
            elif owner_event in transfer_events:
                owner_kind = transfer_events[owner_event]
                label = "Reviewed " + owner_kind
            elif owner_event in loan_events:
                owner_kind, label = "loan", "Reviewed loan payment"
            owner = SourceInterpretationOwner(row_id, owner_kind, owner_event, label)
        if row_kind == "cash":
            row = CashActivityReviewRow(
                row_id,
                source_day,
                description,
                amount,
                account_name,
                status,
                entry_key,
                category_id,
                purpose,
                allowed,
                tracking_scope,
                accounting_description,
                bool(description),
                source_provenance,
            )
        else:
            kwargs = (
                {
                    "transaction_date": date.fromisoformat(transaction_day) if transaction_day else None,
                    "transaction_date_provenance": transaction_provenance if has_transaction_day else None,
                    "financial_account_id": account_id,
                    "financial_account_kind": financial_kind,
                    "tracking_scope": tracking_scope,
                }
                if row_kind == "register"
                else {}
            )
            cls = RegisterActivityReviewRow if row_kind == "register" else CardPurchaseReviewRow
            row = cls(
                row_id,
                transaction_day if has_transaction_day else source_day,
                candidate_day,
                candidate_provenance if candidate_day else None,
                effective_day,
                description,
                amount,
                account_name,
                status,
                entry_key,
                category_id,
                purpose,
                allowed,
                **kwargs,
            )
        transfer = bool(
            (allowed or status == "Description needs review")
            and entry_key is None
            and amount
            and transfer_review_scope(financial_kind, tracking_scope)
            and owner is None
        )
        uses = school_by_row.get(row_id, ())
        categories = tuple(sorted({use.category_id for use in uses}))
        summary = (
            "Loan funding · "
            + "; ".join(
                f"{category_names.get(use.category_id, use.category_id)} ${use.amount_minor // 100}.{use.amount_minor % 100:02d}"
                for use in uses
            )
            if uses
            else ""
        )
        if owner is not None and owner.owner_kind == "asset_event":
            summary = owner.label
        notice = notices.get(row_id)
        if notice is not None:
            summary = "Zero activity acknowledged · no posting"
        result.append(
            (source, row_kind, row, account_id, transfer, owner, pending.get(row_id), categories, summary, notice)
        )
    return tuple(result), excluded

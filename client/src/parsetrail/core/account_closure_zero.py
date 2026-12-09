"""Reuse independent zero observations; never create a closing balance."""

import json
from datetime import date

from parsetrail.core.account_closure_types import ClosureZeroReference
from parsetrail.core.account_workspace import AccountWorkspaceReference


def facts(reference):
    if reference.origin == "structured":
        return (
            "structured-zero-1",
            reference.structured_fact_id,
            reference.date.isoformat(),
            reference.tracking_scope,
        )
    return (
        reference.source_section_id,
        reference.value_id,
        reference.date.isoformat(),
        reference.tracking_scope,
        reference.origin,
    )


def read(store, revision_ids):
    """One batch proof projection, retaining historical facts separately from current admission."""
    from parsetrail.core.account_consolidation import identity_map
    from parsetrail.core.source_values import SOURCE_VALUE_RULES

    result = {}
    identities = identity_map(store)
    query = (
        "SELECT r.lifecycle_revision_id,r.source_section_id,r.dated_value_id,r.zero_date,r.tracking_scope,r.origin,"
        "a.key,a.kind,z.closing_minor,z.closing_provenance,z.balance_scope,f.end_iso,f.end_provenance,x.parser_id,"
        "lower(hex(s.sha256)),"
        "EXISTS(SELECT 1 FROM SourceFactLocations l WHERE l.node_id=z.section_id AND l.field_code=5),"
        "EXISTS(SELECT 1 FROM SourceFactLocations l WHERE l.node_id=f.node_id AND l.field_code=2),"
        "(SELECT ba.key FROM CurrentExtractions h JOIN SourceAccountBindings b ON b.extraction_id=h.extraction_id "
        "JOIN Accounts ba ON ba.id=b.ledger_account_id "
        "WHERE h.extraction_id=x.id AND h.source_id=s.id AND b.source_identity=z.source_identity "
        "AND b.source_identity_form=z.source_identity_form LIMIT 1),"
        "va.key,v.value_date,v.amount_minor,v.tracking_scope,"
        "NOT EXISTS(SELECT 1 FROM DatedValueWithdrawals w WHERE w.value_id=v.value_id) "
        "AND NOT EXISTS(SELECT 1 FROM AccountDatedValues n WHERE n.corrects_value_id=v.value_id),"
        "EXISTS(SELECT 1 FROM AccountClosureReviews n WHERE n.terminal_value_id=v.value_id),"
        "json_extract(v.source_proof,'$.source_sha256'),a.id,v.origin,"
        "CASE WHEN v.origin='source' THEN (SELECT vba.key FROM Sources vs "
        "JOIN CurrentExtractions vh ON vh.source_id=vs.id JOIN SourceAccountBindings vb ON vb.extraction_id=vh.extraction_id "
        "JOIN Accounts vba ON vba.id=vb.ledger_account_id "
        "WHERE lower(hex(vs.sha256))=json_extract(v.source_proof,'$.source_sha256') "
        "AND vb.source_identity=json_extract(v.source_proof,'$.source_identity') "
        "AND vb.source_identity_form=json_extract(v.source_proof,'$.source_identity_form') "
        "LIMIT 1) ELSE NULL END,f.kind,a.tracking_scope "
        "FROM AccountClosureZeroReferences r JOIN AccountLifecycleDecisions l ON l.revision_id=r.lifecycle_revision_id "
        "JOIN Accounts a ON a.id=l.account_id LEFT JOIN SourceSections z ON z.section_id=r.source_section_id "
        "LEFT JOIN SourceExtractions x ON x.id=z.extraction_id LEFT JOIN Sources s ON s.id=x.source_id "
        "LEFT JOIN SourceFacts f ON f.extraction_id=x.id LEFT JOIN AccountDatedValues v ON v.value_id=r.dated_value_id "
        "LEFT JOIN Accounts va ON va.id=v.account_id "
        "WHERE r.lifecycle_revision_id IN (SELECT value FROM json_each(?))"
    )
    for row in store.connection.execute(query, (json.dumps(revision_ids),)):
        revision, section, value, raw_day, scope, origin, account, kind = row[:8]
        valid = True
        if origin == "statement":
            rule = SOURCE_VALUE_RULES.get(row[13])
            valid = (
                rule is not None
                and (rule.financial_kind, rule.tracking_scope) == (kind, scope)
                and row[8] == 0
                and row[9] in {"observed", "derived"}
                and row[10] == scope
                and row[11] == raw_day
                and row[12] in {"observed", "derived"}
                and row[15]
                and row[16]
                and row[28] == "statement"
            )
            reference = AccountWorkspaceReference("original", account, row[14])
            active = identities.get(row[17], row[17]) == account and row[29] == scope
            basis = "Imported statement zero balance"
        else:
            valid = (
                origin == "reviewed"
                and identities.get(row[18], row[18]) == account
                and row[19] == raw_day
                and row[20] == 0
                and row[21] == scope
                and not row[23]
            )
            reference = AccountWorkspaceReference("dated_value", account, row[24], value_id=value)
            active = bool(
                row[22] and row[29] == scope and (row[26] != "source" or identities.get(row[27], row[27]) == account)
            )
            basis = "Independently reviewed zero balance"
        if not valid:
            from parsetrail.core.profile_store import ProfileFormatError

            raise ProfileFormatError("account_closure_zero_history_integrity")
        result[revision] = (
            ClosureZeroReference(date.fromisoformat(raw_day), scope, origin, reference, section, value, basis),
            active,
        )
    structured = tuple(
        store.connection.execute(
            "SELECT r.lifecycle_revision_id,r.fact_id,r.zero_date,r.tracking_scope,a.key "
            "FROM AccountClosureStructuredZeroReferences r JOIN AccountLifecycleDecisions l "
            "ON l.revision_id=r.lifecycle_revision_id JOIN Accounts a ON a.id=l.account_id "
            "WHERE r.lifecycle_revision_id IN (SELECT value FROM json_each(?))",
            (json.dumps(revision_ids),),
        )
    )
    if structured:
        from parsetrail.core.account_structured_activity import historical_zeros

        records = historical_zeros(store, tuple(row[1] for row in structured))
        for revision, local, raw_day, scope, owner in structured:
            record = records.get(local)
            if (
                revision in result
                or record is None
                or record.portfolio_minor != 0
                or record.portfolio_date.isoformat() != raw_day
                or scope != "account_total"
            ):
                from parsetrail.core.profile_store import ProfileFormatError

                raise ProfileFormatError("account_closure_zero_history_integrity")
            reference = AccountWorkspaceReference(
                "original",
                owner,
                record.source_sha256,
                structured_node_reference=record.portfolio_node_reference,
            )
            result[revision] = (
                ClosureZeroReference(
                    record.portfolio_date,
                    scope,
                    "structured",
                    reference,
                    basis=record.source_format + " observed portfolio zero at its stated as-of date",
                    structured_fact_id=local,
                    source_format=record.source_format,
                ),
                record.current and record.effective and identities.get(record.account_id, record.account_id) == owner,
            )
    return result


def eligible(store, account, scope, balance_date, balance):
    from parsetrail.core.account_workspace import _all_observed, _reviewed_points, _sections, _value_rows

    if balance != 0 or balance_date is None:
        return None
    sections = _sections(store, scope)
    observed, _ = _all_observed(store, account, scope, sections)
    own_values = {
        row[0]
        for row in store.connection.execute(
            "SELECT terminal_value_id FROM AccountClosureReviews WHERE terminal_value_id IS NOT NULL"
        )
    }
    values = tuple(row for row in _value_rows(store, scope) if row[0] not in own_values)
    points = tuple(
        p
        for p in (*observed, *_reviewed_points(values))
        if p.date == balance_date and p.date <= date.today() and p.tracking_scope == account.tracking_scope
    )
    if not points or any(p.debit_minor != 0 or p.status == "conflict" for p in points):
        return None
    for point in points:
        reference = point.references[0]
        if reference.structured_node_reference is not None:
            from parsetrail.core.account_structured_activity import records

            record = next(
                r for r in records(store, scope) if r.portfolio_node_reference == reference.structured_node_reference
            )
            return ClosureZeroReference(
                point.date,
                point.tracking_scope,
                "structured",
                reference,
                basis=record.source_format + " observed portfolio zero at its stated as-of date",
                structured_fact_id=record.local_id,
                source_format=record.source_format,
            )
        if reference.value_id is not None:
            if (
                reference.source_sha256
                and store.connection.execute(
                    "SELECT 1 FROM AccountDatedValues v JOIN Sources s ON lower(hex(s.sha256))=json_extract(v.source_proof,'$.source_sha256') "
                    "JOIN CurrentExtractions h ON h.source_id=s.id JOIN SourceAccountBindings b ON b.extraction_id=h.extraction_id "
                    "JOIN Accounts a ON a.id=b.ledger_account_id WHERE v.value_id=? "
                    "AND b.source_identity=json_extract(v.source_proof,'$.source_identity') "
                    "AND b.source_identity_form=json_extract(v.source_proof,'$.source_identity_form') "
                    "AND a.key IN (SELECT value FROM json_each(?))",
                    (reference.value_id, scope),
                ).fetchone()
                is None
            ):
                continue
            return ClosureZeroReference(
                point.date,
                point.tracking_scope,
                "reviewed",
                reference,
                value_id=reference.value_id,
                basis="Independently reviewed zero balance",
            )
        # The source point identifier includes its raw section identity; avoid
        # matching another section in a shared multi-account PDF by source alone.
        candidates = [r for r in sections if "source:" + r[1] + ":" + r[13] == point.point_id]
        for row in candidates:
            section = store.connection.execute(
                "SELECT z.section_id FROM SourceSections z JOIN SourceExtractions x ON x.id=z.extraction_id "
                "JOIN Sources s ON s.id=x.source_id JOIN CurrentExtractions h ON h.extraction_id=x.id "
                "WHERE lower(hex(s.sha256))=? AND z.source_identity=? AND z.source_identity_form=?",
                (row[1], row[13], row[14]),
            ).fetchone()
            if section:
                return ClosureZeroReference(
                    point.date,
                    point.tracking_scope,
                    "statement",
                    reference,
                    source_section_id=section[0],
                    basis="Imported statement zero balance",
                )
    return None

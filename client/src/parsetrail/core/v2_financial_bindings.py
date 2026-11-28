"""Current extraction-owned binding projections with portable boundary keys."""

from parsetrail.core.v2_storage_ids import digest_bytes

REFERENCE_SQL = "'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id))"
OBSERVATION_JOINS = (
    " JOIN SourceFactNodes n ON n.node_id=o.row_id AND n.extraction_id=o.extraction_id "
    "JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id "
    "JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id "
)


def current_bindings(connection, source_sha256=None):
    where, args = ("", ()) if source_sha256 is None else (" WHERE s.sha256=?", (digest_bytes(source_sha256),))
    return tuple(
        connection.execute(
            "SELECT " + REFERENCE_SQL + ",a.key,CASE WHEN r.ledger_account_id IS NOT NULL THEN 'row' "
            "WHEN b.ledger_account_id IS NOT NULL THEN 'source' "
            "WHEN o.source_account IS NULL AND f.ledger_account_id IS NOT NULL THEN 'file' END "
            "FROM SourceObservations o"
            + OBSERVATION_JOINS
            + "JOIN SourceSections section ON section.section_id=o.section_id "
            "LEFT JOIN RowAccountAssignments r ON r.row_id=o.row_id "
            "LEFT JOIN SourceAccountBindings b ON b.extraction_id=x.id AND b.source_identity=o.source_account "
            "AND b.source_identity_form=o.source_account_form LEFT JOIN FileAccountAssertions f ON f.extraction_id=x.id "
            "LEFT JOIN Accounts a ON a.id=COALESCE(r.ledger_account_id,b.ledger_account_id,CASE WHEN o.source_account IS NULL THEN f.ledger_account_id END)"
            + where
            + " ORDER BY s.sha256,section.ordinal,o.ordinal",
            args,
        )
    )


def source_bindings(connection):
    return tuple(
        connection.execute(
            "SELECT lower(hex(s.sha256)),b.source_identity,b.source_identity_form,a.key "
            "FROM SourceAccountBindings b JOIN SourceExtractions x ON x.id=b.extraction_id "
            "JOIN Sources s ON s.id=x.source_id JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id "
            "JOIN Accounts a ON a.id=b.ledger_account_id ORDER BY s.sha256,b.source_identity,b.source_identity_form"
        )
    )


def file_bindings(connection):
    return tuple(
        connection.execute(
            "SELECT lower(hex(s.sha256)),a.key FROM FileAccountAssertions b JOIN SourceExtractions x ON x.id=b.extraction_id "
            "JOIN Sources s ON s.id=x.source_id JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id "
            "JOIN Accounts a ON a.id=b.ledger_account_id ORDER BY s.sha256"
        )
    )


def row_bindings(connection):
    return tuple(
        connection.execute(
            "SELECT lower(hex(s.sha256))," + REFERENCE_SQL + ",a.key FROM RowAccountAssignments b "
            "JOIN SourceObservations o ON o.row_id=b.row_id"
            + OBSERVATION_JOINS
            + "JOIN Accounts a ON a.id=b.ledger_account_id ORDER BY s.sha256,o.row_id"
        )
    )

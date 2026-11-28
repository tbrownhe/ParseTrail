"""Financial reads join compact keys without loading archives or losing exact sums."""

from datetime import date

from parsetrail.core.ledger import JournalEntry, Posting
from parsetrail.core.v2_extraction_canonical import source_observation_reference
from parsetrail.core.v2_financial_bindings import current_bindings, file_bindings, row_bindings, source_bindings
from parsetrail.core.v2_financial_read_facts import read_report_observations
from parsetrail.core.v2_journal_reads import exact_grouped_postings, journal_index, read_journal_entries
from parsetrail.core.v2_storage_journals import insert_journal, read_current_consumption, read_source_uses

from .test_v2_storage_journals import profile  # noqa: F401


def test_scalar_report_has_two_reads_qualified_keys_and_current_head_scope(profile):  # noqa: F811
    db, evidence, _ = profile
    statements = []
    db.set_trace_callback(statements.append)
    grouped = read_report_observations(db)
    db.set_trace_callback(None)
    assert len(statements) == 2
    rows = grouped[evidence.source_sha256]
    assert tuple(row.row_id for row in rows) == tuple(
        source_observation_reference(evidence, row.row_id) for row in evidence.payload.rows
    )
    assert rows[0].amount.minor == -105
    assert all("SourceOriginals" not in sql and "SourceFactLocations" not in sql for sql in statements)
    db.execute("DELETE FROM CurrentExtractions")
    assert read_report_observations(db) == {}


def test_grouped_totals_keep_public_account_keys_and_exact_overflow_fallback(profile):  # noqa: F811
    db, _, entry = profile
    insert_journal(db, entry)
    assert exact_grouped_postings(
        db, start=date(2026, 1, 1), end=date(2026, 2, 1), account_kind="expense", openings=(entry.key,)
    ) == (("expense", 1, 105),)
    huge = 2**62
    value = JournalEntry(
        "large",
        "large-event",
        date(2026, 1, 16),
        "Exact synthetic sum",
        (Posting("bank", huge), Posting("bank", huge), Posting("expense", -huge), Posting("expense", -huge)),
        reviewed=True,
    )
    insert_journal(db, value)
    assert exact_grouped_postings(db, start=date(2026, 1, 16), end=date(2026, 1, 17), financial=True) == (
        ("bank", 0, 2**63),
    )


def test_normalized_journal_index_has_qualified_consumption_and_no_manifest_reads(profile):  # noqa: F811
    db, evidence, entry = profile
    physical, _ = insert_journal(db, entry)
    row = db.execute("SELECT row_id FROM SourceObservations ORDER BY ordinal LIMIT 1").fetchone()[0]
    db.execute("INSERT INTO JournalAllocations VALUES(?,?,?)", (physical, row, -105))

    class Store:
        connection = db

        def profile_revision(self):
            return 1

    store = Store()
    statements = []
    db.set_trace_callback(statements.append)
    index = journal_index(store)
    db.set_trace_callback(None)
    reference = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
    assert index.by_row == {reference: [entry]}
    assert index.consumption == {reference: -105}
    assert index.active == {entry.key: entry}
    assert len(statements) == 6
    assert all("payload" not in sql and "SourceOriginals" not in sql for sql in statements)
    assert journal_index(store) is index
    assert read_journal_entries(db, entry_keys=(entry.key,)) == (entry,)
    assert read_current_consumption(db) == {reference: -105}
    assert read_source_uses(db, "JournalAllocations") == ((entry.key, reference, -105),)


def test_current_binding_queries_keep_row_precedence_and_portable_account_keys(profile):  # noqa: F811
    db, evidence, _ = profile
    extraction = db.execute("SELECT id FROM SourceExtractions").fetchone()[0]
    bank = db.execute("SELECT id FROM Accounts WHERE key='bank'").fetchone()[0]
    other = db.execute(
        "INSERT INTO Accounts(key,name,kind,currency,role,purpose) "
        "VALUES('bank-two','Other bank','asset','USD','financial','normal') RETURNING id"
    ).fetchone()[0]
    row = db.execute("SELECT row_id FROM SourceObservations ORDER BY ordinal LIMIT 1").fetchone()[0]
    db.execute("INSERT INTO FileAccountAssertions VALUES(?,?)", (extraction, bank))
    db.execute("INSERT INTO RowAccountAssignments VALUES(?,?)", (row, other))
    first, second = (source_observation_reference(evidence, item.row_id) for item in evidence.payload.rows)
    assert current_bindings(db) == ((first, "bank-two", "row"), (second, "bank", "file"))
    assert source_bindings(db) == ()
    assert file_bindings(db) == ((evidence.source_sha256, "bank"),)
    assert row_bindings(db) == ((evidence.source_sha256, first, "bank-two"),)

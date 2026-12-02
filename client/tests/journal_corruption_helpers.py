"""Forensic damage fixtures for immutable SQL journals, never normal writers.

Restore every guard after bypassing it. These helpers intentionally permit an
invalid body or forged digest so independent admission/semantic audits are tested.
They do not change source-use rows or saved receipt/decision proofs.
"""

from __future__ import annotations

import hashlib
import json


def replace_journal_record(connection, key, serialized, *, coherent_digest=True):
    owned = not connection.in_transaction
    foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
    if owned:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("BEGIN")
    try:
        _replace_journal_record(connection, key, serialized, coherent_digest=coherent_digest)
    except BaseException:
        if owned:
            connection.rollback()
        raise
    else:
        if owned:
            connection.commit()
    finally:
        if owned:
            connection.execute(f"PRAGMA foreign_keys={foreign_keys}")


def _replace_journal_record(connection, key, serialized, *, coherent_digest):
    try:
        document = json.loads(serialized) if isinstance(serialized, (str, bytes)) else serialized
    except (ValueError, TypeError):
        document = None
    entry_id = connection.execute("SELECT entry_id FROM JournalEntries WHERE key=?", (key,)).fetchone()[0]
    tables = ("JournalEntries", "JournalEntryFacts", "JournalPostings", "JournalPostingAllocations", "JournalEvents")
    placeholders = ",".join("?" for _ in tables)
    guards = connection.execute(
        f"SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name IN ({placeholders}) ORDER BY name",
        tables,
    ).fetchall()
    ignore_checks = connection.execute("PRAGMA ignore_check_constraints").fetchone()[0]
    foreign_keys = connection.execute("PRAGMA foreign_keys").fetchone()[0]
    # Outside-writer corruption must also exercise missing references rather than
    # having the normal FK writer guard prevent the fixture from being created.
    if not connection.in_transaction:
        connection.execute("PRAGMA foreign_keys=OFF")
    connection.execute("PRAGMA ignore_check_constraints=ON")
    try:
        for name, _sql in guards:
            connection.execute('DROP TRIGGER "' + name.replace('"', '""') + '"')
        if not isinstance(document, dict):
            connection.execute("UPDATE JournalEntries SET canonical_sha256=zeroblob(32) WHERE entry_id=?", (entry_id,))
            return
        event = connection.execute("SELECT event_id FROM JournalEvents WHERE key=?", (document["event_id"],)).fetchone()
        if event is None:
            event = connection.execute(
                "INSERT INTO JournalEvents(key) VALUES (?) RETURNING event_id", (document["event_id"],)
            ).fetchone()
        connection.execute(
            "UPDATE JournalEntryFacts SET event_id=?,posting_date=?,description=?,origin=?,reviewed=?,reason=? WHERE entry_id=?",
            (
                event[0],
                document["posting_date"],
                document["description"],
                document["origin"],
                document["reviewed"],
                document["reason"],
                entry_id,
            ),
        )
        connection.execute("DELETE FROM JournalPostingAllocations WHERE entry_id=?", (entry_id,))
        connection.execute("DELETE FROM JournalPostings WHERE entry_id=?", (entry_id,))
        for ordinal, posting in enumerate(document["postings"]):
            account = connection.execute("SELECT id FROM Accounts WHERE key=?", (posting["account_id"],)).fetchone()
            connection.execute(
                "INSERT INTO JournalPostings VALUES (?,?,?,?)",
                (entry_id, ordinal, account[0] if account is not None else -1, posting["amount_minor"]),
            )
            for number, allocation in enumerate(posting["allocations"]):
                reference = allocation["observation_id"]
                source, derived = None, None
                if reference.startswith("source:v1:") and len(reference) == 204:
                    from parsetrail.core.evidence_reference import decode_source_allocation
                    from parsetrail.core.storage_ids import observation_ids

                    decoded = decode_source_allocation(reference)
                    source = observation_ids(connection, (decoded,), current=False).get(decoded, -1)
                elif reference.startswith("derived:v1:"):
                    found = connection.execute(
                        "SELECT observation_id FROM DerivedFinancialObservations WHERE key=?", (reference[11:],)
                    ).fetchone()
                    derived = found[0] if found else -1
                else:
                    source = -1
                connection.execute(
                    "INSERT INTO JournalPostingAllocations VALUES (?,?,?,?,?,?)",
                    (entry_id, ordinal, number, source, derived, allocation["amount_minor"]),
                )
        if coherent_digest:
            canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
            connection.execute(
                "UPDATE JournalEntries SET canonical_sha256=? WHERE entry_id=?",
                (hashlib.sha256(canonical).digest(), entry_id),
            )
    finally:
        for _name, sql in guards:
            connection.execute(sql)
        connection.execute(f"PRAGMA ignore_check_constraints={ignore_checks}")
        if not connection.in_transaction:
            connection.execute(f"PRAGMA foreign_keys={foreign_keys}")


def insert_fixture_journal(connection, entry):
    """Create a complete sealed fixture; never bypass normal SQL validity guards."""
    from parsetrail.core.storage_journals import configure_journal_connection, decode_journal, insert_journal

    if isinstance(entry, str):
        entry = decode_journal(entry)
    configure_journal_connection(connection)
    owned = not connection.in_transaction
    if owned:
        connection.execute("BEGIN")
    try:
        identifier, created = insert_journal(connection, entry)
        assert created
    except BaseException:
        if owned:
            connection.rollback()
        raise
    else:
        if owned:
            connection.commit()
        return identifier

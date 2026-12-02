"""Inspect and deliberately damage typed receipt fixtures without runtime aliases."""

from parsetrail.core import compact_receipts as compact


def checked_receipt(connection):
    owned = not connection.in_transaction
    if owned:
        connection.execute("BEGIN")
    try:
        row = connection.execute(
            "SELECT " + ",".join(compact._HEADER_FIELDS) + " FROM CompactPostingReceipts ORDER BY id DESC"
        ).fetchone()
        _header, logical, result = compact._checked(connection, row)
        return logical["request"], result
    finally:
        if owned:
            connection.rollback()


def delete_receipts(connection):
    """Forensic removal of receipt and children, preserving all original guards."""
    assert not connection.in_transaction
    tables = tuple(compact._FIELDS) + ("CompactPostingReceipts",)
    connection.execute("BEGIN")
    connection.execute("PRAGMA defer_foreign_keys=ON")
    try:
        for table in tables:
            name = "immutable_" + table + "_delete"
            trigger = connection.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
            connection.execute("DROP TRIGGER " + name)
            connection.execute("DELETE FROM " + table)
            connection.execute(trigger)
        connection.commit()
    except BaseException:
        connection.rollback()
        raise

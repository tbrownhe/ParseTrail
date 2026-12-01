"""Synthetic allocation comparison; no owner documents or profile are accessed."""

import hashlib
import sqlite3
import time


def measure_location_layouts(associations=162_776, distinct=49_343):
    columns = "kind TEXT,page INTEGER,line INTEGER,end_line INTEGER,row INTEGER,column INTEGER,sheet TEXT,start INTEGER,end INTEGER,location_ordinal INTEGER,x0 REAL,y0 REAL,x1 REAL,y1 REAL,sha256 BLOB,fingerprint_version TEXT"
    values = []
    for index in range(distinct):
        kind = index % 10
        base = [None] * 16
        base[0:2] = ["pdf_table_row" if kind == 0 else "pdf_chars" if kind == 1 else "pdf_line", 1 + index // 20_000]
        if kind == 0:
            base[4] = 1 + index % 20_000
            base[10:14] = [1.25, 2.5, 100.5, 110.75]
        elif kind == 1:
            base[7:9] = [index, index + 5]
        else:
            base[2] = 1 + index % 20_000
        values.append(tuple(base))
    results = {}
    for layout in ("inline", "interned"):
        connection = sqlite3.connect(":memory:")
        connection.execute("PRAGMA page_size=4096")
        if layout == "inline":
            connection.execute(
                f"CREATE TABLE Links(node_id INTEGER,field INTEGER,ordinal INTEGER,{columns},PRIMARY KEY(node_id,field,ordinal)) WITHOUT ROWID"
            )
        else:
            connection.execute(
                f"CREATE TABLE Locations(id INTEGER PRIMARY KEY,extraction_id INTEGER,fingerprint BLOB,{columns},UNIQUE(extraction_id,fingerprint),UNIQUE(id,extraction_id))"
            )
            connection.execute(
                "CREATE TABLE Links(node_id INTEGER,field INTEGER,ordinal INTEGER,extraction_id INTEGER,location_id INTEGER,PRIMARY KEY(node_id,field,ordinal)) WITHOUT ROWID"
            )
        start = time.perf_counter()
        if layout == "inline":
            connection.executemany(
                "INSERT INTO Links VALUES (" + ",".join("?" for _ in range(19)) + ")",
                ((index // 5, index % 5, 0, *values[index % distinct]) for index in range(associations)),
            )
        else:
            connection.executemany(
                "INSERT INTO Locations VALUES (" + ",".join("?" for _ in range(19)) + ")",
                (
                    (index + 1, 1, hashlib.sha256(repr(value).encode()).digest(), *value)
                    for index, value in enumerate(values)
                ),
            )
            connection.executemany(
                "INSERT INTO Links VALUES (?,?,?,?,?)",
                ((index // 5, index % 5, 0, 1, 1 + index % distinct) for index in range(associations)),
            )
        connection.commit()
        elapsed = time.perf_counter() - start
        query = (
            "SELECT * FROM Links ORDER BY node_id,field,ordinal"
            if layout == "inline"
            else "SELECT l.node_id,l.field,l.ordinal,"
            + ",".join("v." + name.split()[0] for name in columns.split(","))
            + " FROM Links l JOIN Locations v ON v.id=l.location_id ORDER BY l.node_id,l.field,l.ordinal"
        )
        read_start = time.perf_counter()
        rows = connection.execute(query).fetchall()
        read_seconds = time.perf_counter() - read_start
        assert len(rows) == associations
        assert rows[-1][3:] == values[(associations - 1) % distinct]
        size = connection.execute("PRAGMA page_count").fetchone()[0] * 4096
        results[layout] = {"allocated_bytes": size, "insert_seconds": elapsed, "read_seconds": read_seconds}
        connection.close()
    return results


def test_compact_location_layout_measurement():
    results = measure_location_layouts()
    print(results)
    assert all(row["allocated_bytes"] > 0 for row in results.values())

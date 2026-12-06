"""Bounded synthetic read journey, including unrelated admitted source rows."""

import sqlite3
from datetime import date, timedelta
from time import perf_counter

from parsetrail.core.loan_payments import digest
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.storage_ids import digest_bytes, entity_ids
from parsetrail.core.transactions import transaction_scope

from .test_ordinary_batch import DEFINITION


def test_history_preview_and_confirm_cost_does_not_query_per_point_or_decode_sources(tmp_path):
    measurements = []
    for assets, points, sources in ((1, 1, 0), (25, 80, 2000)):
        path = tmp_path / f"{assets}.db"
        with ProfileStore.create(path) as store:
            if sources:
                source = (
                    "Date,Account,Description,Amount,ReportedBalance\n"
                    + "".join(
                        f"10/01/2026,Checking A,Unrelated synthetic item {number},-$0.01,Unavailable\n"
                        for number in range(sources)
                    )
                ).encode()
                evidence = build_source_evidence(source, DEFINITION, suffix=".csv")
                store.import_source(source, DEFINITION, evidence, suffix=".csv")
            for number in range(assets):
                store.add_financial_account(
                    FinancialAccount(f"asset:{number}", f"Asset {number}", "asset", None, product_type="tangible_asset")
                )
            with store._atomic_write("synthetic_values"):
                accounts = entity_ids(store.connection, "account", tuple(f"asset:{number}" for number in range(assets)))
                rows = []
                for asset in range(assets):
                    for point in range(points):
                        number = len(rows) + 1
                        day = (date(2026, 1, 1) + timedelta(days=point)).isoformat()
                        record = (number, f"asset:{asset}", day, 100001 + point, 0, "Synthetic observation")
                        created = "2026-12-05T00:00:00+00:00"
                        rows.append(
                            (
                                number,
                                accounts[record[1]],
                                *record[2:],
                                digest_bytes(digest([*record, created])),
                                created,
                            )
                        )
                store.connection.executemany("INSERT INTO TangibleAssetValues VALUES (?,?,?,?,?,?,?,?)", rows)
            for action in range(5 if assets > 1 else 0):
                frame = store.tangible_asset_value_history(f"asset:{action}")
                revision = frame.observations[0].revisions[-1]
                store.correct_tangible_asset_value(
                    revision.observation_id,
                    expected_revision_id=revision.revision_id,
                    expected_version=revision.version,
                    value_date=date(2025, 12, 31),
                    amount_minor=100003,
                    annual_rate_basis_points=0,
                    reason="Synthetic backward correction",
                    expected_profile_revision=frame.profile_revision,
                    expected_history_sha256=frame.proof_sha256,
                    request_id=f"fixture-correction:{action}",
                )
        with ProfileStore.open(path) as store:
            reads, queries = [], []

            def authorizer(action, table, column, _database, _trigger, reads=reads):
                if action == sqlite3.SQLITE_READ:
                    reads.append((table, column))
                return sqlite3.SQLITE_OK

            store.connection.set_authorizer(authorizer)
            store.connection.set_trace_callback(queries.append)

            def measured(name, operation, queries=queries, assets=assets, points=points, sources=sources):
                queries.clear()
                started = perf_counter()
                result = operation()
                milliseconds = (perf_counter() - started) * 1000
                selects = sum(query.lstrip().upper().startswith(("SELECT", "WITH")) for query in queries)
                measurements.append((assets, assets * points, sources, name, round(milliseconds, 3), selects))
                return result, selects

            frame, cold = measured("fresh history", lambda: store.tangible_asset_value_history("asset:0"))
            frame, warm = measured("warm command history", lambda: store.tangible_asset_value_history("asset:0"))
            with transaction_scope(store):
                frame, _ = measured("owned history", lambda: store.tangible_asset_value_history("asset:0"))
                _, reused = measured("same snapshot history", lambda: store.tangible_asset_value_history("asset:0"))
                assert reused <= 1
            root = frame.observations[0].observation_id
            preview, previews = measured(
                "preview",
                lambda root=root: store.preview_tangible_asset_value(
                    "asset:0",
                    action="correct",
                    observation_id=root,
                    value_date=date(2025, 12, 30),
                    amount_minor=77777,
                    annual_rate_basis_points=0,
                    reason="Measured correction",
                ),
            )
            result, confirms = measured(
                "confirm",
                lambda root=root, preview=preview: store.correct_tangible_asset_value(
                    root,
                    expected_revision_id=preview.expected_revision_id,
                    expected_version=preview.expected_version,
                    value_date=date(2025, 12, 30),
                    amount_minor=77777,
                    annual_rate_basis_points=0,
                    reason="Measured correction",
                    expected_profile_revision=preview.history.profile_revision,
                    expected_history_sha256=preview.history.proof_sha256,
                    request_id="measured-confirm",
                ),
            )
            assert result.replacement_revision_id is not None
            assert cold < 100 and warm < 100 and previews < 120 and confirms < 160
            assert not any(table == "SourceOriginals" for table, _column in reads)
            store.connection.set_authorizer(None)
            store.connection.set_trace_callback(None)
            store.audit_profile()
    print("asset-count,value-points,source-rows,operation,ms,SELECTs:", measurements)
    assert measurements[6][5] <= measurements[0][5] + 3

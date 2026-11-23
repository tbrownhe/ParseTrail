"""Repeated archive validation is shared only within an unchanged operation."""

from parsetrail.core.v2_loan_history_lines import parse_loan_history
from parsetrail.core.v2_profile_store import V2ProfileStore

from devtools.parser_engine_pilot import test_loan_history_lines as capital

from .test_v2_loan_payments import PREFERENCES, _profile


def test_multiple_loan_components_share_one_overlap_inventory(tmp_path, monkeypatch):
    evidence = parse_loan_history(
        capital.DEFINITION,
        capital.lines(
            changes={
                5: "01/16/2026 Payment Received -$100.00 -$10.00 = -$110.00",
            }
        ),
    )
    path = tmp_path / "components.db"
    _profile(path, evidence=evidence)
    with V2ProfileStore.open(path) as store:
        calls = 0
        original = store._source_overlap_index

        def counted(**kwargs):
            nonlocal calls
            calls += 1
            return original(**kwargs)

        monkeypatch.setattr(store, "_source_overlap_index", counted)
        store.connection.execute("BEGIN")
        try:
            rows = store._loan_component_rows(PREFERENCES, source_sha256=evidence.source_sha256)
            assert len(rows) == 2 and all(row.eligible for row in rows)
            assert calls == 1
        finally:
            store.connection.execute("ROLLBACK")


def test_lender_only_manifest_does_not_build_unused_bank_inventory(tmp_path, monkeypatch):
    path = tmp_path / "lender-only.db"
    _bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:

        def unused_bank_inventory(*_args, **_kwargs):
            raise AssertionError("A lender-only posting has no selected bank evidence")

        monkeypatch.setattr(store, "_transfer_movements", unused_bank_inventory)
        store.connection.execute("BEGIN")
        try:
            manifest = store._loan_build((None, rows), PREFERENCES)
            assert manifest.bank is None and manifest.principal_minor == 20000 and manifest.interest_minor == 2000
        finally:
            store.connection.execute("ROLLBACK")


def test_posting_index_reuse_ends_on_any_write_epoch_even_rolled_back(tmp_path):
    path = tmp_path / "index-epoch.db"
    _bank, rows = _profile(path)
    with V2ProfileStore.open(path) as store:
        source = store.connection.execute(
            "SELECT source_sha256 FROM SourceObservations WHERE row_id=?", (rows[0],)
        ).fetchone()[0]
        store.connection.execute("BEGIN")
        try:
            with store._verified_source_operation(retained_sources=frozenset({source})):
                first = store._source_overlap_index(_posting_only=True)
                assert store._source_overlap_index(_posting_only=True) is first
                store.connection.execute("SAVEPOINT changed")
                store.add_category_account("expense:changed", "Changed", "expense")
                store.connection.execute("ROLLBACK TO changed")
                store.connection.execute("RELEASE changed")
                assert store._source_overlap_index(_posting_only=True) is not first
            assert store._source_read_posting_overlap is None and store._source_read_evidence is None
        finally:
            store.connection.execute("ROLLBACK")

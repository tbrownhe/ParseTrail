"""Independent receipt audit keeps a bounded source-index lifetime, not less proof."""

from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence

from .test_pending_transfers import designate
from .test_resolution_changes import pending, save_ready
from .test_transfers import BANK_DEFINITION


def test_full_audit_reuses_bulk_inventory_across_many_retained_sources(tmp_path, monkeypatch):
    path = tmp_path / "many-sources.db"
    pending(path)
    with ProfileStore.open(path) as store:
        for index in range(8):
            value = 101 + index
            source = (
                "Date,Account,Description,Amount,ReportedBalance\n"
                f"01/10/2026,Checking A,Public sent {index},-${value}.00,Unavailable\n"
                f"01/12/2026,Savings B,Public received {index},${value}.00,Unavailable\n"
            ).encode()
            evidence = build_source_evidence(source, BANK_DEFINITION, suffix=".csv")
            store.import_source(source, BANK_DEFINITION, evidence, suffix=".csv")
            store.bind_source_account(evidence.source_sha256, "Checking A", "opaque", "a")
            store.bind_source_account(evidence.source_sha256, "Savings B", "opaque", "b")
            for row in evidence.payload.rows:
                designate(store, source_observation_reference(evidence, row.row_id))
        _preview, saved = save_ready(store)
        assert len(saved.links) == 10 and len(saved.added_entry_keys) == 20
    builds = []
    original = ProfileStore._transaction_source_inventory

    def counted(reader):
        key = reader.connection.total_changes, reader._source_scope_token
        cached = getattr(reader, "_normal_transaction_inventory", None)
        if not reader._source_scope_active or cached is None or cached[0] != key:
            builds.append(True)
        return original(reader)

    monkeypatch.setattr(ProfileStore, "_transaction_source_inventory", counted)
    before = path.read_bytes()
    with ProfileStore.open(path, read_only=True) as store:
        assert len(builds) <= 4  # Independent passes, never one whole inventory per source.
        assert not store.connection.in_transaction
        assert not store._source_scope_active and store._source_scope_token is None
        assert store._source_read_epoch is None
        assert store._normal_transaction_inventory[0][1] is not store._source_scope_token
        assert store.connection.execute("SELECT count(*) FROM TransferResolutionLinks").fetchone() == (10,)
    assert path.read_bytes() == before

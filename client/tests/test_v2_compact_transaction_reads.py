"""Ordinary selected/full reads keep portable keys and avoid evidence graphs."""

from types import SimpleNamespace

import pytest
from parsetrail.core import v2_pending_transfers as pending
from parsetrail.core import v2_resolution as resolution
from parsetrail.core import v2_review_decisions as reviews
from parsetrail.core import v2_transaction_reads as reads
from parsetrail.core.v2_financial_bindings import current_bindings
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import ProfileFormatError

from .test_v2_compact_resolution_storage import Store, movement


class ReadStore(Store):
    def current_account_bindings(self, source_sha256=None):
        return tuple(
            SimpleNamespace(row_id=row, ledger_account_id=account)
            for row, account, _level in current_bindings(self.connection, source_sha256)
            if account is not None
        )

    def financial_accounts(self):
        return tuple(SimpleNamespace(id=key) for key in ("bank", "other"))

    def profile_revision(self):
        return 0

    def source_overlap_posting_blocks(self, _rows):
        return {}


@pytest.fixture
def profile():
    store = ReadStore()
    try:
        for row in store.rows:
            account = store.connection.execute(
                "SELECT id FROM Accounts WHERE key=?", (store.bindings[row.row_id],)
            ).fetchone()[0]
            store.connection.execute(
                "INSERT INTO RowAccountAssignments VALUES (?,?)",
                (
                    store.connection.execute(
                        "SELECT node_id FROM SourceFactNodes WHERE extraction_id=? AND logical_id=?",
                        (row.extraction_id, bytes.fromhex(row.logical_id)),
                    ).fetchone()[0],
                    account,
                ),
            )
        yield store
    finally:
        store.connection.close()


def test_selected_binding_projection_returns_domain_keys_in_two_queries(profile):
    statements = []
    profile.connection.set_trace_callback(statements.append)
    selected = frozenset(row.row_id for row in profile.rows)
    assert reads.selected_current_bindings(profile.connection, selected) == profile.bindings
    assert len(statements) == 2


def test_selected_and_full_ordinary_rows_agree_without_blob_or_proof_reads(profile):
    import sqlite3

    def authorizer(action, table, column, *_):
        if action == sqlite3.SQLITE_READ and (
            table in {"SourceFactLocations", "SourceFactRawFields", "SourceDispositions"}
            or table in {"SourceOriginals", "Definitions"}
            and column == "content"
        ):
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    profile.connection.set_authorizer(authorizer)
    full, excluded = reads.ordinary_review_rows(profile, preferences=V2Preferences())
    selected, selected_excluded = reads.ordinary_review_rows(
        profile, preferences=V2Preferences(), row_ids=frozenset({profile.rows[0].row_id})
    )
    assert excluded == selected_excluded == 0
    assert selected == full[:1]
    assert tuple(item[2].row_id for item in full) == tuple(row.row_id for row in profile.rows)
    assert tuple(item[3] for item in full) == ("bank", "other")


def test_selected_bare_hashes_are_refused_instead_of_resolving_ambiguously(profile):
    with pytest.raises(ProfileFormatError, match="ordinary_review_scope_invalid"):
        reads.ordinary_review_rows(
            profile, preferences=V2Preferences(), row_ids=frozenset({profile.rows[0].logical_id})
        )
    assert reads.ordinary_review_rows(profile, preferences=V2Preferences(), row_ids=frozenset()) == ((), 0)
    with pytest.raises(ProfileFormatError, match="ordinary_review_scope_invalid"):
        reads.ordinary_review_rows(profile, preferences=V2Preferences(), source_sha256="invalid-source")


def test_pending_and_posted_resolution_owners_remain_logical_refs(profile):
    original = movement(profile)
    revision = pending.insert_draft(
        profile,
        pending.PendingTransferDraft(original.row_id, original, "a" * 64, None),
        basis="b" * 64,
        reason="Reviewed",
    )
    selected, _ = reads.ordinary_review_rows(profile, preferences=V2Preferences(), row_ids=frozenset({original.row_id}))
    assert selected[0][-1] == revision
    event = resolution.insert_leg(profile, original, reason="Reviewed", basis="c" * 64)
    selected, _ = reads.ordinary_review_rows(profile, preferences=V2Preferences(), row_ids=frozenset({original.row_id}))
    owner = selected[0][-2]
    assert owner.row_id == original.row_id and owner.event_id == event and owner.owner_kind == "resolution"


def test_zero_review_category_is_projected_as_public_account_key():
    store = ReadStore(zero=True)
    try:
        row = store.rows[0]
        reviews.insert_zero(
            store,
            reviews.ZeroReviewDraft(row.row_id, row.source_sha256, "bank", "expense", "expense"),
            reason="Reviewed zero",
            basis="a" * 64,
        )
        selected, _ = reads.ordinary_review_rows(store, preferences=V2Preferences(), row_ids=frozenset({row.row_id}))
        assert selected[0][2].category_id == "expense"
        assert selected[0][2].status == "Reviewed zero amount"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        store.connection.close()


@pytest.mark.parametrize("source_count", (1, 20))
def test_full_and_selected_query_counts_do_not_grow_per_source(profile, source_count):
    import hashlib

    from parsetrail.core import v2_source_facts as facts

    from .test_v2_source_facts import add_parent

    for index in range(1, source_count):
        evidence = profile.evidence.model_copy(
            update={"source_sha256": hashlib.sha256(str(index).encode()).hexdigest()}
        )
        add_parent(profile.connection, evidence)
        facts.insert_source_facts(profile.connection, evidence, ".pdf")
    all_rows = facts.read_source_observations(profile.connection)
    statements = []

    def assert_query_budget(base_count):
        # Typed purchase/return classification adds one set-based inventory
        # read and one completeness check: inner joins must not hide a damaged
        # acquisition. Keep these explicit so extra reads cannot silently
        # consume a larger general budget or grow per source/row.
        inventory = [sql for sql in statements if "FROM AssetAcquisitions q JOIN JournalEntries" in sql]
        completeness = [sql for sql in statements if sql == "SELECT count(*) FROM AssetAcquisitions"]
        assert len(inventory) == len(completeness) == 1
        assert len(statements) - len(inventory) - len(completeness) == base_count

    profile.connection.set_trace_callback(statements.append)
    full, _ = reads.ordinary_review_rows(profile, preferences=V2Preferences())
    assert len(full) == 2 * source_count
    assert_query_budget(16)
    statements.clear()
    selected, _ = reads.ordinary_review_rows(
        profile, preferences=V2Preferences(), row_ids=frozenset(row.row_id for row in all_rows)
    )
    assert len(selected) == 2 * source_count
    assert_query_budget(12)


def test_unactivated_extraction_rows_cannot_enter_ordinary_work(profile):
    from parsetrail.core import v2_source_facts as facts
    from parsetrail.core.v2_evidence_reference import ExtractionNodeRef, encode_source_allocation

    connection = profile.connection
    original = profile.rows[0].extraction_id
    staged = connection.execute(
        "INSERT INTO SourceExtractions(source_id,definition_id,canonical_sha256,canonical_version,schema_version,parser_id,definition_revision,engine_version,extractor_version) SELECT source_id,definition_id,?,canonical_version,schema_version,parser_id,definition_revision,engine_version,extractor_version FROM SourceExtractions WHERE id=? RETURNING id",
        (b"f" * 32, original),
    ).fetchone()[0]
    # Deliberately unadmitted synthetic staging records: this test checks the
    # read boundary, not an unavailable replacement/staging admission API.
    node_ids = {}
    for node, logical, kind in connection.execute(
        "SELECT node_id,logical_id,kind FROM SourceFactNodes WHERE extraction_id=?", (original,)
    ).fetchall():
        node_ids[node] = connection.execute(
            "INSERT INTO SourceFactNodes(extraction_id,logical_id,kind) VALUES (?,?,?) RETURNING node_id",
            (staged, logical, kind),
        ).fetchone()[0]
    for table in ("SourceFacts", "SourceSections", "SourceObservations"):
        columns = tuple(column[0] for column in facts.TABLES[table])
        for saved in connection.execute("SELECT * FROM " + table + " WHERE extraction_id=?", (original,)).fetchall():
            values = dict(zip(columns, saved, strict=True))
            values["extraction_id"] = staged
            for key in ("node_id", "section_id", "row_id"):
                if key in values:
                    values[key] = node_ids[values[key]]
            connection.execute(
                "INSERT INTO " + table + " VALUES (" + ",".join("?" for _ in columns) + ")", tuple(values.values())
            )
    assert connection.execute("SELECT count(*) FROM SourceObservations").fetchone() == (4,)
    actual, _ = reads.ordinary_review_rows(profile, preferences=V2Preferences())
    assert len(actual) == 2
    assert {item[2].row_id for item in actual} == {row.row_id for row in profile.rows}
    inactive = encode_source_allocation(
        ExtractionNodeRef(profile.rows[0].source_sha256, (b"f" * 32).hex(), profile.rows[0].logical_id)
    )
    with pytest.raises(ProfileFormatError, match="ordinary_review_scope_invalid"):
        reads.ordinary_review_rows(profile, preferences=V2Preferences(), row_ids=frozenset({inactive}))

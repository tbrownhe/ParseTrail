"""Real compact SQL identities around unchanged transfer/review decisions."""

import sqlite3
from dataclasses import replace
from types import SimpleNamespace

import pytest
from parsetrail.core import v2_pending_transfers as pending
from parsetrail.core import v2_resolution as resolution
from parsetrail.core import v2_resolution_batch as batch
from parsetrail.core import v2_review_decisions as reviews
from parsetrail.core import v2_source_facts as facts
from parsetrail.core.ledger import AccountKind, LedgerAccount
from parsetrail.core.v2_loan_payments import CLEARING
from parsetrail.core.v2_profile_store import ProfileFormatError
from parsetrail.core.v2_settlements import TransferMovement
from parsetrail.core.v2_storage_journals import JOURNAL_SQL, configure_journal_connection
from parsetrail.core.v2_storage_schema import SQL

from .test_v2_source_facts import add_parent, envelope


class Store:
    def __init__(self, *, zero=False):
        self.connection = sqlite3.connect(":memory:")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.executescript(SQL + facts.SQL + JOURNAL_SQL)
        configure_journal_connection(self.connection)
        original = envelope()
        first, second = original.payload.rows
        first = first.model_copy(
            update={
                "components": (),
                "amount": first.amount.model_copy(
                    update={"minor": 0 if zero else -105, "raw": "0" if zero else "-105"}
                ),
            }
        )
        second = second.model_copy(
            update={"components": (), "amount": second.amount.model_copy(update={"minor": 105, "raw": "105"})}
        )
        self.evidence = original.model_copy(
            update={"payload": original.payload.model_copy(update={"rows": (first, second)})}
        )
        add_parent(self.connection, self.evidence)
        facts.insert_source_facts(self.connection, self.evidence, ".pdf")
        self.connection.executemany(
            "INSERT INTO Accounts(key,name,kind,currency,role,purpose,product_type) VALUES (?,?,?,'USD',?,?,?)",
            (
                ("bank", "Bank", "asset", "financial", "normal", "checking"),
                ("other", "Other", "asset", "financial", "normal", "checking"),
                ("expense", "Expense", "expense", "category", "normal", None),
                (CLEARING, "Clearing", "asset", "internal", "clearing", None),
            ),
        )
        self.header = facts.read_source_facts(self.connection, self.evidence.source_sha256)
        self.rows = facts.read_source_observations(self.connection)
        self.bindings = {row.row_id: account for row, account in zip(self.rows, ("bank", "other"), strict=True)}

    def _read_snapshot_cached(self, _key, build):
        return build()

    def _require_writable(self):
        pass

    def _ensure_transfer_clearing(self):
        pass

    def _ledger_accounts(self):
        return {
            key: LedgerAccount(
                key,
                key,
                AccountKind.ASSET,
                source_account_id=None if key == CLEARING else key,
                purpose="clearing" if key == CLEARING else "normal",
            )
            for key in ("bank", "other", CLEARING)
        }

    def _active_consumed(self):
        return {}

    def _transfer_source_validation_context(self):
        return {
            "observations": {
                row.row_id: (row.source_sha256, row.row_role, row.date_role, row.date.iso, row.amount.minor)
                for row in self.rows
            }
        }

    def _validate_transfer_movements_source(self, movements, *, _context, _resolution):
        for movement in movements:
            expected = next(row for row in self.rows if row.row_id == movement.row_id)
            if (movement.source_sha256, movement.amount_minor, movement.posting_date) != (
                expected.source_sha256,
                expected.amount.minor,
                expected.date.iso,
            ):
                raise ProfileFormatError("transfer_history_integrity")

    def current_account_bindings(self):
        return tuple(SimpleNamespace(row_id=row, ledger_account_id=account) for row, account in self.bindings.items())

    def canonical_account_id(self, identity):
        return identity

    def transaction_source_row(self, row_id):
        return next(row for row in self.rows if row.row_id == row_id)

    def transaction_source_context(self, _source):
        return (
            self.header,
            {row.row_id: row for row in self.rows},
            self.bindings,
            {row.row_id: True for row in self.rows},
            {},
            {},
        )

    def _financial_account_index(self):
        return {
            key: SimpleNamespace(kind="asset", tracking_scope="account_total", product_type="checking")
            for key in ("bank", "other")
        }

    def _category_for_posting(self, key):
        assert key == "expense"

    def source_account_bindings(self, _source):
        return self.current_account_bindings()

    def account_bindings(self, _source):
        return self.current_account_bindings()


@pytest.fixture
def profile():
    store = Store()
    try:
        yield store
    finally:
        store.connection.close()


def movement(store, index=0):
    row = store.rows[index]
    account = store.bindings[row.row_id]
    return TransferMovement(
        row.row_id,
        row.source_sha256,
        account,
        account,
        "asset",
        row.date.iso,
        row.date.provenance,
        True,
        row.amount.minor,
        row.description.text,
    )


def test_pending_revision_storage_uses_integer_ownership_and_blob_digests(profile):
    original = movement(profile)
    draft = pending.PendingTransferDraft(original.row_id, original, "a" * 64, None)
    number = pending.insert_draft(profile, draft, basis="b" * 64, reason="Reviewed")
    saved = pending.read_history(profile)
    assert len(saved) == 1 and saved[0].movement == original
    assert saved[0].row_id.startswith("source:v1:")
    assert profile.connection.execute(
        "SELECT typeof(row_id),typeof(extraction_id),typeof(account_id),typeof(context_sha256),length(record_sha256) FROM PendingTransferReviews"
    ).fetchone() == ("integer", "integer", "integer", "blob", 32)
    withdrawal = replace(draft, prior_revision_id=number, action="withdrawn")
    pending.insert_draft(profile, withdrawal, basis="c" * 64, reason="Withdrawn")
    assert tuple(row.action for row in pending.read_history(profile, row_ids=frozenset({draft.row_id}))) == (
        "pending",
        "withdrawn",
    )
    assert profile.connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_pending_bare_or_foreign_source_reference_refuses_before_writing(profile):
    original = movement(profile)
    for bad in (replace(original, row_id=profile.rows[0].logical_id), replace(original, source_sha256="f" * 64)):
        draft = pending.PendingTransferDraft(bad.row_id, bad, "a" * 64, None)
        with pytest.raises(ProfileFormatError, match="source_observation_identity_invalid"):
            pending.insert_draft(profile, draft, basis="b" * 64, reason="Reviewed")
    assert profile.connection.execute("SELECT count(*) FROM PendingTransferReviews").fetchone() == (0,)


def test_zero_review_integer_roundtrip_preserves_nonposting_history():
    store = Store(zero=True)
    try:
        row = store.rows[0]
        draft = reviews.ZeroReviewDraft(row.row_id, row.source_sha256, "bank", "expense", "expense")
        first = reviews.insert_zero(store, draft, reason="Reviewed zero", basis="a" * 64)
        reviews.insert_zero(
            store, replace(draft, prior_revision_id=first, action="withdrawn"), reason="Withdraw zero", basis="b" * 64
        )
        history = reviews.zero_history(store)
        assert tuple(item.action for item in history) == ("reviewed", "withdrawn")
        assert all(
            (item.row_id, item.account_id, item.category_id) == (row.row_id, "bank", "expense") for item in history
        )
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert store.connection.execute(
            "SELECT typeof(row_id),typeof(account_id),length(record_sha256) FROM ZeroAmountReviews LIMIT 1"
        ).fetchone() == ("integer", "integer", 32)
    finally:
        store.connection.close()


def test_unresolved_legs_journals_and_link_roundtrip_preserve_stable_proofs(profile):
    events = tuple(
        resolution.insert_leg(profile, movement(profile, index), reason="Reviewed", basis="a" * 64) for index in (0, 1)
    )
    items = resolution.transfer_legs(profile)
    assert tuple(item.id for item in items) == events
    assert tuple(item.row_ids[0] for item in items) == tuple(row.row_id for row in profile.rows)
    identity = resolution.insert_link(
        profile, events[0], events[1], items[0].version, items[1].version, basis="a" * 64, reason="Matched"
    )
    link = resolution.links(profile, items)[0]
    assert link.link_id == identity and link.status == "active"
    assert (link.outgoing_id, link.incoming_id) == events
    assert profile.connection.execute(
        "SELECT typeof(outgoing_id),typeof(incoming_id),length(record_sha256) FROM TransferResolutionLinks"
    ).fetchone() == ("integer", "integer", 32)
    assert profile.connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_helpers_refuse_standalone_autocommit(profile):
    original = movement(profile)
    profile.connection.commit()
    with pytest.raises(ProfileFormatError, match="transaction_required"):
        pending.insert_draft(
            profile,
            pending.PendingTransferDraft(original.row_id, original, "a" * 64, None),
            basis="b" * 64,
            reason="Reviewed",
        )
    with pytest.raises(ProfileFormatError, match="requires_transaction"):
        resolution.endpoint_ids(profile, (), create=True)
    with pytest.raises(ProfileFormatError, match="requires_transaction"):
        resolution.insert_link(
            profile, "out", "in", "a" * 64, "b" * 64, basis="c" * 64, reason="Reviewed", _endpoints={"out": 1, "in": 2}
        )


def test_pdf_identity_origin_is_extraction_bound_and_reads_in_one_query(profile):
    row = profile.rows[0]
    account_id = profile.connection.execute("SELECT id FROM Accounts WHERE key='bank'").fetchone()[0]
    profile.connection.execute(
        "INSERT INTO SourceAccountBindings VALUES (?,?,?,?)",
        (row.extraction_id, "synthetic-account", "opaque", account_id),
    )
    original = reviews.lock_pdf_account(profile, "bank", row.source_sha256)
    assert original.extraction_sha256 == row.extraction_sha256
    statements = []
    profile.connection.set_trace_callback(statements.append)
    assert reviews.identity_locks(profile) == (original,)
    assert len(statements) == 1
    profile.connection.set_trace_callback(None)
    changes = profile.connection.total_changes
    assert reviews.lock_pdf_account(profile, "bank", row.source_sha256) == original
    assert changes == profile.connection.total_changes
    profile.connection.execute("UPDATE AccountImportOrigins SET record_sha256=?", (b"\0" * 32,))
    with pytest.raises(ProfileFormatError, match="account_identity_origin_integrity"):
        reviews.identity_locks(profile)


def test_unresolved_history_and_link_corruption_refuse(profile):
    events = tuple(
        resolution.insert_leg(profile, movement(profile, index), reason="Reviewed", basis="a" * 64) for index in (0, 1)
    )
    items = resolution.transfer_legs(profile)
    resolution.insert_link(profile, *events, items[0].version, items[1].version, basis="b" * 64, reason="Matched")
    profile.connection.execute("UPDATE TransferResolutionLinks SET record_sha256=?", (b"\0" * 32,))
    with pytest.raises(ProfileFormatError, match="resolution_link_integrity"):
        resolution.links(profile, items)
    profile.connection.execute("UPDATE UnresolvedTransferLegs SET record_sha256=?", (b"\0" * 32,))
    with pytest.raises(ProfileFormatError, match="resolution_history_integrity"):
        resolution.transfer_legs(profile)


def test_typed_mixed_endpoint_resolution_does_not_confuse_integer_id_overlap(profile):
    event = resolution.insert_leg(profile, movement(profile), reason="Reviewed", basis="a" * 64)
    profile.connection.execute(
        "INSERT INTO LoanEvents(key,sequence,manifest,entry_versions,reference,reason,request_basis,record_sha256) VALUES ('loan:synthetic',1,'{}','[]','Synthetic','Reviewed',?,?)",
        ("a" * 64, b"a" * 32),
    )
    endpoints = resolution.endpoint_ids(profile, (event, "loan:synthetic"), create=True)
    assert endpoints[event] != endpoints["loan:synthetic"]
    assert profile.connection.execute(
        "SELECT unresolved_event_id,loan_event_id FROM ResolutionEndpoints ORDER BY id"
    ).fetchall() == [(1, None), (None, 1)]
    statements = []
    profile.connection.set_trace_callback(statements.append)
    assert resolution.endpoint_ids(profile, (event, "loan:synthetic")) == endpoints
    assert len(statements) == 1
    profile.connection.set_trace_callback(None)
    identity = resolution.insert_link(
        profile, event, "loan:synthetic", "a" * 64, "b" * 64, basis="c" * 64, reason="Matched"
    )
    assert profile.connection.execute("SELECT key,outgoing_id,incoming_id FROM TransferResolutionLinks").fetchone() == (
        identity,
        endpoints[event],
        endpoints["loan:synthetic"],
    )
    assert profile.connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_pending_context_uses_qualified_source_and_domain_account_keys(profile):
    original = movement(profile)
    before = pending._context(profile, original)
    resolution.insert_leg(profile, original, reason="Reviewed", basis="a" * 64)
    after = pending._context(profile, original)
    assert before != after
    assert (
        pending._context(profile, original, releasing_entry_keys=(resolution.transfer_legs(profile)[0].entry_keys[0],))
        == before
    )


def test_link_withdrawal_and_relink_preserve_complete_immutable_history(profile, monkeypatch):
    from parsetrail.core.v2_transactions import command_transaction

    # This fixture has no loan/origination records; their separately owned
    # history readers are outside this transfer-link storage unit boundary.
    monkeypatch.setattr(resolution, "loan_items", lambda _store: ())
    monkeypatch.setattr(resolution, "origination_items", lambda _store: ())
    events = tuple(
        resolution.insert_leg(profile, movement(profile, index), reason="Reviewed", basis="a" * 64) for index in (0, 1)
    )
    items = resolution.transfer_legs(profile)
    identity = resolution.insert_link(
        profile, *events, items[0].version, items[1].version, basis="b" * 64, reason="Matched"
    )
    original = resolution.links(profile, items)[0]
    with command_transaction(profile.connection, write=True):
        with pytest.raises(ProfileFormatError, match="resolution_link_changed"):
            resolution.withdraw_link(profile, identity, expected_version="0" * 64, reason="Withdraw")
        resolution.withdraw_link(profile, identity, expected_version=original.version, reason="Withdraw")
        changes = profile.connection.total_changes
        resolution.withdraw_link(profile, identity, expected_version=original.version, reason="Withdraw")
        assert profile.connection.total_changes == changes
    retired = resolution.links(profile, items)[0]
    assert retired.status == "withdrawn" and retired.version == original.version
    new_identity = resolution.insert_link(
        profile, *events, items[0].version, items[1].version, basis="c" * 64, reason="Match again"
    )
    history = resolution.links(profile, items)
    assert {item.link_id: item.status for item in history} == {identity: "withdrawn", new_identity: "active"}
    assert profile.connection.execute(
        "SELECT typeof(link_id),length(record_sha256) FROM TransferResolutionActions"
    ).fetchone() == ("integer", 32)


def test_retry_projects_complete_public_owners_in_three_set_queries(profile):
    movements = tuple(movement(profile, index) for index in (0, 1))
    events = tuple(resolution.insert_leg(profile, item, reason="Reviewed", basis="a" * 64) for item in movements)
    items = resolution.transfer_legs(profile)
    resolution.insert_link(profile, *events, items[0].version, items[1].version, basis="a" * 64, reason="Reviewed")
    history = resolution.links(profile, items)
    pair = resolution.ResolutionCandidate("row:" + movements[0].row_id, "row:" + movements[1].row_id, 0, True)
    preview = SimpleNamespace(
        added_movements=movements,
        pairs=(pair,),
        plan=SimpleNamespace(snapshot=SimpleNamespace(basis_sha256="a" * 64, items=())),
    )
    statements = []
    profile.connection.set_trace_callback(statements.append)
    assert batch._retry(profile, preview, "Reviewed", items, history) == history
    assert len(statements) == 3
    profile.connection.set_trace_callback(None)


def test_outer_rollback_removes_every_new_journal_endpoint_and_link(profile):
    tables = (
        "JournalEntries",
        "JournalAllocations",
        "JournalPostings",
        "JournalPostingAllocations",
        "UnresolvedTransferLegs",
        "ResolutionEndpoints",
        "TransferResolutionLinks",
    )
    before = {table: profile.connection.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in tables}
    profile.connection.execute("SAVEPOINT whole_review")
    events = tuple(
        resolution.insert_leg(profile, movement(profile, index), reason="Reviewed", basis="a" * 64) for index in (0, 1)
    )
    items = resolution.transfer_legs(profile)
    resolution.insert_link(profile, *events, items[0].version, items[1].version, basis="b" * 64, reason="Matched")
    profile.connection.execute("ROLLBACK TO SAVEPOINT whole_review")
    profile.connection.execute("RELEASE SAVEPOINT whole_review")
    assert {
        table: profile.connection.execute("SELECT count(*) FROM " + table).fetchone()[0] for table in tables
    } == before
    assert profile.connection.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("damage", ("digest", "account", "row"))
def test_pending_history_rejects_changed_storage_mapping_or_checksum(profile, damage):
    original = movement(profile)
    pending.insert_draft(
        profile,
        pending.PendingTransferDraft(original.row_id, original, "a" * 64, None),
        basis="b" * 64,
        reason="Reviewed",
    )
    if damage == "digest":
        profile.connection.execute("UPDATE PendingTransferReviews SET record_sha256=?", (b"\0" * 32,))
    elif damage == "account":
        profile.connection.execute(
            "UPDATE PendingTransferReviews SET account_id=(SELECT id FROM Accounts WHERE key='other')"
        )
    else:
        profile.connection.execute(
            "UPDATE PendingTransferReviews SET row_id=(SELECT row_id FROM SourceObservations ORDER BY ordinal DESC LIMIT 1)"
        )
    with pytest.raises(ProfileFormatError, match="pending_transfer_history_integrity"):
        pending.read_history(profile)

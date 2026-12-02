"""Public synthetic annotations preserve accounting, evidence and exact scope."""

import gzip
import hashlib
import json
import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest
from parsetrail.core import schema_migrations as migrations
from parsetrail.core import transaction_tags as tags_module
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_commands import StoreCommand, profile_operations
from parsetrail.core.profile_service import ProfileService
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_pipeline import build_source_evidence
from parsetrail.core.storage_schema import TAG_TABLES
from parsetrail.core.transaction_tags import TagFilter

from .institution_helpers import add_test_financial_account
from .scoped_preferences_helpers import isolated_preferences
from .test_category_reports import DEFINITION

SOURCE = (
    b"Date,Account,Description,Amount,ReportedBalance\n"
    b"10/01/2026,Checking A,Restaurant,-$100.00,$900.00\n"
    b"10/02/2026,Checking A,Refund,$20.00,$920.00\n"
    b"10/03/2026,Checking A,Train,-$40.00,$880.00\n"
    b"10/04/2026,Checking A,Pending,-$5.00,$875.00\n"
)


def profile(tmp_path):
    path = tmp_path / "synthetic.db"
    e = build_source_evidence(SOURCE, DEFINITION, suffix=".csv")
    store = ProfileStore.create(path)
    store.import_source(SOURCE, DEFINITION, e, suffix=".csv")
    add_test_financial_account(store, FinancialAccount("cash", "Synthetic checking", "asset", "synthetic"))
    store.add_category_account("expense:food", "Restaurants", "expense")
    store.add_category_account("expense:transport", "Transportation", "expense")
    store.bind_source_account(e.source_sha256, "Checking A", "opaque", "cash")
    rows = tuple(source_observation_reference(e, r.row_id) for r in e.payload.rows)
    return path, store, e, rows


def tag(store, name, kind=1):
    return store.save_transaction_tag(
        None, kind, name, expected_basis_sha256=store.tag_snapshot().basis_sha256, request_id=uuid4().hex
    ).saved_tag_id


def assign(store, ids, add=(), remove=()):
    preview = store.preview_transaction_tags(
        tuple(ids),
        add_tag_ids=tuple(add),
        remove_tag_ids=tuple(remove),
        expected_basis_sha256=store.tag_snapshot().basis_sha256,
    )
    return store.apply_transaction_tags(preview, request_id=uuid4().hex)


def report(store, value=TagFilter(), **kwargs):
    return store.tagged_category_report(
        kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1), tag_filter=value, **kwargs
    )


def test_catalog_unicode_scoped_uniqueness_archive_restore_and_explicit_move(tmp_path):
    _, s, _, _ = profile(tmp_path)
    with s:
        assert [k.name for k in s.tag_snapshot().kinds] == ["Travel", "Business", "Project", "Hobby"]
        a = tag(s, "  Ｊapan 2026  ")
        assert s.tag_snapshot().tags[0].name == "Japan 2026"
        with pytest.raises(ProfileFormatError, match="tag_name_conflict"):
            tag(s, "jAPAN 2026")
        b = tag(s, "Japan 2026", 2)
        c = tag(s, "Café")
        with pytest.raises(ProfileFormatError, match="tag_name_conflict"):
            tag(s, "Cafe\u0301")
        with pytest.raises(ProfileFormatError, match="tag_name_invalid"):
            tag(s, "bad\nname")
        with pytest.raises(ProfileFormatError, match="move_requires_preview"):
            s.save_transaction_tag(
                a, 3, "Japan 2026", expected_basis_sha256=s.tag_snapshot().basis_sha256, request_id=uuid4().hex
            )
        with pytest.raises(ProfileFormatError, match="tag_name_conflict"):
            s.preview_tag_kind_move(a, 2, expected_basis_sha256=s.tag_snapshot().basis_sha256)
        ids = tuple(t.transaction_id for t in s.tag_snapshot().transactions)
        assign(s, ids[:1], (a,))
        preview = s.preview_tag_kind_move(a, 3, expected_basis_sha256=s.tag_snapshot().basis_sha256)
        assert (preview.affected_transaction_count, preview.posted_transaction_count) == (1, 0)
        saved = s.move_transaction_tag(preview, request_id="move")
        assert next(t for t in saved.snapshot.tags if t.id == a).kind_id == 3
        assert s.move_transaction_tag(preview, request_id="move").already_applied
        s.save_transaction_tag(
            a, 3, "Japan 2026", archived=True, expected_basis_sha256=s.tag_snapshot().basis_sha256, request_id="archive"
        )
        with pytest.raises(ProfileFormatError, match="tag_archived"):
            assign(s, ids[1:2], (a,))
        assert s.tag_snapshot().transactions[0].tag_ids == (a,)
        s.save_transaction_tag(
            a,
            3,
            "Japan 2026",
            archived=False,
            expected_basis_sha256=s.tag_snapshot().basis_sha256,
            request_id="restore",
        )
        s.save_tag_kind(
            3, "Projects", archived=True, expected_basis_sha256=s.tag_snapshot().basis_sha256, request_id="archive-kind"
        )
        with pytest.raises(ProfileFormatError, match="tag_archived"):
            assign(s, ids[1:2], (a,))
        s.save_tag_kind(3, "Projects", expected_basis_sha256=s.tag_snapshot().basis_sha256, request_id="restore-kind")
        assert {a, b, c} == {t.id for t in s.tag_snapshot().tags}
        with pytest.raises(ProfileFormatError, match="kind_name_conflict"):
            s.save_tag_kind(
                None, " travel ", expected_basis_sha256=s.tag_snapshot().basis_sha256, request_id="duplicate-kind"
            )
        s.audit_profile()


def test_exact_set_atomic_idempotent_stale_refusal_and_financial_basis_independence(tmp_path, monkeypatch):
    path, s, e, rows = profile(tmp_path)
    with s:
        financial = s.source_interpretation_snapshot(e.source_sha256, kind="cash").basis_sha256
        protected = migrations._protected_rows(s.connection)
        protected = {k: v for k, v in protected.items() if k not in TAG_TABLES}
        a, b = tag(s, "Japan 2026"), tag(s, "Aiku Apothecary", 2)
        ids = tuple(t.transaction_id for t in s.tag_snapshot().transactions)
        assert tuple(t.row_id for t in s.tag_snapshot(source_sha256=e.source_sha256).transactions) == rows
        assign(s, ids, (b,))
        preview = s.preview_transaction_tags(
            ids[:2], add_tag_ids=(a,), remove_tag_ids=(b,), expected_basis_sha256=s.tag_snapshot().basis_sha256
        )
        assert (preview.changed_transaction_count, preview.added_count, preview.removed_count) == (2, 2, 2)
        original = tags_module._record

        def failed(*_args, **_kwargs):
            raise RuntimeError("synthetic transaction failure")

        monkeypatch.setattr(tags_module, "_record", failed)
        before = s.tag_snapshot()
        with pytest.raises(RuntimeError, match="synthetic"):
            s.apply_transaction_tags(preview, request_id="apply")
        assert s.tag_snapshot() == before
        monkeypatch.setattr(tags_module, "_record", original)
        result = s.apply_transaction_tags(preview, request_id="apply")
        assert result.changed_transaction_ids == ids[:2]
        assert [t.tag_ids for t in result.snapshot.transactions] == [(a,), (a,), (b,), (b,)]
        assert s.apply_transaction_tags(preview, request_id="apply").already_applied
        with pytest.raises(ProfileFormatError, match="request_conflict"):
            s.apply_transaction_tags(replace(preview, transaction_ids=ids[2:]), request_id="apply")
        with pytest.raises(ProfileFormatError, match="basis_stale"):
            s.apply_transaction_tags(preview, request_id="other")
        assign(s, ids[:1], remove=(a,))
        with pytest.raises(ProfileFormatError, match="retry_superseded"):
            s.apply_transaction_tags(preview, request_id="apply")
        assert s.source_interpretation_snapshot(e.source_sha256, kind="cash").basis_sha256 == financial
        migrations._verify_protected_rows(s.connection, protected)
        s.audit_profile()
        expected = s.tag_snapshot()
    with ProfileStore.open(path) as reopened:
        assert reopened.tag_snapshot() == expected


def test_reports_net_refunds_corrections_same_kind_filters_and_no_double_money(tmp_path):
    path, s, e, rows = profile(tmp_path)
    with s:
        a, b = tag(s, "Japan 2026"), tag(s, "Japan 2027")
        business = tag(s, "Aiku Apothecary", 2)
        ids = tuple(t.transaction_id for t in s.tag_snapshot().transactions)
        assign(s, ids[:2], (a, b, business))
        assign(s, ids[3:], (a,))
        original = s.post_reviewed_cash_category(rows[0], "expense:food", reason="Explicit expense")
        s.post_reviewed_cash_category(
            rows[1], "expense:food", reason="Explicit expense refund", purpose="expense_refund"
        )
        s.post_reviewed_cash_category(rows[2], "expense:transport", reason="Train fare")
        r = report(s, TagFilter(include_tag_ids=(a, b), include_mode="any"))
        assert r.total_minor == 8_000 and len(r.rows) == 2 and r.pending_transaction_count == 1
        assert report(s, TagFilter(include_tag_ids=(a, b, business), include_mode="all")).total_minor == 8_000
        assert report(s, TagFilter(exclude_kind_ids=(1,))).total_minor == 4_000
        assert report(s, TagFilter(untagged=True)).total_minor == 4_000
        assert report(s, TagFilter(exclude_tag_ids=(business,))).total_minor == 4_000
        s.correct_reviewed_cash_category(original, "expense:transport", reason="Correct category")
        r = report(s, TagFilter(include_tag_ids=(a,)))
        assert r.total_minor == 8_000
        assert {c.name: c.amount_minor for c in r.categories if c.amount_minor} == {
            "Restaurants": -2_000,
            "Transportation": 10_000,
        }
        assert len(r.rows) == 2
        assert (
            sum(c.amount_minor for c in report(s).categories)
            == s.reviewed_category_summary(kind="expense", start=r.start, end=r.end).total_minor
            == 12_000
        )
        s.save_transaction_tag(
            a, 1, "Japan 2026", archived=True, expected_basis_sha256=s.tag_snapshot().basis_sha256, request_id="archive"
        )
        assert report(s, TagFilter(include_tag_ids=(a,))).total_minor == 8_000
        assert "archived" in report(s, TagFilter(include_tag_ids=(a,))).filter_summary
        assert report(s, TagFilter(untagged=True)).total_minor == 4_000
        s.import_source(SOURCE, DEFINITION, e, suffix=".csv")
        assert len(s.tag_snapshot().transactions) == 4
        s.audit_profile()
    backup = ProfileStore.snapshot_to(path, tmp_path / "backup.dbb")
    restored = ProfileStore.snapshot_to(backup, tmp_path / "restored.db")
    with ProfileStore.open(restored, read_only=True) as checked:
        assert report(checked, TagFilter(include_tag_ids=(a,))).total_minor == 8_000


@pytest.mark.parametrize(
    "bad",
    [
        TagFilter(include_tag_ids=(True,)),
        TagFilter(include_mode="bad"),
        TagFilter(untagged=1),
        TagFilter(include_tag_ids=(999,)),
        TagFilter(exclude_kind_ids=(999,)),
    ],
)
def test_filter_refuses_invalid_and_unknown_ids(tmp_path, bad):
    _, s, _, _ = profile(tmp_path)
    with s, pytest.raises(ProfileFormatError):
        report(s, bad)


@pytest.mark.parametrize("failure", [False, True])
def test_actual_format35_upgrade_preserves_all_existing_rows_and_rollback(tmp_path, monkeypatch, failure):
    fixture = Path(__file__).with_name("fixtures") / "v2_format35_tags_public_profile.sql.gz"
    metadata = json.loads(fixture.with_suffix("").with_suffix(".json").read_text())
    raw = gzip.decompress(fixture.read_bytes())
    assert hashlib.sha256(raw).hexdigest() == metadata["sql_sha256"]
    path = tmp_path / "format35.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(raw.decode())
        assert migrations.inspect_revision(connection) == "v2_0035"
        protected = migrations._protected_rows(connection)
    original = path.read_bytes()
    if failure:

        def failed(_connection):
            raise RuntimeError("synthetic migration failure")

        monkeypatch.setattr(migrations, "_before_commit", failed)
        with pytest.raises(RuntimeError, match="synthetic"):
            ProfileStore.open(path)
        assert path.read_bytes() == original
        with sqlite3.connect(path) as connection:
            assert migrations.inspect_revision(connection) == "v2_0035"
        return
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(
            store.connection,
            protected,
            conversions=frozenset(
                {"JournalEntries", "JournalEntryFacts", "PendingTransferReviews", "UnresolvedTransferLegs"}
            ),
        )
        assert [k.name for k in store.tag_snapshot().kinds] == list(tags_module.SEED_KINDS)
        assert store.connection.execute("SELECT revision FROM TagState").fetchone() == (0,)
        assert migrations.inspect_revision(store.connection) == migrations.REVISIONS[-1].revision
        assert (
            store.tagged_category_report(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 400
        )
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision


def test_service_commands_no_blob_reads_and_canonical_frozen_dtos(tmp_path, monkeypatch):
    path, s, _, rows = profile(tmp_path)
    with s:
        s.post_reviewed_cash_category(rows[0], "expense:food", reason="Expense")
    service = ProfileService(
        path, profile_operations(), preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    try:
        service.ready.result(10)
        snap = service.submit("store.read", StoreCommand("tag_snapshot")).result(10)

        def forbidden(*_args, **_kwargs):
            raise AssertionError("ordinary tag command read source evidence")

        for name in ("load_import", "_iter_verified_imports", "_verified_saved_import"):
            monkeypatch.setattr(ProfileStore, name, forbidden)
        saved = service.submit(
            "store.write",
            StoreCommand(
                "save_transaction_tag",
                (None, 1, "Japan"),
                {"expected_basis_sha256": snap.value.basis_sha256, "request_id": "service-create"},
            ),
            expected=snap.token,
        ).result(10)
        assert saved.token.revision == snap.token.revision
        assert saved.value.saved_tag_id == 1
        preview = service.submit(
            "store.read",
            StoreCommand(
                "preview_transaction_tags",
                ((snap.value.transactions[0].transaction_id,),),
                {"add_tag_ids": (1,), "expected_basis_sha256": saved.value.snapshot.basis_sha256},
            ),
        ).result(10)
        applied = service.submit(
            "store.write", StoreCommand("apply_transaction_tags", (preview.value,), {"request_id": "service-apply"})
        ).result(10)
        assert applied.committed
        result = service.submit(
            "store.read",
            StoreCommand(
                "tagged_category_report",
                kwargs={
                    "kind": "expense",
                    "start": date(2026, 10, 1),
                    "end": date(2026, 11, 1),
                    "tag_filter": TagFilter(include_tag_ids=(1,)),
                },
            ),
        ).result(10)
        assert result.value.total_minor == 10_000
        assert (
            service.submit(
                "store.write", StoreCommand("apply_transaction_tags", (preview.value,), {"request_id": "service-apply"})
            )
            .result(10)
            .value.already_applied
        )
    finally:
        assert service.close(10)


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE TagKinds SET name='tamper' WHERE id=1",
        "DELETE FROM TransactionTagMemberships",
        "UPDATE TagState SET revision=0",
    ],
)
def test_admission_refuses_out_of_band_metadata_changes(tmp_path, mutation):
    path, s, _, _ = profile(tmp_path)
    with s:
        a = tag(s, "Japan")
        assign(s, (s.tag_snapshot().transactions[0].transaction_id,), (a,))
    with sqlite3.connect(path) as connection:
        connection.execute(mutation)
    with pytest.raises(ProfileFormatError, match="tag_"):
        ProfileStore.open(path)


@pytest.mark.parametrize("committed,competing", [(False, False), (True, False), (True, True)])
def test_tag_lost_commit_ack_receipt_proves_saved_but_not_later_metadata_snapshot(tmp_path, committed, competing):
    from parsetrail.core.profile_service import ProfileCommitUncertain

    path, s, _, _ = profile(tmp_path)
    s.__exit__()
    fired, armed = [], [False]

    class LostAcknowledgment:
        def __init__(self, connection):
            self.connection = connection

        def __getattr__(self, name):
            return getattr(self.connection, name)

        def execute(self, sql, *args):
            if sql == "COMMIT" and armed[0] and not fired:
                fired.append(True)
                self.connection.execute("COMMIT" if committed else "ROLLBACK")
                if competing:
                    with ProfileStore.open(path) as other:
                        tag(other, "Competing tag", 2)
                raise sqlite3.OperationalError("synthetic lost metadata acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(selected):
        store = ProfileStore.open(selected, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(path, profile_operations(), store_factory=factory)
    try:
        service.ready.result(10)
        before = service.submit("store.read", StoreCommand("tag_snapshot")).result(10)
        armed[0] = True
        command = StoreCommand(
            "save_transaction_tag",
            (None, 1, "Japan"),
            {"expected_basis_sha256": before.value.basis_sha256, "request_id": "lost-ack"},
        )
        if not committed:
            with pytest.raises(ProfileCommitUncertain):
                service.submit("store.write", command, expected=before.token).result(10)
        else:
            result = service.submit("store.write", command, expected=before.token).result(10)
            assert result.committed and result.current is (not competing)
            assert len(result.value.snapshot.tags) == 1
            current = service.submit("store.read", StoreCommand("tag_snapshot")).result(10)
            assert len(current.value.tags) == 1 + int(competing)
            assert (result.value.snapshot.basis_sha256 == current.value.basis_sha256) is (not competing)
    finally:
        assert service.close(10)
    with ProfileStore.open(path) as checked:
        assert len(checked.tag_snapshot().tags) == int(committed) + int(competing)


def test_card_repayment_tags_do_not_copy_to_counterpart_or_create_expense(tmp_path):
    from parsetrail.core.preferences import Preferences

    from .test_transfers import _profile

    path = tmp_path / "card-payment.db"
    cash, card = _profile(path, bank_date="01/03/2026")
    with ProfileStore.open(path) as store:
        a = tag(store, "Japan")
        mapping = {t.row_id: t.transaction_id for t in store.tag_snapshot().transactions}
        assign(store, (mapping[cash],), (a,))
        before = store.tag_snapshot()
        event = store.post_reviewed_transfer(cash, card, preferences=Preferences(), reason="Confirmed repayment")
        assert store.tag_snapshot() == before
        assert next(t for t in store.tag_snapshot().transactions if t.row_id == card).tag_ids == ()
        result = store.tagged_category_report(
            kind="expense", start=date(2026, 1, 1), end=date(2026, 2, 1), tag_filter=TagFilter(include_tag_ids=(a,))
        )
        assert result.total_minor == 0 and result.rows == ()
        assert store.account_positions(as_of=date(2026, 1, 4)).transfer_clearing_debit_minor == 2_000
        state = store.transfer_review_snapshot(preferences=Preferences())
        store.withdraw_reviewed_transfer(
            event, expected_basis_sha256=state.basis_sha256, reason="Withdraw reviewed match"
        )
        assert store.tag_snapshot() == before
        store.audit_profile()


def test_pending_refund_and_overlap_sources_never_infer_annotation_links(tmp_path):
    _, s, e, rows = profile(tmp_path)
    with s:
        a = tag(s, "Japan")
        ids = tuple(t.transaction_id for t in s.tag_snapshot().transactions)
        assign(s, ids[:1], (a,))
        s.post_reviewed_cash_category(rows[0], "expense:food", reason="Expense")
        s.post_reviewed_cash_category(rows[1], "expense:food", purpose="expense_refund", reason="Refund")
        assert report(s, TagFilter(include_tag_ids=(a,))).total_minor == 10_000
        other = SOURCE.replace(b"Restaurant", b"Overlapping restaurant")
        overlap = build_source_evidence(other, DEFINITION, suffix=".csv")
        s.import_source(other, DEFINITION, overlap, suffix=".csv")
        assert len(s.tag_snapshot().transactions) == 8
        assert all(t.tag_ids == () for t in s.tag_snapshot(source_sha256=overlap.source_sha256).transactions)
        assert s.tag_snapshot(source_sha256=e.source_sha256).transactions[0].tag_ids == (a,)
        assign(s, ids[1:2], (a,))
        assert report(s, TagFilter(include_tag_ids=(a,))).total_minor == 8_000


def test_card_date_correction_moves_tagged_money_to_replacement_period(tmp_path):
    from parsetrail.core.preferences import Preferences

    from .test_card_purchase_review import _chase_profile

    path = tmp_path / "card-date.db"
    evidence = _chase_profile(path)
    reference = source_observation_reference(evidence, evidence.payload.accounts[0].rows[0].row_id)
    with ProfileStore.open(path) as store:
        account = evidence.payload.accounts[0]
        store.bind_source_account(evidence.source_sha256, account.source_identity, account.source_identity_form, "card")
        a = tag(store, "Japan")
        identifier = next(t.transaction_id for t in store.tag_snapshot().transactions if t.row_id == reference)
        assign(store, (identifier,), (a,))
        before = store.tag_snapshot()
        original = store.post_reviewed_card_purchase(
            reference,
            "expense:food",
            reason="Reviewed date",
            preferences=Preferences(),
            accounting_date=date(2026, 3, 17),
        )
        store.correct_reviewed_card_purchase(
            original, "expense:travel", reason="Correct date and category", accounting_date=date(2026, 4, 1)
        )
        assert store.tag_snapshot() == before
        march = store.tagged_category_report(
            kind="expense", start=date(2026, 3, 1), end=date(2026, 4, 1), tag_filter=TagFilter(include_tag_ids=(a,))
        )
        april = store.tagged_category_report(
            kind="expense", start=date(2026, 4, 1), end=date(2026, 5, 1), tag_filter=TagFilter(include_tag_ids=(a,))
        )
        assert march.total_minor == 0 and march.rows == ()
        assert april.total_minor == 1_000 and len(april.rows) == 1
        assert april.rows[0].category_id == "expense:travel"
        store.audit_profile()


def test_tagged_income_uses_natural_sign_and_empty_scope_retains_source_limits(tmp_path):
    _, store, _, rows = profile(tmp_path)
    with store:
        store.add_category_account("income:work", "Work", "income")
        a = tag(store, "Aiku Apothecary", 2)
        ids = tuple(t.transaction_id for t in store.tag_snapshot().transactions)
        assign(store, ids[1:2], (a,))
        store.post_reviewed_cash_category(rows[1], "income:work", purpose="income", reason="Explicit income")
        result = store.tagged_category_report(
            kind="income", start=date(2026, 10, 1), end=date(2026, 11, 1), tag_filter=TagFilter(include_tag_ids=(a,))
        )
        assert result.total_minor == 2_000 and result.rows[0].amount_minor == 2_000
        empty = report(store, TagFilter(include_tag_ids=(a,)), category_id="expense:food")
        assert empty.total_minor == 0 and empty.rows == ()
        assert any("Whole profile: 3 activity row(s) across 1 source(s)" in text for text in empty.qualifications)


def test_cancelled_read_refuses_and_confirmed_write_still_completes(tmp_path):
    from threading import Event

    from parsetrail.core.profile_service import ProfileOperation

    path, s, _, _ = profile(tmp_path)
    with s:
        a = tag(s, "Japan")
        snap = s.tag_snapshot()
        identifier = snap.transactions[0].transaction_id
        preview = s.preview_transaction_tags((identifier,), add_tag_ids=(a,), expected_basis_sha256=snap.basis_sha256)
        with pytest.raises(ProfileFormatError, match="transaction_missing"):
            s.preview_transaction_tags((identifier, 999), add_tag_ids=(a,), expected_basis_sha256=snap.basis_sha256)
        with pytest.raises(ProfileFormatError, match="ids_invalid"):
            s.preview_transaction_tags((True,), add_tag_ids=(a,), expected_basis_sha256=snap.basis_sha256)
        with pytest.raises(ProfileFormatError, match="cancelled"):
            report(s, cancelled=lambda: True)
    entered, release = Event(), Event()

    def blocked(_store, _args, _cancelled):
        entered.set()
        assert release.wait(5)

    operations = profile_operations()
    operations["blocked"] = ProfileOperation(blocked)
    service = ProfileService(path, operations)
    try:
        service.ready.result(10)
        first = service.submit("blocked")
        assert entered.wait(5)
        future = service.submit(
            "store.write", StoreCommand("apply_transaction_tags", (preview,), {"request_id": "cancelled"})
        )
        assert not future.request_cancel()
        release.set()
        first.result(10)
        saved = future.result(10)
        assert saved.committed and saved.value.changed_transaction_ids == (identifier,)
    finally:
        release.set()
        assert service.close(10)
    with ProfileStore.open(path) as checked:
        assert checked.tag_snapshot().transactions[0].tag_ids == (a,)
        assert checked.connection.execute(
            "SELECT count(*) FROM TagMutationReceipts WHERE request_id='cancelled'"
        ).fetchone() == (1,)

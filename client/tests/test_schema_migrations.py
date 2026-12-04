"""Format-34 adoption and forward migrations never discard saved work."""

import gzip
import hashlib
import json
import os
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from threading import Event, Lock

import pytest
from alembic import command
from parsetrail.core import profile_store as store_module
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.command_serialization import command_json_default
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.profile_service import ProfileOperation, ProfileService, ProfileServiceError
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from sqlalchemy.exc import DatabaseError

from .test_pending_transfers import designate
from .test_transfer_batch import _profile

FIXTURE = Path(__file__).with_name("fixtures") / "v2_format34_public_profile.sql.gz"
BASELINE_METADATA = json.loads(FIXTURE.with_suffix("").with_suffix(".json").read_text(encoding="utf-8"))
_BASELINE_READ_STATES = {}


@pytest.fixture(autouse=True)
def clear_baseline_read_states():
    _BASELINE_READ_STATES.clear()
    yield
    _BASELINE_READ_STATES.clear()


def _verify_preserved(connection, protected):
    old_columns = protected.get("JournalEntries", ((),))[0]
    current = {row[1] for row in connection.execute("PRAGMA table_info(JournalEntries)")}
    conversions = (
        frozenset({"JournalEntries", "JournalEntryFacts", "PendingTransferReviews", "UnresolvedTransferLegs"})
        if "payload" in old_columns and "payload" not in current
        else frozenset()
    )
    migrations._verify_protected_rows(connection, protected, conversions=conversions)


@pytest.mark.parametrize("fail", [False, True])
def test_frozen37_normalization_preserves_all_historical_values_and_receipt_bytes(tmp_path, monkeypatch, fail):
    fixture = FIXTURE.with_name("current_profile_0037.sql.gz")
    metadata = json.loads(fixture.with_name("current_profile_0037.metadata.json").read_text())
    content = gzip.decompress(fixture.read_bytes())
    assert hashlib.sha256(content).hexdigest() == metadata["sql_sha256"]
    path = tmp_path / "profile.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(content.decode())
        before = migrations._protected_rows(connection)
        journals = dict(connection.execute("SELECT key,payload FROM JournalEntries"))
        receipts = connection.execute("SELECT * FROM PostingRequestReceipts ORDER BY id").fetchall()
    original = path.read_bytes()
    if fail:
        monkeypatch.setattr(
            migrations,
            "_before_commit",
            lambda _connection: (_ for _ in ()).throw(RuntimeError("synthetic final refusal")),
        )
        with pytest.raises(RuntimeError, match="synthetic final refusal"):
            migrations.upgrade_profile(path)
        assert path.read_bytes() == original
        with sqlite3.connect(path) as connection:
            assert migrations.inspect_revision(connection) == "v2_0037"
            migrations._verify_protected_rows(connection, before)
        return
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    from parsetrail.core.storage_journals import stored_journal_payloads

    with ProfileStore.open(path, read_only=True) as store:
        _verify_preserved(store.connection, before)
        assert stored_journal_payloads(store.connection) == journals
        assert store.connection.execute("SELECT * FROM PostingRequestReceipts ORDER BY id").fetchall() == receipts
        assert "payload" not in {row[1] for row in store.connection.execute("PRAGMA table_info(JournalEntries)")}
        assert "movement_payload" not in {
            row[1] for row in store.connection.execute("PRAGMA table_info(PendingTransferReviews)")
        }
        assert "movement_payload" not in {
            row[1] for row in store.connection.execute("PRAGMA table_info(UnresolvedTransferLegs)")
        }
        assert store.connection.execute("PRAGMA foreign_key_check").fetchall() == []
        store.audit_profile()


def populated(path, *, baseline=False):
    if baseline:
        content = gzip.decompress(FIXTURE.read_bytes())
        assert hashlib.sha256(content).hexdigest() == BASELINE_METADATA["sql_sha256"]
        with sqlite3.connect(path) as connection:
            connection.executescript(content.decode("utf-8"))
            assert migrations.schema_fingerprint(connection) == migrations.BASELINE.schema_sha256
        return
    evidence = _profile(path)
    with ProfileStore.open(path) as store:
        store.add_category_account("expense:food", "Food", "expense")
        store.add_category_account("expense:other", "Other", "expense")
        row = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        key = store.post_reviewed_cash_category(row, "expense:food", reason="Reviewed synthetic purchase")
        store.correct_reviewed_cash_category(key, "expense:other", reason="New authored correction")
        store.rename_category_account("expense:other", "Dining")
        store.set_category_budget_rate("expense:other", date(2026, 1, 1), 12_345)
        designate(store, source_observation_reference(evidence, evidence.payload.rows[3].row_id))
    return evidence


def unstamp(path):
    with sqlite3.connect(path) as connection:
        revision = migrations.inspect_revision(connection)
        version = connection.execute("PRAGMA user_version").fetchone()[0]
    if (version, revision) in {(35, "v2_0035"), (36, "v2_0036"), (37, "v2_0037")}:
        # Build a real frozen baseline shape from public synthetic old-domain
        # work. New tables must be empty; no authored acquisition/configuration
        # data may be discarded by this test-only fixture construction.
        _BASELINE_READ_STATES[path] = state(path)[1:]
        baseline = sqlite3.connect(":memory:")
        try:
            baseline.executescript(gzip.decompress(FIXTURE.read_bytes()).decode("utf-8"))
            names = {row[0] for row in baseline.execute("SELECT name FROM sqlite_master")}
        finally:
            baseline.close()
        with sqlite3.connect(path) as connection:
            tables = [
                row[0]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT GLOB 'sqlite_*'"
                )
                if row[0] not in names
            ]
            for table in tables:
                if table == "TagKinds":
                    assert connection.execute("SELECT * FROM TagKinds ORDER BY id").fetchall() == [
                        (1, "Travel", "travel", 0),
                        (2, "Business", "business", 0),
                        (3, "Project", "project", 0),
                        (4, "Hobby", "hobby", 0),
                    ]
                elif table == "TagState":
                    assert connection.execute("SELECT * FROM TagState").fetchall() == [(1, 0)]
                elif table == "ReviewPresentationState":
                    assert connection.execute("SELECT * FROM ReviewPresentationState").fetchall() == [(1, 0, 0)]
                elif table == "ReviewColumnLayouts":
                    rows = connection.execute(
                        "SELECT family,payload FROM ReviewColumnLayouts ORDER BY family"
                    ).fetchall()
                    assert [family for family, _payload in rows] == ["profile", "statement"]
                    for family, payload in rows:
                        assert json.loads(payload) == {
                            "family": family,
                            "order": [
                                "date",
                                "description",
                                "source_amount",
                                "review_choice",
                                "account",
                                "tags",
                                "kind",
                                "state",
                                "source_date",
                                "posting_date",
                            ],
                            "hidden": ["kind", "state", "source_date", "posting_date"],
                            "widths": [],
                            "sort_column": "date",
                            "sort_descending": False,
                        }
                else:
                    assert connection.execute(f'SELECT count(*) FROM "{table}"').fetchone() == (0,)
            for table in reversed(tables):
                connection.execute(f'DROP TABLE "{table}"')
            connection.execute("PRAGMA user_version=34")
            assert migrations.schema_fingerprint(connection) == migrations.BASELINE.schema_sha256
    with sqlite3.connect(path) as connection:
        connection.execute(f"DROP TABLE {migrations.VERSION_TABLE}")


def state(path):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
        revision = migrations.inspect_revision(connection)
        if revision != migrations.REVISIONS[-1].revision:
            assert revision in (None, migrations.BASELINE_REVISION)
            captured = _BASELINE_READ_STATES.get(path)
            if captured is not None:
                return (migrations._protected_rows(connection), *captured)
            expected = BASELINE_METADATA["financial_state"]
            return (
                migrations._protected_rows(connection),
                connection.execute("SELECT profile_id FROM ProfileState").fetchone()[0],
                connection.execute("SELECT commit_revision FROM ProfileState").fetchone()[0],
                tuple(expected[0]),
                expected[1],
                json.dumps(expected[2], sort_keys=True),
            )
    with ProfileStore.open(path, read_only=True) as store:
        return (
            migrations._protected_rows(store.connection),
            store.profile_identity(),
            store.profile_revision(),
            store._reconciliation_rule_and_version(),
            store._source_overlap_basis(),
            json.dumps(store.account_positions(as_of=date(2026, 1, 31)), default=command_json_default, sort_keys=True),
        )


def assert_preserved(path, before):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as connection:
        _verify_preserved(connection, before[0])
    # HEAD reads independently exercise current financial projections. A rolled
    # back older revision remains read-only and is checked against every exact
    # retained row; its frozen synthetic expectations come from the old runtime.
    assert state(path)[1:] == before[1:]


def test_fresh_creation_and_populated_unstamped_adoption_preserve_every_existing_value(tmp_path):
    path = tmp_path / "saved.db"
    populated(path, baseline=True)
    with sqlite3.connect(path) as connection:
        assert migrations.inspect_revision(connection) == migrations.BASELINE_REVISION
    unstamp(path)
    before = state(path)
    with ProfileStore.open(path, audit=False) as store:
        assert migrations.require_current(store.connection) == migrations.REVISIONS[-1].revision
        assert not store.connection.in_transaction
    assert_preserved(path, before)
    # Retrying adoption reads the already committed stamp rather than restamping.
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    assert_preserved(path, before)


@pytest.mark.parametrize("fail", [False, True])
def test_real_format34_financed_asset_history_backfills_without_new_money(tmp_path, monkeypatch, fail):
    path = tmp_path / "prior-financed.db"
    fixture = FIXTURE.with_name("v2_format34_financed_asset.sql.gz")
    metadata = json.loads(fixture.with_suffix("").with_suffix(".json").read_text(encoding="utf-8"))
    content = gzip.decompress(fixture.read_bytes())
    assert hashlib.sha256(content).hexdigest() == metadata["sql_sha256"]
    with sqlite3.connect(path) as connection:
        connection.executescript(content.decode("utf-8"))
        assert migrations.inspect_revision(connection) == migrations.BASELINE_REVISION
        before = migrations._protected_rows(connection)
        assert connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (7,)
    original = path.read_bytes()
    if fail:

        def refused(_connection):
            raise RuntimeError("Synthetic failure after acquisition backfill")

        monkeypatch.setattr(migrations, "_before_commit", refused)
        with pytest.raises(RuntimeError, match="after acquisition backfill"):
            ProfileStore.open(path, audit=False)
        assert path.read_bytes() == original
        with sqlite3.connect(path) as connection:
            assert migrations.inspect_revision(connection) == migrations.BASELINE_REVISION
            _verify_preserved(connection, before)
        return
    with ProfileStore.open(path, audit=False) as store:
        _verify_preserved(store.connection, before)
        acquisitions = store.acquisition_snapshot()
        assert len(acquisitions.acquisitions) == 2
        assert sum(item.status == "active" for item in acquisitions.acquisitions) == 1
        assert sum(item.amount_minor for item in acquisitions.acquisitions if item.status == "active") == 1_500_000
        assert sum(item.recorded_cost_minor for item in acquisitions.totals) == 1_500_000
        group = next(
            item for item in store.monthly_budget_summary(date(2026, 1, 1)).categories if item.is_planning_group
        )
        assert group.reviewed_spending_minor == 1_500_000
        assert store.tangible_asset_values(as_of=date(2026, 1, 16))[0].amount_minor == 1_500_000
        store.audit_profile()
    assert migrations.upgrade_profile(path) == migrations.REVISIONS[-1].revision
    restored = ProfileStore.snapshot_to(path, tmp_path / "financed-restored.db")
    with ProfileStore.open(restored, read_only=True) as store:
        _verify_preserved(store.connection, before)
        assert store.acquisition_snapshot() == acquisitions
        assert store.connection.execute("SELECT count(*) FROM AssetAcquisitions").fetchone() == (2,)


def test_readonly_and_backup_restore_do_not_stamp_unstamped_source(tmp_path):
    path = tmp_path / "saved.db"
    populated(path, baseline=True)
    unstamp(path)
    original = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="upgrade_required"):
        ProfileStore.open(path, read_only=True)
    with sqlite3.connect(path) as connection:
        assert migrations.inspect_revision(connection) is None
    backup = ProfileStore.snapshot_to(path, tmp_path / "checkpoint.dbb")
    restored = ProfileStore.snapshot_to(backup, tmp_path / "restored.db")
    assert path.read_bytes() == original
    with ProfileStore.open(restored, read_only=True) as store:
        assert migrations.inspect_revision(store.connection) == migrations.REVISIONS[-1].revision
    assert_preserved(restored, state(path))
    with ProfileStore.open(restored):
        pass
    assert_preserved(restored, state(path))
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "mutation", ("old", "new", "legacy", "empty", "multiple", "unknown", "shape", "trigger", "extra", "prefix")
)
def test_unsupported_or_malformed_schema_never_adopts_or_mutates(tmp_path, mutation):
    path = tmp_path / "refused.db"
    with ProfileStore.create(path):
        pass
    with sqlite3.connect(path) as connection:
        if mutation in {"old", "new", "legacy"}:
            connection.execute(
                f"PRAGMA user_version={ {'old': 33, 'new': migrations.REVISIONS[-1].schema_version + 1, 'legacy': 1}[mutation] }"
            )
        elif mutation == "empty":
            connection.execute(f"DELETE FROM {migrations.VERSION_TABLE}")
        elif mutation == "multiple":
            connection.execute(f"INSERT INTO {migrations.VERSION_TABLE} VALUES ('other')")
        elif mutation == "unknown":
            connection.execute(f"UPDATE {migrations.VERSION_TABLE} SET version_num='future_revision'")
        elif mutation == "shape":
            connection.execute(f"ALTER TABLE {migrations.VERSION_TABLE} ADD COLUMN untrusted TEXT")
        elif mutation == "trigger":
            connection.execute("DROP TRIGGER immutable_Sources_update")
        elif mutation == "extra":
            connection.execute("CREATE INDEX extra_undeclared_index ON Accounts(name)")
        else:
            connection.execute("CREATE TABLE sqlitexUntrusted(value TEXT)")
    before = path.read_bytes()
    for read_only in (True, False):
        with pytest.raises(ProfileFormatError):
            ProfileStore.open(path, read_only=read_only)
        assert path.read_bytes() == before


def test_adoption_always_fully_audits_even_when_startup_audit_disabled(tmp_path):
    path = tmp_path / "corrupt.db"
    populated(path, baseline=True)
    unstamp(path)
    with sqlite3.connect(path) as connection:
        trigger = connection.execute(
            "SELECT sql FROM sqlite_master WHERE name='immutable_SourceObservations_update'"
        ).fetchone()[0]
        connection.execute("DROP TRIGGER immutable_SourceObservations_update")
        connection.execute("UPDATE SourceObservations SET amount_minor=amount_minor+1")
        connection.execute(trigger)
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="source_fact_canonical_mismatch"):
        ProfileStore.open(path, audit=False)
    assert path.read_bytes() == before
    with sqlite3.connect(path) as connection:
        assert migrations.inspect_revision(connection) is None


@pytest.mark.parametrize("failure", ("stamp", "precommit", "identity"))
def test_adoption_failure_rolls_back_metadata_and_all_existing_values(tmp_path, monkeypatch, failure):
    path = tmp_path / "saved.db"
    populated(path, baseline=True)
    unstamp(path)
    before = state(path)

    def fail(*_args, **_kwargs):
        raise RuntimeError("injected migration failure")

    if failure == "stamp":
        original = command.stamp

        def stamp(*args, **kwargs):
            original(*args, **kwargs)
            fail()

        monkeypatch.setattr(command, "stamp", stamp)
    elif failure == "precommit":
        monkeypatch.setattr(migrations, "_before_commit", fail)
    else:
        identity = migrations._file_identity
        calls = []

        def changed(path):
            calls.append(None)
            value = identity(path)
            return value if len(calls) < 3 else (value[0], value[1] + 1)

        monkeypatch.setattr(migrations, "_file_identity", changed)
    with pytest.raises(RuntimeError if failure != "identity" else ProfileFormatError):
        ProfileStore.open(path, audit=False)
    assert_preserved(path, before)
    with sqlite3.connect(path) as connection:
        assert migrations.inspect_revision(connection) is None


def future_revision(
    tmp_path, monkeypatch, path, body, *, target_sql=("CREATE INDEX test_next_index ON Accounts(name)",)
):
    """Install a test-only additive revision, without changing production HEAD."""
    tree = tmp_path / "test-migrations"
    versions = tree / "versions"
    versions.mkdir(parents=True)
    (tree / "env.py").write_text((migrations.MIGRATIONS_PATH / "env.py").read_text())
    current_head = migrations.REVISIONS[-1]
    for registered in migrations.REVISIONS:
        number = registered.revision.removeprefix("v2_")
        filename = ("baseline_" if number == "0034" else "revision_") + number + ".py"
        (versions / filename).write_text((migrations.MIGRATIONS_PATH / "versions" / filename).read_text())
    (versions / "test_next.py").write_text(
        f"from alembic import op\nrevision='test_next'\ndown_revision={current_head.revision!r}\n"
        "branch_labels=None\ndepends_on=None\ndef upgrade():\n" + "\n".join("    " + line for line in body.splitlines())
    )
    template = tmp_path / "fingerprint-template.db"
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as source:
        with sqlite3.connect(template) as target:
            source.backup(target)
    migrations.upgrade_profile(template)
    with sqlite3.connect(template) as connection:
        connection.execute("BEGIN")
        for sql in target_sql:
            connection.execute(sql)
        fingerprint = migrations.schema_fingerprint(connection)
        connection.rollback()
    monkeypatch.setattr(migrations, "MIGRATIONS_PATH", tree)
    monkeypatch.setattr(
        migrations,
        "REVISIONS",
        (*migrations.REVISIONS, migrations.SchemaRevision("test_next", current_head.schema_version + 1, fingerprint)),
    )


@pytest.mark.parametrize("failure", (None, "ddl", "commit", "authored", "precommit"))
def test_future_additive_upgrade_atomicity_and_preserved_data(tmp_path, monkeypatch, failure):
    path = tmp_path / "saved.db"
    populated(path)
    before = state(path)
    body = "op.execute('CREATE INDEX test_next_index ON Accounts(name)')"
    if failure == "ddl":
        body += "\nraise RuntimeError('injected DDL failure')"
    elif failure == "commit":
        body += "\nop.get_bind().exec_driver_sql('COMMIT')"
    elif failure == "authored":
        body += "\nop.execute(\"UPDATE Accounts SET name='must not change' WHERE key='expense:other'\")"
    future_revision(tmp_path, monkeypatch, path, body)
    if failure == "precommit":
        monkeypatch.setattr(migrations, "_before_commit", lambda _raw: (_ for _ in ()).throw(RuntimeError("precommit")))
    original = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="upgrade_required"):
        ProfileStore.open(path, read_only=True)
    assert path.read_bytes() == original
    if failure:
        expected_error = (
            DatabaseError if failure == "commit" else ProfileFormatError if failure == "authored" else RuntimeError
        )
        with pytest.raises(expected_error):
            ProfileStore.open(path)
        with sqlite3.connect(path) as connection:
            assert migrations.inspect_revision(connection) == migrations.REVISIONS[-2].revision
            _verify_preserved(connection, before[0])
            assert connection.execute("SELECT 1 FROM sqlite_master WHERE name='test_next_index'").fetchone() is None
    else:
        with ProfileStore.open(path) as store:
            assert migrations.require_current(store.connection) == "test_next"
            assert migrations._protected_rows(store.connection) == before[0]
            assert store.profile_identity() == before[1] and store.profile_revision() == before[2]
            assert store._reconciliation_rule_and_version() == before[3]
        assert_preserved(path, before)


@pytest.mark.parametrize("unstamped,fail_audit", ((False, False), (True, False), (False, True), (True, True)))
def test_future_column_and_table_upgrade_uses_head_auditor_only_after_ddl(tmp_path, monkeypatch, unstamped, fail_audit):
    path = tmp_path / "saved.db"
    populated(path, baseline=unstamped)
    if unstamped:
        unstamp(path)
    before = state(path)
    sql = ("ALTER TABLE Accounts ADD COLUMN review_tag TEXT", "CREATE TABLE ReviewMetadata(id TEXT PRIMARY KEY)")
    future_revision(
        tmp_path, monkeypatch, path, "\n".join(f"op.execute({statement!r})" for statement in sql), target_sql=sql
    )
    original = ProfileStore.audit_profile
    calls = []

    def head_audit(self, **kwargs):
        # This is a real query against the new HEAD shape, which cannot run on
        # the valid old schema. Never require an old runtime auditor to migrate.
        assert self.connection.execute("SELECT review_tag FROM Accounts").fetchall()
        assert self.connection.execute("SELECT count(*) FROM ReviewMetadata").fetchone() == (0,)
        calls.append(None)
        if fail_audit:
            raise ProfileFormatError("synthetic_head_admission_refusal")
        return original(self, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile", head_audit)
    if fail_audit:
        with pytest.raises(ProfileFormatError, match="head_admission_refusal"):
            ProfileStore.open(path)
        with sqlite3.connect(path) as connection:
            assert migrations.inspect_revision(connection) == (None if unstamped else migrations.REVISIONS[-2].revision)
            _verify_preserved(connection, before[0])
        assert len(calls) == 1
    else:
        with ProfileStore.open(path) as store:
            _verify_preserved(store.connection, before[0])
            assert migrations.require_current(store.connection) == "test_next"
            assert store.profile_identity() == before[1] and store.profile_revision() == before[2]
            assert store._reconciliation_rule_and_version() == before[3]
        assert len(calls) == 2  # Before migration commit, then independent new open.


@pytest.mark.parametrize("moment", ("before", "stamp", "audit", "precommit"))
def test_cancelled_adoption_rolls_back_metadata_without_losing_saved_work(tmp_path, monkeypatch, moment):
    path = tmp_path / "saved.db"
    populated(path, baseline=True)
    unstamp(path)
    before = state(path)
    cancelled = [moment == "before"]
    if moment == "stamp":
        original = command.stamp

        def stamp(*args, **kwargs):
            original(*args, **kwargs)
            cancelled[0] = True

        monkeypatch.setattr(command, "stamp", stamp)
    elif moment == "audit":
        original = ProfileStore.audit_profile

        def audit(self, **kwargs):
            original(self, **kwargs)
            cancelled[0] = True

        monkeypatch.setattr(ProfileStore, "audit_profile", audit)
    elif moment == "precommit":
        monkeypatch.setattr(migrations, "_before_commit", lambda _raw: cancelled.__setitem__(0, True))
    with pytest.raises(ProfileFormatError, match="cancelled"):
        ProfileStore.open(path, audit=False, cancelled=lambda: cancelled[0])
    assert_preserved(path, before)
    with sqlite3.connect(path) as connection:
        assert migrations.inspect_revision(connection) is None


def test_future_head_fresh_creation_stamps_only_the_trusted_new_file(tmp_path, monkeypatch):
    template = tmp_path / "baseline.db"
    with ProfileStore.create(template):
        pass
    sql = ("ALTER TABLE Accounts ADD COLUMN review_tag TEXT", "CREATE TABLE ReviewMetadata(id TEXT PRIMARY KEY)")
    future_revision(
        tmp_path, monkeypatch, template, "\n".join(f"op.execute({statement!r})" for statement in sql), target_sql=sql
    )
    monkeypatch.setattr(store_module, "SCHEMA_VERSION", migrations.REVISIONS[-1].schema_version)
    capture = migrations.capture_created_profile

    def future_head_ddl(connection, path, identity):
        # Simulate the actual future creator's updated HEAD DDL, not a baseline
        # profile created before registering a later revision.
        for statement in sql:
            connection.execute(statement)
        return capture(connection, path, identity)

    monkeypatch.setattr(migrations, "capture_created_profile", future_head_ddl)
    path = tmp_path / "fresh-head.db"
    with ProfileStore.create(path) as store:
        assert migrations.require_current(store.connection) == "test_next"
        assert store.connection.execute("PRAGMA user_version").fetchone() == (migrations.REVISIONS[-1].schema_version,)
        assert store.connection.execute("SELECT count(*) FROM ReviewMetadata").fetchone() == (0,)
        assert store.source_ids() == ()
    unstamp(path)
    before = path.read_bytes()
    for read_only in (False, True):
        # The private creation proof does not authorize general adoption of an
        # unstamped HEAD database which appeared at an existing selected path.
        with pytest.raises(ProfileFormatError, match="unsupported_profile_format"):
            ProfileStore.open(path, read_only=read_only)
    assert path.read_bytes() == before


def test_failed_creation_never_deletes_a_replacement_file(tmp_path, monkeypatch):
    replacement = tmp_path / "replacement.db"
    populated(replacement)
    replacement_bytes = replacement.read_bytes()
    path = tmp_path / "new.db"

    def replace_then_fail(_staging, _proof):
        os.replace(replacement, path)
        raise RuntimeError("synthetic replacement before initialization")

    monkeypatch.setattr(migrations, "initialize_created_profile", replace_then_fail)
    with pytest.raises(RuntimeError, match="replacement before"):
        ProfileStore.create(path)
    assert path.read_bytes() == replacement_bytes
    with ProfileStore.open(path, read_only=True) as store:
        assert store.category_accounts()


@pytest.mark.parametrize("fail_open", (False, True))
def test_published_creation_never_deletes_independently_committed_work(tmp_path, monkeypatch, fail_open):
    path = tmp_path / "published.db"
    link, open_profile = os.link, ProfileStore.open
    committed = []

    def publish_then_commit(source, destination):
        link(source, destination)
        if destination == path:
            with open_profile(path) as other:
                other.add_category_account("expense:concurrent", "Independent committed work", "expense")
            committed.append(None)

    def open_after_publication(_cls, selected, **kwargs):
        if fail_open and selected == path and committed:
            raise RuntimeError("synthetic postpublication admission failure")
        return open_profile(selected, **kwargs)

    monkeypatch.setattr(os, "link", publish_then_commit)
    monkeypatch.setattr(ProfileStore, "open", classmethod(open_after_publication))
    if fail_open:
        with pytest.raises(RuntimeError, match="postpublication"):
            ProfileStore.create(path)
    else:
        with ProfileStore.create(path) as store:
            assert any(item.id == "expense:concurrent" for item in store.category_accounts())
    assert committed and path.is_file()
    with open_profile(path, read_only=True) as saved:
        assert any(item.id == "expense:concurrent" for item in saved.category_accounts())
    assert not tuple(tmp_path.glob("*.create"))


def test_changed_private_staging_data_is_retained_on_creation_refusal(tmp_path, monkeypatch):
    path = tmp_path / "selected.db"
    initialize = migrations.initialize_created_profile
    changed = []

    def initialize_then_commit(staging, proof):
        initialize(staging, proof)
        with ProfileStore.open(staging) as other:
            other.add_category_account("expense:concurrent", "Independent committed work", "expense")
        changed.append(staging)

    monkeypatch.setattr(migrations, "initialize_created_profile", initialize_then_commit)
    with pytest.raises(ProfileFormatError, match="changed_existing_data"):
        ProfileStore.create(path)
    assert not path.exists() and changed[0].is_file()
    with ProfileStore.open(changed[0], read_only=True) as retained:
        assert any(item.id == "expense:concurrent" for item in retained.category_accounts())


def test_backup_releases_source_read_lock_before_target_migration(tmp_path, monkeypatch):
    source = tmp_path / "source.db"
    populated(source)
    before = source.read_bytes()
    upgrade = migrations.upgrade_profile
    observed = []

    def target_upgrade(target, **kwargs):
        assert target != source
        other = sqlite3.connect(source, timeout=0.05, isolation_level=None)
        try:
            # Fails with the previous source-SHARED -> global-lock order.
            other.execute("BEGIN EXCLUSIVE")
            other.execute("ROLLBACK")
            observed.append(None)
        finally:
            other.close()
        return upgrade(target, **kwargs)

    monkeypatch.setattr(migrations, "upgrade_profile", target_upgrade)
    ProfileStore.snapshot_to(source, tmp_path / "backup.dbb")
    assert observed == [None] and source.read_bytes() == before


def test_service_close_cancels_first_adoption_and_cleans_up_owned_resources(tmp_path, monkeypatch):
    path = tmp_path / "saved.db"
    populated(path, baseline=True)
    unstamp(path)
    before = state(path)
    entered, release = Event(), Event()

    def checkpoint(_raw):
        entered.set()
        assert release.wait(10)

    monkeypatch.setattr(migrations, "_before_commit", checkpoint)
    service = ProfileService(path, {"read": ProfileOperation(lambda *_args: None)})
    try:
        assert entered.wait(10)
        assert not service.close(0)
    finally:
        release.set()
        assert service.close(10)
    with pytest.raises(ProfileFormatError, match="cancelled"):
        service.ready.result(1)
    assert_preserved(path, before)
    with sqlite3.connect(path) as connection:
        assert migrations.inspect_revision(connection) is None


@pytest.mark.parametrize("fail_audit", (False, True))
def test_prior_revision_backup_restores_to_upgraded_new_target_without_source_mutation(
    tmp_path, monkeypatch, fail_audit
):
    path = tmp_path / "saved.db"
    populated(path)
    before = state(path)
    backup = ProfileStore.snapshot_to(path, tmp_path / "old-checkpoint.dbb")
    source_bytes, backup_bytes = path.read_bytes(), backup.read_bytes()
    sql = ("ALTER TABLE Accounts ADD COLUMN review_tag TEXT", "CREATE TABLE ReviewMetadata(id TEXT PRIMARY KEY)")
    future_revision(
        tmp_path, monkeypatch, path, "\n".join(f"op.execute({statement!r})" for statement in sql), target_sql=sql
    )
    original = ProfileStore.audit_profile

    def head_audit(self, **kwargs):
        assert self.connection.execute("SELECT review_tag FROM Accounts").fetchall()
        assert self.connection.execute("SELECT count(*) FROM ReviewMetadata").fetchone() == (0,)
        if fail_audit:
            raise ProfileFormatError("synthetic_restored_head_refusal")
        return original(self, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile", head_audit)
    with pytest.raises(ProfileFormatError, match="upgrade_required"):
        ProfileStore.open(backup, read_only=True)
    destination = tmp_path / "restored.db"
    if fail_audit:
        with pytest.raises(ProfileFormatError, match="restored_head_refusal"):
            ProfileStore.snapshot_to(backup, destination)
        assert not destination.exists() and not tuple(tmp_path.glob("*.partial"))
    else:
        assert ProfileStore.snapshot_to(backup, destination) == destination.resolve()
        with ProfileStore.open(destination, read_only=True) as store:
            assert migrations.require_current(store.connection) == "test_next"
            _verify_preserved(store.connection, before[0])
            assert store.profile_identity() == before[1] and store.profile_revision() == before[2]
            assert store._reconciliation_rule_and_version() == before[3]
    assert path.read_bytes() == source_bytes and backup.read_bytes() == backup_bytes


@pytest.mark.parametrize("journal_mode", ("DELETE", "WAL"))
def test_external_adoption_forces_new_service_generation_and_stale_token_refusal(tmp_path, journal_mode):
    path = tmp_path / "service.db"
    populated(path)
    with sqlite3.connect(path) as connection:
        connection.execute(f"PRAGMA journal_mode={journal_mode}")
    # A separate external metadata commit must invalidate even a financially
    # unchanged actor snapshot, including its cross-command digest certificate.
    service = ProfileService(
        path, {"read": ProfileOperation(lambda store, _args, _cancelled: store._reconciliation_rule_and_version())}
    )
    try:
        first = service.ready.result(10)
        before = service.submit("read").result(10)
        assert first == before.token
        with sqlite3.connect(path) as outside:
            outside.execute(f"UPDATE {migrations.VERSION_TABLE} SET version_num=version_num")
        with pytest.raises(ProfileServiceError, match="stale"):
            service.submit("read", expected=before.token).result(10)
        after = service.submit("read").result(10)
        assert after.value == before.value and after.token.generation > before.token.generation
        assert after.token.profile_id == before.token.profile_id and after.token.revision == before.token.revision
    finally:
        assert service.close(10)


def test_competing_adopters_reread_stamp_under_the_same_write_lock(tmp_path, monkeypatch):
    path = tmp_path / "saved.db"
    populated(path, baseline=True)
    unstamp(path)
    before = state(path)
    stamps = []
    original = command.stamp

    def stamp(*args, **kwargs):
        stamps.append(None)
        return original(*args, **kwargs)

    monkeypatch.setattr(command, "stamp", stamp)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(migrations.upgrade_profile, path) for _ in range(2)]
        assert [future.result(10) for future in futures] == [migrations.REVISIONS[-1].revision] * 2
    assert len(stamps) == 1
    assert_preserved(path, before)


def test_distinct_profile_adopters_serialize_alembic_global_context_without_crossing_data(tmp_path, monkeypatch):
    paths = (tmp_path / "first.db", tmp_path / "second.db")
    for path in paths:
        populated(path, baseline=True)
        unstamp(path)
    before = [state(path) for path in paths]
    active, peaks = [0], []
    observed = Lock()
    original = command.stamp

    def stamp(*args, **kwargs):
        with observed:
            active[0] += 1
            peaks.append(active[0])
        try:
            time.sleep(0.02)
            return original(*args, **kwargs)
        finally:
            with observed:
                active[0] -= 1

    monkeypatch.setattr(command, "stamp", stamp)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(migrations.upgrade_profile, path) for path in paths]
        assert [future.result(10) for future in futures] == [migrations.REVISIONS[-1].revision] * 2
    assert max(peaks) == 1
    for path, saved in zip(paths, before, strict=True):
        assert_preserved(path, saved)


@pytest.mark.parametrize(
    "operation,expected_audits,expected_originals",
    (
        ("create", 2, 0),
        ("normal", 1, 1),
        ("light", 0, 0),
        ("adopt", 2, 2),
        ("adopt_light", 1, 1),
    ),
)
def test_baseline_audit_materialization_counts(tmp_path, monkeypatch, operation, expected_audits, expected_originals):
    path = tmp_path / "saved.db"
    if operation != "create":
        populated(path, baseline=operation.startswith("adopt"))
        if operation.startswith("adopt"):
            unstamp(path)
    audits, originals = [], []
    audit, imports = ProfileStore.audit_profile, ProfileStore._iter_verified_imports

    def counted_audit(self, **kwargs):
        audits.append(None)
        return audit(self, **kwargs)

    def counted_imports(self):
        for value in imports(self):
            originals.append(None)
            yield value

    monkeypatch.setattr(ProfileStore, "audit_profile", counted_audit)
    monkeypatch.setattr(ProfileStore, "_iter_verified_imports", counted_imports)
    if operation == "create":
        with ProfileStore.create(path):
            pass
    else:
        with ProfileStore.open(path, audit=operation not in {"light", "adopt_light"}):
            pass
    assert (len(audits), len(originals)) == (expected_audits, expected_originals)

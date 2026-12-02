"""Display settings live in verified snapshots without acquiring financial authority."""

import gzip
import hashlib
import json
import sqlite3
from dataclasses import replace
from datetime import date
from pathlib import Path

import pytest
from parsetrail.core import profile_service as service_module
from parsetrail.core import review_presentation as presentation
from parsetrail.core import schema_migrations as migrations
from parsetrail.core.profile_commands import StoreCommand, profile_operations
from parsetrail.core.profile_service import ProfileCommitUncertain, ProfileService, ProfileServiceError
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.review_presentation import (
    COLUMN_IDS,
    DEFAULT_COLUMN_ORDER,
    DEFAULT_HIDDEN,
    KindColorOverride,
    ReviewColumnLayout,
    ReviewPresentationPatch,
    default_layout,
)
from parsetrail.core.storage_schema import PRESENTATION_TABLES

from .scoped_preferences_helpers import isolated_preferences
from .test_transaction_tags import profile, tag


def changed_layout(family="profile"):
    return ReviewColumnLayout(
        family,
        order=(
            "description",
            "date",
            "tags",
            "account",
            "review_choice",
            "source_amount",
            "kind",
            "state",
            "source_date",
            "posting_date",
        ),
        hidden=("account", "kind", "posting_date"),
        widths=(("description", 330), ("date", 104), ("tags", 260)),
        sort_column="source_amount",
        sort_descending=True,
    )


def apply(store, patch):
    return store.patch_review_presentation(
        patch, expected_basis_sha256=store.review_presentation_snapshot().basis_sha256
    )


def protected_domain_rows(store):
    return {
        name: value
        for name, value in migrations._protected_rows(store.connection).items()
        if name not in PRESENTATION_TABLES
    }


def test_defaults_scoped_patches_stable_kind_colors_reopen_and_literal_database_backup(tmp_path):
    path, store, evidence, _rows = profile(tmp_path)
    with store:
        before = store.review_presentation_snapshot()
        assert before.revision == 0 and not before.show_kind_names and not before.kind_colors
        assert tuple(layout.family for layout in before.layouts) == ("profile", "statement")
        assert before.layout("profile").order == DEFAULT_COLUMN_ORDER == COLUMN_IDS
        assert before.layout("profile").hidden == DEFAULT_HIDDEN
        assert before.layout("statement") == default_layout("statement")
        unchanged = protected_domain_rows(store)
        tag_basis = store.tag_snapshot().basis_sha256
        financial_basis = store.source_interpretation_snapshot(evidence.source_sha256, kind="cash").basis_sha256
        updated = apply(
            store,
            ReviewPresentationPatch(
                layouts=(changed_layout(),), show_kind_names=True, kind_colors=(KindColorOverride(1, "#ab12cd"),)
            ),
        )
        assert updated.revision > before.revision and updated.basis_sha256 != before.basis_sha256
        assert updated.layout("profile") == presentation.canonical_layout(changed_layout())
        assert updated.layout("statement") == before.layout("statement")
        assert updated.kind_colors == (KindColorOverride(1, "#AB12CD"),)
        assert updated.show_kind_names
        assert apply(store, ReviewPresentationPatch()) == updated
        assert (
            apply(
                store,
                ReviewPresentationPatch(
                    layouts=(updated.layout("profile"),), show_kind_names=True, kind_colors=updated.kind_colors
                ),
            )
            == updated
        )
        migrations._verify_protected_rows(store.connection, unchanged)
        assert store.tag_snapshot().basis_sha256 == tag_basis
        assert store.source_interpretation_snapshot(evidence.source_sha256, kind="cash").basis_sha256 == financial_basis
        tag_snapshot = store.tag_snapshot()
        store.save_tag_kind(1, "Trips", expected_basis_sha256=tag_snapshot.basis_sha256, request_id="rename-kind")
        assert store.review_presentation_snapshot() == updated
        store.audit_profile()
    with ProfileStore.open(path, read_only=True) as reopened:
        assert reopened.review_presentation_snapshot() == updated
    backup = ProfileStore.snapshot_to(path, tmp_path / "settings.dbb")
    assert backup.read_bytes().startswith(b"SQLite format 3\0")
    restored = ProfileStore.snapshot_to(backup, tmp_path / "restored.db")
    with ProfileStore.open(restored, read_only=True) as store:
        assert store.review_presentation_snapshot() == updated
        assert store.tag_snapshot().kinds[0].name == "Trips"


@pytest.mark.parametrize(
    "layout",
    [
        replace(default_layout("profile"), hidden=("date",)),
        replace(default_layout("profile"), hidden=("description",)),
        replace(default_layout("profile"), order=COLUMN_IDS[:-1]),
        replace(default_layout("profile"), order=COLUMN_IDS + ("tags",)),
        replace(default_layout("profile"), hidden=("unknown",)),
        replace(default_layout("profile"), family="legacy"),
        replace(default_layout("profile"), widths=(("date", True),)),
        replace(default_layout("profile"), widths=(("date", 23),)),
        replace(default_layout("profile"), widths=(("date", 4097),)),
        replace(default_layout("profile"), widths=(("date", 80), ("date", 81))),
        replace(default_layout("profile"), sort_column="printed_private_text"),
        replace(default_layout("profile"), sort_descending=1),
    ],
)
def test_invalid_layouts_refuse_without_touching_any_saved_state(tmp_path, layout):
    _, store, _, _ = profile(tmp_path)
    with store:
        before = store.review_presentation_snapshot()
        unchanged = migrations._protected_rows(store.connection)
        with pytest.raises(ProfileFormatError, match="review_presentation_"):
            apply(store, ReviewPresentationPatch(layouts=(layout,)))
        assert store.review_presentation_snapshot() == before
        migrations._verify_protected_rows(store.connection, unchanged)


@pytest.mark.parametrize(
    "color",
    [
        KindColorOverride(1, "red"),
        KindColorOverride(1, "#FFFF"),
        KindColorOverride(1, "#AABBCCDD"),
        KindColorOverride(True, "#123456"),
        KindColorOverride(999, "#123456"),
    ],
)
def test_complete_patch_prevalidation_is_atomic(tmp_path, color):
    _, store, _, _ = profile(tmp_path)
    with store:
        before = store.review_presentation_snapshot()
        with pytest.raises(ProfileFormatError, match="review_presentation_"):
            apply(
                store, ReviewPresentationPatch(layouts=(changed_layout(),), show_kind_names=True, kind_colors=(color,))
            )
        assert store.review_presentation_snapshot() == before


def test_stale_cas_reset_and_failure_after_writes_preserve_unrelated_settings(tmp_path, monkeypatch):
    _, store, _, _ = profile(tmp_path)
    with store:
        before = store.review_presentation_snapshot()
        styled = apply(
            store, ReviewPresentationPatch(kind_colors=(KindColorOverride(1, "#123456"),), show_kind_names=True)
        )
        with pytest.raises(ProfileFormatError, match="review_presentation_stale"):
            store.patch_review_presentation(
                ReviewPresentationPatch(layouts=(changed_layout(),)), expected_basis_sha256=before.basis_sha256
            )
        assert store.review_presentation_snapshot() == styled
        saved = apply(store, ReviewPresentationPatch(layouts=(changed_layout(),)))
        assert saved.show_kind_names and saved.kind_colors == styled.kind_colors
        original_snapshot = presentation.snapshot
        calls = []

        def fail_after_write(owned):
            calls.append(None)
            if len(calls) == 2:
                raise RuntimeError("Synthetic failure after presentation writes")
            return original_snapshot(owned)

        monkeypatch.setattr(presentation, "snapshot", fail_after_write)
        with pytest.raises(RuntimeError, match="after presentation writes"):
            store.patch_review_presentation(
                ReviewPresentationPatch(
                    layouts=(changed_layout("statement"),),
                    show_kind_names=False,
                    kind_colors=(KindColorOverride(2, "#56789A"),),
                ),
                expected_basis_sha256=saved.basis_sha256,
            )
        monkeypatch.setattr(presentation, "snapshot", original_snapshot)
        assert store.review_presentation_snapshot() == saved
        reset = apply(
            store,
            ReviewPresentationPatch(layouts=(default_layout("profile"),), kind_colors=(KindColorOverride(1, None),)),
        )
        assert reset.layout("profile") == default_layout("profile") and reset.kind_colors == ()
        assert reset.show_kind_names


@pytest.mark.parametrize("failure", [False, True])
def test_frozen_actual36_migration_preserves_all_financial_and_tag_rows(tmp_path, monkeypatch, failure):
    fixture = Path(__file__).with_name("fixtures") / "v2_format36_presentation_public_profile.sql.gz"
    metadata = json.loads(fixture.with_suffix("").with_suffix(".json").read_text())
    raw = gzip.decompress(fixture.read_bytes())
    assert hashlib.sha256(raw).hexdigest() == metadata["sql_sha256"]
    assert metadata["schema_sha256"] == migrations.REVISIONS[2].schema_sha256
    path = tmp_path / "actual36.db"
    with sqlite3.connect(path) as connection:
        connection.executescript(raw.decode())
        assert migrations.inspect_revision(connection) == "v2_0036"
        protected = migrations._protected_rows(connection)
        assert connection.execute("SELECT count(*) FROM TagMutationReceipts").fetchone() == (2,)
    original = path.read_bytes()
    with pytest.raises(ProfileFormatError, match="upgrade_required"):
        ProfileStore.open(path, read_only=True)
    assert path.read_bytes() == original
    if failure:

        def refused(_connection):
            raise RuntimeError("Synthetic failure before migration commit")

        monkeypatch.setattr(migrations, "_before_commit", refused)
        with pytest.raises(RuntimeError, match="before migration commit"):
            ProfileStore.open(path)
        assert path.read_bytes() == original
        with sqlite3.connect(path) as connection:
            assert migrations.inspect_revision(connection) == "v2_0036"
            migrations._verify_protected_rows(connection, protected)
        return
    with ProfileStore.open(path) as store:
        migrations._verify_protected_rows(
            store.connection,
            protected,
            conversions=frozenset(
                {"JournalEntries", "JournalEntryFacts", "PendingTransferReviews", "UnresolvedTransferLegs"}
            ),
        )
        assert migrations.inspect_revision(store.connection) == "v2_0039"
        assert store.review_presentation_snapshot().revision == 0
        assert len(store.tag_snapshot().tags) == 1
        assert (
            store.reviewed_category_summary(kind="expense", start=date(2026, 10, 1), end=date(2026, 11, 1)).total_minor
            == 10_000
        )
    assert migrations.upgrade_profile(path) == "v2_0039"


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE ReviewColumnLayouts SET payload='{}' WHERE family='profile'",
        "DELETE FROM ReviewColumnLayouts WHERE family='statement'",
        "UPDATE ReviewPresentationState SET revision=-1",
        "INSERT INTO TagKindColorOverrides VALUES (1,'invalid')",
    ],
)
def test_admission_and_verified_backup_refuse_malformed_presentation(tmp_path, mutation):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA ignore_check_constraints=ON")
        connection.execute(mutation)
    before = path.read_bytes()
    with pytest.raises(ProfileFormatError):
        ProfileStore.open(path)
    assert path.read_bytes() == before
    destination = tmp_path / "refused.dbb"
    with pytest.raises(ProfileFormatError):
        ProfileStore.snapshot_to(path, destination)
    assert not destination.exists() and path.read_bytes() == before


def test_actor_presentation_success_stale_and_rolled_back_failure_preserve_financial_and_tag_preparations(
    tmp_path, monkeypatch
):
    path, store, evidence, rows = profile(tmp_path)
    with store:
        identifier = store.tag_snapshot().transactions[0].transaction_id
        japan = tag(store, "Japan")
    service = ProfileService(
        path, profile_operations(), preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    try:
        service.ready.result(10)

        def read(method, args=(), kwargs=None):
            return service.submit("store.read", StoreCommand(method, args, kwargs or {})).result(10)

        finance = read("source_interpretation_snapshot", (evidence.source_sha256,), {"kind": "cash"})
        tags = read("tag_snapshot")
        tag_preview = read(
            "preview_transaction_tags",
            ((identifier,),),
            {"add_tag_ids": (japan,), "expected_basis_sha256": tags.value.basis_sha256},
        )
        settings = read("review_presentation_snapshot")

        def forbidden(*_args, **_kwargs):
            raise AssertionError("presentation command decoded evidence or readmitted unchanged financial data")

        for method in ("load_import", "_iter_verified_imports", "_verified_saved_import"):
            monkeypatch.setattr(ProfileStore, method, forbidden)
        command = StoreCommand(
            "patch_review_presentation",
            (ReviewPresentationPatch(layouts=(changed_layout(),), show_kind_names=True),),
            {"expected_basis_sha256": settings.value.basis_sha256},
        )
        saved = service.submit("store.write", command, expected=finance.token).result(10)
        assert saved.committed and saved.current and saved.token == finance.token
        with pytest.raises(ProfileFormatError, match="review_presentation_stale"):
            service.submit("store.write", command, expected=finance.token).result(10)
        assert read("review_presentation_snapshot").token == finance.token
        original_patch = presentation.patch

        def failed_patch(*args, **kwargs):
            original_patch(*args, **kwargs)
            raise RuntimeError("Synthetic presentation transaction failure")

        monkeypatch.setattr(presentation, "patch", failed_patch)
        with pytest.raises(RuntimeError, match="transaction failure"):
            service.submit(
                "store.write",
                StoreCommand(
                    "patch_review_presentation",
                    (ReviewPresentationPatch(show_kind_names=False),),
                    {"expected_basis_sha256": saved.value.basis_sha256},
                ),
                expected=finance.token,
            ).result(10)
        monkeypatch.setattr(presentation, "patch", original_patch)
        after = read("review_presentation_snapshot")
        assert after.token == finance.token and after.value == saved.value
        assert read("tag_snapshot").value.basis_sha256 == tags.value.basis_sha256
        assert (
            read("source_interpretation_snapshot", (evidence.source_sha256,), {"kind": "cash"}).value.basis_sha256
            == finance.value.basis_sha256
        )
        tagged = service.submit(
            "store.write",
            StoreCommand("apply_transaction_tags", (tag_preview.value,), {"request_id": "prepared-before-style"}),
            expected=finance.token,
        ).result(10)
        assert tagged.committed and tagged.token == finance.token
        posted = service.submit(
            "store.write",
            StoreCommand(
                "post_reviewed_cash_category",
                (rows[0], "expense:food"),
                {"reason": "Prepared before display changes", "expected_basis_sha256": finance.value.basis_sha256},
            ),
            expected=finance.token,
        ).result(10)
        assert posted.committed
    finally:
        assert service.close(10)


@pytest.mark.parametrize("committed", [False, True])
def test_uncertain_presentation_commit_requires_reload_instead_of_claiming_saved(tmp_path, committed):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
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
                raise sqlite3.OperationalError("Synthetic lost presentation acknowledgment")
            return self.connection.execute(sql, *args)

    def factory(selected):
        store = ProfileStore.open(selected, audit=False)
        if not fired:
            store.connection = LostAcknowledgment(store.connection)
        return store

    service = ProfileService(path, profile_operations(), store_factory=factory)
    try:
        service.ready.result(10)
        before = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        armed[0] = True
        with pytest.raises(ProfileCommitUncertain):
            service.submit(
                "store.write",
                StoreCommand(
                    "patch_review_presentation",
                    (ReviewPresentationPatch(show_kind_names=True),),
                    {"expected_basis_sha256": before.value.basis_sha256},
                ),
                expected=before.token,
            ).result(10)
        current = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        assert current.value.show_kind_names is committed
    finally:
        assert service.close(10)


def test_external_mutation_still_invalidates_expected_actor_token(tmp_path):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    service = ProfileService(path, profile_operations())
    try:
        service.ready.result(10)
        before = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        with sqlite3.connect(path) as outside:
            outside.execute("UPDATE ReviewPresentationState SET show_kind_names=1")
        with pytest.raises(ProfileServiceError, match="profile_command_stale"):
            service.submit(
                "store.write",
                StoreCommand(
                    "patch_review_presentation",
                    (ReviewPresentationPatch(show_kind_names=False),),
                    {"expected_basis_sha256": before.value.basis_sha256},
                ),
                expected=before.token,
            ).result(10)
    finally:
        assert service.close(10)


def test_style_proof_is_cumulative_across_adjacent_commits_and_noop(tmp_path):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    service = ProfileService(path, profile_operations())
    try:
        service.ready.result(10)
        current = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        original_token = current.token
        raw_before = service_module._presentation_file_hint(path)

        def save(patch):
            nonlocal current
            current = service.submit(
                "store.write",
                StoreCommand(
                    "patch_review_presentation", (patch,), {"expected_basis_sha256": current.value.basis_sha256}
                ),
                expected=original_token,
            ).result(10)
            assert current.token == original_token and current.committed and current.current
            return current

        first = save(ReviewPresentationPatch(show_kind_names=True))
        raw_first = service_module._presentation_file_hint(path)
        assert raw_first != raw_before
        assert first.presentation_change == (raw_before, raw_first)
        assert raw_first[0][2] == first.token.file_instance[1]
        second = save(ReviewPresentationPatch(kind_colors=(KindColorOverride(1, "#123456"),)))
        raw_second = service_module._presentation_file_hint(path)
        assert second.presentation_change == (raw_before, raw_second)
        assert save(ReviewPresentationPatch()).presentation_change is None
        third = save(ReviewPresentationPatch(show_kind_names=False))
        assert third.presentation_change == (raw_before, service_module._presentation_file_hint(path))
        read = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        assert read.presentation_change is None
    finally:
        assert service.close(10)


@pytest.mark.parametrize("intervening", ["tag", "financial", "other_noop_write"])
def test_style_proof_chain_breaks_at_any_nonpresentation_write(tmp_path, intervening):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    service = ProfileService(path, profile_operations())
    try:
        service.ready.result(10)
        current = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        first = service.submit(
            "store.write",
            StoreCommand(
                "patch_review_presentation",
                (ReviewPresentationPatch(show_kind_names=True),),
                {"expected_basis_sha256": current.value.basis_sha256},
            ),
        ).result(10)
        assert first.presentation_change is not None
        if intervening == "tag":
            tags = service.submit("store.read", StoreCommand("tag_snapshot")).result(10)
            command = StoreCommand(
                "save_tag_kind",
                (1, "Trips"),
                {"expected_basis_sha256": tags.value.basis_sha256, "request_id": "between-styles"},
            )
        elif intervening == "financial":
            command = StoreCommand("add_category_account", ("expense:between", "Between styles", "expense"))
        else:
            command = StoreCommand("ensure_builtin_category", ("builtin:loan-interest",))
        unrelated = service.submit("store.write", command).result(10)
        assert unrelated.presentation_change is None
        raw_before = service_module._presentation_file_hint(path)
        second = service.submit(
            "store.write",
            StoreCommand(
                "patch_review_presentation",
                (ReviewPresentationPatch(show_kind_names=False),),
                {"expected_basis_sha256": first.value.basis_sha256},
            ),
        ).result(10)
        assert second.presentation_change == (raw_before, service_module._presentation_file_hint(path))
        assert second.presentation_change[0] != first.presentation_change[0]
    finally:
        assert service.close(10)


@pytest.mark.parametrize("mutation", ["database", "preferences", "schema"])
def test_outside_change_after_style_stat_capture_never_receives_proof(tmp_path, monkeypatch, mutation):
    from parsetrail.core.preferences import Preferences, save_preferences

    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    preferences_paths = tmp_path / "preferences.json"
    service = ProfileService(path, profile_operations(), preferences_paths=isolated_preferences(preferences_paths))
    try:
        service.ready.result(10)
        before = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        original_hint = service_module._presentation_file_hint
        calls = []

        def changed_after_capture(selected):
            result = original_hint(selected)
            calls.append(None)
            if len(calls) == 2:
                if mutation in {"database", "schema"}:
                    with sqlite3.connect(path) as outside:
                        outside.execute(
                            "DROP TABLE TagState"
                            if mutation == "schema"
                            else "UPDATE ReviewPresentationState SET show_kind_names=0"
                        )
                else:
                    save_preferences(
                        isolated_preferences(preferences_paths),
                        replace(Preferences(), allow_assumed_posting_dates=True),
                    )
            return result

        monkeypatch.setattr(service_module, "_presentation_file_hint", changed_after_capture)
        result = service.submit(
            "store.write",
            StoreCommand(
                "patch_review_presentation",
                (ReviewPresentationPatch(show_kind_names=True),),
                {"expected_basis_sha256": before.value.basis_sha256},
            ),
        ).result(10)
        assert len(calls) == 2 and result.committed and not result.current
        assert result.presentation_change is None
    finally:
        assert service.close(10)


@pytest.mark.parametrize("extra_write", ["tag", "financial"])
def test_proof_checks_actual_financial_and_tag_authority_not_only_command_name(tmp_path, monkeypatch, extra_write):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    service = ProfileService(path, profile_operations())
    try:
        service.ready.result(10)
        before = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        original_patch = presentation.patch

        def mixed_changes(store, *args, **kwargs):
            result = original_patch(store, *args, **kwargs)
            if extra_write == "financial":
                store.add_category_account("expense:actual-change", "Actual non-style change", "expense")
            else:
                tags = store.tag_snapshot()
                store.save_tag_kind(
                    1, "Trips", expected_basis_sha256=tags.basis_sha256, request_id="same-command-extra-tag-change"
                )
            return result

        monkeypatch.setattr(presentation, "patch", mixed_changes)
        result = service.submit(
            "store.write",
            StoreCommand(
                "patch_review_presentation",
                (ReviewPresentationPatch(show_kind_names=True),),
                {"expected_basis_sha256": before.value.basis_sha256},
            ),
        ).result(10)
        assert result.committed and result.current and result.presentation_change is None
    finally:
        assert service.close(10)


def test_wrapper_handler_cannot_emit_style_proof_and_readmission_breaks_chain(tmp_path):
    from parsetrail.core.profile_commands import write_store
    from parsetrail.core.profile_service import ProfileOperation

    path, store, _, _ = profile(tmp_path)
    store.__exit__()

    def wrapped(store, command, cancelled):
        return write_store(store, command, cancelled)

    operations = profile_operations()
    operations["wrapped"] = ProfileOperation(wrapped, write=True)
    service = ProfileService(path, operations)
    try:
        service.ready.result(10)
        before = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        command = StoreCommand(
            "patch_review_presentation",
            (ReviewPresentationPatch(show_kind_names=True),),
            {"expected_basis_sha256": before.value.basis_sha256},
        )
        saved = service.submit("wrapped", command).result(10)
        assert saved.committed and saved.presentation_change is None
        with sqlite3.connect(path) as outside:
            outside.execute("UPDATE ReviewPresentationState SET show_kind_names=0")
        read = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        assert read.token.generation > saved.token.generation
        raw_before = service_module._presentation_file_hint(path)
        current = service.submit(
            "store.write",
            StoreCommand(
                "patch_review_presentation",
                (ReviewPresentationPatch(show_kind_names=True),),
                {"expected_basis_sha256": read.value.basis_sha256},
            ),
        ).result(10)
        assert current.presentation_change == (raw_before, service_module._presentation_file_hint(path))
    finally:
        assert service.close(10)


@pytest.mark.parametrize(
    "scope",
    (
        "revision",
        "profile_id",
        "file_instance",
        "session_id",
        "generation",
        "preferences_sha256",
        "financial",
        "wrapped",
        "compound",
        "cas",
    ),
)
def test_only_registered_presentation_patch_can_ignore_owned_financial_revision(tmp_path, scope):
    from parsetrail.core.profile_commands import CompoundCommand, write_store
    from parsetrail.core.profile_service import ProfileOperation

    path, store, _, _ = profile(tmp_path)
    store.__exit__()

    def wrapped(store, command, cancelled):
        return write_store(store, command, cancelled)

    operations = profile_operations()
    operations["wrapped"] = ProfileOperation(wrapped, write=True)
    service = ProfileService(path, operations)
    try:
        service.ready.result(10)
        before = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
        financial = service.submit(
            "store.write",
            StoreCommand("add_category_account", ("expense:scope", "Scope", "expense")),
            expected=before.token,
        ).result(10)
        assert financial.token.generation == before.token.generation
        assert financial.token.revision != before.token.revision
        changes = {
            "profile_id": "different-profile",
            "file_instance": (0, 0),
            "session_id": "different-session",
            "generation": before.token.generation + 1,
            "preferences_sha256": "different-preferences",
        }
        expected = replace(before.token, **{scope: changes[scope]}) if scope in changes else before.token
        command = StoreCommand(
            "patch_review_presentation",
            (ReviewPresentationPatch(show_kind_names=True),),
            {"expected_basis_sha256": "wrong-basis" if scope == "cas" else before.value.basis_sha256},
        )
        operation = "store.write"
        if scope == "wrapped":
            operation = "wrapped"
        elif scope == "compound":
            operation, command = (
                "compound.write",
                CompoundCommand(
                    "category_change",
                    (StoreCommand("add_category_account", ("expense:compound-stale", "Must not save", "expense")),),
                ),
            )
        elif scope == "financial":
            command = StoreCommand("add_category_account", ("expense:stale", "Must not save", "expense"))
        if scope == "revision":
            saved = service.submit(operation, command, expected=expected).result(10)
            assert saved.committed and saved.current and saved.token == financial.token
            assert saved.value.show_kind_names
        elif scope == "cas":
            with pytest.raises(ProfileFormatError, match="review_presentation_stale"):
                service.submit(operation, command, expected=expected).result(10)
            current = service.submit("store.read", StoreCommand("review_presentation_snapshot")).result(10)
            assert current.token == financial.token and not current.value.show_kind_names
        else:
            with pytest.raises(ProfileServiceError, match="profile_command_stale"):
                service.submit(operation, command, expected=expected).result(10)
    finally:
        assert service.close(10)

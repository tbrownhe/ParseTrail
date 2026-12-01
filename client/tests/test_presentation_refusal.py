"""A refused display patch cannot revoke unchanged confirmed financial authority."""

from dataclasses import replace

import pytest
from parsetrail.core.ordinary_changes import OrdinaryChangeSelection
from parsetrail.core.preferences import save_preferences
from parsetrail.core.profile_commands import PreferencesCommand, StoreCommand, profile_operations
from parsetrail.core.profile_service import ProfileService, ProfileServiceError
from parsetrail.core.profile_store import ProfileStore
from parsetrail.core.review_presentation import ReviewPresentationPatch

from .scoped_preferences_helpers import isolated_preferences
from .test_transaction_tags import profile


def read(service, method, args=(), **kwargs):
    return service.submit("store.read", StoreCommand(method, args, kwargs)).result(10)


def prepare_after_preferences_change(service, row_id):
    old_style = read(service, "review_presentation_snapshot")
    settings = service.submit("preferences.read", PreferencesCommand()).result(10)
    changed = service.submit(
        "preferences.update",
        PreferencesCommand(
            "patch",
            {"allow_assumed_posting_dates": True},
            expected_file_fingerprint=settings.value.file_fingerprint,
        ),
        expected=settings.token,
    ).result(10)
    assert changed.committed and changed.current
    assert changed.token.generation > old_style.token.generation
    frame = read(service, "ordinary_change_snapshot", preferences=changed.value.preferences)
    prepared = read(
        service,
        "preview_ordinary_changes",
        ((OrdinaryChangeSelection(row_id, "classify", "expense", "expense:food"),),),
        reason="Public explicitly confirmed expense",
        expected_basis_sha256=frame.value.basis_sha256,
        expected_profile_sha256=frame.value.profile_sha256,
        preferences=changed.value.preferences,
    )
    assert prepared.token == frame.token == changed.token
    stale_style = StoreCommand(
        "patch_review_presentation",
        (ReviewPresentationPatch(show_kind_names=True),),
        {"expected_basis_sha256": old_style.value.basis_sha256},
    )
    return old_style, stale_style, prepared


def test_stale_generation_layout_refusal_preserves_admission_and_confirmed_financial_preview(tmp_path, monkeypatch):
    path, store, _, rows = profile(tmp_path)
    store.__exit__()
    audits = []
    original_audit = ProfileStore.audit_profile

    def audited(store, **kwargs):
        audits.append(store.profile_identity())
        return original_audit(store, **kwargs)

    monkeypatch.setattr(ProfileStore, "audit_profile", audited)
    service = ProfileService(
        path, profile_operations(), preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    try:
        service.ready.result(10)
        old_style, stale_style, prepared = prepare_after_preferences_change(service, rows[0])
        with pytest.raises(ProfileServiceError, match="^profile_command_stale$"):
            service.submit("store.write", stale_style, expected=old_style.token).result(10)
        current = read(service, "review_presentation_snapshot")
        assert current.token == prepared.token
        assert current.value == old_style.value and not current.value.show_kind_names
        assert len(audits) == 1
        posted = service.submit(
            "store.write", StoreCommand("post_ordinary_changes", (prepared.value,)), expected=prepared.token
        ).result(10)
        assert posted.committed and posted.current and not posted.value.already_saved
        assert posted.token.generation == prepared.token.generation
        assert len(audits) == 1
    finally:
        assert service.close(10)
    with ProfileStore.open(path, read_only=True) as verified:
        assert len(verified._active_journal_entries()) == 1
        assert [(p.account_id, p.amount_minor) for p in verified._active_journal_entries()[0].postings] == [
            ("cash", -10000),
            ("expense:food", 10000),
        ]


@pytest.mark.parametrize("change", ("database", "preferences", "tag"))
def test_real_changes_after_layout_refusal_still_invalidate_confirmed_financial_token(tmp_path, change):
    path, store, _, rows = profile(tmp_path)
    store.__exit__()
    preferences_paths = tmp_path / "preferences.json"
    service = ProfileService(path, profile_operations(), preferences_paths=isolated_preferences(preferences_paths))
    try:
        service.ready.result(10)
        old_style, stale_style, prepared = prepare_after_preferences_change(service, rows[0])
        with pytest.raises(ProfileServiceError, match="^profile_command_stale$"):
            service.submit("store.write", stale_style, expected=old_style.token).result(10)
        assert read(service, "review_presentation_snapshot").token == prepared.token
        if change == "preferences":
            save_preferences(
                isolated_preferences(preferences_paths),
                replace(prepared.value.preferences, allow_assumed_posting_dates=False),
            )
        else:
            with ProfileStore.open(path) as external:
                if change == "database":
                    external.add_category_account("expense:outside", "Outside authored category", "expense")
                else:
                    external.save_tag_kind(
                        1,
                        "Trips",
                        expected_basis_sha256=external.tag_snapshot().basis_sha256,
                        request_id="public-outside-tag-edit",
                    )
        with pytest.raises(ProfileServiceError, match="^profile_command_stale$"):
            service.submit(
                "store.write", StoreCommand("post_ordinary_changes", (prepared.value,)), expected=prepared.token
            ).result(10)
        current = read(service, "ordinary_change_snapshot", preferences=prepared.value.preferences)
        assert current.token.generation > prepared.token.generation
        assert all(capability.state == "pending" for capability in current.value.capabilities)
    finally:
        assert service.close(10)
    with ProfileStore.open(path, read_only=True) as verified:
        assert verified._active_journal_entries() == ()


def test_malformed_preferences_during_refusal_invalidate_admission_without_masking_stale_error(tmp_path, monkeypatch):
    path, store, _, rows = profile(tmp_path)
    store.__exit__()
    preferences_paths = tmp_path / "preferences.json"
    service = ProfileService(path, profile_operations(), preferences_paths=isolated_preferences(preferences_paths))
    try:
        service.ready.result(10)
        old_style, stale_style, prepared = prepare_after_preferences_change(service, rows[0])
        original_preferences = preferences_paths.read_bytes()
        original_database = path.read_bytes()
        original_token = ProfileService._token
        token_calls = []

        def corrupt_before_rollback_stability_check(actor):
            token = original_token(actor)
            if actor is service:
                token_calls.append(token)
                # The first call pins the valid transaction snapshot. The
                # second checks unchanged authority after the refusal rolls
                # back; make the separate preferences file malformed then.
                if len(token_calls) == 2:
                    preferences_paths.write_bytes(b"public malformed preferences {")
            return token

        with monkeypatch.context() as scoped:
            scoped.setattr(ProfileService, "_token", corrupt_before_rollback_stability_check)
            with pytest.raises(ProfileServiceError, match="^profile_command_stale$"):
                service.submit("store.write", stale_style, expected=old_style.token).result(10)
        assert len(token_calls) == 2
        assert not service._admitted
        with pytest.raises(ValueError, match="^preferences_shape$"):
            service.submit(
                "store.write", StoreCommand("post_ordinary_changes", (prepared.value,)), expected=prepared.token
            ).result(10)
        assert not service._admitted and path.read_bytes() == original_database
        preferences_paths.write_bytes(original_preferences)
        current = read(service, "review_presentation_snapshot")
        assert current.token.generation > prepared.token.generation
        assert current.value == old_style.value
        with pytest.raises(ProfileServiceError, match="^profile_command_stale$"):
            service.submit(
                "store.write", StoreCommand("post_ordinary_changes", (prepared.value,)), expected=prepared.token
            ).result(10)
        assert path.read_bytes() == original_database
    finally:
        assert service.close(10)
    with ProfileStore.open(path, read_only=True) as verified:
        assert verified._active_journal_entries() == ()

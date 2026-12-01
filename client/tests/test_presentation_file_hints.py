"""Only verified presentation-only intervals reuse financial view snapshots."""

from dataclasses import replace
from pathlib import Path
from shutil import copy2

import pytest
from parsetrail.core.profile_commands import StoreCommand, profile_operations
from parsetrail.core.profile_service import ProfileOperation, ProfileService
from parsetrail.core.review_presentation import KindColorOverride, ReviewPresentationPatch
from parsetrail.gui.document_browser import (
    _PRESENTATION_HINTS,
    _raw_profile_revision,
    profile_revision,
    record_presentation_change,
)

from .scoped_preferences_helpers import isolated_preferences
from .test_transaction_tags import profile


def no_change_write(_store, _arguments, _cancelled):
    return None


def refused_write(_store, _arguments, _cancelled):
    raise ValueError("Synthetic unrelated refusal")


@pytest.fixture(autouse=True)
def isolated_hint_cache():
    _PRESENTATION_HINTS.clear()
    yield
    _PRESENTATION_HINTS.clear()


@pytest.fixture
def actor(tmp_path):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    operations = profile_operations()
    operations["synthetic.no_change"] = ProfileOperation(no_change_write, write=True)
    operations["synthetic.refusal"] = ProfileOperation(refused_write, write=True)
    service = ProfileService(path, operations, preferences_paths=isolated_preferences(tmp_path / "preferences.json"))
    service.ready.result(15)
    try:
        yield path, service
    finally:
        assert service.close(15)


def read(service, method="review_presentation_snapshot"):
    return service.submit("store.read", StoreCommand(method)).result(15)


def style(service, basis, color):
    return service.submit(
        "store.write",
        StoreCommand(
            "patch_review_presentation",
            (ReviewPresentationPatch(kind_colors=(KindColorOverride(1, color),)),),
            {"expected_basis_sha256": basis.value.basis_sha256},
        ),
        expected=basis.token,
    ).result(15)


def observe(path, outcome):
    assert outcome.committed and outcome.current
    return record_presentation_change(path, outcome.presentation_change, token=outcome.token)


def test_style_save_reuses_financial_hint_but_real_financial_change_refreshes(actor):
    path, service = actor
    basis = read(service)
    before = profile_revision(path)
    saved = style(service, basis, "#123456")
    assert saved.token == basis.token and saved.presentation_change is not None
    assert _raw_profile_revision(path) != before
    assert observe(path, saved)
    assert profile_revision(path) == before
    financial = service.submit(
        "store.write",
        StoreCommand("add_category_account", ("expense:later", "Later category", "expense")),
        expected=saved.token,
    ).result(15)
    assert financial.current and financial.presentation_change is None
    assert profile_revision(path) == _raw_profile_revision(path) != before
    assert not observe(path, saved)


def test_out_of_order_gui_delivery_keeps_contiguous_styles_at_original_hint(actor):
    path, service = actor
    before = profile_revision(path)
    first = style(service, read(service), "#123456")
    second = style(service, first, "#654321")
    assert first.presentation_change[0] == second.presentation_change[0] == before
    assert observe(path, second)
    assert profile_revision(path) == before
    assert not observe(path, first)
    assert profile_revision(path) == before


def test_same_authority_chain_reset_preserves_canonical_hint_for_all_later_styles(actor):
    path, service = actor
    before = profile_revision(path)
    first = style(service, read(service), "#123456")
    assert observe(path, first)
    physical = _raw_profile_revision(path)
    noop = service.submit("synthetic.no_change", expected=first.token).result(15)
    assert noop.token == first.token and noop.presentation_change is None
    assert _raw_profile_revision(path) == physical
    second = style(service, first, "#234567")
    assert second.presentation_change[0] == physical
    assert observe(path, second) and profile_revision(path) == before
    third = style(service, second, "#345678")
    assert third.presentation_change[0] == physical
    assert observe(path, third) and profile_revision(path) == before


def test_readmission_changes_authority_and_does_not_extend_old_hint_alias(actor):
    path, service = actor
    first = style(service, read(service), "#123456")
    assert observe(path, first)
    physical = _raw_profile_revision(path)
    with pytest.raises(ValueError, match="Synthetic unrelated refusal"):
        service.submit("synthetic.refusal", expected=first.token).result(15)
    fresh = read(service)
    assert fresh.token != first.token and _raw_profile_revision(path) == physical
    second = style(service, fresh, "#234567")
    assert observe(path, second) and profile_revision(path) == physical
    third = style(service, second, "#345678")
    assert observe(path, third) and profile_revision(path) == physical


def test_intervening_tag_write_is_not_hidden_by_a_later_color_change(actor):
    path, service = actor
    before = profile_revision(path)
    first = style(service, read(service), "#123456")
    assert observe(path, first)
    tags = read(service, "tag_snapshot")
    renamed = service.submit(
        "store.write",
        StoreCommand(
            "save_tag_kind",
            (1, "Trips"),
            {"expected_basis_sha256": tags.value.basis_sha256, "request_id": "hint-kind-rename"},
        ),
        expected=tags.token,
    ).result(15)
    assert renamed.current
    after_tag = _raw_profile_revision(path)
    assert profile_revision(path) == after_tag != before
    second = style(service, first, "#654321")
    assert second.presentation_change[0] == after_tag
    assert observe(path, second)
    assert profile_revision(path) == after_tag


def test_unknown_external_change_after_actor_before_delivery_remains_visible(actor):
    path, service = actor
    before = profile_revision(path)
    saved = style(service, read(service), "#123456")
    # An independent writer changes authoritative category metadata after the
    # actor has checked its result but before that result reaches the GUI.
    from parsetrail.core.profile_store import ProfileStore

    with ProfileStore.open(path) as other:
        other.add_category_account("expense:external", "External category", "expense")
    assert not observe(path, saved)
    assert profile_revision(path) == _raw_profile_revision(path) != before


def test_same_bytes_new_file_instance_never_uses_old_presentation_proof(tmp_path):
    path, store, _, _ = profile(tmp_path)
    store.__exit__()
    service = ProfileService(
        path, profile_operations(), preferences_paths=isolated_preferences(tmp_path / "preferences.json")
    )
    try:
        service.ready.result(15)
        saved = style(service, read(service), "#123456")
    finally:
        assert service.close(15)
    replacement = tmp_path / "replacement.db"
    copy2(path, replacement)
    replacement.replace(path)
    assert (path.stat().st_dev, path.stat().st_ino) != saved.token.file_instance
    assert not observe(path, saved)
    assert profile_revision(path) == _raw_profile_revision(path)


def test_invalid_missing_foreign_instance_and_wal_changes_do_not_hide_refresh(actor):
    path, service = actor
    saved = style(service, read(service), "#123456")
    assert not record_presentation_change(path, (), token=saved.token)
    assert not record_presentation_change(path, saved.presentation_change, token=object())
    foreign = replace(saved.token, file_instance=(saved.token.file_instance[0], saved.token.file_instance[1] + 1))
    assert not record_presentation_change(path, saved.presentation_change, token=foreign)
    assert not record_presentation_change(Path(str(path) + ".missing"), saved.presentation_change, token=saved.token)
    assert observe(path, saved)
    canonical = profile_revision(path)
    # WAL creation is an unrecognized external change, not a presentation proof.
    wal = path.with_name(path.name + "-wal")
    try:
        wal.write_bytes(b"synthetic unknown WAL marker")
        assert profile_revision(path) == _raw_profile_revision(path) != canonical
    finally:
        wal.unlink()

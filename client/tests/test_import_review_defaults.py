"""Fresh preview defaults do not rewrite saved choices or authorize finance."""

import json

import pytest
from parsetrail.core.preferences import Preferences, load_preferences, save_preferences

from .scoped_preferences_helpers import isolated_preferences, seed_preferences


def test_missing_preferences_default_to_attention_only_without_creating_a_file(tmp_path):
    path = tmp_path / "not-created.json"
    preferences = load_preferences(isolated_preferences(path))
    assert preferences.import_preview_mode == "when_needed"
    assert preferences == Preferences()
    assert not preferences.allow_abbreviated_account_matching
    assert not preferences.allow_assumed_posting_dates
    assert preferences.auto_post_loan_payments
    assert preferences.auto_record_statement_values
    assert preferences.show_original_for_new_accounts
    assert preferences.preparation_workers is None
    assert not path.exists()


@pytest.mark.parametrize(
    "partial",
    [
        {"allow_abbreviated_account_matching": False},
        {"allow_abbreviated_account_matching": True, "allow_assumed_posting_dates": True},
    ],
)
def test_missing_preview_key_uses_new_default_and_preserves_other_saved_flags(tmp_path, partial):
    path = tmp_path / "existing.json"
    path.write_text(json.dumps({"schema_version": 1, "preferences": partial}), encoding="utf-8")
    original = path.read_bytes()
    preferences = load_preferences(isolated_preferences(path))
    assert preferences.import_preview_mode == "when_needed"
    assert preferences.allow_abbreviated_account_matching is partial["allow_abbreviated_account_matching"]
    assert preferences.allow_assumed_posting_dates is partial.get("allow_assumed_posting_dates", False)
    assert preferences.auto_post_loan_payments and preferences.auto_record_statement_values
    assert path.read_bytes() == original


@pytest.mark.parametrize("mode", ["always", "when_needed"])
def test_explicit_saved_preview_mode_and_independent_opt_ins_survive_reopen(tmp_path, mode):
    path = tmp_path / "saved.json"
    expected = Preferences(True, True, mode, True, True)
    seed_preferences(isolated_preferences(path), expected)
    original = path.read_bytes()
    assert load_preferences(isolated_preferences(path)) == expected
    assert load_preferences(isolated_preferences(path)).import_preview_mode == mode
    assert path.read_bytes() == original


@pytest.mark.parametrize("workers", [None, 1, 6, 8])
def test_original_and_workers_roundtrip_without_changing_financial_opt_ins(tmp_path, workers):
    from dataclasses import replace

    path = tmp_path / "saved.json"
    preferences = replace(Preferences(), show_original_for_new_accounts=False, preparation_workers=workers)
    seed_preferences(isolated_preferences(path), preferences)
    assert load_preferences(isolated_preferences(path)) == preferences
    assert load_preferences(isolated_preferences(path)).auto_post_loan_payments


@pytest.mark.parametrize("workers", [0, 9, True, "Auto", 1.5])
def test_invalid_worker_preference_is_rejected_on_read_and_write(tmp_path, workers):
    from dataclasses import replace

    path = tmp_path / "saved.json"
    preferences = replace(Preferences(), preparation_workers=workers)
    with pytest.raises(ValueError, match="preferences_shape"):
        save_preferences(isolated_preferences(path), preferences)
    isolated_preferences(path).local.write_text(
        json.dumps({"schema_version": 1, "preferences": {"preparation_workers": workers}}), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="preferences_shape"):
        load_preferences(isolated_preferences(path))

"""Fresh preview defaults do not rewrite saved choices or authorize finance."""

import json

import pytest
from parsetrail.core.v2_preferences import V2Preferences, load_preferences, save_preferences


def test_missing_preferences_default_to_attention_only_without_creating_a_file(tmp_path):
    path = tmp_path / "not-created.json"
    preferences = load_preferences(path)
    assert preferences.import_preview_mode == "when_needed"
    assert preferences == V2Preferences()
    assert not preferences.allow_abbreviated_account_matching
    assert not preferences.allow_assumed_posting_dates
    assert not preferences.auto_post_loan_payments
    assert not preferences.auto_record_statement_values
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
    path.write_text(json.dumps(partial), encoding="utf-8")
    original = path.read_bytes()
    preferences = load_preferences(path)
    assert preferences.import_preview_mode == "when_needed"
    assert preferences.allow_abbreviated_account_matching is partial["allow_abbreviated_account_matching"]
    assert preferences.allow_assumed_posting_dates is partial.get("allow_assumed_posting_dates", False)
    assert not preferences.auto_post_loan_payments and not preferences.auto_record_statement_values
    assert path.read_bytes() == original


@pytest.mark.parametrize("mode", ["always", "when_needed"])
def test_explicit_saved_preview_mode_and_independent_opt_ins_survive_reopen(tmp_path, mode):
    path = tmp_path / "saved.json"
    expected = V2Preferences(True, True, mode, True, True)
    save_preferences(path, expected)
    original = path.read_bytes()
    assert load_preferences(path) == expected
    assert load_preferences(path).import_preview_mode == mode
    assert path.read_bytes() == original

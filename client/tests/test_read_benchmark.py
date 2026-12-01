"""Benchmark uses explicit isolated read-only inputs and emits aggregates only."""

import json

from parsetrail.core.preferences import Preferences, save_preferences
from parsetrail.core.profile_store import SCHEMA_VERSION, ProfileStore
from scripts.read_benchmark import run

from .scoped_preferences_helpers import isolated_preferences


def test_read_benchmark_reports_all_actor_cases_without_financial_content(tmp_path):
    profile = tmp_path / "synthetic.db"
    preferences = tmp_path / "preferences.json"
    with ProfileStore.create(profile) as store:
        store.add_category_account("expense:private-fixture", "Synthetic confidential label", "expense")
    save_preferences(isolated_preferences(preferences), Preferences())
    original = profile.read_bytes()
    report = run(profile, isolated_preferences(preferences), samples=2, cold=1)
    assert report["schema"] == SCHEMA_VERSION
    assert report["read_only"] is True
    assert len(report["cold_admission_ms"]) == 1
    assert set(report["cases"]) == {
        "review",
        "transfers",
        "positions",
        "reconciliation",
        "empty_report",
        "empty_drilldown",
    }
    assert all(case["samples"] == 2 for case in report["cases"].values())
    assert "Synthetic confidential label" not in json.dumps(report)
    assert str(profile) not in json.dumps(report)
    assert profile.read_bytes() == original

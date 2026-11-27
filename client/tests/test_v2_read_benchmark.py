"""Benchmark uses explicit isolated read-only inputs and emits aggregates only."""

import json

from parsetrail.core.v2_preferences import V2Preferences, save_preferences
from parsetrail.core.v2_profile_store import SCHEMA_VERSION, V2ProfileStore
from scripts.v2_read_benchmark import run


def test_read_benchmark_reports_all_actor_cases_without_financial_content(tmp_path):
    profile = tmp_path / "synthetic.db"
    preferences = tmp_path / "preferences.json"
    with V2ProfileStore.create(profile) as store:
        store.add_category_account("expense:private-fixture", "Synthetic confidential label", "expense")
    save_preferences(preferences, V2Preferences())
    original = profile.read_bytes()
    report = run(profile, preferences, samples=2, cold=1)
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

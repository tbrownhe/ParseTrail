"""The performance fixture exercises admitted writers, not fabricated SQL rows."""

import gc
import importlib.util
import sys
import weakref
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "parsetrail_synthetic_transaction_benchmark",
    Path(__file__).parents[2] / "scripts/benchmark_transactions.py",
)
_BENCHMARK = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _BENCHMARK
_SPEC.loader.exec_module(_BENCHMARK)
Shape, run = _BENCHMARK.Shape, _BENCHMARK.run


def test_growth_shape_keeps_one_public_confirmation_with_larger_history():
    shape = _BENCHMARK.make_shape(scale=2)
    assert shape == Shape(1892, 38338, 3510, 1562, 400)
    assert shape.new_entries <= _BENCHMARK.MAX_BASELINE_BATCH_ROWS == 2000


def test_evidence_counter_does_not_retain_complete_admission_inputs():
    definition = (
        Path(__file__).parents[2] / "devtools/source_fixtures/synthetic-posted-cash-definition.json"
    ).read_bytes()
    source = (
        b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,cash-a,Counter retention,-$5.01,Unavailable\n"
    )
    evidence = _BENCHMARK.build_source_evidence(source, definition, suffix=".csv")
    reference = weakref.ref(evidence)
    _BENCHMARK.METER.reset("admission_counter_regression")
    with _BENCHMARK.instrumentation():
        for _ in range(3):
            _BENCHMARK.SourceEvidence.model_validate(evidence)
        assert _BENCHMARK.METER.decodes == 3
        del evidence
        gc.collect()
        assert reference() is None


def test_synthetic_benchmark_posts_new_rows_retries_and_independently_audits(monkeypatch):
    monkeypatch.setattr(_BENCHMARK, "MAX_BASELINE_BATCH_ROWS", 5)
    report = run(Shape(4, 80, 12, 10, 2), repeats=1, read_repeats=2)
    assert report["shape"]["baseline_entries"] == 12
    assert report["shape"]["new_entries"] == 10
    assert report["setup_phases"]["baseline_post"]["calls"] == 3
    assert report["exact_money"] == {
        "baseline_expense_minor": sum(501 + number for number in range(4, 12)),
        "added_expense_minor": sum(501 + number for number in range(12, 22)),
        "transfer_net_minor": 0,
        "transfer_sides": 4,
        "transfer_clearing_abs_minor": 400002,
        "posting_date": "2026-10-01",
    }
    assert len(report["admissions"]) == 1
    assert report["admissions"][0]["extraction_reconstructions"] >= 4
    assert report["admissions"][0]["journal_payload_read_authorizations"] == 0
    assert report["admissions"][0]["journal_digest_read_authorizations"] > 0
    assert report["admissions"][0]["typed_journal_read_authorizations"] > 0
    assert report["admissions"][0]["completed_journal_audits"] > 0
    assert report["guards"]["normalized_journal_probe_allowed"]
    assert report["guards"]["retired_journal_payload_absent"]
    assert all(report["guards"].values())
    assert report["summary"]["normal.review"]["samples"] == 2
    assert report["summary"]["normal.transfer_preview"]["samples"] == 2
    assert report["summary"]["normal.transfer_post"]["samples"] == 1
    assert report["summary"]["normal.transfer_refresh"]["samples"] == 1
    assert report["summary"]["normal.transfer_retry"]["samples"] == 1
    assert report["summary"]["normal.post"]["samples"] == 1
    assert report["summary"]["normal.refresh"]["samples"] == 1
    assert report["summary"]["normal.retry"]["samples"] == 1
    for sample in report["samples"]:
        assert sample["sql_count"] > 0
        assert sample["wall_seconds"] >= sample["sql_seconds"]
        assert sample["evidence_decodes"] == 0
        assert sample["extraction_reconstructions"] == 0
        assert sample["archive_read_authorizations"] == 0
        assert sample["journal_payload_read_authorizations"] == 0
        assert sample["completed_journal_audits"] == 0

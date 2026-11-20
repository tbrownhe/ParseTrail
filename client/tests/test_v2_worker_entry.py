"""Installed-entry shape for the first packaged 2.0 decoder worker."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys

import pytest
from parsetrail.core.runtime_smoke import _sample_pdf
from parsetrail.core.v2_worker_limits import WorkerError, _worker_launch


def test_pdf_text_worker_entry_runs_without_gui_bootstrap() -> None:
    process = subprocess.run(
        [sys.executable, "-m", "parsetrail.main", "--v2-parser-worker", "simple", str(512 * 1024 * 1024)],
        input=_sample_pdf(),
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert process.returncode == 0
    assert json.loads(process.stdout)["pages"] == ["ParseTrail smoke"]
    assert process.stderr == b""


def test_pdf_annotation_worker_entry_runs_without_gui_bootstrap() -> None:
    process = subprocess.run(
        [sys.executable, "-m", "parsetrail.main", "--v2-parser-worker", "annotation-period", str(512 * 1024 * 1024)],
        input=_sample_pdf(),
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert process.returncode == 0
    assert json.loads(process.stdout) == {"dates": []}
    assert process.stderr == b""


def test_citi_benefit_worker_entry_is_bounded_and_does_not_bootstrap_gui() -> None:
    source = _sample_pdf()
    process = subprocess.run(
        [sys.executable, "-m", "parsetrail.main", "--v2-parser-worker", "citi-benefits", str(512 * 1024 * 1024)],
        input=source,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert process.returncode == 0 and process.stderr == b""
    assert json.loads(process.stdout) == {
        "source_sha256": hashlib.sha256(source).hexdigest(),
        "extractor_version": "citi-benefit-geometry-v1",
        "amounts": [],
    }


def test_frozen_launch_uses_app_entry_and_refuses_unknown_workers() -> None:
    source_command = _worker_launch("pdf_text_fixed", 512 * 1024 * 1024, frozen=False, executable="python")
    frozen_command = _worker_launch("pdf_text_fixed", 512 * 1024 * 1024, frozen=True, executable="app.exe")
    assert source_command == ["python", "-m", "parsetrail.core.v2_pdf_text_worker", "fixed", "536870912"]
    assert frozen_command == ["app.exe", "--v2-parser-worker", "fixed", "536870912"]
    annotation_command = _worker_launch("pdf_annotation_period", 512 * 1024 * 1024, frozen=True, executable="app.exe")
    assert annotation_command == ["app.exe", "--v2-parser-worker", "annotation-period", "536870912"]
    xlsx_command = _worker_launch("xlsx_evidence", 512 * 1024 * 1024, frozen=True, executable="app.exe")
    assert xlsx_command == ["app.exe", "--v2-parser-worker", "xlsx-evidence", "536870912"]
    anchored_command = _worker_launch("pdf_anchored_table", 512 * 1024 * 1024, frozen=True, executable="app.exe")
    wells_command = _worker_launch("pdf_wells_table", 512 * 1024 * 1024, frozen=True, executable="app.exe")
    citi_command = _worker_launch("pdf_citi_table", 512 * 1024 * 1024, frozen=True, executable="app.exe")
    assert anchored_command == ["app.exe", "--v2-parser-worker", "anchored-table", "536870912"]
    assert wells_command == ["app.exe", "--v2-parser-worker", "wells-table", "536870912"]
    assert citi_command == ["app.exe", "--v2-parser-worker", "citi-table", "536870912"]
    benefits_command = _worker_launch("pdf_citi_benefits", 512 * 1024 * 1024, frozen=True, executable="app.exe")
    assert benefits_command == ["app.exe", "--v2-parser-worker", "citi-benefits", "536870912"]
    with pytest.raises(WorkerError, match="unsupported_worker"):
        _worker_launch("unknown", 512 * 1024 * 1024, frozen=True, executable="app.exe")

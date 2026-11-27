"""The archive audit reports only aggregate results for synthetic sources."""

from pathlib import Path

import pytest

from devtools.parser_engine_pilot.audit_full_archive import audit


def test_csv_archive_audit_checks_signed_definition_and_source_evidence(tmp_path: Path) -> None:
    source = (
        b'<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.0 Transitional//EN">'
        b"Date,Description,Principal,Interest,Fees,Total,\n"
        b"10/01/2026,Payment,-$80.00,-$20.00,$0.00,-$100.00,\n"
    )
    (tmp_path / "source.csv").write_bytes(source)

    summary, failures = audit((tmp_path,), suffix=".csv")

    assert failures == []
    assert summary["source_count"] == 1
    assert summary["parsed_counts"] == {"mohela_account_history_export": 1}
    assert summary["observation_counts"] == {"mohela_account_history_export": 1}
    assert "source.csv" not in str(summary)


def test_archive_audit_refuses_empty_source_set(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="no_archive_sources"):
        audit((tmp_path,), suffix=".csv")


@pytest.mark.parametrize("refuse", (False, True), ids=("success", "refusal"))
def test_pdf_archive_uses_one_fresh_decode_scope_per_file(tmp_path, monkeypatch, refuse):
    from parsetrail.core import v2_bounded_pdf_text as decoded
    from parsetrail.core.v2_source_pipeline import SourcePipelineError

    from devtools.parser_engine_pilot import audit_full_archive as audit_module
    from devtools.parser_engine_pilot.synthetic_family_sources import family_sources

    case = next(case for case in family_sources() if case.definition_name == "capital-one-loan-pilot-definition.json")
    (tmp_path / "first.pdf").write_bytes(case.source)
    (tmp_path / "second.pdf").write_bytes(case.source)
    original = decoded.run_worker
    held, calls = [], []

    def run(mode, *args, **kwargs):
        calls.append(mode)
        held.append(decoded._operation_decodes.get())
        return original(mode, *args, **kwargs)

    monkeypatch.setattr(decoded, "run_worker", run)
    if refuse:

        def reject(*_args, **_kwargs):
            assert decoded._operation_decodes.get()
            raise SourcePipelineError("source_evidence_failed")

        monkeypatch.setattr(audit_module, "build_source_evidence", reject)
    summary, failures = audit_module.audit((tmp_path,))
    assert summary["source_count"] == 2
    assert len(failures) == (2 if refuse else 0)
    assert calls == ["pdf_text_simple", "pdf_text_simple"]
    assert len(held) == 2 and held[0] is not held[1] and all(cache == {} for cache in held)
    assert decoded._operation_decodes.get() is None

"""Graphic source proof survives prepared confirmation without a second decoder.

The bounded child's proof is injected here; image recognition itself is checked
in the worker's public fixtures and authorized read-only source replay.
"""

import hashlib

import pytest
from parsetrail.core import v2_source_pipeline as pipeline
from parsetrail.core.v2_citi_benefits import CitiBenefitEvidence
from parsetrail.core.v2_import_warnings import evidence_import_warnings
from parsetrail.core.v2_prepared_import import PreparedImportSession
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_source_import import import_prepared_catalog_source
from parsetrail.core.v2_worker_limits import WorkerError

from devtools.parser_engine_pilot.synthetic_family_sources import pdf_document, text_page
from devtools.parser_engine_pilot.test_citi_benefits import valid_payload
from devtools.parser_engine_pilot.test_legacy_citi_lines import DEFINITION, lines

from .test_v2_catalog_import import _verified_catalog


def source():
    return pdf_document(
        (
            text_page(
                "Synthetic statement", *(line.raw for line in lines({5: "Date Description Amount"}).lines), "$12.00"
            ),
            text_page("CITI SIMPLICITY LIFETIME SAVINGS:", "$12.00"),
        ),
        metadata={"Producer": "Synthetic legacy layout"},
    )


def test_prepared_graphic_proof_is_saved_exactly_and_never_decoded_after_confirmation(tmp_path, monkeypatch):
    document = source()
    catalog = _verified_catalog((DEFINITION,))
    observed_lines = []
    calls = []
    real_lines = pipeline.page_lines

    def capture(*args, **kwargs):
        result = real_lines(*args, **kwargs)
        observed_lines.append(result)
        return result

    def proof(selected, *, cancelled):
        assert selected == document and (cancelled is None or not cancelled())
        printed = observed_lines[-1]
        calls.append(printed.source_sha256)
        payload = valid_payload(printed.source_sha256)
        for item in payload["amounts"]:
            line = next(
                line for line in printed.lines if line.page == item["location"]["page"] and line.normalized == "$12.00"
            )
            item["location"]["line"] = line.line
            item["line_sha256"] = hashlib.sha256(line.raw.encode()).hexdigest()
        return CitiBenefitEvidence.from_payload(payload, printed.source_sha256)

    def forbidden(*_args, **_kwargs):
        pytest.fail("A prepared confirmation or saved evidence read decoded the source again")

    monkeypatch.setattr(pipeline, "page_lines", capture)
    monkeypatch.setattr(pipeline, "legacy_citi_benefit_candidate", lambda _lines: True)
    monkeypatch.setattr(pipeline, "decode_citi_benefits", proof)
    with V2ProfileStore.create(tmp_path / "fresh.db") as store:
        with PreparedImportSession(document, catalog=catalog, suffix=".pdf") as prepared:
            review = prepared.format_review(store)
            selection = review.selection("pdf_citicc_201505")
            prepared.select_format(selection)
            expected = prepared._evidence
            assert expected.schema_version == 3 and len(calls) == 1
            original_accounts = pipeline.parse_legacy_citi(DEFINITION, observed_lines[-1]).payload.accounts
            assert expected.payload.accounts == original_accounts
            assert not any(w.classification == "requires_review" for w in evidence_import_warnings(expected))
            monkeypatch.setattr(pipeline, "decode_citi_benefits", forbidden)
            monkeypatch.setattr(pipeline, "decode_pdf_default_layout", forbidden)
            result = import_prepared_catalog_source(store, prepared, catalog=catalog, selection=selection)
        assert result.evidence == expected
        assert store.load_import(result.source_sha256).evidence == expected
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        assert len(calls) == 1


def test_supplemental_worker_failure_cannot_silently_clear_unknown_money(monkeypatch):
    monkeypatch.setattr(pipeline, "legacy_citi_benefit_candidate", lambda _lines: True)

    def failed(*_args, **_kwargs):
        raise WorkerError("invalid_citi_benefit_output")

    monkeypatch.setattr(pipeline, "decode_citi_benefits", failed)
    with pytest.raises(pipeline.SourcePipelineError, match="source_evidence_failed"):
        pipeline.build_source_evidence(source(), DEFINITION, suffix=".pdf")

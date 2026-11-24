"""Full active review rows do not enlarge recognition or grant apply authority."""

import hashlib
import json
from dataclasses import FrozenInstanceError, replace

import pytest
from parsetrail.core import v2_pdf_routing, v2_prepared_import, v2_source_pipeline
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.v2_bounded_pdf_text import DecodedPDFText
from parsetrail.core.v2_format_recognition import review_rows_from_evidence
from parsetrail.core.v2_import_accounts import ImportAccountChoice, commit_import_accounts, prepare_import_accounts
from parsetrail.core.v2_prepared_import import PreparedImportSession
from parsetrail.core.v2_profile_store import ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_source_import import ImportCancelled

from .test_v2_catalog_import import DEFINITION, _verified_catalog
from .test_v2_import_accounts import account, assert_unwritten


def source_rows():
    # Repeated source occurrences must remain distinct, including beyond row 5.
    identity = "Source account " + "A" * 170
    description = "Repeated purchase " + "detail " * 45
    row = f"10/01/2026,{identity},{description},-$4.01,$995.99\n".encode()
    return b"Date,Account,Description,Amount,ReportedBalance\n" + row * 8


def forbidden(*_args, **_kwargs):
    pytest.fail("Active review must not parse or decode its retained source again")


def test_active_review_has_every_exact_occurrence_and_preserves_bounded_authority(tmp_path, monkeypatch):
    catalog = _verified_catalog()
    source = source_rows()
    with V2ProfileStore.create(tmp_path / "full-review.db") as store:
        with PreparedImportSession(source, catalog=catalog, suffix=".csv") as session:
            review = session.review(store)
            candidate = review.recognition.candidates[0]
            assert review.review_rows == () and session._review.review_rows == ()
            assert len(candidate.preview_rows) == 5 and candidate.row_count == 8
            monkeypatch.setattr(v2_prepared_import, "build_source_evidence", forbidden)
            monkeypatch.setattr(v2_source_pipeline, "parse_csv", forbidden)
            full = session.materialize_review_rows()
            projected = full.review_rows[0]
            expected = SourceEvidence.model_validate_json(session._outputs[candidate.parser_id][0])
            assert full.recognition == review.recognition
            assert session._review == review and session._phase == "reviewed"
            assert projected.source_sha256 == hashlib.sha256(source).hexdigest()
            assert (projected.parser_id, projected.revision, projected.definition_sha256) == (
                candidate.parser_id,
                candidate.revision,
                candidate.definition_sha256,
            )
            assert (projected.engine_version, projected.extractor_version) == (
                expected.engine_version,
                expected.extractor_version,
            )
            assert len(projected.rows) == 8 and len({row.row_id for row in projected.rows}) == 8
            for index, (row, original) in enumerate(zip(projected.rows, expected.payload.rows, strict=True)):
                assert row.row_id == original.row_id
                assert row.description == original.description.text
                assert len(row.description) > 240 and len(row.source_account) > 160
                assert (row.date, row.date_role, row.amount, row.running_balance, row.components) == (
                    original.date,
                    original.date_role,
                    original.amount,
                    original.running_balance,
                    original.components,
                )
                assert row.amount.minor == -401 and row.amount.raw == "-$4.01"
                assert row.locations == tuple(fragment.location for fragment in original.fragments)
                assert row.locations[0].row == index + 2
            with pytest.raises(FrozenInstanceError):
                projected.parser_id = "forged"
            choices = tuple(ImportAccountChoice(group.group_id, account().id) for group in full.groups)
            plan = prepare_import_accounts(full, choices, candidate.parser_id, (account(),))
            assert plan == prepare_import_accounts(review, choices, candidate.parser_id, (account(),))
            # Presentation changes do not alter the private selection proof.
            full = replace(full, review_rows=(replace(projected, rows=()),))
            session.select(plan)
            result = commit_import_accounts(store, session, catalog, plan)
            assert len(result.evidence.payload.rows) == 8
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_ambiguous_active_candidates_keep_their_own_exact_interpretation(tmp_path):
    alternate = json.loads(DEFINITION.read_bytes())
    alternate["parser_id"] = "synthetic_other_csv"
    alternate["columns"]["total"], alternate["columns"]["balance"] = (
        alternate["columns"]["balance"],
        alternate["columns"]["total"],
    )
    catalog = _verified_catalog((DEFINITION.read_bytes(), json.dumps(alternate).encode()))
    with V2ProfileStore.create(tmp_path / "ambiguous.db") as store:
        with PreparedImportSession(source_rows(), catalog=catalog, suffix=".csv") as session:
            session.review(store)
            review = session.materialize_review_rows()
            assert len(review.review_rows) == 2
            for candidate, projection in zip(review.recognition.candidates, review.review_rows, strict=True):
                assert projection.parser_id == candidate.parser_id
                assert len(candidate.preview_rows) == 5 and len(projection.rows) == 8
                assert projection.rows[-1].amount.minor == candidate.preview_rows[0].amount.minor
                assert projection.rows[-1].amount.raw == candidate.preview_rows[0].amount.raw
            assert {projection.rows[-1].amount.minor for projection in review.review_rows} == {-401, 99599}
            assert_unwritten(store)


@pytest.mark.parametrize("stage", ["before", "during"])
def test_active_projection_cancellation_does_not_select_or_write(tmp_path, stage):
    with V2ProfileStore.create(tmp_path / "cancel.db") as store:
        with PreparedImportSession(source_rows(), catalog=_verified_catalog(), suffix=".csv") as session:
            review = session.review(store)
            checks = 0

            def cancelled():
                nonlocal checks
                checks += 1
                return stage == "before" or checks >= 6

            with pytest.raises(ImportCancelled):
                session.materialize_review_rows(cancelled=cancelled)
            assert session._phase == "reviewed" and session._review == review
            assert_unwritten(store)


@pytest.mark.parametrize("corruption", ["truncated", "identity"])
def test_active_projection_refuses_corrupt_retained_output(tmp_path, corruption):
    with V2ProfileStore.create(tmp_path / "corrupt.db") as store:
        with PreparedImportSession(source_rows(), catalog=_verified_catalog(), suffix=".csv") as session:
            review = session.review(store)
            parser = review.recognition.candidates[0].parser_id
            content, digest = session._outputs[parser]
            if corruption == "truncated":
                content = content[:-8]
            else:
                evidence = SourceEvidence.model_validate_json(content)
                content = evidence.model_copy(update={"source_sha256": "0" * 64}).model_dump_json().encode()
                digest = hashlib.sha256(content).digest()
            session._outputs[parser] = (content, digest)
            with pytest.raises((ProfileFormatError, ValueError), match="format_changed|evidence_mismatch"):
                session.materialize_review_rows()
            assert_unwritten(store)


def test_pdf_active_review_preserves_later_rows_without_redecoding(tmp_path, monkeypatch):
    from devtools.parser_engine_pilot.test_savings_lines import pages

    definition = DEFINITION.parents[1] / "parser_engine_pilot" / "happen-savings-pilot-definition.json"
    catalog = _verified_catalog((definition.read_bytes(),))
    text = pages()
    text[0] = (
        text[0]
        .replace("110.00", "107.00")
        .replace(
            "09/20 Interest Paid 10.00 107.00",
            "\n".join(f"09/20 Interest Paid 1.00 {balance}.00" for balance in range(101, 108)),
        )
    )
    decoded = DecodedPDFText(
        ("Summary of Accounts\n" + text[0], text[1]), (("Creator", "VCTransaction"), ("Title", "StmtAPISvc"))
    )
    monkeypatch.setattr(v2_pdf_routing, "decode_pdf", lambda *_args, **_kwargs: decoded)
    monkeypatch.setattr(v2_source_pipeline, "decode_pdf", lambda *_args, **_kwargs: decoded)
    with V2ProfileStore.create(tmp_path / "pdf.db") as store:
        with PreparedImportSession(b"%PDF-synthetic", catalog=catalog, suffix=".pdf") as session:
            bounded = session.review(store)
            assert bounded.recognition.candidates[0].row_count == 7
            monkeypatch.setattr(v2_pdf_routing, "decode_pdf", forbidden)
            monkeypatch.setattr(v2_source_pipeline, "decode_pdf", forbidden)
            monkeypatch.setattr(v2_prepared_import, "build_source_evidence", forbidden)
            full = session.materialize_review_rows()
            rows = full.review_rows[0].rows
            assert len(rows) == 7 and len({row.row_id for row in rows}) == 7
            assert rows[-1].running_balance.minor == 10700
            assert rows[-1].date.provenance == "derived" and rows[-1].date.raw is None
            assert rows[-1].locations[0].kind == "pdf_line"
            assert rows[-1].source_account == "1234"
            assert_unwritten(store)


def test_statement_projection_preserves_sections_and_summary_date_role():
    from devtools.parser_engine_pilot.test_savings_lines import parse

    evidence = parse()
    first = evidence.payload.accounts[0]
    original = first.rows[0]
    summary = original.model_copy(
        update={
            "row_id": hashlib.sha256(b"summary").hexdigest(),
            "row_role": "period_summary",
            "date_role": "statement_period_end",
            "date": evidence.payload.end,
            "source_account": "9876",
        }
    )
    second = first.model_copy(update={"source_identity": "9876", "rows": (summary,)})
    payload = evidence.payload.model_copy(update={"accounts": (first, second), "independent_balance_verified": False})
    evidence = SourceEvidence.model_validate_json(evidence.model_copy(update={"payload": payload}).model_dump_json())
    projected = review_rows_from_evidence(evidence)
    assert [row.source_account for row in projected.rows] == ["1234", "9876"]
    assert projected.rows[1].date_role == "statement_period_end"
    assert projected.rows[1].date == evidence.payload.end
    assert projected.rows[1].amount == original.amount
    assert evidence.payload.capture_verified is False

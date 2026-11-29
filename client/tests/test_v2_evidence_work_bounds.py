"""Parent evidence work cancellation cannot retain a partially imported source."""

from pathlib import Path
from threading import Event

import pytest
from parsetrail.core import v2_channel_occurrences, v2_citi_evidence
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_source_import import import_source
from parsetrail.core.v2_source_pipeline import SourcePipelineError, build_source_evidence

from devtools.parser_engine_pilot.synthetic_family_sources import family_sources


def test_citi_parent_matching_cancellation_preserves_empty_profile(tmp_path, monkeypatch):
    case = next(case for case in family_sources() if case.definition_name == "recent-citi-pilot-definition.json")
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / case.definition_name).read_bytes()
    stopped = Event()
    actual = v2_citi_evidence.resolve

    def cancel_during_parent_resolution(*args, cancelled=None, **kwargs):
        assert cancelled is stopped.is_set or cancelled.__self__ is stopped
        stopped.set()
        return actual(*args, cancelled=cancelled, **kwargs)

    monkeypatch.setattr(v2_citi_evidence, "resolve", cancel_during_parent_resolution)
    with V2ProfileStore.create(tmp_path / "synthetic.db") as store:
        with pytest.raises(SourcePipelineError, match="cancelled"):
            import_source(
                store,
                case.source,
                definition,
                suffix=".pdf",
                cancelled=stopped.is_set,
                parse=lambda source, declaration: build_source_evidence(
                    source, declaration, suffix=".pdf", cancelled=stopped.is_set
                ),
            )
        assert store.source_ids() == ()
        for table in ("SourceOriginals", "SourceExtractions", "SourceFacts", "SourceObservations"):
            assert store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


def test_parent_work_budget_refusal_has_safe_explicit_reason_and_no_import(tmp_path, monkeypatch):
    case = next(case for case in family_sources() if case.definition_name == "recent-citi-pilot-definition.json")
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / case.definition_name).read_bytes()
    monkeypatch.setattr(v2_channel_occurrences, "MAX_MATCH_WORK_BYTES", 1)
    with V2ProfileStore.create(tmp_path / "limited.db") as store:
        with pytest.raises(SourcePipelineError, match="^occurrence_work_limit$"):
            import_source(
                store,
                case.source,
                definition,
                suffix=".pdf",
                parse=lambda source, declaration: build_source_evidence(source, declaration, suffix=".pdf"),
            )
        assert store.source_ids() == ()


def test_citi_output_cancellation_reaches_import_without_saving_evidence(tmp_path, monkeypatch):
    from parsetrail.core import v2_citi_source_output

    case = next(case for case in family_sources() if case.definition_name == "recent-citi-pilot-definition.json")
    definition = (Path(__file__).parents[2] / "devtools/parser_engine_pilot" / case.definition_name).read_bytes()
    stopped = Event()
    actual = v2_citi_source_output._raw_line

    def cancel_after_source_lookup(*args):
        result = actual(*args)
        stopped.set()
        return result

    monkeypatch.setattr(v2_citi_source_output, "_raw_line", cancel_after_source_lookup)
    with V2ProfileStore.create(tmp_path / "output-cancelled.db") as store:
        with pytest.raises(SourcePipelineError, match="^cancelled$"):
            import_source(
                store,
                case.source,
                definition,
                suffix=".pdf",
                cancelled=stopped.is_set,
                parse=lambda source, declaration: build_source_evidence(
                    source, declaration, suffix=".pdf", cancelled=stopped.is_set
                ),
            )
        assert store.source_ids() == ()

"""Real current-profile actor commands cannot fall back to archive evidence."""

import pytest
from parsetrail.core.source_evidence import SourceEvidence
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_service import ProfileOperation, ProfileService
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_source_facts import read_source_facts

from .test_v2_profile_review import prepared


def snapshot(store, _arguments, cancelled):
    return store.profile_review_snapshot(preferences=V2Preferences(), cancelled=cancelled)


def header(store, source, _cancelled):
    return read_source_facts(store.connection, source)


def test_real_owned_sql_snapshot_and_fact_values_need_no_evidence(tmp_path, monkeypatch):
    path = tmp_path / "fresh.db"
    card, cash = prepared(path)
    service = ProfileService(path, {"review": ProfileOperation(snapshot), "header": ProfileOperation(header)})
    try:
        admitted = service.ready.result(10)

        def forbidden(*_args, **_kwargs):
            raise AssertionError("ordinary command accessed full evidence")

        monkeypatch.setattr(V2ProfileStore, "load_import", forbidden)
        monkeypatch.setattr(SourceEvidence, "model_validate_json", forbidden)
        result = service.submit("review", expected=admitted).result(10)
        assert {row.source_sha256 for row in result.value.rows} == {
            card.source_sha256,
            *(e.source_sha256 for e in cash),
        }
        again = service.submit("review", expected=result.token).result(10)
        assert again.value == result.value and again.token == result.token
        facts = service.submit("header", cash[0].source_sha256).result(10).value
        assert facts.kind == "activity_export" and facts.start.iso
    finally:
        assert service.close(10)


def test_actor_refuses_full_evidence_return_type():
    from parsetrail.core.v2_profile_service import _data
    from parsetrail.core.v2_source_pipeline import build_source_evidence

    from .test_v2_ordinary_batch import DEFINITION

    evidence = build_source_evidence(
        b"Date,Account,Description,Amount,ReportedBalance\n10/01/2026,A,Public,-$4.00,Unavailable\n",
        DEFINITION,
        suffix=".csv",
    )
    with pytest.raises(TypeError, match="data"):
        _data(evidence)

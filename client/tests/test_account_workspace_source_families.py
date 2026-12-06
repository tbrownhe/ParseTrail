"""Scoped observed values retain independently established statement-family facts."""

import pytest
from parsetrail.core.profile_store import ProfileStore

from .test_source_values import AS_OF, FAMILY_FACTS, setup
from .test_source_values import samples as samples


@pytest.mark.parametrize("family", sorted(FAMILY_FACTS))
def test_scoped_statement_observation_matches_supported_family(tmp_path, samples, family):
    path = tmp_path / "observed.db"
    evidence = setup(path, samples, family)
    kind, scope, expected = FAMILY_FACTS[family]
    before = path.read_bytes()
    with ProfileStore.open(path, read_only=True) as store:
        statements = []
        store.connection.set_trace_callback(statements.append)
        overview = store.account_overview_snapshot("target", as_of=AS_OF)
        store.connection.set_trace_callback(None)
        assert overview.account.kind == kind
        assert overview.tracking_scope == scope
        assert overview.observed_status == "known"
        assert len(overview.latest_observed) == 1
        observation = overview.latest_observed[0]
        assert observation.debit_minor == expected
        assert observation.tracking_scope == scope
        assert observation.date.isoformat() == evidence.payload.end.iso
        assert observation.references[0].source_sha256 == evidence.source_sha256
        assert observation.references[0].route == "original"
        assert overview.position_debit_minor is None
        assert overview.recorded_debit_minor == 0
        assert overview.latest_reviewed_values == ()
        assert not any("SourceOriginals" in sql or "SourceFactRawFields" in sql for sql in statements)
    assert path.read_bytes() == before

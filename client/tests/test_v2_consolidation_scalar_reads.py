"""Consolidation uses every scalar occurrence while leaving display proof lazy."""

from dataclasses import replace

import pytest
from parsetrail.core import v2_source_facts
from parsetrail.core.v2_profile_store import V2ProfileStore
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_account_consolidation import _profile, _source


@pytest.mark.parametrize("both_posted", [False, True])
def test_scalar_consolidation_matches_full_location_oracle_and_keeps_single_source_cohorts(
    tmp_path, monkeypatch, both_posted
):
    path = tmp_path / "scalar-consolidation.db"
    _profile(path, sources=False)
    with V2ProfileStore.open(path) as store:
        _source(store, "old", amount=1000)
        _source(store, "kept", 1, amount=1000, post=both_posted)
        _source(store, "old", 2, amount=3000, post=False)
        original = store._source_overlap_index
        with transaction_scope(store, write=False), store._verified_source_operation():
            detailed = original()
            projected = original(_with_locations=False)
            assert detailed[0]
            assert projected[0] == {key: replace(row, locations=()) for key, row in detailed[0].items()}
            assert projected[2:] == detailed[2:]
            assert projected[1].count_pairs() == detailed[1].count_pairs()
            for key in detailed[0]:
                assert projected[1].neighbors(key) == detailed[1].neighbors(key)
            # Existing posting-only pruning cannot replace this full inventory:
            # the pair's separate account cohorts acquire edges after regrouping.
            posting_only = original(_posting_only=True)
            assert set(projected[0]) > set(posting_only[0])

            def full_oracle(**kwargs):
                kwargs.pop("_with_locations", None)
                return original(**kwargs)

            with monkeypatch.context() as context:
                context.setattr(store, "_source_overlap_index", full_oracle)
                expected = store.account_consolidation_snapshot("kept", "old")

            def no_printed_graph(*_args, **_kwargs):
                raise AssertionError("Consolidation expanded unrelated printed observation graphs")

            with monkeypatch.context() as context:
                context.setattr(v2_source_facts, "read_source_observations", no_printed_graph)
                actual = store.account_consolidation_snapshot("kept", "old")
            assert actual == expected
            if both_posted:
                assert any("posted on both" in blocker for blocker in actual.blockers)
            else:
                assert not actual.blockers
                assert any("repeated source occurrences" in warning for warning in actual.warnings)


def test_consolidation_confirm_and_exact_retry_never_load_printed_graphs(tmp_path, monkeypatch):
    path = tmp_path / "confirm.db"
    _profile(path)
    with V2ProfileStore.open(path) as store:
        preview = store.account_consolidation_snapshot("kept", "old")
        originals = {
            table: store.connection.execute(f"SELECT * FROM {table}").fetchall()
            for table in (
                "Sources",
                "SourceOriginals",
                "SourceExtractions",
                "CurrentExtractions",
                "SourceFacts",
                "SourceFactNodes",
                "SourceSections",
                "SourceObservations",
                "SourceObservationComponents",
                "SourceObservationFragments",
                "SourceDispositions",
                "SourceFactRawFields",
                "SourceFactLocations",
                "SourceFactQualifications",
                "JournalEntries",
                "JournalAllocations",
            )
        }

        def no_printed_graph(*_args, **_kwargs):
            raise AssertionError("Consolidation confirmation expanded complete observation graphs")

        with monkeypatch.context() as context:
            context.setattr(v2_source_facts, "read_source_observations", no_printed_graph)
            arguments = {
                "expected_basis_sha256": preview.basis_sha256,
                "expected_profile_sha256": preview.profile_sha256,
                "reason": "Same actual continuing obligation",
                "reference": "Synthetic replacement account",
            }
            result = store.consolidate_accounts("kept", "old", **arguments)
            assert store.consolidate_accounts("kept", "old", **arguments) == result
        for table, rows in originals.items():
            assert store.connection.execute(f"SELECT * FROM {table}").fetchall() == rows
        store.audit_profile()

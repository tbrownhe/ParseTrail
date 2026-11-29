"""Original targets are available only through the admitted read command boundary."""

import pytest
from parsetrail.core.v2_original_navigation import OriginalNavigationError, OriginalRowRequest
from parsetrail.core.v2_profile_commands import StoreCommand, read_store, write_store
from parsetrail.core.v2_profile_service import ProfileServiceError

from .test_v2_original_navigation import imported as imported


def test_original_target_command_reads_exact_row_without_granting_write_authority(imported):
    store, evidence, rows = imported
    command = StoreCommand("transaction_original_targets", ((OriginalRowRequest(rows[0]),),))
    before = store.connection.total_changes
    result = read_store(store, command, lambda: False)
    assert result.targets and not result.unavailable
    assert {target.row_id for target in result.targets} == {rows[0]}
    assert {target.source_sha256 for target in result.targets} == {evidence.source_sha256}
    with pytest.raises(ProfileServiceError, match="profile_store_command_unavailable"):
        write_store(store, command, lambda: False)
    assert store.connection.total_changes == before


def test_original_target_command_forwards_cooperative_cancellation(imported):
    store, _evidence, rows = imported
    before = store.connection.total_changes
    with pytest.raises(OriginalNavigationError, match="original_navigation_cancelled"):
        read_store(store, StoreCommand("transaction_original_targets", ((OriginalRowRequest(rows[0]),),)), lambda: True)
    assert store.connection.total_changes == before
    assert not store.connection.in_transaction

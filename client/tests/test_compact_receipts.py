"""Selected typed authorization survives retries, audits and historical receipts."""

import copy
import json
import sqlite3

import pytest
from parsetrail.core import compact_receipts as compact
from parsetrail.core import ordinary_changes as changes
from parsetrail.core.command_serialization import command_payload
from parsetrail.core.extraction_canonical import source_observation_reference
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import ProfileFormatError, ProfileStore
from parsetrail.core.transactions import transaction_scope

from .test_ordinary_changes import _preview, _selection
from .test_resolution_batch import prepared, proposal
from .test_transaction_store import _historical_receipts, _setup, _tamper


def _header(connection):
    return connection.execute(
        "SELECT " + ",".join(compact._HEADER_FIELDS) + " FROM CompactPostingReceipts ORDER BY id DESC"
    ).fetchone()


def _rewrite_envelope(connection, identifier):
    header = dict(zip(compact._HEADER_FIELDS, _header(connection), strict=True))
    assert header["id"] == identifier
    rows = compact._load_rows(connection, identifier)
    logical, result = compact._expand(connection, header["request_kind"], rows, header["result_fields"])
    header.update(
        request_sha256=compact._hash(logical),
        result_sha256=compact._hash(result),
        members_sha256=compact._members_digest(rows),
    )
    header["record_sha256"] = compact._header_digest(header)
    _tamper(
        connection,
        "CompactPostingReceipts",
        "UPDATE CompactPostingReceipts SET request_sha256=?,result_sha256=?,members_sha256=?,record_sha256=? WHERE id=?",
        (
            header["request_sha256"],
            header["result_sha256"],
            header["members_sha256"],
            header["record_sha256"],
            identifier,
        ),
    )


def test_ordinary_selected_receipt_reconstructs_every_authorization_and_result(tmp_path):
    path = tmp_path / "ordinary.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        selected = tuple(
            _selection(source_observation_reference(evidence, row.row_id)) for row in evidence.payload.rows[:2]
        )
        preview = _preview(store, selected)
        result = changes.post(store, preview)
        with transaction_scope(store):
            header, logical, saved = compact._checked(store.connection, _header(store.connection))
            assert logical == compact.selected_request("ordinary_change", command_payload(preview))
            assert saved["row_ids"] == list(result.row_ids)
            assert saved["entry_keys"] == list(result.entry_keys)
            assert header["format_version"] == 2
            altered = copy.deepcopy(command_payload(preview))
            altered["preferences"]["full_startup_audit"] = not altered["preferences"]["full_startup_audit"]
            with pytest.raises(ProfileFormatError, match="posting_request_conflict"):
                compact.read_request_receipt(
                    store.connection,
                    header["request_id"],
                    altered,
                    authorization_generation=header["authorization_generation"],
                )
        revision = store.profile_revision()
        assert changes.post(store, preview).already_saved
        assert store.profile_revision() == revision
        assert store.connection.execute("SELECT count(*) FROM PostingRequestReceipts").fetchone() == (0,)
        for table in compact._FIELDS:
            columns = {row[1] for row in store.connection.execute(f"PRAGMA table_info({table})")}
            assert not columns & {"payload", "request_payload", "result_payload", "manifest", "snapshot"}
        store.audit_profile()


def test_resolution_stores_only_selected_graph_and_keeps_complete_intent(tmp_path):
    path = tmp_path / "resolution.db"
    prepared(path)
    with ProfileStore.open(path) as store:
        preview = proposal(store)
        request = command_payload(preview)
        expected = compact.selected_request("resolution_review", request)
        unselected = copy.deepcopy(request)
        unselected["plan"]["snapshot"]["items"].extend(
            {"id": "unselected:" + str(index), "version": "", "description": "large ignored preview context" * 100}
            for index in range(1000)
        )
        unselected["plan"]["conflicts"] = ["unselected context"] * 1000
        assert compact.selected_request("resolution_review", unselected) == expected
        result = store.post_transfer_resolutions(preview)
        with transaction_scope(store):
            _, actual, saved = compact._checked(store.connection, _header(store.connection))
            assert actual == expected
            assert saved["entry_keys"] == list(result.added_entry_keys)
            assert saved["resolution_link_ids"] == [link.link_id for link in result.links]
        assert "ready_pairs" not in actual["request"]["plan"]
        assert "candidates" not in actual["request"]["plan"]["snapshot"]
        assert len(json.dumps(actual)) < len(json.dumps(unselected)) / 100
        assert store.post_transfer_resolutions(preview).already_saved
        store.audit_profile()


@pytest.mark.parametrize("damage", ["pair_gap", "max_gap"])
def test_resolution_selected_window_is_independent_of_forged_envelope(tmp_path, damage):
    path = tmp_path / "window.db"
    prepared(path)
    with ProfileStore.open(path) as store:
        store.post_transfer_resolutions(proposal(store))
    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        identifier = _header(connection)[0]
        if damage == "pair_gap":
            _tamper(
                connection,
                "CompactResolutionPairs",
                "UPDATE CompactResolutionPairs SET day_gap=day_gap+1 WHERE receipt_id=?",
                (identifier,),
            )
        else:
            _tamper(
                connection,
                "CompactReceiptGroups",
                "UPDATE CompactReceiptGroups SET max_day_gap=0 WHERE receipt_id=? AND ordinal=-1",
                (identifier,),
            )
        _rewrite_envelope(connection, identifier)
    with pytest.raises(ProfileFormatError, match="posting_receipt_integrity"):
        ProfileStore.open(path, read_only=True)


@pytest.mark.parametrize("damage", ["preferences", "profile", "manual", "automatic", "pair_order"])
def test_resolution_authorization_is_anchored_in_immutable_effects(tmp_path, damage):
    path = tmp_path / "authorization.db"
    prepared(path)
    with ProfileStore.open(path) as store:
        store.post_transfer_resolutions(proposal(store))
    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        identifier = _header(connection)[0]
        if damage == "preferences":
            _tamper(
                connection,
                "CompactReceiptPreferences",
                "UPDATE CompactReceiptPreferences SET allow_assumed_posting_dates=1-allow_assumed_posting_dates WHERE receipt_id=?",
                (identifier,),
            )
        elif damage == "profile":
            _tamper(
                connection,
                "CompactReceiptGroups",
                "UPDATE CompactReceiptGroups SET profile_sha256=zeroblob(32) WHERE receipt_id=? AND ordinal=-1",
                (identifier,),
            )
        elif damage == "manual":
            _tamper(
                connection,
                "CompactResolutionPairs",
                "UPDATE CompactResolutionPairs SET manual_ordinal=0 WHERE receipt_id=? AND ordinal=0",
                (identifier,),
            )
        elif damage == "automatic":
            _tamper(
                connection,
                "CompactResolutionPairs",
                "UPDATE CompactResolutionPairs SET automatic=1-automatic WHERE receipt_id=? AND ordinal=0",
                (identifier,),
            )
        else:
            _tamper(
                connection,
                "CompactResolutionPairs",
                "UPDATE CompactResolutionPairs SET ordinal=ordinal+100 WHERE receipt_id=?",
                (identifier,),
            )
            _tamper(
                connection,
                "CompactResolutionPairs",
                "UPDATE CompactResolutionPairs SET ordinal=101-ordinal WHERE receipt_id=?",
                (identifier,),
            )
        _rewrite_envelope(connection, identifier)
    with pytest.raises(ProfileFormatError, match="posting_receipt_integrity"):
        ProfileStore.open(path, read_only=True)


def test_resolution_500_character_user_note_saves_retries_and_audits(tmp_path):
    from parsetrail.core.resolution_batch import pair_key

    path = tmp_path / "long-note.db"
    prepared(path)
    with ProfileStore.open(path) as store:
        plan = store.prepare_transfer_resolutions(preferences=Preferences())
        pairs = tuple(pair_key(pair) for pair in plan.ready_pairs)
        preview = store.preview_transfer_resolutions(plan, pairs, reason="N" * 500)
        result = store.post_transfer_resolutions(preview)
        assert result.links and all(
            link.reason.startswith("N" * 500 + "\n[Selected authorization ") for link in result.links
        )
        assert store.post_transfer_resolutions(preview).already_saved
        store.audit_profile()
        with pytest.raises(ProfileFormatError, match="resolution_.*reason"):
            store.preview_transfer_resolutions(plan, pairs, reason="N" * 501)
        with pytest.raises(ProfileFormatError, match="resolution_.*reason"):
            store.preview_transfer_resolutions(plan, pairs, reason=result.links[0].reason)


@pytest.mark.parametrize(
    "base,tail",
    [
        ("N" * 501, "\n[Selected authorization " + "a" * 64 + "]\n[Resolution set " + "b" * 64 + "]"),
        ("N" * 500, "\n[Selected authorization " + "A" * 64 + "]\n[Resolution set " + "b" * 64 + "]"),
        ("N" * 500, "\n[Selected authorization " + "a" * 63 + "]\n[Resolution set " + "b" * 64 + "]"),
        ("N" * 500, "\n[Selected authorization " + "a" * 64 + "]\n[Resolution set " + "b" * 64 + "] trailing"),
    ],
)
def test_generated_resolution_note_refuses_unbounded_or_malformed_tail(base, tail):
    from parsetrail.core.resolution import saved_reason_text

    with pytest.raises(ProfileFormatError, match="resolution_reason_required"):
        saved_reason_text(base + tail)


def test_historical_retry_remains_byte_identical_and_conflicts_with_new_format(tmp_path):
    path = tmp_path / "historical.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        reference = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        key = store.post_reviewed_cash_category(reference, "expense:food", reason="Historical explicit review")
        with transaction_scope(store):
            header, logical, result = compact._checked(store.connection, _header(store.connection))
    _historical_receipts(path)
    with ProfileStore.open(path) as store:
        before = store.connection.execute("SELECT * FROM PostingRequestReceipts").fetchall()
        assert store.post_reviewed_cash_category(reference, "expense:food", reason="Historical explicit review") == key
        assert store.connection.execute("SELECT * FROM PostingRequestReceipts").fetchall() == before
        assert store.connection.execute("SELECT count(*) FROM CompactPostingReceipts").fetchone() == (0,)
        with transaction_scope(store, write=True), pytest.raises(ProfileFormatError, match="posting_request_conflict"):
            compact.record_request_receipt(
                store.connection,
                request_id=header["request_id"],
                request_kind=header["request_kind"],
                payload=logical["request"],
                expected_revision=store.profile_revision(),
                authorization_generation=header["authorization_generation"],
                result=result,
            )
        with transaction_scope(store):
            from parsetrail.core.transaction_posting import read_request_receipt

            changed = copy.deepcopy(logical["request"])
            changed["entries"][0]["reason"] = "Different authorization"
            with pytest.raises(ProfileFormatError, match="posting_request_conflict"):
                read_request_receipt(
                    store.connection,
                    header["request_id"],
                    changed,
                    authorization_generation=header["authorization_generation"],
                )
        store.audit_profile()


def test_historical_resolution_retries_with_its_original_effect_authorization(tmp_path, monkeypatch):
    from parsetrail.core import resolution_batch

    path = tmp_path / "historical-resolution.db"
    prepared(path)
    with ProfileStore.open(path) as store:
        preview = proposal(store)
        saved_reason = resolution_batch._saved_reason
        # Exercise only the retained historical domain codec in an isolated
        # fixture. Normal writers always choose the typed current format.
        with monkeypatch.context() as legacy:
            legacy.setattr(compact, "SUPPORTED_KINDS", compact.SUPPORTED_KINDS - {"resolution_review"})
            legacy.setattr(
                resolution_batch, "_saved_reason", lambda preview, **_kwargs: saved_reason(preview, receipt_format=1)
            )
            result = store.post_transfer_resolutions(preview)
        before = store.connection.execute(
            "SELECT * FROM PostingRequestReceipts WHERE request_kind='resolution_review'"
        ).fetchall()
        assert before
        retried = store.post_transfer_resolutions(preview)
        assert retried.already_saved and retried.links == result.links
        assert (
            store.connection.execute(
                "SELECT * FROM PostingRequestReceipts WHERE request_kind='resolution_review'"
            ).fetchall()
            == before
        )
        store.audit_profile()


def test_typed_result_cannot_be_forged_by_rehashing_the_envelope(tmp_path):
    path = tmp_path / "result.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        store.post_reviewed_cash_category(
            source_observation_reference(evidence, evidence.payload.rows[0].row_id),
            "expense:food",
            reason="Explicit review",
        )
    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        identifier = _header(connection)[0]
        _tamper(
            connection, "CompactReceiptJournals", "DELETE FROM CompactReceiptJournals WHERE receipt_id=?", (identifier,)
        )
        _rewrite_envelope(connection, identifier)
    with pytest.raises(ProfileFormatError, match="posting_receipt_(effects_)?integrity"):
        ProfileStore.open(path, read_only=True)


def test_typed_ordinary_effects_still_require_real_financial_result_after_all_hashes_are_forged(tmp_path):
    path = tmp_path / "forged-choice.db"
    with ProfileStore.create(path) as store:
        evidence = _setup(store)
        reference = source_observation_reference(evidence, evidence.payload.rows[0].row_id)
        changes.post(store, _preview(store, [_selection(reference)]))
    with sqlite3.connect(path) as connection:
        connection.execute("BEGIN")
        header = dict(zip(compact._HEADER_FIELDS, _header(connection), strict=True))
        identifier = header["id"]
        target = connection.execute("SELECT id FROM Accounts WHERE key='expense:travel'").fetchone()[0]
        _tamper(
            connection,
            "CompactOrdinaryEffects",
            "UPDATE CompactOrdinaryEffects SET category_id=?,after_category_id=? WHERE receipt_id=?",
            (target, target, identifier),
        )
        rows = compact._load_rows(connection, identifier)
        logical, _result = compact._expand(connection, "ordinary_change", rows, header["result_fields"])
        request = logical["request"]
        digest = changes.request_digest(
            [effect["selection"] for effect in request["effects"]],
            request["basis_sha256"],
            request["profile_sha256"],
            request["preferences"],
            request["reason"],
        )
        request["request_sha256"] = digest
        preview = changes._hash(
            ["ordinary-change-preview-1", {key: value for key, value in request.items() if key != "preview_sha256"}]
        )
        _tamper(
            connection,
            "CompactReceiptGroups",
            "UPDATE CompactReceiptGroups SET request_sha256=?,preview_sha256=? WHERE receipt_id=?",
            (bytes.fromhex(digest), bytes.fromhex(preview), identifier),
        )
        _tamper(
            connection,
            "CompactPostingReceipts",
            "UPDATE CompactPostingReceipts SET request_id=? WHERE id=?",
            ("ordinary-change:" + digest, identifier),
        )
        _rewrite_envelope(connection, identifier)
        from parsetrail.core.profile_store import _decode_journal
        from parsetrail.core.transaction_posting import _receipt_effects, _verify_request_digests

        logical, result = compact._expand(
            connection, "ordinary_change", compact._load_rows(connection, identifier), header["result_fields"]
        )
        _verify_request_digests("ordinary_change", logical["request"])
        with pytest.raises(ProfileFormatError, match="posting_receipt_effects_integrity"):
            _receipt_effects(connection, "ordinary_change", logical["request"], result, _decode_journal)
    with pytest.raises(ProfileFormatError, match="posting_receipt_integrity"):
        ProfileStore.open(path, read_only=True)

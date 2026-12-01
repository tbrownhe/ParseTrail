"""Routine imports can skip display, while validation and explicit opt-in remain authoritative."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.data_catalog import key_id_for_public_key
from parsetrail.core.format_recognition import candidate_from_evidence, recognize_catalog_source
from parsetrail.core.import_accounts import automatic_import_plan, build_import_account_review
from parsetrail.core.preferences import Preferences, load_preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_evidence import SourceDisposition
from parsetrail.core.workspace import ImportSkipped, Workspace
from scripts.catalog_release import signed_catalog_bytes

from devtools.parser_engine_pilot.synthetic_family_sources import family_sources

from .scoped_preferences_helpers import isolated_preferences, seed_preferences


@pytest.fixture
def known_pdf(tmp_path):
    pilot = Path(__file__).resolve().parents[2] / "devtools/parser_engine_pilot"
    case = next(item for item in family_sources() if item.definition_name == "happen-savings-pilot-definition.json")
    definitions = tmp_path / "definitions"
    definitions.mkdir()
    (definitions / case.definition_name).write_bytes((pilot / case.definition_name).read_bytes())
    contexts = json.loads((pilot / "account-contexts.json").read_bytes())
    parser_id = json.loads((pilot / case.definition_name).read_bytes())["parser_id"]
    (definitions / "account-contexts.json").write_text(json.dumps({parser_id: contexts[parser_id]}))
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    snapshot, signature, _catalog = signed_catalog_bytes(
        definitions, private, release_sequence=1, source_revision="a" * 40
    )
    workspace = Workspace.create(
        tmp_path / "review.db",
        tmp_path / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    release = tmp_path / "release"
    release.mkdir()
    (release / "catalog.json").write_bytes(snapshot)
    (release / "catalog.sig").write_bytes(signature)
    workspace.install_catalog_release(release)
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_financial_account(
            FinancialAccount("savings", "My savings", "asset", "happen", product_type="savings")
        )
    first = tmp_path / "first.pdf"
    first.write_bytes(case.source)
    result = workspace.import_file(first)
    with ProfileStore.open(workspace.profile_path) as store:
        section = result.evidence.payload.accounts[0]
        store.bind_source_account(
            result.source_sha256, section.source_identity, section.source_identity_form, "savings"
        )
    second = tmp_path / "second.pdf"
    second.write_bytes(case.source + b"\n% another synthetic export\n")
    return workspace, second


def review_for(workspace, source):
    catalog = workspace.catalog_cache.load_current()
    recognition = recognize_catalog_source(source.read_bytes(), catalog=catalog, suffix=".pdf")
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        return build_import_account_review(store, recognition, catalog, preferences=workspace.preferences())


def test_remembered_partial_identity_obeys_preference_without_inventing_full_number(known_pdf):
    workspace, source = known_pdf
    review = review_for(workspace, source)
    assert review.groups[0].suggested_account_id == "savings"
    assert not review.groups[0].automatic and review.groups[0].offer_enable_abbreviated_matching
    workspace.set_allow_abbreviated_account_matching(True)
    review = review_for(workspace, source)
    assert review.groups[0].automatic and review.groups[0].suggested_account_id == "savings"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.financial_accounts()[0].full_account_number is None


def test_default_attention_only_routine_import_skips_dialog_and_posts_no_money(known_pdf, monkeypatch):
    from parsetrail.core.prepared_import import PreparedImportSession

    workspace, source = known_pdf
    workspace.set_allow_abbreviated_account_matching(True)
    assert workspace.preferences().import_preview_mode == "when_needed"
    review = review_for(workspace, source)
    assert not review.recognition.candidates[0].attention_codes
    assert automatic_import_plan(review) is not None

    def unexpected(*_args):
        raise AssertionError("Routine import should not request an import preview")

    monkeypatch.setattr(PreparedImportSession, "materialize_review_rows", unexpected)
    result = workspace.import_file(source, review_import=unexpected)
    assert result.status == "imported"
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert len(store.source_ids()) == 2
        assert store.source_account_bindings(result.source_sha256)[0].ledger_account_id == "savings"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_attention_projection_keeps_unknown_content_informational_and_explicit_defect_visible(known_pdf):
    workspace, _source = known_pdf
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        evidence = store.load_import(store.source_ids()[0]).evidence
    original = evidence.payload.accounts[0]
    row = original.rows[0]
    rows = tuple(row.model_copy(update={"row_id": f"{index:064x}", "occurrence": index}) for index in range(6))
    rows = (
        *rows[:5],
        rows[5].model_copy(update={"date": row.date.model_copy(update={"raw": None, "provenance": "assumed"})}),
    )
    codes = ("summary_window_unclassified", "summary_window_tail_unclassified", "unresolved_after_stop")
    payload = evidence.payload.model_copy(
        update={
            "accounts": (original.model_copy(update={"rows": rows}),),
            "dispositions": tuple(
                SourceDisposition(code=code, location=row.fragments[0].location)
                for code in (*codes, "source_total_mismatch")
            ),
        }
    )
    catalog = workspace.catalog_cache.load_current()
    item = next(item for item in catalog.definitions if item.identity.parser_id == evidence.parser_id)
    candidate = candidate_from_evidence(item, evidence.model_copy(update={"payload": payload}), catalog)
    assert len(candidate.preview_rows) == 5
    assert candidate.attention_codes == ("source_total_mismatch",)
    assert all(warning.classification == "informational" for warning in candidate.warnings if warning.code in codes)
    assert "source_posting_date_assumed" not in candidate.attention_codes
    assert any(
        warning.code == "source_posting_date_assumed" and warning.classification == "informational"
        for warning in candidate.warnings
    )


def test_date_estimates_and_unverified_capture_do_not_alone_require_import_preview(known_pdf):
    workspace, source = known_pdf
    workspace.set_allow_abbreviated_account_matching(True)
    workspace.set_import_preview_mode("when_needed")
    review = review_for(workspace, source)
    candidate = review.recognition.candidates[0]
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        evidence = store.load_import(store.source_ids()[0]).evidence
    account = evidence.payload.accounts[0]
    estimated = account.rows[0].date.model_copy(update={"raw": None, "provenance": "assumed"})
    payload = evidence.payload.model_copy(
        update={
            "accounts": (
                account.model_copy(update={"rows": (account.rows[0].model_copy(update={"date": estimated}),)}),
            )
        }
    )
    catalog = workspace.catalog_cache.load_current()
    item = next(item for item in catalog.definitions if item.identity.parser_id == evidence.parser_id)
    candidate = candidate_from_evidence(item, evidence.model_copy(update={"payload": payload}), catalog)
    assert {warning.code for warning in candidate.warnings} >= {
        "source_posting_date_assumed",
        "source_capture_unverified",
    }
    assert not candidate.attention_codes
    assert (
        automatic_import_plan(replace(review, recognition=replace(review.recognition, candidates=(candidate,))))
        is not None
    )


def test_current_suffix_match_conflicting_with_confirmed_association_requires_choice(known_pdf):
    workspace, source = known_pdf
    workspace.set_allow_abbreviated_account_matching(True)
    workspace.set_import_preview_mode("when_needed")
    with ProfileStore.open(workspace.profile_path) as store:
        store.add_financial_account(
            FinancialAccount("second", "Other savings", "asset", "happen", "99991234", product_type="savings")
        )
    review = review_for(workspace, source)
    assert review.groups[0].matching_ambiguous
    assert not review.groups[0].automatic and review.groups[0].suggested_account_id is None
    assert automatic_import_plan(review) is None


def test_preview_policy_requires_attention_for_new_unknown_ambiguous_and_warnings(known_pdf):
    workspace, source = known_pdf
    workspace.set_allow_abbreviated_account_matching(True)
    workspace.set_import_preview_mode("when_needed")
    review = review_for(workspace, source)
    assert automatic_import_plan(review) is not None
    candidate = review.recognition.candidates[0]
    for changed in (
        replace(review, import_preview_mode="always"),
        replace(review, recovery_notice="Inputs changed"),
        replace(review, groups=(replace(review.groups[0], automatic=False),)),
        replace(review, groups=(replace(review.groups[0], suggested_account_id=None),)),
        replace(review, recognition=replace(review.recognition, candidates=(candidate, candidate))),
        replace(
            review,
            recognition=replace(
                review.recognition, candidates=(replace(candidate, attention_codes=("source_total_mismatch",)),)
            ),
        ),
    ):
        assert automatic_import_plan(changed) is None


def test_outside_preference_change_during_preparation_requires_fresh_retry_without_partial_import(
    known_pdf, monkeypatch
):
    from parsetrail.core.prepared_import import PreparedImportSession
    from parsetrail.core.profile_service import ProfileServiceError

    workspace, source = known_pdf
    workspace.set_allow_abbreviated_account_matching(True)
    workspace.set_import_preview_mode("when_needed")
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        original_sources = store.source_ids()
    original = PreparedImportSession.select

    def preference_changed(*args, **kwargs):
        result = original(*args, **kwargs)
        workspace.set_import_preview_mode("always")
        return result

    monkeypatch.setattr(PreparedImportSession, "select", preference_changed)
    asked = []

    def cancel(_path, review):
        asked.append(review.recovery_notice)
        return None

    with pytest.raises(ProfileServiceError, match="profile_preferences_changed"):
        workspace.import_file(source, review_import=cancel)
    assert asked == []
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.source_ids() == original_sources
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    monkeypatch.setattr(PreparedImportSession, "select", original)
    with pytest.raises(ImportSkipped):
        workspace.import_file(source, review_import=cancel)
    assert len(asked) == 1
    with ProfileStore.open(workspace.profile_path, read_only=True) as store:
        assert store.source_ids() == original_sources
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


@pytest.mark.parametrize("bad", [None, [], {}, True, "never"])
def test_preview_preferences_validate_shape_and_use_attention_only_default(tmp_path, bad):
    path = tmp_path / "prefs.json"
    paths = isolated_preferences(path)
    path.write_text(json.dumps({"schema_version": 1, "preferences": {"allow_abbreviated_account_matching": False}}))
    assert load_preferences(isolated_preferences(path)).import_preview_mode == "when_needed"
    paths.application.write_text(json.dumps({"schema_version": 1, "preferences": {"import_preview_mode": bad}}))
    with pytest.raises(ValueError, match="preferences_shape"):
        load_preferences(isolated_preferences(path))
    seed_preferences(paths, Preferences(import_preview_mode="when_needed"))
    assert load_preferences(isolated_preferences(path)).import_preview_mode == "when_needed"

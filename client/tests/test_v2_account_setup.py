"""Fixed account configuration is portable, explicit and separate from money."""

import json
import shutil
from dataclasses import replace

import pytest
from parsetrail.core.v2_account_products import AccountProductProfile
from parsetrail.core.v2_account_setup import (
    FORMAT,
    MAX_SETUP_BYTES,
    AccountMatchingIdentity,
    AccountSetupAccount,
    AccountSetupDocument,
    apply_setup_import,
    export_setup,
    matching_identities,
    parse_setup,
    preview_setup_import,
    setup_bytes,
    validate_matching_identities,
)
from parsetrail.core.v2_format_recognition import recognize_catalog_source
from parsetrail.core.v2_import_accounts import build_import_account_review
from parsetrail.core.v2_institutions import Institution
from parsetrail.core.v2_preferences import V2Preferences
from parsetrail.core.v2_profile_store import FinancialAccount, ProfileFormatError, V2ProfileStore
from parsetrail.core.v2_transactions import transaction_scope

from .test_v2_catalog_import import SOURCE, _verified_catalog


def document(*accounts):
    return AccountSetupDocument(
        (Institution("chase", "Chase"),), tuple(sorted(accounts, key=lambda item: item.account.id))
    )


def account(
    key="checking", *, number="123456789012", aliases=(), kind="asset", product="checking", scope="account_total"
):
    return AccountSetupAccount(
        FinancialAccount(key, key.title(), kind, "chase", number, scope, product), tuple(sorted(aliases))
    )


def bare_file():
    return json.loads(setup_bytes(document(account())))


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value.update(extra="unrecognized"),
        lambda value: value.update(version=True),
        lambda value: value.update(format="other"),
        lambda value: value["accounts"][0].update(balance=100),
        lambda value: value["accounts"][0].update(currency="EUR"),
        lambda value: value["accounts"][0].update(kind="expense"),
        lambda value: value["accounts"][0].update(institution_key="missing"),
        lambda value: value["accounts"][0].update(name="A\nB"),
        lambda value: value["accounts"][0].update(matching_identities=[{"form": "last_four", "value": "12"}]),
        lambda value: value["accounts"][0].update(matching_identities=[{"form": "full", "value": "XXXX1234"}]),
        lambda value: value["accounts"].append(dict(value["accounts"][0])),
    ],
)
def test_fixed_schema_refuses_unknown_or_invalid_configuration(mutation):
    value = bare_file()
    mutation(value)
    with pytest.raises(ProfileFormatError):
        parse_setup(json.dumps(value).encode())


@pytest.mark.parametrize(
    "content",
    [b"", b"\xff", b"[]", b'{"format":"a","format":"b"}', b"NaN", b" " * (MAX_SETUP_BYTES + 1)],
    ids=["empty", "invalid-utf8", "array", "duplicate-key", "nonfinite", "oversize"],
)
def test_bounded_codec_refuses_malformed_duplicate_or_nonfinite_json(content):
    with pytest.raises(ProfileFormatError):
        parse_setup(content)


def test_account_export_import_roundtrip_is_deterministic_idempotent_and_contains_no_financial_state(tmp_path):
    original, target = tmp_path / "original.db", tmp_path / "new.db"
    with V2ProfileStore.create(original) as store:
        store.add_financial_account(account().account)
        store.add_category_account("expense:private-category", "Unexported category", "expense")
        content = export_setup(store)
        assert content == export_setup(store)
        raw = json.loads(content)
        assert raw["format"] == FORMAT and raw["version"] == 1
        assert len(raw["accounts"]) == 1
        assert set(raw["accounts"][0]) == {
            "id",
            "name",
            "kind",
            "currency",
            "institution_key",
            "full_account_number",
            "tracking_scope",
            "product_type",
            "matching_identities",
        }
        assert b"private-category" not in content and b"profile_id" not in content
    with V2ProfileStore.create(target) as store:
        before = store.connection.total_changes
        preview = preview_setup_import(store, content)
        assert store.connection.total_changes == before
        assert preview.accounts[0].status == "add"
        assert preview.accounts[0].masked_identity == "•••• 9012"
        result = apply_setup_import(store, preview)
        assert result.added_account_ids == ("checking",)
        assert export_setup(store) == content
        for table in (
            "Sources",
            "SourceOriginals",
            "JournalEntries",
            "OpeningDecisions",
            "AccountImportOrigins",
            "TangibleAssetValues",
        ):
            assert store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        again = preview_setup_import(store, content)
        assert again.accounts[0].status == "already_present"
        changes, revision = store.connection.total_changes, store.profile_revision()
        assert not apply_setup_import(store, again).added_account_ids
        assert store.connection.total_changes == changes and store.profile_revision() == revision
    with V2ProfileStore.open(target, read_only=True) as store:
        assert export_setup(store) == content


def test_conflicting_metadata_is_never_overwritten_and_explicit_skip_preserves_other_additions(tmp_path):
    content = setup_bytes(document(account(), account("savings", number="111122223333", product="savings")))
    with V2ProfileStore.create(tmp_path / "target.db") as store:
        existing = replace(account().account, name="Existing user nickname")
        store.add_financial_account(existing)
        preview = preview_setup_import(store, content)
        assert [entry.status for entry in preview.accounts] == ["conflict", "add"]
        before = store.connection.total_changes
        with pytest.raises(ProfileFormatError, match="account_setup_conflicts"):
            apply_setup_import(store, preview)
        assert store.connection.total_changes == before
        result = apply_setup_import(store, preview, skip_account_ids=("checking",))
        assert result.added_account_ids == ("savings",) and result.skipped_account_ids == ("checking",)
        assert next(item for item in store.financial_accounts() if item.id == "checking") == existing


def test_duplicate_full_identity_with_distinct_keys_is_a_conflict_not_a_name_merge(tmp_path):
    content = setup_bytes(document(account("first"), account("second")))
    with V2ProfileStore.create(tmp_path / "target.db") as store:
        preview = preview_setup_import(store, content)
        assert all(entry.status == "conflict" for entry in preview.accounts)
        with pytest.raises(ProfileFormatError, match="account_setup_conflicts"):
            apply_setup_import(store, preview)
        assert store.financial_accounts() == ()


def test_reused_category_key_is_a_preview_conflict(tmp_path):
    with V2ProfileStore.create(tmp_path / "target.db") as store:
        store.add_category_account("checking", "Category", "expense")
        preview = preview_setup_import(store, setup_bytes(document(account())))
        assert preview.accounts[0].status == "conflict"
        with pytest.raises(ProfileFormatError, match="account_setup_conflicts"):
            apply_setup_import(store, preview)


def test_stale_forged_and_cross_file_preview_refuse_before_configuration_changes(tmp_path):
    path = tmp_path / "target.db"
    content = setup_bytes(document(account()))
    with V2ProfileStore.create(path) as store:
        preview = preview_setup_import(store, content)
        with pytest.raises(ProfileFormatError, match="account_setup_changed"):
            apply_setup_import(store, replace(preview, document_sha256="0" * 64))
        assert store.financial_accounts() == ()
        store.add_category_account("expense:other", "Other", "expense")
        with pytest.raises(ProfileFormatError, match="account_setup_changed"):
            apply_setup_import(store, preview)
        current = preview_setup_import(store, content)
    clone = tmp_path / "clone.db"
    shutil.copyfile(path, clone)
    with V2ProfileStore.open(clone) as store:
        with pytest.raises(ProfileFormatError, match="account_setup_changed"):
            apply_setup_import(store, current)
        assert store.financial_accounts() == ()


def test_failure_after_accounts_before_aliases_rolls_back_entire_import(tmp_path):
    content = setup_bytes(document(account(aliases=(AccountMatchingIdentity("opaque", "printed-token"),))))
    with V2ProfileStore.create(tmp_path / "target.db") as store:
        store.connection.execute(
            "CREATE TEMP TRIGGER injected_alias_failure BEFORE INSERT ON AccountMatchingIdentities "
            "BEGIN SELECT RAISE(ABORT,'synthetic alias failure'); END"
        )
        preview = preview_setup_import(store, content)
        before = store.profile_revision()
        with pytest.raises(Exception, match="synthetic alias failure"):
            apply_setup_import(store, preview)
        assert store.financial_accounts() == () and store.profile_revision() == before
        assert store.connection.execute("SELECT count(*) FROM AccountMatchingIdentities").fetchone() == (0,)
        assert not store.connection.in_transaction


def test_context_change_does_not_retarget_retained_matching_alias(tmp_path):
    content = setup_bytes(document(account(aliases=(AccountMatchingIdentity("opaque", "printed-token"),))))
    with V2ProfileStore.create(tmp_path / "target.db") as store:
        apply_setup_import(store, preview_setup_import(store, content))
        assert matching_identities(store)["checking"] == (AccountMatchingIdentity("opaque", "printed-token"),)
        store.update_financial_account(replace(account().account, institution_key="citi"))
        assert matching_identities(store) == {}
        validate_matching_identities(store)
        exported = parse_setup(export_setup(store))
        assert AccountMatchingIdentity("opaque", "printed-token") not in exported.accounts[0].matching_identities
    with V2ProfileStore.open(tmp_path / "target.db", read_only=True) as store:
        validate_matching_identities(store)


@pytest.mark.parametrize(
    "form,identity,allow,automatic",
    [
        ("opaque", "printed-token", False, True),
        ("last_four", "5678", False, False),
        ("last_four", "5678", True, True),
        ("full", "12345678", False, True),
    ],
)
def test_restored_matching_metadata_preserves_identity_and_abbreviation_policy(
    tmp_path, form, identity, allow, automatic
):
    content = setup_bytes(document(account(number=None, aliases=(AccountMatchingIdentity(form, identity),))))
    with V2ProfileStore.create(tmp_path / "match.db") as store:
        apply_setup_import(store, preview_setup_import(store, content))
        catalog = _verified_catalog()
        csv = recognize_catalog_source(SOURCE, catalog=catalog, suffix=".csv")
        section = replace(csv.candidates[0].source_accounts[0], source_identity=identity, source_form=form)
        candidate = replace(
            csv.candidates[0],
            institution_key="chase",
            account_kind="asset",
            source_accounts=(section,),
            account_profiles=(AccountProductProfile("chase", "checking", "account_total"),),
        )
        recognition = replace(csv, suffix=".pdf", candidates=(candidate,))
        review = build_import_account_review(
            store, recognition, catalog, V2Preferences(allow_abbreviated_account_matching=allow)
        )
        assert review.groups[0].suggested_account_id == "checking"
        assert review.groups[0].automatic is automatic
        # The same opaque text on a generic export never acquires institution authority.
        generic = build_import_account_review(store, csv, catalog, V2Preferences(True, True))
        assert not any(group.automatic for group in generic.groups)


def test_full_aliases_feed_existing_account_numbers_without_binding_any_source(tmp_path):
    alias = AccountMatchingIdentity("full", "999988887777")
    with V2ProfileStore.create(tmp_path / "target.db") as store:
        apply_setup_import(
            store, preview_setup_import(store, setup_bytes(document(account(number=None, aliases=(alias,)))))
        )
        with transaction_scope(store):
            assert store.account_numbers("checking") == (alias.value,)
        assert store.source_ids() == ()


def _recognized_pdf(
    identity, form, *, institution="chase", kind="asset", product="checking", scope="account_total", parser=None
):
    catalog = _verified_catalog()
    csv = recognize_catalog_source(SOURCE, catalog=catalog, suffix=".csv")
    section = replace(
        csv.candidates[0].source_accounts[0], source_identity=identity, source_form=form, source_scope=scope
    )
    candidate = replace(
        csv.candidates[0],
        institution_key=institution,
        account_kind=kind,
        source_accounts=(section,),
        account_profiles=(AccountProductProfile(institution, product, scope),),
        **({"parser_id": parser} if parser is not None else {}),
    )
    return replace(csv, suffix=".pdf", candidates=(candidate,)), catalog


def test_restored_opaque_alias_collisions_stay_ambiguous(tmp_path):
    alias = AccountMatchingIdentity("opaque", "shared-token")
    content = setup_bytes(
        document(account("first", number=None, aliases=(alias,)), account("second", number=None, aliases=(alias,)))
    )
    with V2ProfileStore.create(tmp_path / "ambiguous.db") as store:
        apply_setup_import(store, preview_setup_import(store, content))
        recognition, catalog = _recognized_pdf(alias.value, alias.form)
        review = build_import_account_review(store, recognition, catalog, V2Preferences(True, True))
        assert review.groups[0].matching_ambiguous
        assert review.groups[0].suggested_account_id is None and not review.groups[0].automatic


@pytest.mark.parametrize("form,value", [("last_four", "0001"), ("opaque", "masked0001")])
def test_explicit_restored_alias_cannot_bypass_wells_full_identity_policy(tmp_path, form, value):
    loan = FinancialAccount("loan", "Personal loan", "liability", "wellsfargo", None, "principal_component", "loan")
    content = setup_bytes(
        AccountSetupDocument(
            (Institution("wellsfargo", "Wells Fargo"),),
            (AccountSetupAccount(loan, (AccountMatchingIdentity(form, value),)),),
        )
    )
    with V2ProfileStore.create(tmp_path / "wells.db") as store:
        apply_setup_import(store, preview_setup_import(store, content))
        recognition, catalog = _recognized_pdf(
            value,
            form,
            institution="wellsfargo",
            kind="liability",
            product="loan",
            scope="principal_component",
            parser="pdf_wfloanper_202306",
        )
        review = build_import_account_review(store, recognition, catalog, V2Preferences(True, True))
        assert review.groups[0].suggested_account_id is None and not review.groups[0].automatic


def test_export_preserves_canonical_consolidated_numbers_without_copying_consolidation_history(tmp_path):
    from .test_v2_account_consolidation import _confirm, _profile

    source = tmp_path / "source.db"
    _profile(source, sources=False)
    with V2ProfileStore.open(source) as store:
        _confirm(store)
        content = export_setup(store)
        parsed = parse_setup(content)
        assert len(parsed.accounts) == 1 and parsed.accounts[0].account.id == "kept"
        assert {alias.value for alias in parsed.accounts[0].matching_identities} == {
            "1234567890121234",
            "1234567890125678",
        }
    with V2ProfileStore.create(tmp_path / "target.db") as store:
        apply_setup_import(store, preview_setup_import(store, content))
        assert store.account_numbers("kept") == ("1234567890121234", "1234567890125678")
        assert store.account_consolidation_history() == () and store.source_ids() == ()


def test_validated_pdf_source_identity_exports_as_metadata_but_generic_csv_binding_does_not(tmp_path):
    from .test_v2_account_consolidation import _profile
    from .test_v2_import_accounts import commit_import_accounts, proposal

    path = tmp_path / "pdf.db"
    _profile(path)
    with V2ProfileStore.open(path) as store:
        for account_id in ("kept", "old"):
            source = next(
                sha for sha, _identity, _form, bound in store._source_account_binding_rows() if bound == account_id
            )
            with transaction_scope(store, write=True):
                store.lock_pdf_import_account(account_id, source)
        exported = parse_setup(export_setup(store))
        assert all(any(alias.form == "last_four" for alias in entry.matching_identities) for entry in exported.accounts)
    with V2ProfileStore.create(tmp_path / "csv.db") as store:
        catalog, _review, plan, prepared = proposal(store)
        commit_import_accounts(store, prepared, catalog, plan)
        exported = parse_setup(export_setup(store))
        assert len(exported.accounts) == 1 and not exported.accounts[0].matching_identities


def test_alias_validation_cache_refuses_bad_appended_metadata_and_recovers_after_rollback(tmp_path):
    alias = AccountMatchingIdentity("opaque", "valid-token")
    with V2ProfileStore.create(tmp_path / "metadata.db") as store:
        apply_setup_import(
            store, preview_setup_import(store, setup_bytes(document(account(number=None, aliases=(alias,)))))
        )
        with transaction_scope(store, write=True):
            assert matching_identities(store)["checking"] == (alias,)
            with pytest.raises(RuntimeError, match="rollback injected corruption"):
                with store._atomic_write("alias_probe"):
                    store.connection.execute(
                        "INSERT INTO AccountMatchingIdentities(account_id,institution_id,kind,tracking_scope,product_type,identity_form,identity) "
                        "SELECT a.id,a.institution_id,a.kind,a.tracking_scope,a.product_type,'last_four','bad' FROM Accounts a WHERE a.key='checking'"
                    )
                    with pytest.raises(ProfileFormatError, match="account_matching_identity_integrity"):
                        matching_identities(store)
                    raise RuntimeError("rollback injected corruption")
            assert matching_identities(store)["checking"] == (alias,)
        store.audit_profile()

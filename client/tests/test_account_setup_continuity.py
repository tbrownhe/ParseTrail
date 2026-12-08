"""Portable continuity is an explicit metadata claim, never copied source proof."""

import json

import pytest
from parsetrail.core.account_continuity import continuity_aliases
from parsetrail.core.account_setup import apply_setup_import, export_setup, parse_setup, preview_setup_import
from parsetrail.core.institutions import Institution
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore


def continuity_setup(path):
    with ProfileStore.create(path) as store:
        store.register_institution(Institution("lendingclub", "LendingClub"))
        store.register_institution(Institution("happen", "Happen Bank"))
        for key, institution, number in (("older", "lendingclub", "1111110177"), ("current", "happen", "2222222468")):
            store.add_financial_account(
                FinancialAccount(
                    key, key.title() + " savings", "asset", institution, number, "account_total", "savings"
                )
            )
        preview = store.account_continuity_snapshot("current", "older")
        assert not preview.blockers
        store.approve_account_continuity(
            "current",
            "older",
            expected_basis_sha256=preview.basis_sha256,
            expected_profile_sha256=preview.profile_sha256,
            reason="Same savings account, different statement identity",
            reference="Reviewed the two synthetic statement identities",
            attest_same_underlying_account=True,
        )
        return export_setup(store)


def test_continuity_configuration_roundtrip_explicit_idempotent_and_not_source_backed(tmp_path):
    content = continuity_setup(tmp_path / "original.db")
    document = parse_setup(content)
    assert json.loads(content)["version"] == 2
    assert len(document.accounts) == 2 and len(document.continuities) == 1
    assert {identity.institution_key for identity in document.continuities[0].identities} == {"happen", "lendingclub"}
    assert all("source_sha256" not in identity for identity in json.loads(content)["continuities"][0]["identities"])
    with ProfileStore.create(tmp_path / "fresh.db") as store:
        preview = preview_setup_import(store, content)
        assert not any(entry.status == "conflict" for entry in preview.accounts)
        with pytest.raises(ProfileFormatError, match="account_setup_continuity_confirmation_required"):
            apply_setup_import(store, preview)
        assert not store.financial_accounts()
        apply_setup_import(store, preview, confirm_continuities=True)
        assert [account.id for account in store.active_financial_accounts()] == ["current"]
        assert len(store.financial_accounts()) == 2 and store.canonical_account_id("older") == "current"
        aliases = continuity_aliases(store)
        assert aliases and {alias.provenance_kind for alias in aliases} == {"imported_configuration"}
        assert all(alias.source_sha256 is None and alias.extraction_sha256 is None for alias in aliases)
        for table in (
            "Sources",
            "SourceOriginals",
            "JournalEntries",
            "JournalPostings",
            "AccountDatedValues",
            "OpeningDecisions",
        ):
            assert store.connection.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
        assert export_setup(store) == content
        repeated = preview_setup_import(store, content)
        assert {entry.status for entry in repeated.accounts} == {"already_present"}
        changes = store.connection.total_changes
        apply_setup_import(store, repeated, confirm_continuities=True)
        assert store.connection.total_changes == changes
        store.audit_profile()


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["continuities"][0]["identities"][0].update(product_type="checking"),
        lambda value: value["continuities"][0]["identities"][0].update(institution_key="chase"),
        lambda value: value["continuities"][0]["identities"][0].update(source_sha256="a" * 64),
        lambda value: value["continuities"][0]["identities"].clear(),
        lambda value: value["continuities"][0].update(absorbed_account_id="current"),
        lambda value: value["continuities"].append(dict(value["continuities"][0])),
        lambda value: value["continuities"][0].update(mode="arbitrary_merge"),
    ],
)
def test_portable_continuity_codec_rejects_broad_or_forged_authority(tmp_path, mutation):
    value = json.loads(continuity_setup(tmp_path / "original.db"))
    mutation(value)
    with pytest.raises(ProfileFormatError):
        parse_setup(json.dumps(value).encode())


def test_continuity_configuration_skip_is_whole_group_and_stale_does_not_partially_apply(tmp_path):
    content = continuity_setup(tmp_path / "original.db")
    with ProfileStore.create(tmp_path / "target.db") as store:
        preview = preview_setup_import(store, content)
        with pytest.raises(ProfileFormatError, match="account_setup_continuity_skip_group"):
            apply_setup_import(store, preview, skip_account_ids=("older",), confirm_continuities=True)
        assert not store.financial_accounts()
        store.add_category_account("expense:sentinel", "Retained category", "expense")
        with pytest.raises(ProfileFormatError, match="account_setup_changed"):
            apply_setup_import(store, preview, confirm_continuities=True)
        assert not store.financial_accounts()
        fresh = preview_setup_import(store, content)
        result = apply_setup_import(store, fresh, skip_account_ids=("current", "older"), confirm_continuities=True)
        assert not result.added_account_ids and not store.account_consolidation_history()


def test_different_existing_identity_scope_conflicts_instead_of_silent_skip(tmp_path):
    content = continuity_setup(tmp_path / "source.db")
    with ProfileStore.create(tmp_path / "target.db") as store:
        apply_setup_import(store, preview_setup_import(store, content), confirm_continuities=True)
        changed = json.loads(content)
        changed["continuities"][0]["identities"][0]["value"] = "3333332468"
        preview = preview_setup_import(store, json.dumps(changed).encode())
        assert all(entry.status == "conflict" for entry in preview.accounts)
        before = store.connection.total_changes
        with pytest.raises(ProfileFormatError, match="account_setup_conflicts"):
            apply_setup_import(store, preview, confirm_continuities=True)
        assert store.connection.total_changes == before


def test_configuration_roundtrips_prior_same_bank_members_before_cross_bank_continuity(tmp_path):
    with ProfileStore.create(tmp_path / "source.db") as store:
        for key, institution, number in (
            ("legacy", "lendingclub", "3333330177"),
            ("older", "lendingclub", "1111110177"),
            ("current", "happen", "2222222468"),
        ):
            store.add_financial_account(
                FinancialAccount(key, key.title(), "asset", institution, number, "account_total", "savings")
            )
        ordinary = store.account_consolidation_snapshot("older", "legacy")
        store.consolidate_accounts(
            "older",
            "legacy",
            expected_basis_sha256=ordinary.basis_sha256,
            expected_profile_sha256=ordinary.profile_sha256,
            reason="Same-bank duplicate record",
            reference="Synthetic ordinary account records",
        )
        continuity = store.account_continuity_snapshot("current", "older")
        store.approve_account_continuity(
            "current",
            "older",
            expected_basis_sha256=continuity.basis_sha256,
            expected_profile_sha256=continuity.profile_sha256,
            reason="Same account, new statement identity",
            reference="Synthetic identity review",
            attest_same_underlying_account=True,
        )
        content = export_setup(store)
    with ProfileStore.create(tmp_path / "target.db") as store:
        preview = preview_setup_import(store, content)
        assert not any(row.status == "conflict" for row in preview.accounts)
        apply_setup_import(store, preview, confirm_continuities=True)
        assert store.account_members("current") == ("current", "legacy", "older")
        assert export_setup(store) == content
        repeated = preview_setup_import(store, content)
        assert all(row.status == "already_present" for row in repeated.accounts)
        before = store.connection.total_changes
        apply_setup_import(store, repeated, confirm_continuities=True)
        assert store.connection.total_changes == before
        store.audit_profile()


def test_parsed_statement_aliases_export_as_configuration_claims_and_still_match_scoped(tmp_path):
    from parsetrail.core.account_matching import contextual_account_candidates, match_with_continuity
    from parsetrail.core.preferences import Preferences

    from .test_account_continuity_ui import continuity_workspace

    source_root = tmp_path / "parsed"
    source_root.mkdir()
    workspace, _sources = continuity_workspace(source_root)
    catalog = workspace.catalog_cache.load_current()
    with ProfileStore.open(workspace.profile_path) as store:
        snapshot = store.account_continuity_snapshot("current", "old", catalog=catalog)
        assert not snapshot.blockers
        assert any(alias.provenance_kind == "retained_source" for alias in snapshot.retained_aliases)
        store.approve_account_continuity(
            "current",
            "old",
            expected_basis_sha256=snapshot.basis_sha256,
            expected_profile_sha256=snapshot.profile_sha256,
            catalog=catalog,
            reason="Reviewed fictional parsed bank identities",
            reference="Two retained synthetic originals",
            attest_same_underlying_account=True,
        )
        content = export_setup(store)
    with ProfileStore.create(tmp_path / "fresh.db") as store:
        apply_setup_import(store, preview_setup_import(store, content), confirm_continuities=True)
        aliases = continuity_aliases(store)
        assert {alias.provenance_kind for alias in aliases} == {"imported_configuration"}
        assert all(alias.source_sha256 is None for alias in aliases)
        assert export_setup(store) == content
        context = {
            "institution_key": "lendingclub",
            "kind": "asset",
            "product_type": "savings",
            "tracking_scope": "account_total",
            "candidates": contextual_account_candidates(store),
            "continuity_aliases": aliases,
            "preferences": Preferences(),
        }
        assert match_with_continuity("4111100997", "full", **context).ledger_account_id == "current"
        context["institution_key"] = "happen"
        assert match_with_continuity("4111100997", "full", **context).ledger_account_id is None
        context["institution_key"] = "lendingclub"
        context["product_type"] = "checking"
        assert match_with_continuity("4111100997", "full", **context).ledger_account_id is None
        store.audit_profile()


def test_identity_list_order_is_semantically_idempotent(tmp_path):
    value = json.loads(continuity_setup(tmp_path / "source.db"))
    value["continuities"][0]["identities"].reverse()
    content = json.dumps(value).encode()
    with ProfileStore.create(tmp_path / "target.db") as store:
        apply_setup_import(store, preview_setup_import(store, content), confirm_continuities=True)
        again = preview_setup_import(store, content)
        assert all(entry.status == "already_present" for entry in again.accounts)
        before = store.connection.total_changes
        apply_setup_import(store, again, confirm_continuities=True)
        assert store.connection.total_changes == before


def test_existing_physical_metadata_can_adopt_dependent_configured_joins(tmp_path):
    from parsetrail.core.account_setup import AccountSetupAccount, AccountSetupDocument, setup_bytes
    from parsetrail.core.account_setup_continuity import SetupContinuity, SetupContinuityIdentity

    accounts = tuple(
        AccountSetupAccount(FinancialAccount(key, key, "asset", bank, number, "account_total", "savings"))
        for key, bank, number in (
            ("current", "happen", "2222222468"),
            ("legacy", "lendingclub", "3333330177"),
            ("older", "lendingclub", "1111110177"),
        )
    )
    identities = tuple(
        SetupContinuityIdentity(
            item.account.id,
            item.account.institution_key,
            "asset",
            "USD",
            "savings",
            "account_total",
            "full",
            item.account.full_account_number,
        )
        for item in accounts
    )
    document = AccountSetupDocument(
        (Institution("happen", "Happen Bank"), Institution("lendingclub", "LendingClub")),
        accounts,
        (
            SetupContinuity("older", "legacy", "consolidation", "Duplicate record", "Configured review"),
            SetupContinuity(
                "current",
                "older",
                "continuity",
                "Changed statement identity",
                "Configured review",
                tuple(sorted(identities)),
            ),
        ),
    )
    with ProfileStore.create(tmp_path / "target.db") as store:
        for item in accounts:
            store.add_financial_account(item.account)
        preview = preview_setup_import(store, setup_bytes(document))
        assert not any(entry.status == "conflict" for entry in preview.accounts)
        apply_setup_import(store, preview, confirm_continuities=True)
        assert store.account_members("current") == ("current", "legacy", "older")
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
        store.audit_profile()


def test_long_ordered_join_forest_codec_stays_bounded_without_recursive_membership_walks():
    from parsetrail.core.account_setup import AccountSetupAccount, AccountSetupDocument, setup_bytes
    from parsetrail.core.account_setup_continuity import SetupContinuity, mapping

    keys = tuple(f"account-{index:04}" for index in range(1024))
    accounts = tuple(
        AccountSetupAccount(FinancialAccount(key, key, "asset", "lendingclub", None, "account_total", "savings"))
        for key in keys
    )
    links = tuple(
        SetupContinuity(keys[index], keys[index - 1], "consolidation", "Duplicate record", "Synthetic metadata review")
        for index in range(1, len(keys))
    )
    document = AccountSetupDocument((Institution("lendingclub", "LendingClub"),), accounts, links)
    assert set(mapping(document).values()) == {keys[-1]}
    content = setup_bytes(document)
    assert len(content) < 2 * 1024 * 1024 and parse_setup(content) == document


def test_configuration_grants_only_the_reviewed_aliases_not_other_physical_metadata(tmp_path):
    value = json.loads(continuity_setup(tmp_path / "source.db"))
    for identity in value["continuities"][0]["identities"]:
        identity.update(form="opaque", value="reviewed-" + identity["member_account_id"])
    with ProfileStore.create(tmp_path / "target.db") as store:
        content = json.dumps(value).encode()
        apply_setup_import(store, preview_setup_import(store, content), confirm_continuities=True)
        aliases = continuity_aliases(store)
        assert {(alias.source_identity_form, alias.source_identity) for alias in aliases} == {
            ("opaque", "reviewed-current"),
            ("opaque", "reviewed-older"),
        }
        assert all(alias.provenance_kind == "imported_configuration" for alias in aliases)
        store.audit_profile()


def test_final_group_financial_conflicts_can_be_skipped_before_dependent_joins(tmp_path):
    from parsetrail.core.account_setup import AccountSetupAccount, AccountSetupDocument, setup_bytes
    from parsetrail.core.account_setup_continuity import SetupContinuity, SetupContinuityIdentity

    from .test_account_consolidation import _opening as opening

    accounts = tuple(
        AccountSetupAccount(FinancialAccount(key, key, "asset", bank, number, "account_total", "savings"))
        for key, bank, number in (
            ("current", "happen", "2222222468"),
            ("legacy", "lendingclub", "3333330177"),
            ("older", "lendingclub", "1111110177"),
            ("unrelated", "happen", "4444441111"),
        )
    )
    identities = tuple(
        SetupContinuityIdentity(
            item.account.id,
            item.account.institution_key,
            "asset",
            "USD",
            "savings",
            "account_total",
            "full",
            item.account.full_account_number,
        )
        for item in accounts[:3]
    )
    document = AccountSetupDocument(
        (Institution("happen", "Happen Bank"), Institution("lendingclub", "LendingClub")),
        accounts,
        (
            SetupContinuity("older", "legacy", "consolidation", "Duplicate record", "Configured review"),
            SetupContinuity(
                "current",
                "older",
                "continuity",
                "Changed statement identity",
                "Configured review",
                tuple(sorted(identities)),
            ),
        ),
    )
    with ProfileStore.create(tmp_path / "target.db") as store:
        for item in accounts[:3]:
            store.add_financial_account(item.account)
        opening(store, account="legacy", amount=0)
        opening(store, account="current", amount=0)
        before = tuple(store.connection.execute("SELECT * FROM JournalEntries ORDER BY key"))
        preview = preview_setup_import(store, setup_bytes(document))
        assert {entry.account.id for entry in preview.accounts if entry.status == "conflict"} == {
            "current",
            "legacy",
            "older",
        }
        apply_setup_import(store, preview, skip_account_ids=("current", "legacy", "older"), confirm_continuities=True)
        assert "unrelated" in {account.id for account in store.financial_accounts()}
        assert not store.account_consolidation_history()
        assert tuple(store.connection.execute("SELECT * FROM JournalEntries ORDER BY key")) == before
        store.audit_profile()

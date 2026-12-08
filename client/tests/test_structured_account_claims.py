"""Sequential structured imports and explicit account drafts stay local claims."""

from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from parsetrail.core.account_creation import suggest_account_creation, suggest_account_from_facts
from parsetrail.core.account_matching import contextual_account_candidates, source_account_assignment_options
from parsetrail.core.data_catalog import key_id_for_public_key
from parsetrail.core.import_accounts import ImportAccountChoice, prepare_import_accounts
from parsetrail.core.profile_commands import CompoundCommand, read_compound, write_compound
from parsetrail.core.profile_store import FinancialAccount, ProfileStore
from parsetrail.core.source_facts import read_source_structured_account_claims
from parsetrail.core.structured_import import FIDELITY_ACTIVITY, VANGUARD_POSITIONS, parse_structured
from parsetrail.core.workspace import Workspace
from scripts.catalog_release import signed_catalog_bytes

from devtools.parser_engine_pilot.structured_fixtures import csv_source, investment_source

from .scoped_preferences_helpers import isolated_preferences

FIXTURES = Path(__file__).parents[2] / "devtools/parser_engine_pilot/structured_definitions"


def test_qfx_then_both_csv_exports_reach_explicit_account_review_and_creation(tmp_path):
    private = Ed25519PrivateKey.generate()
    public = private.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    workspace = Workspace.create(
        tmp_path / "profile.db",
        tmp_path / "catalog",
        trusted_keys={key_id_for_public_key(public): public},
        preferences_paths=isolated_preferences(tmp_path / "preferences.json"),
    )
    snapshot, signature, _ = signed_catalog_bytes(FIXTURES, private, release_sequence=1, source_revision="a" * 40)
    workspace.catalog_cache.activate(snapshot, signature)
    catalog = workspace.catalog_cache.load_current()
    first = FinancialAccount(
        "first", "Fictional retirement account", "asset", None, None, "account_total", "investment"
    )
    second = FinancialAccount(
        "second", "Another fictional retirement account", "asset", None, None, "account_total", "investment"
    )
    cases = (
        ("qfx_local_file", ".qfx", investment_source().replace(b"FAKE-ACCOUNT-A", b"123456789012"), first, True),
        (
            "vanguard_retirement_csv",
            ".csv",
            csv_source(
                VANGUARD_POSITIONS,
                [("PLAN-FAKE", "Fictional plan", "Fictional fund", "2.00001", "4.25", "100000.00", "")],
            ),
            first,
            False,
        ),
        (
            "fidelity_retirement_csv",
            ".csv",
            csv_source(
                FIDELITY_ACTIVITY,
                [
                    (
                        "1/2/2026",
                        "Fictional plan",
                        "PLAN-OTHER",
                        "BUY",
                        "Fictional transaction",
                        "Fictional fund",
                        "Employee",
                        "Self",
                        "2.000001",
                        "12.34",
                    )
                ],
            ),
            second,
            True,
        ),
    )
    called = []
    for parser_id, suffix, source, account, create in cases:
        evidence = parse_structured((FIXTURES / (parser_id + "-definition.json")).read_bytes(), source, suffix=suffix)
        assert not evidence.payload.rows
        identity, form = evidence.payload.facts[0].source_account, evidence.payload.facts[0].source_account_form
        draft = suggest_account_creation(evidence, catalog=catalog, source_identity=identity, source_form=form)
        assert draft.product_type == "investment" and draft.source_locations
        assert draft.institution_key is None and not draft.verified_context and draft.full_account_number is None
        path = tmp_path / (parser_id + suffix)
        path.write_bytes(source)

        def choose(_path, review, *, selected_parser=parser_id, selected_account=account, create_account=create):
            called.append(selected_parser)
            assert len(review.groups) == 1 and review.groups[0].suggested_account_id is None
            assert not review.groups[0].automatic
            return prepare_import_accounts(
                review,
                (ImportAccountChoice(review.groups[0].group_id, selected_account.id),),
                selected_parser,
                (selected_account,) if create_account else (),
            )

        result = workspace.import_file(path, review_import=choose)
        assert result.status == "imported"
        with ProfileStore.open(workspace.profile_path, read_only=True) as store:
            reads = []
            store.connection.set_trace_callback(reads.append)
            claims = read_source_structured_account_claims(store.connection, result.source_sha256)
            store.connection.set_trace_callback(None)
            assert len(claims) == 1 and claims[0].fact_count == len(evidence.payload.facts)
            assert claims[0].product_type == "investment" and claims[0].source_locations
            assert len(reads) == 1
            context = read_compound(store, CompoundCommand("source_facts", (result.source_sha256,)), lambda: False)
            assert len(context) == 4 and context[0].structured_accounts == claims
            saved_draft = suggest_account_from_facts(
                *context, catalog=catalog, source_identity=identity, source_form=form
            )
            assert saved_draft == draft
            options = source_account_assignment_options(
                *context, identity, form, catalog=catalog, accounts=store.active_financial_accounts()
            )
            assert account.id in {option.account_id for option in options}
            assert all(option.continuity_authority is None for option in options)

            def authorize(action, table, _column, _database, _trigger):
                import sqlite3

                if action == sqlite3.SQLITE_READ and (
                    table in {"SourceOriginals", "SourceStructuredFields"}
                    or (table == "Definitions" and _column == "content")
                ):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK

            store.connection.set_authorizer(authorize)
            candidates = contextual_account_candidates(store, catalog=catalog)
            store.connection.set_authorizer(None)
            assert all(candidate.full_account_number is None for candidate in candidates)
            assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    assert called == [case[0] for case in cases]


def test_saved_noncash_source_supports_explicit_assignment_and_batch_visibility(tmp_path):
    from parsetrail.core.batch_account_assignment import plan_account_assignments
    from parsetrail.core.preferences import Preferences

    from .test_catalog_import import _verified_catalog

    declaration = (FIXTURES / "qfx_local_file-definition.json").read_bytes()
    source = investment_source().replace(b"FAKE-ACCOUNT-A", b"123456789012")
    evidence = parse_structured(declaration, source, suffix=".qfx")
    catalog = _verified_catalog((declaration,))
    with ProfileStore.create(tmp_path / "unbound.db") as store:
        store.import_source(source, declaration, evidence, suffix=".qfx")
        account = FinancialAccount(
            "chosen", "Fictional chosen retirement", "asset", None, None, "account_total", "investment"
        )
        store.add_financial_account(account)
        plan = plan_account_assignments(store, catalog=catalog, preferences=Preferences())
        assert len(plan.groups) == 1 and plan.groups[0].status == "manual"
        assert plan.groups[0].targets[0].row_count == len(evidence.payload.facts)
        assert plan.groups[0].suggested_account_id is None
        context = read_compound(store, CompoundCommand("source_facts", (evidence.source_sha256,)), lambda: False)
        identity, form = "123456789012", "full"
        draft = suggest_account_from_facts(*context, catalog=catalog, source_identity=identity, source_form=form)
        assert draft.product_type == "investment" and draft.full_account_number is None
        write_compound(
            store,
            CompoundCommand(
                "source_account_assignment_save", (evidence.source_sha256, identity, form, account.id, catalog, None)
            ),
            lambda: False,
        )
        assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id == account.id
        assert store.connection.execute("SELECT count(*) FROM SourceObservations").fetchone() == (0,)
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)

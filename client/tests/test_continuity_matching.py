"""Continuity grants match exact local source context without lending bank identities."""

from dataclasses import replace

import pytest
from parsetrail.core import pdf_routing, source_pipeline
from parsetrail.core.account_continuity import AccountContinuityAlias
from parsetrail.core.account_matching import (
    LedgerAccountCandidate,
    contextual_account_candidates,
    match_with_continuity,
    source_account_assignment_options,
)
from parsetrail.core.batch_account_assignment import (
    AccountAssignmentChoice,
    apply_account_assignments,
    plan_account_assignments,
)
from parsetrail.core.bounded_pdf_text import DecodedPDFText
from parsetrail.core.format_recognition import recognize_catalog_source
from parsetrail.core.import_accounts import (
    ImportAccountChoice,
    build_import_account_review,
    commit_import_accounts,
    compatible_import_accounts,
    prepare_import_accounts,
)
from parsetrail.core.preferences import Preferences
from parsetrail.core.profile_store import FinancialAccount, ProfileFormatError, ProfileStore
from parsetrail.core.source_facts import (
    read_source_dispositions,
    read_source_facts,
    read_source_observations,
    read_source_sections,
)
from parsetrail.core.source_import import ImportCancelled, prepare_catalog_source
from parsetrail.core.workspace import Workspace

from devtools.parser_engine_pilot import test_savings_lines as happen
from devtools.parser_engine_pilot import test_summary_savings_lines as lendingclub

from .job_wait import wait_for_jobs
from .scoped_preferences_helpers import isolated_preferences
from .test_source_account_context import _catalog


def alias(**changes):
    value = AccountContinuityAlias(
        1,
        "old",
        "current",
        "oldbank",
        "1234567890",
        "full",
        "asset",
        "USD",
        "savings",
        "account_total",
        "authored_full",
    )
    return replace(value, **changes)


def decide(*, identity="1234567890", form="full", aliases=None, candidates=None, allow=False, **context):
    return match_with_continuity(
        identity,
        form,
        institution_key=context.pop("institution_key", "oldbank"),
        kind=context.pop("kind", "asset"),
        product_type=context.pop("product_type", "savings"),
        tracking_scope=context.pop("tracking_scope", "account_total"),
        candidates=candidates
        or (LedgerAccountCandidate("current", "newbank", "asset", "9999888877", "savings", "account_total"),),
        continuity_aliases=(alias(),) if aliases is None else aliases,
        preferences=Preferences(allow_abbreviated_account_matching=allow),
        **context,
    )


def test_exact_full_and_opaque_grants_resolve_only_the_approved_current_account():
    assert decide().ledger_account_id == "current"
    result = decide(
        identity="masked-account",
        form="opaque",
        aliases=(alias(source_identity="masked-account", source_identity_form="opaque"),),
    )
    assert result.status == "automatic" and result.ledger_account_id == "current"


@pytest.mark.parametrize(
    "context",
    [
        {"institution_key": "newbank"},
        {"institution_key": "thirdbank"},
        {"product_type": "checking"},
        {"product_type": None},
        {"tracking_scope": "cash_component"},
        {"tracking_scope": None},
        {"kind": "liability"},
    ],
)
def test_identity_alone_never_authorizes_another_bank_product_or_unknown_context(context):
    assert decide(**context).ledger_account_id is None


def test_full_alias_does_not_approve_suffix_or_changed_identity():
    assert decide(identity="7890", form="last_four", allow=True).ledger_account_id is None
    assert decide(identity="1234567891").ledger_account_id is None


@pytest.mark.parametrize("allow", [False, True])
def test_retained_suffix_alias_keeps_existing_preference(allow):
    result = decide(
        identity="7890",
        form="last_four",
        allow=allow,
        aliases=(alias(source_identity="7890", source_identity_form="last_four", provenance_kind="retained_source"),),
    )
    assert result.status == ("automatic" if allow else "review")
    assert result.ledger_account_id == ("current" if allow else None)
    assert result.suggestions == ("current",)


def test_approved_alias_and_ordinary_number_collision_stay_ambiguous():
    candidates = (
        LedgerAccountCandidate("current", "newbank", "asset", "9999888877", "savings", "account_total"),
        LedgerAccountCandidate("other", "oldbank", "asset", "1234567890", "savings", "account_total"),
    )
    result = decide(candidates=candidates)
    assert result.status == "ambiguous" and result.ledger_account_id is None
    assert result.suggestions == ("current", "other")


def test_multiple_approved_canonical_accounts_are_not_an_automatic_match():
    candidates = (
        LedgerAccountCandidate("current", "newbank", "asset", None, "savings", "account_total"),
        LedgerAccountCandidate("other", "thirdbank", "asset", None, "savings", "account_total"),
    )
    result = decide(candidates=candidates, aliases=(alias(), alias(canonical_account_id="other")))
    assert result.status == "ambiguous" and result.ledger_account_id is None


def test_alias_never_overrides_family_full_identity_policy():
    result = decide(
        identity="7890",
        form="last_four",
        allow=True,
        require_full_identity=True,
        aliases=(alias(source_identity="7890", source_identity_form="last_four"),),
    )
    assert result.status == "review" and result.suggestions == ()


@pytest.fixture
def continued_savings(tmp_path, monkeypatch, request):
    """Actual finite parser output and signed routes; only text decoding is synthetic."""
    catalog = _catalog(
        tmp_path / "definitions",
        (happen.DEFINITION, lendingclub.DEFINITION),
        institution={"happen_savings_line_pilot": "happen", "lendingclub_savings_line_pilot": "lendingclub"},
        kind="asset",
    )

    def decoded(source, *, cancelled=None):
        if cancelled is not None and cancelled():
            raise ImportCancelled("cancelled")
        if b"happen" in source:
            pages = happen.pages()
            if b"unapproved" in source:
                pages = [page.replace("XXXXXX1234", "XXXXXX9876") for page in pages]
            return DecodedPDFText(
                ("Summary of Accounts\n" + pages[0], pages[1]), (("Creator", "VCTransaction"), ("Title", "StmtAPISvc"))
            )
        pages = lendingclub.pages()
        if b"wrong-number" in source:
            pages = [page.replace("1234567890", "888800001234") for page in pages]
        return DecodedPDFText(tuple(pages), (("Creator", "ImageCentre Statements"),))

    monkeypatch.setattr(pdf_routing, "decode_pdf", decoded)
    monkeypatch.setattr(source_pipeline, "decode_pdf", decoded)
    with ProfileStore.create(tmp_path / "continuity.db") as store:
        store.register_catalog_institutions(catalog)
        store.add_financial_account(
            FinancialAccount("old", "Old savings", "asset", "happen", "888800001234", "account_total", "savings")
        )
        store.add_financial_account(
            FinancialAccount(
                "current", "Current savings", "asset", "lendingclub", "1234567890", "account_total", "savings"
            )
        )
        originals = []
        for source, definition, account_id in (
            (b"%PDF-happen-initial", happen.DEFINITION, "old"),
            (b"%PDF-lendingclub-initial", lendingclub.DEFINITION, "current"),
        ):
            evidence = source_pipeline.build_source_evidence(source, definition, suffix=".pdf")
            store.import_source(source, definition, evidence, suffix=".pdf")
            section = evidence.payload.accounts[0]
            store.bind_source_account(
                evidence.source_sha256, section.source_identity, section.source_identity_form, account_id
            )
            originals.append(evidence)
        if getattr(request, "param", None) == "mismatched_binding":
            source = b"%PDF-lendingclub-wrong-number-historical"
            evidence = source_pipeline.build_source_evidence(source, lendingclub.DEFINITION, suffix=".pdf")
            store.import_source(source, lendingclub.DEFINITION, evidence, suffix=".pdf")
            section = evidence.payload.accounts[0]
            store.bind_source_account(
                evidence.source_sha256, section.source_identity, section.source_identity_form, "old"
            )
        preview = store.account_continuity_snapshot("current", "old", catalog=catalog)
        assert not preview.blockers
        store.approve_account_continuity(
            "current",
            "old",
            expected_basis_sha256=preview.basis_sha256,
            expected_profile_sha256=preview.profile_sha256,
            reason="Synthetic bank transition",
            reference="synthetic-only",
            attest_same_underlying_account=True,
            catalog=catalog,
        )
        yield store, catalog, tuple(originals)


def _future_plan(store, catalog, source=b"%PDF-happen-future", *, allow_abbreviated=False):
    recognition = recognize_catalog_source(source, catalog=catalog, suffix=".pdf")
    review = build_import_account_review(
        store, recognition, catalog, Preferences(allow_abbreviated_account_matching=allow_abbreviated)
    )
    choices = (ImportAccountChoice(review.groups[0].group_id, "current"),)
    plan = prepare_import_accounts(review, choices, recognition.candidates[0].parser_id)
    prepared = prepare_catalog_source(source, catalog=catalog, suffix=".pdf", selection=plan.selection)
    return review, plan, prepared


@pytest.mark.parametrize("allow_abbreviated", [False, True])
def test_parsed_happen_import_resolves_to_current_savings_and_preserves_original_context(
    continued_savings, monkeypatch, allow_abbreviated
):
    store, catalog, originals = continued_savings
    review, plan, prepared = _future_plan(store, catalog, allow_abbreviated=allow_abbreviated)
    assert review.groups[0].suggested_account_id == "current"
    assert review.groups[0].automatic is allow_abbreviated
    assert [item.id for item in compatible_import_accounts(review, review.groups[0].group_id)] == ["current"]
    # No routine matching/import inspection reconstructs retained original blobs.
    monkeypatch.setattr(store, "load_import", lambda *_args: pytest.fail("routine original reread"))
    result = commit_import_accounts(store, prepared, catalog, plan)
    section = result.evidence.payload.accounts[0]
    assert (section.opening.minor, section.closing.minor) == (10000, 11000)
    assert section.rows[0].date.iso == "2026-09-20" and section.rows[0].amount.minor == 1000
    assert section.rows[0].amount.locations[0].kind == "pdf_line"
    assert result.evidence.parser_id == "happen_savings_line_pilot"
    assert store.source_account_bindings(result.source_sha256)[0].ledger_account_id == "current"
    assert store.source_account_bindings(originals[0].source_sha256)[0].ledger_account_id == "old"
    assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


@pytest.mark.parametrize("stop", ["cancel", "stale"])
def test_cross_bank_import_cancel_or_stale_review_retains_all_original_assignments(continued_savings, stop):
    store, catalog, originals = continued_savings
    _review, plan, prepared = _future_plan(store, catalog)
    if stop == "stale":
        current = next(item for item in store.financial_accounts() if item.id == "current")
        store.update_financial_account(replace(current, name="Changed after review"))
    before = store.source_ids()
    with pytest.raises(ImportCancelled if stop == "cancel" else ProfileFormatError):
        commit_import_accounts(store, prepared, catalog, plan, cancelled=(lambda: True) if stop == "cancel" else None)
    assert store.source_ids() == before
    assert store.source_account_bindings(originals[0].source_sha256)[0].ledger_account_id == "old"


def test_parsed_archive_batch_uses_specific_continuity_authority(continued_savings):
    store, catalog, _originals = continued_savings
    source = b"%PDF-happen-unassigned"
    evidence = source_pipeline.build_source_evidence(source, happen.DEFINITION, suffix=".pdf")
    store.import_source(source, happen.DEFINITION, evidence, suffix=".pdf")
    plan = plan_account_assignments(store, catalog=catalog, preferences=Preferences())
    assert len(plan.groups) == 1
    group = plan.groups[0]
    assert group.suggested_account_id == "current" and group.eligible_account_ids == ("current",)
    result = apply_account_assignments(
        store,
        plan,
        (AccountAssignmentChoice(group.group_id, "current"),),
        catalog_loader=lambda: catalog,
        preferences_loader=Preferences,
    )
    assert result.assigned_sections == 1
    assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id == "current"
    assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)


def test_contextual_candidates_do_not_promote_foreign_member_numbers(continued_savings):
    store, catalog, _originals = continued_savings
    assert store.account_numbers("current") == ("1234567890", "888800001234")
    # Aggregated presentation identities never become current-bank matching numbers.
    candidates = contextual_account_candidates(store, catalog=catalog)
    assert {(item.institution_key, item.full_account_number) for item in candidates} == {("lendingclub", "1234567890")}


def test_parsed_current_bank_cannot_match_the_foreign_members_full_number(continued_savings):
    store, catalog, _originals = continued_savings
    recognition = recognize_catalog_source(b"%PDF-lendingclub-wrong-number", catalog=catalog, suffix=".pdf")
    review = build_import_account_review(
        store, recognition, catalog, Preferences(allow_abbreviated_account_matching=True)
    )
    assert review.groups[0].source_identity == "888800001234"
    assert review.groups[0].suggested_account_id is None and not review.groups[0].automatic


def test_exact_savings_grant_cannot_authorize_checking_or_ambiguous_product_choices(continued_savings):
    store, catalog, _originals = continued_savings
    recognition = recognize_catalog_source(b"%PDF-happen-product-context", catalog=catalog, suffix=".pdf")
    candidate = recognition.candidates[0]
    from parsetrail.core.account_products import AccountProductProfile

    for product in ("checking", None):
        changed_section = replace(candidate.source_accounts[0], identifying_product_type=product)
        changed = replace(
            candidate,
            identifying_product_type=product,
            source_accounts=(changed_section,),
            account_profiles=tuple(
                AccountProductProfile("happen", item, "account_total") for item in ("checking", "savings")
            ),
        )
        review = build_import_account_review(store, replace(recognition, candidates=(changed,)), catalog)
        assert compatible_import_accounts(review, review.groups[0].group_id) == ()
        assert review.groups[0].suggested_account_id is None


def _unassigned_source(store, source=b"%PDF-happen-manual-review"):
    evidence = source_pipeline.build_source_evidence(source, happen.DEFINITION, suffix=".pdf")
    store.import_source(source, happen.DEFINITION, evidence, suffix=".pdf")
    return evidence


def _source_review_workspace(catalog, tmp_path, monkeypatch):
    workspace = Workspace(
        tmp_path / "continuity.db",
        tmp_path / "isolated-catalog",
        preferences_paths=isolated_preferences(tmp_path / "settings.json"),
    )
    monkeypatch.setattr(workspace.catalog_cache, "load_current", lambda: catalog)
    return workspace


def test_known_pdf_manual_options_exclude_wrong_bank_and_product_without_exact_grant(
    continued_savings,
    tmp_path,
    monkeypatch,
    qapp,
):
    from parsetrail.gui.source_account_review import SourceAccountReview

    store, catalog, originals = continued_savings
    for account in (
        FinancialAccount("ordinary", "Same bank savings", "asset", "happen", None, "account_total", "savings"),
        FinancialAccount("wrong-product", "Same bank checking", "asset", "happen", None, "account_total", "checking"),
        FinancialAccount("wrong-bank", "Other savings", "asset", "lendingclub", None, "account_total", "savings"),
    ):
        store.add_financial_account(account)
    evidence = _unassigned_source(store, b"%PDF-happen-unapproved-manual-review")
    facts_context = (
        read_source_facts(store.connection, evidence.source_sha256),
        read_source_sections(store.connection, evidence.source_sha256),
        read_source_observations(store.connection, evidence.source_sha256),
        read_source_dispositions(store.connection, evidence.source_sha256),
    )
    local = source_account_assignment_options(
        *facts_context,
        "9876",
        "last_four",
        catalog=catalog,
        accounts=store.active_financial_accounts(),
    )
    assert [option.account_id for option in local] == ["ordinary"]
    dialog = SourceAccountReview(_source_review_workspace(catalog, tmp_path, monkeypatch), evidence.source_sha256)
    wait_for_jobs(dialog)
    try:
        assert dialog._read_error is None, dialog.status.text()
        assert dialog._has_snapshot, dialog.status.text()
        ids = {dialog.account_combo.itemData(index) for index in range(dialog.account_combo.count())}
        assert ids == {None, "ordinary"}
        submitted = []
        monkeypatch.setattr(dialog, "_write", submitted.append)
        dialog.account_combo.addItem("Injected incompatible account", "current")
        dialog.account_combo.setCurrentIndex(dialog.account_combo.findData("current"))
        assert not dialog.assign_button.isEnabled()
        dialog._assign()
        assert submitted == []
        assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id is None
        assert store.source_account_bindings(originals[0].source_sha256)[0].ledger_account_id == "old"
    finally:
        dialog.close()
        qapp.processEvents()


def test_manual_pdf_continuity_assignment_carries_exact_authority_through_worker(
    continued_savings,
    tmp_path,
    monkeypatch,
    qapp,
):
    from parsetrail.gui.source_account_review import SourceAccountReview

    store, catalog, originals = continued_savings
    evidence = _unassigned_source(store)
    dialog = SourceAccountReview(_source_review_workspace(catalog, tmp_path, monkeypatch), evidence.source_sha256)
    wait_for_jobs(dialog)
    try:
        assert dialog.account_combo.findData("current") >= 0
        option = dialog._assignment_options[dialog._selected_key()][0]
        assert option.account_id == "current" and option.continuity_authority.institution_key == "happen"
        dialog.account_combo.setCurrentIndex(dialog.account_combo.findData("current"))
        assert dialog.assign_button.isEnabled()
        dialog.assign_button.click()
        wait_for_jobs(dialog)
        assert "Account assignment saved" in dialog.status.text()
        assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id == "current"
        assert store.source_account_bindings(originals[0].source_sha256)[0].ledger_account_id == "old"
        assert store.connection.execute("SELECT count(*) FROM JournalEntries").fetchone() == (0,)
    finally:
        dialog.close()
        qapp.processEvents()


def test_manual_option_unknown_context_preserves_generic_activity_choices(continued_savings):
    from .test_catalog_import import DEFINITION, SOURCE, _verified_catalog

    store, _catalog, _originals = continued_savings
    catalog = _verified_catalog()
    evidence = source_pipeline.build_source_evidence(SOURCE, DEFINITION.read_bytes(), suffix=".csv")
    store.import_source(SOURCE, DEFINITION.read_bytes(), evidence, suffix=".csv")
    row = evidence.payload.rows[0]
    options = source_account_assignment_options(
        read_source_facts(store.connection, evidence.source_sha256),
        read_source_sections(store.connection, evidence.source_sha256),
        read_source_observations(store.connection, evidence.source_sha256),
        read_source_dispositions(store.connection, evidence.source_sha256),
        row.source_account,
        row.source_account_form,
        catalog=catalog,
        accounts=store.active_financial_accounts(),
    )
    assert options == (type(options[0])("current"),)


def test_verified_unidentified_pdf_keeps_manual_choices(continued_savings):
    from .test_catalog_import import _verified_catalog

    store, _catalog, originals = continued_savings
    evidence = originals[0]
    section = evidence.payload.accounts[0]
    catalog = _verified_catalog((happen.DEFINITION,))
    options = source_account_assignment_options(
        read_source_facts(store.connection, evidence.source_sha256),
        read_source_sections(store.connection, evidence.source_sha256),
        read_source_observations(store.connection, evidence.source_sha256),
        read_source_dispositions(store.connection, evidence.source_sha256),
        section.source_identity,
        section.source_identity_form,
        catalog=catalog,
        accounts=store.active_financial_accounts(),
    )
    assert len(options) == 1 and options[0].account_id == "current" and options[0].continuity_authority is None


def test_source_review_forwards_current_catalog_configuration_without_gui_objects(
    continued_savings,
    tmp_path,
    monkeypatch,
    qapp,
):
    from parsetrail.gui.source_account_review import SourceAccountReview

    store, catalog, _originals = continued_savings
    evidence = _unassigned_source(store)
    workspace = _source_review_workspace(catalog, tmp_path, monkeypatch)
    configuration = {
        "profile_path": workspace.profile_path,
        "catalog_cache_path": workspace.catalog_cache.root,
        "trusted_keys": workspace.catalog_cache.trusted_keys,
        "preferences_paths": workspace.preferences_paths,
    }
    dialog = SourceAccountReview(workspace, evidence.source_sha256, workspace_config=configuration)
    wait_for_jobs(dialog)
    try:
        submitted = []
        monkeypatch.setattr(dialog, "_write", submitted.append)
        dialog.account_combo.setCurrentIndex(dialog.account_combo.findData("current"))
        dialog._assign()
        assert len(submitted) == 1
        assert submitted[0].name == "source_account_assignment_save"
        assert submitted[0].kwargs == {"workspace": configuration}
        assert submitted[0].args[-1].source_identity == dialog._selected_key()[0]
    finally:
        dialog.close()
        qapp.processEvents()


def test_source_review_worker_refuses_account_product_changed_after_manual_choice(
    continued_savings,
    tmp_path,
    monkeypatch,
    qapp,
):
    from parsetrail.gui.source_account_review import SourceAccountReview

    store, catalog, _originals = continued_savings
    account = FinancialAccount("ordinary", "Same bank savings", "asset", "happen", None, "account_total", "savings")
    store.add_financial_account(account)
    evidence = _unassigned_source(store, b"%PDF-happen-unapproved-stale")
    dialog = SourceAccountReview(_source_review_workspace(catalog, tmp_path, monkeypatch), evidence.source_sha256)
    wait_for_jobs(dialog)
    try:
        dialog.account_combo.setCurrentIndex(dialog.account_combo.findData("ordinary"))
        assert dialog.assign_button.isEnabled()
        store.update_financial_account(replace(account, product_type="checking"))
        dialog.assign_button.click()
        wait_for_jobs(dialog)
        assert "profile_command_stale" in dialog.status.text()
        assert not dialog.assign_button.isEnabled()
        assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id is None
    finally:
        dialog.close()
        qapp.processEvents()


@pytest.mark.parametrize("continued_savings", ["mismatched_binding"], indirect=True)
def test_inherited_mismatched_binding_never_seeds_numbers_remembering_or_batch_assignment(continued_savings):
    store, catalog, _originals = continued_savings
    candidates = contextual_account_candidates(store, catalog=catalog)
    assert {item.full_account_number for item in candidates} == {"1234567890"}
    source = b"%PDF-lendingclub-wrong-number-future"
    recognition = recognize_catalog_source(source, catalog=catalog, suffix=".pdf")
    review = build_import_account_review(store, recognition, catalog)
    assert review.groups[0].suggested_account_id is None and not review.groups[0].automatic
    evidence = source_pipeline.build_source_evidence(source, lendingclub.DEFINITION, suffix=".pdf")
    store.import_source(source, lendingclub.DEFINITION, evidence, suffix=".pdf")
    plan = plan_account_assignments(store, catalog=catalog, preferences=Preferences())
    group = next(group for group in plan.groups if group.source_identity == "888800001234")
    assert group.status == "choose_account" and group.suggested_account_id is None
    assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id is None


@pytest.mark.parametrize(
    "invalid", ["wrong_identity", "wrong_product", "missing_catalog", "changed_definition", "forged_authority"]
)
def test_manual_assignment_worker_rechecks_context_and_exact_authority(continued_savings, invalid):
    from parsetrail.core.profile_commands import CompoundCommand, write_compound
    from parsetrail.core.profile_service import ProfileServiceError

    store, catalog, _originals = continued_savings
    evidence = _unassigned_source(
        store, b"%PDF-happen-unapproved-worker" if invalid == "wrong_identity" else b"%PDF-happen-worker"
    )
    section = evidence.payload.accounts[0]
    authorities = store.account_continuity_aliases()
    authority = next(
        item for item in authorities if item.institution_key == "happen" and item.source_identity_form == "last_four"
    )
    selected = "current"
    if invalid == "wrong_product":
        store.add_financial_account(
            FinancialAccount("checking", "Wrong product", "asset", "happen", None, "account_total", "checking")
        )
        selected, authority = "checking", None
    elif invalid == "missing_catalog":
        catalog = None
    elif invalid == "changed_definition":
        from .test_catalog_import import _verified_catalog

        catalog = _verified_catalog()
    elif invalid == "forged_authority":
        authority = replace(authority, source_identity="9999")
    command = CompoundCommand(
        "source_account_assignment_save",
        (
            evidence.source_sha256,
            section.source_identity,
            section.source_identity_form,
            selected,
            catalog,
            authority,
        ),
    )
    with pytest.raises(ProfileServiceError, match="source_account_assignment_context_changed"):
        write_compound(store, command, lambda: False)
    assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id is None


def test_manual_assignment_worker_late_cancellation_rolls_back(continued_savings):
    from parsetrail.core.profile_commands import CompoundCommand, write_compound

    store, catalog, _originals = continued_savings
    evidence = _unassigned_source(store)
    section = evidence.payload.accounts[0]
    authority = next(
        item
        for item in store.account_continuity_aliases()
        if item.institution_key == "happen" and item.source_identity_form == "last_four"
    )
    command = CompoundCommand(
        "source_account_assignment_save",
        (
            evidence.source_sha256,
            section.source_identity,
            section.source_identity_form,
            "current",
            catalog,
            authority,
        ),
    )
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls > 1

    with pytest.raises(ImportCancelled):
        write_compound(store, command, cancelled)
    assert calls >= 2
    assert store.source_account_bindings(evidence.source_sha256)[0].ledger_account_id is None


def test_physical_binding_lookup_is_built_once_for_multiple_groups_in_one_revision(continued_savings, monkeypatch):
    from parsetrail.core.transactions import transaction_scope

    store, catalog, _originals = continued_savings
    source = b"%PDF-happen-lookup-count"
    recognition = recognize_catalog_source(source, catalog=catalog, suffix=".pdf")
    candidate = recognition.candidates[0]
    alternate = replace(candidate.source_accounts[0], source_identity="9876")
    recognition = replace(
        recognition, candidates=(replace(candidate, source_accounts=(*candidate.source_accounts, alternate)),)
    )
    calls = 0
    read = store._source_account_binding_rows

    def counted():
        nonlocal calls
        calls += 1
        return read()

    monkeypatch.setattr(store, "_source_account_binding_rows", counted)
    with transaction_scope(store):
        first = build_import_account_review(store, recognition, catalog)
        assert len(first.groups) == 2
        build_import_account_review(store, recognition, catalog)
        assert calls == 1
    with transaction_scope(store):
        build_import_account_review(store, recognition, catalog)
        assert calls == 2

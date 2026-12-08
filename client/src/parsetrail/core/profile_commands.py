"""Data-only desktop requests and explicit profile operation registry.

The service owns the transaction and connection. These adapters contain no GUI
callbacks and never open another profile connection or reconstruct evidence.
"""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from inspect import signature

from parsetrail.core.profile_service import ProfileCommandCancelled, ProfileOperation, ProfileServiceError


@dataclass(frozen=True)
class StoreCommand:
    method: str
    args: tuple = ()
    kwargs: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class CompoundCommand:
    """A named operation executed within one admitted profile transaction."""

    name: str
    args: tuple = ()
    kwargs: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class ExternalCommand:
    """Explicit file publication/recovery; never a normal financial query."""

    name: str
    args: tuple = ()
    kwargs: Mapping = field(default_factory=dict)


@dataclass(frozen=True)
class PreferencesCommand:
    kind: str = "snapshot"
    changes: Mapping = field(default_factory=dict)
    expected_file_fingerprint: str | None = None
    expected_preferences: object | None = None
    introduce: bool = False


def preferences_command(context, command, _cancelled):
    from dataclasses import replace

    from parsetrail.core.preferences import PREFERENCE_SCOPES, Preferences, preferences_bytes

    if type(command) is not PreferencesCommand or type(command.introduce) is not bool:
        raise ProfileServiceError("preferences_command_invalid")
    if command.kind in {"snapshot", "introduction"}:
        if command.changes or command.introduce or command.expected_preferences is not None:
            raise ProfileServiceError("preferences_command_invalid")
        return context.snapshot
    allowed = {
        "allow_abbreviated_account_matching",
        "allow_assumed_posting_dates",
        "import_preview_mode",
        "show_original_for_new_accounts",
        "preparation_workers",
        "auto_post_loan_payments",
        "auto_record_statement_values",
        "full_startup_audit",
    }
    if command.kind == "import_options":
        if (
            type(command.expected_preferences) is not Preferences
            or command.expected_preferences != context.snapshot.preferences
        ):
            raise ValueError("import_options_changed")
        if set(command.changes) != {"auto_post_loan_payments", "auto_record_statement_values"}:
            raise ProfileServiceError("preferences_command_invalid")
    elif command.kind != "patch" or command.introduce or command.expected_preferences is not None:
        raise ProfileServiceError("preferences_command_invalid")
    if not command.changes or set(command.changes) - allowed:
        raise ProfileServiceError("preferences_command_invalid")
    if sum(bool(set(command.changes) & fields) for fields in PREFERENCE_SCOPES.values()) > 1:
        raise ProfileServiceError("preferences_cross_scope_update")
    desired = replace(context.snapshot.preferences, **command.changes)
    if command.introduce:
        introduced = desired.import_intro_profiles
        desired = replace(
            desired,
            import_intro_profiles=(
                *tuple(value for value in introduced if value != context.introduction_identity),
                context.introduction_identity,
            )[-32:],
        )
    preferences_bytes(desired)
    return desired


READ_METHODS = frozenset(
    """
    profile_review_snapshot preview_profile_review_batch ordinary_change_snapshot preview_ordinary_changes
    evidence_authority_snapshot preview_evidence_authority evidence_authority_history
    prepare_transfer_resolutions preview_transfer_resolutions preview_transfer_resolution_changes transfer_resolution_decision_history
    financial_accounts active_financial_accounts effective_account_name
    category_accounts loan_setup_tasks loan_document_snapshot loan_review_snapshot
    loan_notice_history
    asset_events_snapshot asset_receipt_candidates asset_disposition_values search_asset_receipts preview_asset_event estimated_net_worth_snapshot
    loan_resolution_snapshot preview_loan_resolution loan_resolution_history loan_resolution_request_status
    preview_withdraw_loan_resolution preview_keep_loan_resolution
    loan_resolution_attention
    loan_payment_preview loan_history loan_actions loan_source_links
    origination_snapshot loan_setup_snapshot loan_setup_funding_snapshot
    preview_loan_setup_funding preview_loan_origination preview_loan_funding preview_loan_disbursement_expense
    source_interpretation_snapshot cash_activity_review_rows card_purchase_review_rows
    register_activity_review_rows preview_reviewed_ordinary_batch
    resolution_snapshot pending_transfer_snapshot pending_transfer_match_snapshot
    settlement_review_snapshot preview_reviewed_settlement transfer_review_snapshot
    source_overlap_inventory source_overlap_pair preview_source_overlap_batch
    source_overlap_history_row_ids journal_history_row_ids
    account_consolidation_snapshot account_consolidation_history account_members
    account_continuity_snapshot account_continuity_history account_continuity_aliases
    canonical_account_id account_numbers account_source_identities
    statement_summary_snapshot statement_coverage statement_journal_comparisons
    statement_reconciliation_checks reconciliation_snapshot reconciliation_history
    statement_source_reviews statement_source_review_history statement_source_review_snapshot
    opening_review_snapshot opening_review_basis earliest_source_openings
    opening_decision opening_decision_history account_anchor_snapshot source_dated_value_snapshot
    account_positions account_overview_snapshot account_history_snapshot account_activity_page account_comparison_snapshot
    account_closure_snapshot search_account_closure_evidence preview_account_closure
    financial_journal_summary reviewed_category_summary monthly_budget_summary
    reviewed_journal_export tangible_asset_values tangible_asset_value_history preview_tangible_asset_value
    category_budget_history category_budget_targets
    document_summaries source_ids source_account_bindings account_bindings current_account_bindings
    accountless_binding_review_snapshot binding_correction_snapshot binding_correction_history
    financial_account_scope_locked account_identity_lock institutions
    acquisition_snapshot asset_purchase_budget_history transaction_original_targets
    tag_snapshot preview_transaction_tags preview_tag_kind_move tagged_category_report
    review_presentation_snapshot
""".split()
)

WRITE_METHODS = frozenset(
    """
    post_profile_review_batch post_ordinary_changes post_transfer_resolutions post_transfer_resolution_changes resolve_transfer
    apply_evidence_authority refresh_evidence_authority
    withdraw_transfer_resolution withdraw_unresolved_transfer
    post_reviewed_ordinary_batch post_reviewed_cash_category post_reviewed_card_purchase
    post_reviewed_register_category correct_reviewed_cash_category correct_reviewed_card_purchase
    correct_reviewed_register_category withdraw_reviewed_interpretation repair_posted_repeat
    review_zero_amount withdraw_zero_amount_review set_pending_transfer withdraw_pending_transfer
    write_loan_notice_reviews
    confirm_asset_event withdraw_asset_event
    post_reviewed_loan_payment replace_reviewed_loan withdraw_reviewed_loan
    post_loan_resolution keep_loan_resolution withdraw_loan_resolution
    post_loan_origination withdraw_loan_origination post_loan_setup_funding withdraw_loan_setup_funding
    post_reviewed_settlement replace_reviewed_settlement post_reviewed_transfer_batch
    post_reviewed_transfer_selection post_reviewed_transfer record_transfer_pair_review
    withdraw_reviewed_transfer replace_reviewed_transfer post_unresolved_transfer
    record_source_overlap_review post_source_overlap_batch consolidate_accounts approve_account_continuity
    create_tangible_asset set_tangible_asset_value add_tangible_asset_value correct_tangible_asset_value
    withdraw_tangible_asset_value save_reconciliation_decision
    record_statement_source_review record_opening_source_review record_reviewed_dated_value
    record_reviewed_source_value withdraw_reviewed_dated_value record_account_lifecycle
    confirm_account_closure reopen_account_closure
    post_reviewed_opening correct_reviewed_opening withdraw_reviewed_opening post_reviewed_manual_opening
    add_financial_account update_financial_account add_category_account ensure_builtin_category
    rename_category_account set_category_budget_rate bind_source_account clear_source_account_binding
    assert_file_account clear_file_account_assertion assign_row_account assign_rows_account
    clear_row_account_assignment clear_row_account_assignments correct_reviewed_binding
    register_institution lock_pdf_import_account set_asset_purchase_budget_rate
    save_tag_kind save_transaction_tag apply_transaction_tags move_transaction_tag
    patch_review_presentation
""".split()
)


def _invoke(store, command, cancelled, allowed):
    if type(command) is not StoreCommand or command.method not in allowed:
        raise ProfileServiceError("profile_store_command_unavailable")
    method = getattr(store, command.method)
    kwargs = dict(command.kwargs)
    if "cancelled" in signature(method).parameters:
        kwargs["cancelled"] = cancelled
    return method(*command.args, **kwargs)


def read_store(store, command, cancelled):
    return _invoke(store, command, cancelled, READ_METHODS)


def write_store(store, command, cancelled):
    return _invoke(store, command, cancelled, WRITE_METHODS)


def write_compound(store, command, cancelled):
    if type(command) is CompoundCommand and command.name == "source_account_assignment_save":
        from parsetrail.core.account_continuity import continuity_aliases
        from parsetrail.core.account_matching import source_account_assignment_options
        from parsetrail.core.source_import import ImportCancelled
        from parsetrail.core.transactions import transaction_scope

        if set(command.kwargs) - {"workspace"} or len(command.args) != 6:
            raise ProfileServiceError("profile_compound_command_invalid")
        source, identity, form, account_id, catalog, authority = command.args
        with transaction_scope(store, write=True):
            if cancelled():
                raise ImportCancelled()
            if command.kwargs.get("workspace") is not None:
                from parsetrail.core.workspace import Workspace

                catalog = Workspace(**command.kwargs["workspace"]).catalog_cache.load_current()
            context = read_compound(store, CompoundCommand("source_facts", (source,)), cancelled)
            options = source_account_assignment_options(
                *context,
                identity,
                form,
                catalog=catalog,
                accounts=store.active_financial_accounts(),
                continuity_aliases=continuity_aliases(store),
            )
            selected = next((option for option in options if option.account_id == account_id), None)
            if selected is None or selected.continuity_authority != authority:
                raise ProfileServiceError("source_account_assignment_context_changed")
            result = store.bind_source_account(
                source, identity, form, account_id, continuity_authority=authority, catalog=catalog
            )
            if cancelled():
                raise ImportCancelled()
            return result
    if type(command) is CompoundCommand and command.name == "approve_account_continuity":
        from parsetrail.core.workspace import Workspace

        kwargs = dict(command.kwargs)
        workspace = kwargs.pop("workspace", None)
        catalog = Workspace(**workspace).catalog_cache.load_current() if workspace is not None else None
        return store.approve_account_continuity(*command.args, catalog=catalog, cancelled=cancelled, **kwargs)
    if type(command) is CompoundCommand and command.name == "account_setup_apply":
        from parsetrail.core.account_setup import apply_setup_import

        if command.kwargs or len(command.args) not in {2, 3}:
            raise ProfileServiceError("profile_compound_command_invalid")
        return apply_setup_import(
            store,
            command.args[0],
            skip_account_ids=command.args[1],
            confirm_continuities=command.args[2] if len(command.args) == 3 else False,
        )
    if type(command) is CompoundCommand and command.name == "catalog_install":
        from parsetrail.core.workspace import Workspace

        return Workspace(**command.kwargs).install_catalog_release_from_store(store, *command.args)
    if type(command) is CompoundCommand and command.name == "account_assignment_save":
        from parsetrail.core.batch_account_assignment import apply_account_assignments
        from parsetrail.core.workspace import Workspace

        plan, choices, new_accounts = command.args
        workspace = Workspace(**command.kwargs)
        result = apply_account_assignments(
            store,
            plan,
            choices,
            new_accounts=new_accounts,
            catalog_loader=workspace.catalog_cache.load_current,
            preferences_loader=workspace.preferences,
            cancelled=cancelled,
        )
        return result, store.institutions()
    if type(command) is CompoundCommand and command.name == "category_change" and len(command.args) == 1:
        child = command.args[0]
        if type(child) is not StoreCommand or child.method not in {
            "add_category_account",
            "ensure_builtin_category",
            "rename_category_account",
            "set_category_budget_rate",
        }:
            raise ProfileServiceError("profile_category_command_unavailable")
        write_store(store, child, cancelled)
        return store.category_accounts()
    raise ProfileServiceError("profile_compound_command_unavailable")


def read_compound(store, command, cancelled):
    if type(command) is not CompoundCommand:
        raise ProfileServiceError("profile_compound_command_unavailable")
    if command.name == "account_workspace_overview":
        from parsetrail.core.transactions import transaction_scope

        required = {"as_of", "start", "end"}
        if (
            len(command.args) != 1
            or required - command.kwargs.keys()
            or command.kwargs.keys() - required - {"point_budget"}
        ):
            raise ProfileServiceError("profile_compound_command_invalid")
        if cancelled():
            raise ProfileCommandCancelled("profile_account_workspace_cancelled")
        with transaction_scope(store):
            overview = store.account_overview_snapshot(command.args[0], as_of=command.kwargs["as_of"])
            if cancelled():
                raise ProfileCommandCancelled("profile_account_workspace_cancelled")
            history = store.account_history_snapshot(command.args[0], **command.kwargs, cancelled=cancelled)
            if cancelled():
                raise ProfileCommandCancelled("profile_account_workspace_cancelled")
            return overview, history
    if command.name == "account_setup_export":
        from parsetrail.core.account_setup import export_setup

        if command.args or command.kwargs:
            raise ProfileServiceError("profile_compound_command_invalid")
        return export_setup(store)
    if command.name == "account_setup_preview":
        from parsetrail.core.account_setup import preview_setup_import

        if len(command.args) != 1 or command.kwargs:
            raise ProfileServiceError("profile_compound_command_invalid")
        return preview_setup_import(store, command.args[0])
    if command.name == "source_ordinary_changes":
        from parsetrail.core.ordinary_changes import SourceOrdinaryChangeFrame
        from parsetrail.core.transactions import command_preferences

        if command.kwargs or len(command.args) != 2 or command.args[1] not in {"cash", "card", "register"}:
            raise ProfileServiceError("profile_compound_command_invalid")
        source, kind = command.args
        preferences = command_preferences(store.connection)
        source_review = store.source_interpretation_snapshot(
            source, kind=kind, preferences=preferences, cancelled=cancelled
        )
        changes = store.ordinary_change_snapshot(preferences=preferences, source_sha256=source, cancelled=cancelled)
        kinds = {item.row_id: item.kind for item in changes.rows}
        scope = "liability register" if kind == "register" else f"{kind} review"
        changes = replace(
            changes,
            capabilities=tuple(
                replace(
                    capability,
                    state="blocked",
                    can_classify=False,
                    can_return_to_review=False,
                    allowed_purposes=(),
                    reason=f"Outside supported {scope} scope",
                    owning_workflow=None,
                )
                if kinds[capability.row_id] != kind
                else capability
                for capability in changes.capabilities
            ),
        )
        return SourceOrdinaryChangeFrame(source_review, changes)
    if command.name == "source_facts":
        from dataclasses import replace as replace_facts_header

        from parsetrail.core.source_facts import (
            read_source_dispositions,
            read_source_facts,
            read_source_observations,
            read_source_sections,
            read_source_structured_account_claims,
        )

        source = command.args[0]
        header = read_source_facts(store.connection, source)
        if header.kind == "structured_export":
            header = replace_facts_header(
                header, structured_accounts=read_source_structured_account_claims(store.connection, source)
            )
        return (
            header,
            read_source_sections(store.connection, source),
            read_source_observations(store.connection, source),
            read_source_dispositions(store.connection, source),
        )
    if command.name == "source_binding_workspace":
        from parsetrail.core.account_continuity import continuity_aliases
        from parsetrail.core.account_matching import contextual_account_candidates
        from parsetrail.core.profile_store import BindingCorrectionTarget

        source = command.args[0]
        catalog = command.args[1] if len(command.args) > 1 else None
        context = read_compound(store, CompoundCommand("source_facts", (source,)), cancelled)
        bindings = store.source_account_bindings(source)
        accounts = store.active_financial_accounts()
        canonical = {a.id: store.canonical_account_id(a.id) for a in store.financial_accounts()}
        aliases = (contextual_account_candidates(store, catalog=catalog), continuity_aliases(store))
        posted = store.journal_history_row_ids(source)
        overlap = store.source_overlap_history_row_ids(source)
        blockers = tuple(
            (
                (b.source_identity, b.source_identity_form),
                store.binding_correction_snapshot(
                    BindingCorrectionTarget(source, "source", b.source_identity, b.source_identity_form),
                    destination_account_id=None,
                ).ordinary_blockers,
            )
            for b in bindings
        )
        return context, bindings, accounts, canonical, aliases, posted, overlap, blockers, store.institutions()
    if command.name == "accountless_binding_workspace":
        source = command.args[0]
        return (
            store.accountless_binding_review_snapshot(source),
            read_compound(store, CompoundCommand("source_facts", (source,)), cancelled),
            store.institutions(),
        )
    if command.name == "account_assignment_prepare":
        from parsetrail.core.batch_account_assignment import plan_account_assignments
        from parsetrail.core.institutions import catalog_institutions, merge_institutions
        from parsetrail.core.workspace import Workspace

        workspace = Workspace(**command.kwargs)
        catalog = workspace.catalog_cache.load_current()
        institutions = merge_institutions(store.institutions(), catalog_institutions(catalog) if catalog else ())
        plan = plan_account_assignments(
            store, catalog=catalog, preferences=workspace.preferences(), cancelled=cancelled
        )
        return plan, institutions
    if command.name == "transfer_workspace":
        plan = store.prepare_transfer_resolutions(**command.kwargs, cancelled=cancelled)
        names = {account.id: store.effective_account_name(account.id) for account in store.financial_accounts()}
        return plan, names
    if command.name == "account_names":
        return tuple((account, store.effective_account_name(account.id)) for account in store.financial_accounts())
    if command.name == "cash_accounts":
        from parsetrail.core.cash_movement import cash_account_labels

        financial = store.active_financial_accounts()
        return tuple(account for account in financial if account.kind == "asset"), cash_account_labels(financial)
    if command.name == "cash_movement":
        from parsetrail.core.cash_movement import cash_movement_from_store

        return cash_movement_from_store(store, *command.args, **command.kwargs, cancelled=cancelled)
    if command.name == "reviewed_entry_drilldown":
        from parsetrail.core.report_drilldown import reviewed_entry_drilldown_from_store

        result = reviewed_entry_drilldown_from_store(store, *command.args, **command.kwargs)
        return result, () if result.selected_inspection else store.document_summaries()
    if command.name == "source_suffix":
        from parsetrail.core.storage_ids import StorageIdentityError, digest_bytes

        if len(command.args) != 1:
            raise ProfileServiceError("source_identity_invalid")
        try:
            source = digest_bytes(command.args[0])
        except StorageIdentityError:
            raise ProfileServiceError("source_identity_invalid") from None
        row = store.connection.execute("SELECT suffix FROM Sources WHERE sha256=?", (source,)).fetchone()
        if row is None:
            raise ProfileServiceError("source_not_found")
        return row[0]
    if command.name == "transfer_review":
        from parsetrail.core.transfer_planning import (
            max_user_reason_length,
            pair_key,
            plan_transfers,
            select_transfer_plan,
        )

        preferences, gap, require_pending, prefix_length = command.args
        snapshot = store.transfer_review_snapshot(
            preferences=preferences, max_day_gap=gap, **({"require_pending_intents": True} if require_pending else {})
        )
        plan = plan_transfers(snapshot, cancelled=cancelled)
        note_limit = 200
        if plan.selectable_pairs:
            sample = select_transfer_plan(plan, (pair_key(plan.selectable_pairs[0]),))
            note_limit = max_user_reason_length(sample) - prefix_length - 2
        return snapshot, plan, note_limit
    if command.name == "transfer_replacements":
        event, preferences, gap = command.args
        return event, store.transfer_review_snapshot(preferences=preferences, max_day_gap=gap, replacing_event_id=event)
    if command.name == "select_transfer_plan":
        from parsetrail.core.transfer_planning import select_transfer_plan

        return select_transfer_plan(*command.args)
    if command.name == "read_set":
        return tuple(read_store(store, item, cancelled) for item in command.args)
    if command.name == "consolidation_accounts":
        selected = command.args[0]
        return store.active_financial_accounts(), store.canonical_account_id(selected) if selected is not None else None
    if command.name == "account_continuity_accounts":
        selected = command.args[0]
        return (
            store.active_financial_accounts(),
            store.canonical_account_id(selected) if selected is not None else None,
            store.account_continuity_history(),
            store.account_continuity_aliases(),
        )
    if command.name == "account_continuity_snapshot":
        from parsetrail.core.workspace import Workspace

        workspace = command.kwargs.get("workspace")
        catalog = Workspace(**workspace).catalog_cache.load_current() if workspace is not None else None
        return store.account_continuity_snapshot(*command.args, catalog=catalog, cancelled=cancelled)
    if command.name == "loan_disbursement_workspace":
        from parsetrail.core.clearing_allocations import capacities
        from parsetrail.core.storage_event_sides import read_origination_items

        source, _preferences = command.args
        items = read_origination_items(store.connection)
        linked = {
            row[0]
            for row in store.connection.execute(
                "SELECT e.key FROM TransferResolutionLinks v JOIN ResolutionEndpoints p ON p.id=v.outgoing_id "
                "JOIN LoanOriginationEvents e ON e.event_id=p.origination_event_id "
                "WHERE NOT EXISTS(SELECT 1 FROM TransferResolutionActions a WHERE a.link_id=v.link_id)"
            )
        }
        allocation_states = {
            item.endpoint_id: "allocated" if item.remaining_minor == 0 else "partially_allocated"
            for item in capacities(store)
            if item.allocated_minor
        }
        return (
            store.origination_snapshot(source_sha256=source, include_bank=False),
            store.active_financial_accounts(),
            store.category_accounts(),
            {
                item.id: "matched" if item.id in linked else allocation_states.get(item.id, item.status)
                for item in items
            },
        )
    if command.name == "origination_workspace":
        source, preferences = command.args
        accounts = tuple(
            a
            for a in store.active_financial_accounts()
            if a.kind in {"asset", "liability"}
            and (
                a.tracking_scope in {"account_total", "cash_component"}
                or a.kind == "liability"
                and a.tracking_scope == "principal_component"
            )
        )
        return (
            store.origination_snapshot(source_sha256=source),
            accounts,
            {item.id: item.status for item in store.resolution_snapshot(preferences=preferences).items},
        )
    if command.name == "settlement_workspace":
        selected, preferences = command.args
        snapshot = store.settlement_review_snapshot(preferences=preferences)
        event = next((item for item in snapshot.events if item.event_id == selected), None)
        if event is not None and event.status == "active" and not cancelled():
            snapshot = store.settlement_review_snapshot(preferences=preferences, replacing_event_id=event.event_id)
            event = next(item for item in snapshot.events if item.event_id == selected)
        return snapshot, event
    if command.name == "loan_workspace":
        from parsetrail.core.source_facts import read_source_facts

        selected, source, preferences = command.args
        snapshot = store.loan_review_snapshot(preferences, source_sha256=source)
        event = next(
            (
                item
                for item in snapshot.history
                if item.event_id == selected
                and (source is None or any(proof.source_sha256 == source for proof in item.manifest.components))
            ),
            None,
        )
        if event is not None and event.status == "active" and not cancelled():
            snapshot = store.loan_review_snapshot(preferences, source_sha256=source, replacing_event_id=event.event_id)
            event = next(item for item in snapshot.history if item.event_id == selected)
        resolution = store.resolution_snapshot(preferences=preferences)
        context = "All loan statements · principal-component scope"
        if source is not None:
            facts = read_source_facts(store.connection, source)
            start, end = facts.start, facts.end
            names = tuple(dict.fromkeys(row.account_name or "Account not assigned" for row in snapshot.components))
            context = " / ".join(names) + " · principal component · "
            context += f"{start.iso if start and start.iso else 'Unknown start'} to {end.iso if end and end.iso else 'unknown end'}"
        return snapshot, event, {item.id: item.status for item in resolution.items}, context
    if command.name == "loan_preview":
        preview = store.loan_payment_preview(*command.args, **command.kwargs)
        if preview.basis_sha256 != command.kwargs["expected_basis_sha256"]:
            raise ProfileServiceError("loan_changed_since_selection")
        return preview
    if command.name == "overlap_inventory":
        selected = command.args[0]
        inventory = store.source_overlap_inventory()
        direct = (
            store.source_overlap_pair(*selected)
            if selected is not None
            and not any((item.left.row_id, item.right.row_id) == selected for item in inventory.candidates)
            else None
        )
        if direct is not None and direct.basis_sha256 != inventory.basis_sha256:
            raise ProfileServiceError("source_overlap_inventory_changed")
        return inventory, direct, selected
    if command.name == "statement_coverage":
        from parsetrail.core.cash_movement import cash_account_labels

        reconciliation = store.reconciliation_snapshot()
        rows = store.statement_coverage()
        openings = store.earliest_source_openings()
        comparisons = store.statement_journal_comparisons()
        accounts = store.financial_accounts()
        active = store.active_financial_accounts()
        reviewed = frozenset(
            (account.id, review.source_sha256)
            for account in accounts
            for review in store.statement_source_reviews(account.id)
        )
        active_labels = cash_account_labels(active)
        labels = {account.id: active_labels[store.canonical_account_id(account.id)] for account in accounts}
        return rows, openings, comparisons, reconciliation, reviewed, len(active), labels
    if command.name == "overlap_repair_details":
        from parsetrail.core.preferences import Preferences

        pair = command.args[0]
        account = next(account for account in store.financial_accounts() if account.id == pair.left.account_id)
        kind = "cash" if account.kind == "asset" else "card"
        previews = []
        for source_row in (pair.left, pair.right):
            snapshot = store.source_interpretation_snapshot(
                source_row.source_sha256, kind=kind, preferences=Preferences() if kind == "card" else None
            )
            if snapshot.basis_sha256 != pair.basis_sha256:
                return None
            row = next(row for row in snapshot.rows if row.row_id == source_row.row_id)
            entry = next(entry for entry in snapshot.entries if entry.key == row.entry_key)
            previews.append((row, entry, snapshot.categories, account.kind))
        return tuple(previews)
    raise ProfileServiceError("profile_compound_command_unavailable")


def read_evidence(store, command, _cancelled):
    if type(command) is not StoreCommand or command.method != "load_import":
        raise ProfileServiceError("profile_evidence_command_unavailable")
    return store.load_import(*command.args, **command.kwargs)


def read_original(store, command, cancelled):
    if type(command) is not StoreCommand or command.method != "load_original":
        raise ProfileServiceError("profile_original_command_unavailable")
    return store.load_original(*command.args, cancelled=cancelled, **command.kwargs)


def command_operation(command, *, write=False):
    if type(command) is PreferencesCommand:
        if not write and command.kind in {"snapshot", "introduction"}:
            return "preferences.read"
        if write and command.kind in {"patch", "import_options"}:
            return "preferences.update"
        raise ProfileServiceError("preferences_command_invalid")
    if type(command) is StoreCommand:
        if command.method == "load_original" and not write:
            return "original.detail"
        if command.method == "load_import" and not write:
            return "evidence.detail"
        allowed = WRITE_METHODS if write else READ_METHODS
        if command.method not in allowed:
            raise ProfileServiceError("profile_store_command_unavailable")
        return "store.write" if write else "store.read"
    if type(command) is CompoundCommand and not write:
        return "compound.read"
    if (
        type(command) is CompoundCommand
        and write
        and command.name
        in {
            "category_change",
            "account_assignment_save",
            "source_account_assignment_save",
            "catalog_install",
            "account_setup_apply",
            "approve_account_continuity",
        }
    ):
        return "compound.write"
    if type(command) is ExternalCommand and command.name in EXTERNAL_METHODS:
        return "external"
    raise TypeError("profile_jobs_requires_structured_command")


def confirmed_receipt_id(command, value):
    """Identify only writes whose exact effects have an audited durable receipt."""
    if type(command) is not StoreCommand:
        return None
    if command.method in {"confirm_asset_event", "withdraw_asset_event"}:
        return "asset-event:" + value.request_digest
    if command.method in {"post_loan_resolution", "keep_loan_resolution", "withdraw_loan_resolution"}:
        from parsetrail.core.loan_resolution_types import LoanResolutionResult

        return value.request_id if type(value) is LoanResolutionResult else None
    if command.method in TAG_WRITE_METHODS:
        return command.kwargs.get("request_id")
    if command.method == "post_profile_review_batch":
        return "profile-review:" + command.args[0].request_sha256
    if command.method == "post_ordinary_changes":
        return "ordinary-change:" + command.args[0].request_sha256
    if command.method == "post_transfer_resolutions":
        return "resolution-review:" + command.args[0].preview_sha256
    if command.method == "post_transfer_resolution_changes":
        return "resolution-change:" + command.args[0].preview_sha256
    if command.method == "post_reviewed_ordinary_batch":
        import json

        from parsetrail.core.transaction_posting import ordinary_request_digest

        payload = json.loads(json.dumps(asdict(command.args[0]), sort_keys=True, default=str))
        return "ordinary-review:" + ordinary_request_digest(payload)
    if command.method in {
        "post_reviewed_cash_category",
        "post_reviewed_card_purchase",
        "post_reviewed_register_category",
    }:
        return "category-post:" + value
    if command.method in {
        "correct_reviewed_cash_category",
        "correct_reviewed_card_purchase",
        "correct_reviewed_register_category",
    }:
        return "category-correction:" + value
    return None


TAG_WRITE_METHODS = frozenset(
    {"save_tag_kind", "save_transaction_tag", "apply_transaction_tags", "move_transaction_tag"}
)


def confirmed_receipt_table(command):
    if type(command) is StoreCommand and command.method in {"confirm_asset_event", "withdraw_asset_event"}:
        return "AssetEventMutationReceipts"
    if type(command) is StoreCommand and command.method in {
        "post_loan_resolution",
        "keep_loan_resolution",
        "withdraw_loan_resolution",
    }:
        return "LoanResolutionReviews"
    if type(command) is StoreCommand and command.method == "post_transfer_resolution_changes":
        return "ResolutionChangeReceipts"
    return (
        "TagMutationReceipts"
        if type(command) is StoreCommand and command.method in TAG_WRITE_METHODS
        else "CompactPostingReceipts"
    )


def profile_operations():
    from parsetrail.core.profile_imports import profile_import_operations

    return {
        "preferences.read": ProfileOperation(preferences_command, preferences=True),
        "preferences.update": ProfileOperation(preferences_command, write=True, preferences=True),
        "store.read": ProfileOperation(read_store),
        "store.write": ProfileOperation(write_store, write=True, receipt_id=confirmed_receipt_id),
        "compound.read": ProfileOperation(read_compound),
        "compound.write": ProfileOperation(write_compound, write=True),
        "evidence.detail": ProfileOperation(read_evidence, evidence_access=True),
        "original.detail": ProfileOperation(read_original, evidence_access=True),
        **profile_import_operations(),
    }


EXTERNAL_METHODS = frozenset(
    {
        "export_journal",
        "export_estimated_net_worth",
        "export_tagged_category_report",
        "scan_folder",
        "discover_imports",
        "snapshot",
        "recover_original",
        "create_profile",
        "read_import_settings",
        "save_import_settings",
        "read_account_setup",
        "export_account_setup",
    }
)


def execute_external(command, cancelled):
    if type(command) is not ExternalCommand or command.name not in EXTERNAL_METHODS:
        raise ProfileServiceError("profile_external_command_unavailable")
    if cancelled():
        raise ProfileServiceError("profile_external_command_cancelled")
    if command.name == "export_tagged_category_report":
        from parsetrail.core.tag_report_export import export_tagged_category_report

        if len(command.args) != 2 or command.kwargs:
            raise ProfileServiceError("profile_external_command_invalid")
        return export_tagged_category_report(*command.args, cancelled=cancelled)
    if command.name == "read_account_setup":
        from parsetrail.core.account_setup_files import read_setup_file

        if len(command.args) != 1 or command.kwargs:
            raise ProfileServiceError("profile_external_command_invalid")
        return read_setup_file(command.args[0], cancelled=cancelled)
    if command.name == "export_account_setup":
        from parsetrail.core.account_setup_files import write_setup_file

        if len(command.args) != 2 or command.kwargs:
            raise ProfileServiceError("profile_external_command_invalid")
        return write_setup_file(*command.args, cancelled=cancelled)
    if command.name == "export_journal":
        from parsetrail.core.report_export import write_reviewed_journal_workbook

        report, destination = command.args
        return write_reviewed_journal_workbook(report, destination), len(report.entries)
    if command.name == "export_estimated_net_worth":
        from parsetrail.core.report_export import write_estimated_net_worth_workbook

        report, destination = command.args
        return write_estimated_net_worth_workbook(report, destination), len(report.rows)
    if command.name == "scan_folder":
        from parsetrail.core.workspace import folder_source_files

        return folder_source_files(*command.args, **command.kwargs)
    if command.name == "discover_imports":
        from parsetrail.core.managed_originals import discover_imports

        return discover_imports(*command.args, **command.kwargs, cancelled=cancelled)
    if command.name == "read_import_settings":
        from parsetrail.core.import_settings import load_import_settings

        return load_import_settings(*command.args)
    if command.name == "save_import_settings":
        from parsetrail.core.import_settings import save_import_settings

        return save_import_settings(*command.args, **command.kwargs)
    if command.name == "snapshot":
        from parsetrail.core.profile_store import ProfileStore

        return ProfileStore.snapshot_to(*command.args)
    if command.name == "create_profile":
        from pathlib import Path

        from parsetrail.core.profile_store import ProfileStore

        if len(command.args) != 1 or set(command.kwargs) - {"parents"}:
            raise ProfileServiceError("profile_create_command_invalid")
        parents = command.kwargs.get("parents", False)
        if type(parents) is not bool:
            raise ProfileServiceError("profile_create_command_invalid")
        destination = Path(command.args[0]).expanduser().resolve()
        if destination.exists():
            raise FileExistsError(destination)
        missing, created = [], []
        ancestor = destination.parent
        if parents:
            while not ancestor.exists():
                missing.append(ancestor)
                ancestor = ancestor.parent
        try:
            for directory in reversed(missing):
                try:
                    directory.mkdir()
                    created.append(directory)
                except FileExistsError:
                    if not directory.is_dir():
                        raise
            with ProfileStore.create(destination):
                pass
        except Exception:
            for directory in reversed(created):
                try:
                    directory.rmdir()  # Remove only our empty directories; never recurse.
                except OSError:
                    pass
            raise
        return destination
    if command.name == "recover_original":
        from parsetrail.core.workspace import Workspace

        workspace = Workspace(**command.kwargs)
        return workspace.recover_source_original(*command.args)
    raise ProfileServiceError("profile_external_command_unavailable")

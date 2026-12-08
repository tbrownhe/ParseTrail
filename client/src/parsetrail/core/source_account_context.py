"""Finite policy for institution-identifying source families.

A signed format declaration authenticates its rules, not the origin of an
arbitrary generic table. Only reviewed institution-identifying families can
supply document account context. User format selection never upgrades this.
"""

from __future__ import annotations

import hashlib
import json
import re

from parsetrail.core.account_products import AccountProductProfile, account_product
from parsetrail.core.data_catalog import CatalogAccountContext, VerifiedCatalog
from parsetrail.core.occu_products import retained_occu_product, retained_occu_product_from_facts
from parsetrail.core.parser_engine import ENGINE_VERSION, Definition, load_definition
from parsetrail.core.source_evidence import ActivityExportPayload, SourceEvidence, StructuredExportPayload
from parsetrail.core.wells_products import retained_wells_product, retained_wells_product_from_facts

_MOHELA_HEADERS = {
    "mohela_account_history_export": ("Date", "Description", "Principal", "Interest", "Fees", "Total"),
    "mohela_detailed_export": (
        "Date",
        "LoanName",
        "Description",
        "Principal",
        "Interest",
        "Fees",
        "Total",
        "UnpaidPrincipalBalanceValue",
    ),
}
_COMPONENT_COLUMNS = {"principal": "Principal", "interest": "Interest", "fees": "Fees"}

# These are client-reviewed family interpretations, independent of an account's
# authored name or a generic table's text. Multiple products stay multiple.
_FAMILY_PRODUCTS = {
    "chase_card_line_pilot": (("credit_card", "account_total"),),
    "happen_savings_line_pilot": (("savings", "account_total"),),
    "hsa_cash_line_pilot": (("hsa", "cash_component"),),
    "lendingclub_savings_line_pilot": (("savings", "account_total"),),
    "mohela_account_history_export": (("loan", "principal_component"),),
    "mohela_detailed_export": (("loan", "principal_component"),),
    "pdf_capitaloneauto_202402": (("loan", "principal_component"),),
    "pdf_citicc_201505": (("credit_card", "account_total"),),
    "pdf_citicc_202506": (("credit_card", "account_total"),),
    "pdf_citicc_202511": (("credit_card", "account_total"),),
    "pdf_fidelity401k_201810": (("investment", "account_total"),),
    "pdf_fidelityhsa_202001": (("hsa", "account_total"),),
    "pdf_lendingclublus_202506": (("savings", "account_total"),),
    "pdf_occubank_201409": (("checking", "account_total"), ("savings", "account_total")),
    "pdf_occucc_201904": (("credit_card", "account_total"),),
    "pdf_transamerica_202104": (("investment", "account_total"),),
    "pdf_usbankreicc_201405": (("credit_card", "account_total"),),
    "pdf_vanguard_202210": (("investment", "account_total"),),
    "pdf_wfbankper_202105": (("checking", "account_total"), ("savings", "account_total")),
    "pdf_wfloanper_202306": (("loan", "principal_component"),),
    "pdf_yamahafin_202306": (("loan", "account_total"),),
    "synchrony_amazon_store_card": (("credit_card", "account_total"),),
    "wells_business_table_pilot": (("checking", "account_total"), ("savings", "account_total")),
}


def _wells_printed_product(evidence: SourceEvidence) -> str | None:
    """Use an audited printed account title, never its filename or route alone."""
    found = retained_wells_product(evidence)
    return found[0].product_type if found is not None else None


def _identified_product(context, parser_id, printed_wells):
    if parser_id in {"wells_business_table_pilot", "pdf_wfbankper_202105"} and (
        context.institution_key,
        context.kind,
    ) == ("wellsfargo", "asset"):
        printed = printed_wells
        if printed is not None:
            # A conflicting catalog hint must not silently relabel the printed
            # account. Its institution/class remain context; product stays open.
            return context.model_copy(
                update={"product_type": printed if context.product_type in {None, printed} else None}
            )
    if context.product_type is not None:
        return context
    products = {product for product, _scope in _FAMILY_PRODUCTS.get(parser_id, ())}
    if len(products) == 1:
        product_type = next(iter(products))
        if account_product(product_type).kind == context.kind:
            return context.model_copy(update={"product_type": product_type})
    return context


def _reviewed_mohela_declaration(definition: Definition) -> bool:
    """Admit the reviewed family shape, without pinning a whole-file hash list."""
    header = _MOHELA_HEADERS.get(definition.parser_id)
    if header is None:
        return False
    detailed = definition.parser_id == "mohela_detailed_export"
    columns = {
        "date": "Date",
        "description": "Description",
        "total": "Total",
        **_COMPONENT_COLUMNS,
    }
    if detailed:
        columns.update(account="LoanName", balance="UnpaidPrincipalBalanceValue")
    actual_columns = {key: value for key, value in definition.columns.model_dump().items() if value is not None}
    return (
        definition.suffix == ".csv"
        and definition.kind == "activity_export"
        and set(definition.capabilities) == {"table_rows_v1", "components_v1"}
        and definition.header == header
        and actual_columns == columns
        and definition.date_format == "MM/DD/YYYY"
        and definition.date_role == "activity_date"
        and definition.money_format == "usd_symbol_2dp"
        and definition.first_header_cell == "after_last_gt"
        and definition.empty_trailing_column
        and definition.account_key == ("loan_id_dash_v1" if detailed else "unknown")
        and definition.unknown_balance_literals == (("Unavailable",) if detailed else ())
    )


def _csv_cell(field, *, row: int, column: int) -> bool:
    return (
        field.provenance == "observed"
        and field.raw is not None
        and len(field.locations) == 1
        and field.locations[0].kind == "csv_cell"
        and field.locations[0].row == row
        and field.locations[0].column == column
    )


def _reviewed_mohela_rows(rows, engine_version, extractor_version, definition):
    if not rows or engine_version != ENGINE_VERSION or not extractor_version.startswith("python-csv-"):
        return False
    columns = {name: index + 1 for index, name in enumerate(definition.header)}
    detailed = definition.parser_id == "mohela_detailed_export"
    for row in rows:
        if (
            row.row_role != "activity"
            or row.date_role != "activity_date"
            or len(row.fragments) != 1
            or row.fragments[0].channel != "table"
            or row.fragments[0].location.kind != "csv_row"
            or tuple(item.role for item in row.components) != ("principal", "interest", "fee")
        ):
            return False
        source_row = row.fragments[0].location.row
        if source_row < 2 or not _csv_cell(row.date, row=source_row, column=columns["Date"]):
            return False
        if not _csv_cell(row.amount, row=source_row, column=columns["Total"]):
            return False
        for component, name in zip(row.components, ("Principal", "Interest", "Fees"), strict=True):
            if component.amount.minor is None or not _csv_cell(component.amount, row=source_row, column=columns[name]):
                return False
        if sum(component.amount.minor for component in row.components) != row.amount.minor:
            return False
        if detailed:
            if row.source_account_form != "opaque" or re.fullmatch(r"[0-9]+-[0-9]+", row.source_account or "") is None:
                return False
        elif row.source_account is not None or row.source_account_form is not None:
            return False
    return True


def verified_source_account_context(
    evidence: SourceEvidence,
    catalog: VerifiedCatalog | None,
) -> CatalogAccountContext | None:
    """Return context only when the exact signed source family identifies it.

    Generic CSV headers cannot identify an institution, even if only one format
    parses or the user chose that format. PDF keeps its exact signed context;
    mandatory unique routing is enforced by the import boundary. XLSX is excluded.
    """
    payload = evidence.payload
    rows = payload.rows if isinstance(payload, ActivityExportPayload) else ()
    return _verified_context(
        evidence.parser_id,
        evidence.definition_revision,
        evidence.definition_sha256,
        evidence.engine_version,
        evidence.extractor_version,
        payload.kind,
        rows,
        _wells_printed_product(evidence),
        catalog,
    )


def verified_account_context_from_facts(facts, sections, rows, dispositions, catalog):
    printed = retained_wells_product_from_facts(facts, sections, dispositions)
    return _verified_context(
        facts.parser_id,
        facts.definition_revision,
        facts.definition_sha256,
        facts.engine_version,
        facts.extractor_version,
        facts.kind,
        rows,
        printed[0].product_type if printed is not None else None,
        catalog,
    )


def _verified_context(
    parser_id,
    definition_revision,
    definition_sha256,
    engine_version,
    extractor_version,
    kind,
    rows,
    printed_wells,
    catalog,
):
    if catalog is None:
        return None
    entries = tuple(
        item
        for item in catalog.definitions
        if item.identity.parser_id == parser_id
        and item.identity.revision == definition_revision
        and item.sha256 == definition_sha256
    )
    if len(entries) != 1 or entries[0].account_context is None:
        return None
    entry = entries[0]
    if hashlib.sha256(entry.content).hexdigest() != entry.sha256:
        return None
    try:
        raw = json.loads(entry.content)
    except (UnicodeError, ValueError, TypeError):
        return None
    if not isinstance(raw, dict) or (raw.get("parser_id"), raw.get("revision"), raw.get("suffix")) != (
        entry.identity.parser_id,
        entry.identity.revision,
        entry.identity.suffix,
    ):
        return None
    if entry.identity.suffix == ".pdf":
        return _identified_product(entry.account_context, parser_id, printed_wells)
    if entry.identity.suffix != ".csv" or (entry.account_context.institution_key, entry.account_context.kind) != (
        "mohela",
        "liability",
    ):
        return None
    try:
        definition, _digest = load_definition(entry.content)
    except (ValueError, TypeError):
        return None
    if not _reviewed_mohela_declaration(definition) or not (
        kind == "activity_export" and _reviewed_mohela_rows(rows, engine_version, extractor_version, definition)
    ):
        return None
    return _identified_product(entry.account_context, parser_id, printed_wells)


def source_account_product_type(evidence, catalog, source_identity, source_form):
    """Identify a product at the selected section, never another account's title."""
    if isinstance(evidence.payload, StructuredExportPayload):
        from parsetrail.core.structured_values import fact_product

        products = {
            product
            for fact in evidence.payload.facts
            if (fact.source_account, fact.source_account_form) == (source_identity, source_form)
            and (product := fact_product(fact))
        }
        return next(iter(products)) if len(products) == 1 else None
    context = verified_source_account_context(evidence, catalog)
    if context is None:
        return None
    if evidence.parser_id == "pdf_occubank_201409":
        printed = retained_occu_product(evidence, source_identity, source_form)
        if (
            printed is not None
            and (context.institution_key, context.kind) == ("occu", "asset")
            and context.product_type in {None, printed[0]}
        ):
            return printed[0]
        return None
    return context.product_type


def account_product_type_from_facts(facts, sections, rows, dispositions, catalog, identity, form):
    context = verified_account_context_from_facts(facts, sections, rows, dispositions, catalog)
    if context is None:
        return None
    if facts.parser_id == "pdf_occubank_201409":
        printed = retained_occu_product_from_facts(facts, sections, dispositions, identity, form)
        if (
            printed is not None
            and (context.institution_key, context.kind) == ("occu", "asset")
            and context.product_type in {None, printed[0]}
        ):
            return printed[0]
        return None
    return context.product_type


def source_account_profiles(evidence: SourceEvidence, catalog: VerifiedCatalog) -> tuple[AccountProductProfile, ...]:
    """Return compatible format associations without upgrading source provenance.

    Generic CSV compatibility never supplies an institution-identifying context.
    Its current interpretation is asset cash; a catalog label cannot turn that
    into supported credit-card or loan activity. Known component exports retain
    their reviewed liability/principal interpretation.
    """
    entries = tuple(
        item
        for item in catalog.definitions
        if item.identity.parser_id == evidence.parser_id
        and item.identity.revision == evidence.definition_revision
        and item.sha256 == evidence.definition_sha256
    )
    if len(entries) != 1:
        return ()
    entry = entries[0]
    if isinstance(evidence.payload, StructuredExportPayload):
        from parsetrail.core.structured_values import fact_product

        products = tuple(dict.fromkeys(product for fact in evidence.payload.facts if (product := fact_product(fact))))
        return tuple(AccountProductProfile(None, product, "account_total") for product in products)
    context = verified_source_account_context(evidence, catalog)
    if entry.account_profiles:
        profiles = entry.account_profiles
    else:
        pairs = _FAMILY_PRODUCTS.get(evidence.parser_id, ())
        # A renamed generic CSV must not inherit a reviewed lender's product.
        if isinstance(evidence.payload, ActivityExportPayload) and context is None:
            pairs = (
                ()
                if any(row.components for row in evidence.payload.rows)
                else (("checking", "account_total"), ("savings", "account_total"), ("cash", "account_total"))
            )
        institution = context.institution_key if context is not None else None
        profiles = tuple(AccountProductProfile(institution, product, scope) for product, scope in pairs)
    result = []
    for profile in profiles:
        if context is not None:
            if profile.institution_key not in {None, context.institution_key} or profile.kind != context.kind:
                continue
            if context.product_type is not None and profile.product_type != context.product_type:
                continue
            profile = AccountProductProfile(context.institution_key, profile.product_type, profile.tracking_scope)
        if isinstance(evidence.payload, ActivityExportPayload):
            supported_loan = (
                context is not None and context.kind == "liability" and evidence.parser_id in _MOHELA_HEADERS
            )
            if supported_loan:
                if profile.product_type != "loan" or profile.tracking_scope != "principal_component":
                    continue
            elif (
                any(row.components for row in evidence.payload.rows)
                or profile.kind != "asset"
                or profile.tracking_scope != "account_total"
            ):
                continue
        if profile not in result:
            result.append(profile)
    return tuple(result)

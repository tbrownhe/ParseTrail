"""Editable account drafts from exact saved evidence; no binding or posting policy."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from parsetrail.core.data_catalog import VerifiedCatalog
from parsetrail.core.institutions import institution_label
from parsetrail.core.loan_payments import LOAN_PARSERS
from parsetrail.core.occu_products import retained_occu_product, retained_occu_product_from_facts
from parsetrail.core.source_account_context import (
    account_product_type_from_facts,
    source_account_product_type,
    verified_account_context_from_facts,
    verified_source_account_context,
)
from parsetrail.core.source_evidence import (
    DateValue,
    MoneyValue,
    SourceEvidence,
    SourceLocation,
    StatementPayload,
    StructuredExportPayload,
    TextValue,
)
from parsetrail.core.wells_products import retained_wells_product, retained_wells_product_from_facts


@dataclass(frozen=True)
class AccountCreationDraft:
    """Editable metadata beside immutable document context, never book balances.

    Product labels remain unavailable when the saved evidence omits them.
    Source locations identify the selected section or first matching export row.
    """

    name: str = ""
    institution_key: str | None = None
    kind: Literal["asset", "liability"] | None = None
    tracking_scope: Literal["account_total", "principal_component", "cash_component"] | None = None
    full_account_number: str | None = None
    source_identity: str | None = None
    source_form: str | None = None
    verified_context: bool = False
    source_sha256: str | None = None
    source_locations: tuple[SourceLocation, ...] = ()
    product_label: TextValue | None = None
    period_start: DateValue | None = None
    period_end: DateValue | None = None
    opening_balance: MoneyValue | None = None
    closing_balance: MoneyValue | None = None
    product_type: str | None = None


def suggest_account_creation(
    evidence: SourceEvidence,
    *,
    catalog: VerifiedCatalog | None,
    source_identity: str | None = None,
    source_form: str | None = None,
) -> AccountCreationDraft:
    """Import/detail adapter for selected printed facts and signed context."""
    payload = evidence.payload
    if isinstance(payload, StructuredExportPayload):
        from parsetrail.core.source_fact_models import SourceStructuredAccountClaim
        from parsetrail.core.structured_values import fact_product

        grouped = {}
        for fact in payload.facts:
            key = fact.source_account, fact.source_account_form
            grouped.setdefault(key, []).append(fact)
        claims = []
        for (identity, form), facts in grouped.items():
            products = {product for fact in facts if (product := fact_product(fact))}
            currencies = {fact.currency for fact in facts}
            identity_field = next(
                (
                    field
                    for fact in facts
                    for field in fact.fields
                    if field.role in {"account_id", "plan_id", "plan_wrapper_id"}
                ),
                None,
            )
            claims.append(
                SourceStructuredAccountClaim(
                    evidence.source_sha256,
                    0,
                    identity,
                    form,
                    len(facts),
                    next(iter(currencies)) if len(currencies) == 1 else None,
                    next(iter(products)) if len(products) == 1 else None,
                    identity_field.locations if identity_field else (),
                )
            )
        return _structured_draft(
            evidence.source_sha256,
            payload.activity_start,
            payload.activity_end,
            tuple(claims),
            source_identity,
            source_form,
        )
    statement = isinstance(payload, StatementPayload)
    return _creation_draft(
        evidence.parser_id,
        evidence.source_sha256,
        payload.kind,
        payload.accounts if statement else (),
        tuple(row for section in payload.accounts for row in section.rows) if statement else payload.rows,
        payload.start if statement else payload.activity_start,
        payload.end if statement else payload.activity_end,
        verified_source_account_context(evidence, catalog),
        source_account_product_type(evidence, catalog, source_identity, source_form),
        retained_occu_product(evidence, source_identity, source_form),
        retained_wells_product(evidence),
        source_identity,
        source_form,
    )


def suggest_account_from_facts(
    facts,
    sections,
    rows,
    dispositions,
    *,
    catalog: VerifiedCatalog | None,
    source_identity: str | None = None,
    source_form: str | None = None,
    structured_accounts=None,
) -> AccountCreationDraft:
    """Normal account review uses admitted typed facts without archive access."""
    if facts.kind == "structured_export":
        return _structured_draft(
            facts.source_sha256,
            facts.start,
            facts.end,
            facts.structured_accounts if structured_accounts is None else structured_accounts,
            source_identity,
            source_form,
        )
    return _creation_draft(
        facts.parser_id,
        facts.source_sha256,
        facts.kind,
        sections,
        rows,
        facts.start,
        facts.end,
        verified_account_context_from_facts(facts, sections, rows, dispositions, catalog),
        account_product_type_from_facts(facts, sections, rows, dispositions, catalog, source_identity, source_form),
        retained_occu_product_from_facts(facts, sections, dispositions, source_identity, source_form),
        retained_wells_product_from_facts(facts, sections, dispositions),
        source_identity,
        source_form,
    )


def _structured_draft(source_sha256, start, end, claims, identity, form):
    from parsetrail.core.account_products import account_product

    selected = tuple(
        claim for claim in claims if (claim.source_identity, claim.source_identity_form) == (identity, form)
    )
    if len(selected) != 1:
        raise ValueError("selected_source_account_missing")
    claim = selected[0]
    product = account_product(claim.product_type) if claim.product_type else None
    return AccountCreationDraft(
        source_sha256=source_sha256,
        source_identity=identity,
        source_form=form,
        source_locations=claim.source_locations,
        period_start=start,
        period_end=end,
        product_type=claim.product_type,
        kind=product.kind if product else None,
        tracking_scope="account_total" if product else None,
        # Source ACCTID/plan wrappers never become managed bank-number proof.
        institution_key=None,
        full_account_number=None,
        verified_context=False,
    )


def _creation_draft(
    parser_id,
    source_sha256,
    kind,
    sections,
    rows,
    start,
    end,
    context,
    product_type,
    printed_occu,
    printed_wells,
    source_identity,
    source_form,
):
    scope = None
    section = None
    if source_identity is not None:
        if kind == "statement":
            sections = tuple(
                account
                for account in sections
                if (account.source_identity, account.source_identity_form) == (source_identity, source_form)
            )
            if not sections:
                raise ValueError("selected_source_account_missing")
            scopes = {account.balance_scope for account in sections}
            if len(scopes) == 1:
                scope = next(iter(scopes))
            if len(sections) == 1:
                section = sections[0]
        elif not any((row.source_account, row.source_account_form) == (source_identity, source_form) for row in rows):
            raise ValueError("selected_source_account_missing")
    elif kind == "statement" or not any(row.source_account is None for row in rows):
        raise ValueError("account_creation_requires_selected_identity")
    institution = context.institution_key if context is not None else None
    account_kind = context.kind if context is not None else None
    if kind == "activity_export" and context is not None and parser_id in LOAN_PARSERS and account_kind == "liability":
        scope = "principal_component"
    full_number = (
        source_identity
        if source_form == "full"
        and source_identity is not None
        and len(source_identity) <= 80
        and re.search(r"[*xX•●#…]", source_identity) is None
        else None
    )
    label = institution_label(institution) if institution is not None else ""
    # This is an editable label, never an identifier or matching key. Do not
    # concatenate digits separated by masking or other source characters.
    visible_runs = re.findall(r"[0-9]+", source_identity or "")
    visible_tail = visible_runs[-1][-4:] if visible_runs else ""
    product_label = None
    nickname_product = ""
    if institution == "occu" and product_type is not None:
        printed = printed_occu
        if printed is not None:
            _product, product_label = printed
            nickname_product = product_label.text.title()
    if institution == "wellsfargo":
        printed = printed_wells
        if printed is not None:
            product, product_label = printed
            nickname_product = product.nickname_label
        elif context.product_type == "loan":
            nickname_product = "Loan"
        if (
            parser_id == "pdf_wfloanper_202306"
            and source_form == "full"
            and re.fullmatch(r"[0-9]{14}", source_identity or "")
            and source_identity.endswith("0001")
        ):
            # This source family prints a shared trailing sub-identifier. The
            # preceding visible segment distinguishes display names only; full
            # identity remains untouched for matching and all persisted proof.
            visible_tail = source_identity[-8:-4]
    name = " ".join(
        part for part in (label or ("Account" if visible_tail else ""), nickname_product, visible_tail) if part
    )
    if section is not None:
        locations = section.identity_locations
    elif kind != "statement":
        locations = next(
            (
                tuple(fragment.location for fragment in row.fragments)
                for row in rows
                if (row.source_account, row.source_account_form) == (source_identity, source_form)
            ),
            (),
        )
    else:
        locations = ()
    return AccountCreationDraft(
        name=name[:200],
        institution_key=institution,
        kind=account_kind,
        tracking_scope=scope,
        full_account_number=full_number,
        source_identity=source_identity,
        source_form=source_form,
        verified_context=context is not None,
        source_sha256=source_sha256,
        source_locations=locations,
        product_label=product_label,
        period_start=start,
        period_end=end,
        opening_balance=section.opening if section is not None else None,
        closing_balance=section.closing if section is not None else None,
        product_type=product_type,
    )

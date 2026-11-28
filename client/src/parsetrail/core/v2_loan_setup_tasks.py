"""Discover outstanding borrowing decisions without posting or hiding blockers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from parsetrail.core.v2_account_consolidation import identity_map
from parsetrail.core.v2_financial_bindings import file_bindings, row_bindings, source_bindings


@dataclass(frozen=True)
class LoanSetupTask:
    task_id: str
    source_sha256: str
    account_id: str | None
    account_name: str
    kind: str
    status: str
    amount_minor: int | None
    statement_as_of: date | None
    evidenced_date: date | None
    blockers: tuple[str, ...]
    explanation: str


@dataclass(frozen=True)
class LoanSetupTaskGroup:
    account_id: str | None
    account_name: str
    tasks: tuple[LoanSetupTask, ...]


def tasks(store, source_sha256s=None):
    from parsetrail.core.v2_loan_setup import _receipts, discover
    from parsetrail.core.v2_origination import _source_proof, _source_proof_context, history
    from parsetrail.core.v2_profile_store import ProfileFormatError

    completed = {event.row_id for event in history(store) if event.status == "active"}
    consumed = store._active_consumed()
    result = []
    context = _source_proof_context(store)
    headers, observations, bindings, _accounts = context
    canonical = identity_map(store)
    names = dict(store.connection.execute("SELECT key,name FROM Accounts"))
    for row in observations.values():
        facts = headers[row.source_sha256]
        if (
            facts.parser_id != "pdf_capitaloneauto_202402"
            or (row.description.text or "").strip().casefold() != "amount financed"
            or row.row_id in completed
        ):
            continue
        account = bindings.get(row.row_id)
        blockers = []
        try:
            _source_proof(store, row.row_id, _context=context)
        except ProfileFormatError as exc:
            blockers.append(str(exc))
        if consumed.get(row.row_id, 0):
            blockers.append("origination_source_already_used")
        if account is None:
            blockers.insert(0, "loan_account_assignment_required")
        else:
            account = canonical.get(account, account)
        result.append(
            LoanSetupTask(
                "loan-origination:" + row.row_id,
                row.source_sha256,
                account,
                names.get(account, account) if account else "Account not assigned",
                "capital_origination",
                "blocked" if blockers else "ready",
                row.amount.minor,
                date.fromisoformat(facts.end.iso) if facts.kind == "statement" and facts.end.iso is not None else None,
                date.fromisoformat(row.date.iso) if row.date.iso else None,
                tuple(dict.fromkeys(blockers)),
                "Confirm the account before reviewing this borrowing."
                if account is None
                else "Existing evidence or account decisions need correction before this borrowing can post."
                if blockers
                else "Review the printed amount financed and choose its destination.",
            )
        )
    pending = tuple(row for row in discover(store) if row.status != "reviewed")
    receipts = _receipts(store) if any(row.status == "waiting_for_funding" for row in pending) else ()
    explanations = {
        "loan_setup_opening_already_established": "This account already has an opening. Review it before adding borrowing, so debt is not counted twice.",
        "loan_setup_borrowing_already_established": "This account already has reviewed borrowing. Inspect its history before adding another setup.",
        "loan_setup_first_statement_ambiguous": "More than one statement could establish the first-known balance. Inspect the source evidence before proceeding.",
    }
    for row in pending:
        ready = any(
            not receipt.blockers
            and receipt.movement.amount_minor == row.balance_minor
            and receipt.movement.posting_date <= row.balance_as_of
            for receipt in receipts
        )
        result.append(
            LoanSetupTask(
                row.setup_id,
                row.source_sha256,
                canonical.get(row.account_id, row.account_id),
                row.account_name,
                "funding_setup",
                "blocked" if row.blockers else "ready" if ready else "waiting_for_funding",
                row.balance_minor,
                date.fromisoformat(row.balance_as_of),
                None,
                row.blockers,
                " ".join(
                    explanations.get(blocker, "Review the source and account decisions before posting.")
                    for blocker in row.blockers
                )
                if row.blockers
                else "Choose a dated checking receipt to establish the accounting date."
                if ready
                else "Import the dated checking receipt when available. The statement date is not a borrowing date.",
            )
        )
    grouped = {}
    for task in result:
        # Unassigned sources are separate discoverable groups; no invented account.
        key = task.account_id if task.account_id is not None else "source:" + task.source_sha256
        grouped.setdefault(key, []).append(task)
    groups = tuple(
        LoanSetupTaskGroup(
            items[0].account_id,
            items[0].account_name,
            tuple(sorted(items, key=lambda item: (item.statement_as_of or date.min, item.task_id))),
        )
        for items in grouped.values()
    )
    if source_sha256s is not None:
        import re

        if type(source_sha256s) is not tuple or any(
            type(source) is not str or re.fullmatch(r"[0-9a-f]{64}", source) is None for source in source_sha256s
        ):
            raise ProfileFormatError("loan_setup_task_sources_invalid")
        selected = set(source_sha256s)
        # Read each complete current association family once, then apply the
        # requested source scope without one set of queries per statement.
        associated = (
            *((source, account) for source, _identity, _form, account in source_bindings(store.connection)),
            *file_bindings(store.connection),
            *((source, account) for source, _row, account in row_bindings(store.connection)),
        )
        accounts = {canonical.get(account, account) for source, account in associated if source in selected}
        groups = tuple(
            group
            for group in groups
            if group.account_id in accounts or any(task.source_sha256 in selected for task in group.tasks)
        )
    return tuple(
        sorted(
            groups, key=lambda group: (group.account_name.casefold(), group.account_id or "", group.tasks[0].task_id)
        )
    )

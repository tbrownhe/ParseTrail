"""Discover outstanding borrowing decisions without posting or hiding blockers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from parsetrail.core.source_evidence import StatementPayload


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
    from parsetrail.core.v2_origination import _source_proof, history
    from parsetrail.core.v2_profile_store import ProfileFormatError, _rows

    completed = {event.row_id for event in history(store) if event.status == "active"}
    consumed = store._active_consumed()
    result = []
    for (source,) in store.connection.execute(
        "SELECT e.source_sha256 FROM EvidenceSnapshots e JOIN Definitions d ON d.sha256=e.definition_sha256 "
        "WHERE json_extract(CAST(d.content AS TEXT),'$.parser_id')='pdf_capitaloneauto_202402' "
        "ORDER BY e.source_sha256"
    ):
        evidence = store.load_import(source).evidence
        bindings = {binding.row_id: binding.ledger_account_id for binding in store.account_bindings(source)}
        for row in _rows(evidence):
            if (row.description.text or "").strip().casefold() != "amount financed" or row.row_id in completed:
                continue
            account = bindings.get(row.row_id)
            blockers = []
            try:
                _source_proof(store, row.row_id)
            except ProfileFormatError as exc:
                blockers.append(str(exc))
            if consumed.get(row.row_id, 0):
                blockers.append("origination_source_already_used")
            if account is None:
                blockers.insert(0, "loan_account_assignment_required")
            else:
                account = store.canonical_account_id(account)
            result.append(
                LoanSetupTask(
                    "loan-origination:" + row.row_id,
                    source,
                    account,
                    store.effective_account_name(account) if account else "Account not assigned",
                    "capital_origination",
                    "blocked" if blockers else "ready",
                    row.amount.minor,
                    date.fromisoformat(evidence.payload.end.iso)
                    if isinstance(evidence.payload, StatementPayload)
                    else None,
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
                store.canonical_account_id(row.account_id),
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
        accounts = set()
        for source in selected:
            for (account,) in store.connection.execute(
                "SELECT ledger_account_id FROM SourceAccountBindings WHERE source_sha256=? "
                "UNION SELECT ledger_account_id FROM FileAccountAssertions WHERE source_sha256=? "
                "UNION SELECT a.ledger_account_id FROM RowAccountAssignments a JOIN SourceObservations o "
                "ON o.row_id=a.row_id WHERE o.source_sha256=?",
                (source, source, source),
            ):
                accounts.add(store.canonical_account_id(account))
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

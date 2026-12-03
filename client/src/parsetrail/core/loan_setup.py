"""Deferred borrowing setup: a printed position is not a disbursement event.

Pending setups are derived from durable, explicitly bound statement evidence.
Only an explicitly selected, dated, equal bank receipt establishes a posting.
The receipt is posted once through the ordinary transfer-leg machinery.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import date

from parsetrail.core.account_consolidation import identity_map
from parsetrail.core.ledger import JournalEntry, Posting, validate_entry
from parsetrail.core.loan_payments import CLEARING, digest
from parsetrail.core.preferences import Preferences
from parsetrail.core.resolution import canonical, error, now, reason_text
from parsetrail.core.settlements import TransferMovement
from parsetrail.core.source_facts import (
    read_source_dispositions,
    read_source_facts,
    read_source_headers,
    read_source_sections,
)
from parsetrail.core.storage_ids import digest_bytes, entity_ids
from parsetrail.core.transactions import require_transaction_start, transaction_scope
from parsetrail.core.transfer_batch import profile_identity


@dataclass(frozen=True)
class LoanSetupRow:
    setup_id: str
    source_sha256: str
    account_id: str
    account_name: str
    source_identity: str
    balance_minor: int
    balance_as_of: str
    accounting_date: date | None
    status: str
    blockers: tuple[str, ...]
    event_id: str | None = None
    event_version: str | None = None


@dataclass(frozen=True)
class FundingReceipt:
    movement: TransferMovement
    status: str
    blockers: tuple[str, ...]
    existing_event_id: str | None = None


@dataclass(frozen=True)
class LoanSetupSnapshot:
    rows: tuple[LoanSetupRow, ...]
    receipts: tuple[FundingReceipt, ...]
    basis_sha256: str
    profile_identity: str
    candidates_prepared: bool = True


@dataclass(frozen=True)
class LoanSetupFundingPreview:
    setup_id: str
    loan_source_sha256: str
    loan_account_id: str
    principal_minor: int
    bank_row_id: str
    bank_account_id: str
    accounting_date: date
    date_provenance: str
    entries: tuple[JournalEntry, ...]
    receipt_event_id: str | None
    reason: str
    basis_sha256: str
    profile_identity: str
    manifest: str
    preview_sha256: str


def funding_receipts_for_setup(snapshot: LoanSetupSnapshot, setup_id: str) -> tuple[FundingReceipt, ...]:
    """Small, exact-amount candidate list for one setup, retaining blockers.

    Selection is always explicit. Matching amount/date narrows the evidence to
    inspect; it does not establish that a receipt is this loan's funding.
    """
    if not snapshot.candidates_prepared:
        raise error("loan_setup_candidates_not_prepared")
    row = next((row for row in snapshot.rows if row.setup_id == setup_id), None)
    if row is None:
        return ()
    return tuple(
        receipt
        for receipt in snapshot.receipts
        if receipt.movement.amount_minor == row.balance_minor and receipt.movement.posting_date <= row.balance_as_of
    )


def _setup_id(source, identity, account, extraction):
    return "loan-setup:v2:" + digest([source, extraction, identity, account])


def _setup_proof_context(store, source=None):
    sources = source
    if sources is None:
        # Earliest-statement discovery still includes every bound Wells source,
        # including activity statements that cannot establish initial borrowing.
        sources = tuple(
            sha
            for (sha,) in store.connection.execute(
                "SELECT lower(hex(s.sha256)) FROM Sources s "
                "JOIN CurrentExtractions h ON h.source_id=s.id "
                "JOIN SourceExtractions x ON x.id=h.extraction_id "
                "WHERE x.parser_id='pdf_wfloanper_202306' ORDER BY s.sha256"
            )
        )
    headers = (
        read_source_headers(store.connection, _source_sha256s=sources)
        if source is None
        else (read_source_facts(store.connection, source),)
    )
    sections = {
        (section.source_sha256, section.source_identity): section
        for section in read_source_sections(store.connection, sources)
    }
    dispositions = {(item.source_sha256, item.code) for item in read_source_dispositions(store.connection, sources)}
    occupied = {
        section
        for (section,) in store.connection.execute(
            "SELECT DISTINCT 'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)) "
            "FROM SourceSections z JOIN SourceFactNodes n ON n.node_id=z.section_id JOIN SourceExtractions x ON x.id=z.extraction_id "
            "JOIN Sources s ON s.id=x.source_id JOIN CurrentExtractions h ON h.source_id=s.id AND h.extraction_id=x.id "
            "WHERE EXISTS(SELECT 1 FROM SourceObservations o WHERE o.section_id=z.section_id)"
        )
    }
    accounts = {
        account: (kind, role, scope)
        for account, kind, role, scope in store.connection.execute("SELECT key,kind,role,tracking_scope FROM Accounts")
    }
    selected_sources = {header.source_sha256 for header in headers}
    bindings = {
        (sha, identity, form): account
        for sha, identity, form, account in store._source_account_binding_rows()
        if sha in selected_sources
    }
    return {header.source_sha256: header for header in headers}, sections, dispositions, occupied, accounts, bindings


def _proof(store, source, identity, account, *, active=True, _context=None):
    headers, sections, dispositions, occupied, accounts, bindings = (
        _setup_proof_context(store, source) if _context is None else _context
    )
    facts = headers[source]
    section = sections.get((source, identity))
    if (
        facts.parser_id != "pdf_wfloanper_202306"
        or facts.kind != "statement"
        or section is None
        or section.source_identity_form != "full"
        or len(identity) != 14
        or not identity.isascii()
        or not identity.isdigit()
        or section.balance_scope != "principal_component"
        or section.section_id in occupied
        or facts.start.iso is not None
        or facts.end.provenance != "observed"
        or section.opening is None
        or section.closing is None
        or section.opening.provenance != "observed"
        or section.closing.provenance != "observed"
        or section.opening.minor != section.closing.minor
        or type(section.closing.minor) is not int
        or section.closing.minor >= 0
        or not facts.independent_balance_verified
        or (source, "wells_loan_empty_register") not in dispositions
        or accounts.get(account) != ("liability", "financial", "principal_component")
    ):
        raise error("loan_setup_source_unsupported")
    if active and bindings.get((source, identity, "full")) != account:
        raise error("loan_setup_binding_changed")
    return {
        "source_sha256": source,
        "source_identity": identity,
        "account_id": account,
        "evidence_sha256": facts.evidence_sha256,
        "section_id": section.section_id,
        "principal_minor": -section.closing.minor,
        "balance_as_of": facts.end.iso,
    }


def discover(store):
    """One earliest-source pass; no per-document snapshots or journal writes."""
    from parsetrail.core.storage_event_sides import read_origination_summaries

    events = store._read_snapshot_cached(
        "typed_origination_summaries", lambda: read_origination_summaries(store.connection)
    )
    candidates, earliest = [], {}
    context = _setup_proof_context(store)
    headers, _sections, _dispositions, _occupied, _accounts, bindings = context
    canonical = identity_map(store)
    names = dict(store.connection.execute("SELECT key,name FROM Accounts"))
    for (source, identity, _form), account in bindings.items():
        facts = headers[source]
        if facts.parser_id != "pdf_wfloanper_202306" or facts.kind != "statement":
            continue
        canonical_account = canonical.get(account, account)
        day = facts.end.iso
        if day is None:
            raise error("loan_setup_statement_endpoint_unavailable")
        earliest[canonical_account] = min(earliest.get(canonical_account, day), day)
        try:
            proof = _proof(store, source, identity, account, _context=context)
        except Exception as exc:
            from parsetrail.core.profile_store import ProfileFormatError

            if not isinstance(exc, ProfileFormatError):
                raise
            continue
        candidates.append(proof)
    # A subsequently imported earlier statement may change the pending setup
    # candidate. It cannot hide a confirmed event's source or correction entry.
    reviewed_sources = {
        canonical.get(event.account_id, event.account_id): event.source_sha256
        for event in events
        if event.status == "active" and event.mode == "bank_funding"
    }
    first = [
        p
        for p in candidates
        if (
            p["source_sha256"] == reviewed_sources[canonical.get(p["account_id"], p["account_id"])]
            if canonical.get(p["account_id"], p["account_id"]) in reviewed_sources
            else p["balance_as_of"] == earliest[canonical.get(p["account_id"], p["account_id"])]
        )
    ]
    counts = {}
    for proof in first:
        account = canonical.get(proof["account_id"], proof["account_id"])
        counts[account] = counts.get(account, 0) + 1
    result = []
    for proof in first:
        account = proof["account_id"]
        canonical_account = canonical.get(account, account)
        active = [
            e for e in events if e.status == "active" and canonical.get(e.account_id, e.account_id) == canonical_account
        ]
        event = next(
            (e for e in active if e.mode == "bank_funding" and e.source_sha256 == proof["source_sha256"]), None
        )
        blockers = []
        opening = store.opening_decision(account)
        if event is None:
            if opening is not None and opening.state == "active":
                blockers.append("loan_setup_opening_already_established")
            if active:
                blockers.append("loan_setup_borrowing_already_established")
            if counts[canonical_account] != 1:
                blockers.append("loan_setup_first_statement_ambiguous")
        result.append(
            LoanSetupRow(
                _setup_id(proof["source_sha256"], proof["source_identity"], account, proof["evidence_sha256"]),
                proof["source_sha256"],
                account,
                names.get(canonical_account, account),
                proof["source_identity"],
                proof["principal_minor"],
                proof["balance_as_of"],
                event.effective_date if event else None,
                "reviewed" if event else "blocked" if blockers else "waiting_for_funding",
                tuple(blockers),
                event.event_id if event else None,
                event.version if event else None,
            )
        )
    return tuple(result)


def _receipts(store):
    from parsetrail.core.resolution import transfer_legs, validate_history
    from parsetrail.core.storage_event_sides import read_movements, read_origination_summaries

    items, links = validate_history(store)
    matched = {i for link in links if link.status == "active" for i in (link.outgoing_id, link.incoming_id)}
    events = store._read_snapshot_cached(
        "typed_origination_summaries", lambda: read_origination_summaries(store.connection)
    )
    used = {e.row_id for e in events if e.status == "active" and e.mode == "bank_funding"}
    movements = read_movements(store.connection, "UnresolvedTransferLegs")
    movements_by_key = {
        key: movements[event]
        for event, key in store.connection.execute("SELECT event_id,key FROM UnresolvedTransferLegs")
    }
    result = {}
    for movement in store._transfer_movements(Preferences(allow_assumed_posting_dates=True), _resolution=True):
        if movement.account_kind != "asset" or movement.amount_minor <= 0:
            continue
        blockers = () if movement.date_provenance in {"observed", "derived"} else ("loan_setup_receipt_date_unproven",)
        result[movement.row_id] = FundingReceipt(movement, "blocked" if blockers else "unposted", blockers)
    for item in transfer_legs(store):
        if item.status == "withdrawn" or item.direction != "incoming":
            continue
        movement = movements_by_key[item.id]
        if movement.account_kind != "asset":
            continue
        blockers = []
        if item.id in matched:
            blockers.append("loan_setup_receipt_already_matched")
        if movement.row_id in used:
            blockers.append("loan_setup_receipt_already_used")
        if movement.date_provenance not in {"observed", "derived"}:
            blockers.append("loan_setup_receipt_date_unproven")
        result[movement.row_id] = FundingReceipt(
            movement, "blocked" if blockers else "unmatched_transfer", tuple(blockers), item.id
        )
    return tuple(result.values())


def snapshot(store, source_sha256=None, *, include_receipts=True, _basis_sha256=None):
    # Discovery and receipt enumeration share admitted typed endpoint summaries
    # only within this caller's unchanged transaction. Original bytes and cold
    # proof models are not needed to prepare this workspace.
    with store._verified_source_operation(retained_sources=frozenset()):
        return _snapshot(store, source_sha256, include_receipts=include_receipts, _basis_sha256=_basis_sha256)


def _snapshot(store, source_sha256=None, *, include_receipts=True, _basis_sha256=None):
    from dataclasses import replace

    rows = discover(store)
    receipts = _receipts(store) if include_receipts else ()
    rows = tuple(
        replace(row, status="ready")
        if row.status == "waiting_for_funding"
        and any(
            not receipt.blockers
            and receipt.movement.amount_minor == row.balance_minor
            and receipt.movement.posting_date <= row.balance_as_of
            for receipt in receipts
        )
        else row
        for row in rows
        if source_sha256 is None or row.source_sha256 == source_sha256
    )
    return LoanSetupSnapshot(
        rows,
        receipts,
        store._source_overlap_basis() if _basis_sha256 is None else _basis_sha256,
        profile_identity(store),
        include_receipts,
    )


def entries(data, event_id, reason):
    return (
        JournalEntry(
            event_id + ":financing",
            event_id,
            date.fromisoformat(data["bank"]["posting_date"]),
            "Reviewed borrowing from dated funding evidence",
            (
                Posting(data["proof"]["account_id"], -data["proof"]["principal_minor"]),
                Posting(CLEARING, data["proof"]["principal_minor"]),
            ),
            origin="manual",
            reviewed=True,
            reason=reason,
        ),
    )


def build_preview(store, setup_id, bank_row_id, *, expected_basis_sha256, reason):
    reason = reason_text(reason)
    store._require_source_interpretation_basis(expected_basis_sha256, required=True)
    current = snapshot(store)
    row = next((r for r in current.rows if r.setup_id == setup_id), None)
    if row is None:
        raise error("loan_setup_unavailable")
    if row.status == "reviewed":
        raise error("loan_setup_borrowing_already_established")
    if row.blockers:
        raise error(row.blockers[0])
    receipt = next((r for r in current.receipts if r.movement.row_id == bank_row_id), None)
    if receipt is None:
        raise error("loan_setup_receipt_unavailable_or_unsupported")
    if receipt.blockers:
        raise error(receipt.blockers[0])
    bank = receipt.movement
    if bank.amount_minor != row.balance_minor:
        raise error("loan_setup_receipt_principal_mismatch")
    if bank.posting_date > row.balance_as_of:
        raise error("loan_setup_receipt_after_statement_balance")
    if not _bank_binding_current(store, bank):
        raise error("loan_setup_receipt_binding_changed")
    proof = _proof(store, row.source_sha256, row.source_identity, row.account_id)
    data = {"mode": "bank_funding", "proof": proof, "bank": asdict(bank), "receipt_event_id": receipt.existing_event_id}
    manifest = canonical(data)
    event_id = "review:origination:" + digest([manifest, expected_basis_sha256, reason])

    journal = entries(data, event_id, reason)
    accounts = store._loan_accounts(interest=False, materialize=False)
    for entry in journal:
        validate_entry(entry, accounts, {}, {})
    identity = profile_identity(store)
    return LoanSetupFundingPreview(
        row.setup_id,
        row.source_sha256,
        row.account_id,
        row.balance_minor,
        bank.row_id,
        bank.account_id,
        date.fromisoformat(bank.posting_date),
        bank.date_provenance,
        journal,
        receipt.existing_event_id,
        reason,
        expected_basis_sha256,
        identity,
        manifest,
        digest([manifest, expected_basis_sha256, reason, identity]),
    )


def validate_saved(store, saved, *, active, receipt_legs, _context=None):
    """Validate the new codec within the existing immutable origination history."""
    from parsetrail.core.origination import OriginationEvent
    from parsetrail.core.profile_store import _journal_payload

    event_id, row_id, source, account, destination, bank_row, manifest, versions, reason, basis, version, created = (
        saved
    )
    data = json.loads(manifest)
    if set(data) != {"mode", "proof", "bank", "receipt_event_id"} or data["mode"] != "bank_funding":
        raise ValueError
    proof = _proof(store, source, data["proof"]["source_identity"], account, active=active, _context=_context)
    bank = TransferMovement(**data["bank"])
    store._validate_transfer_movements_source((bank,), _resolution=True)
    if (
        data["proof"] != proof
        or canonical(data) != manifest
        or bank.row_id != row_id
        or bank_row != row_id
        or destination != bank.account_id
        or bank.account_kind != "asset"
        or bank.amount_minor != proof["principal_minor"]
        or bank.date_provenance not in {"observed", "derived"}
        or not bank.date_allowed
        or bank.posting_date > proof["balance_as_of"]
        or reason != reason_text(reason)
        or event_id != "review:origination:" + digest([manifest, basis, reason])
        or version != digest([*saved[:-2], created])
    ):
        raise ValueError
    if active and not _bank_binding_current(store, bank):
        raise ValueError
    from parsetrail.core.journal_reads import journal_index

    journal = entries(data, event_id, reason)
    if versions != json.dumps([[e.key, digest(_journal_payload(e))] for e in journal], separators=(",", ":")):
        raise ValueError
    inactive = store._inactive_journal_keys()
    for entry in journal:
        validate_entry(entry, store._ledger_accounts(), {}, {})
        if (
            journal_index(store).entries.get(entry.key) != entry
            or (entry.key in inactive) == active
            or store.connection.execute(
                "SELECT 1 FROM JournalAllocations a JOIN JournalEntries j ON j.entry_id=a.entry_id WHERE j.key=?",
                (entry.key,),
            ).fetchone()
        ):
            raise ValueError
    # The actual receipt leg has its own independent source allocation and history.
    receipt_id = data["receipt_event_id"] or "review:unresolved:" + digest([canonical(data["bank"]), basis, reason])
    from parsetrail.core.storage_event_sides import read_movements

    leg = store.connection.execute("SELECT event_id FROM UnresolvedTransferLegs WHERE key=?", (receipt_id,)).fetchone()
    if (
        leg is None
        or asdict(read_movements(store.connection, "UnresolvedTransferLegs", (leg[0],))[leg[0]]) != data["bank"]
    ):
        raise ValueError
    receipt = next((item for item in receipt_legs if item.id == receipt_id), None)
    if receipt is None or (active and receipt.status == "withdrawn"):
        raise ValueError
    return OriginationEvent(
        event_id,
        row_id,
        source,
        account,
        destination,
        None,
        None,
        proof["principal_minor"],
        tuple(e.key for e in journal),
        reason,
        version,
        "active" if active else "withdrawn",
        row_id,
        "bank_funding",
        date.fromisoformat(bank.posting_date),
        bank.date_provenance,
    )


def post(store, preview):
    from parsetrail.core.origination import _insert_event_record, history
    from parsetrail.core.profile_store import _journal_payload
    from parsetrail.core.resolution import (
        insert_leg,
        insert_link,
        links,
        loan_items,
        origination_items,
        transfer_legs,
    )

    if type(preview) is not LoanSetupFundingPreview:
        raise error("loan_setup_preview_invalid")
    if preview.profile_identity != profile_identity(store):
        raise error("loan_setup_profile_changed")
    if preview.preview_sha256 != digest(
        [preview.manifest, preview.basis_sha256, preview.reason, preview.profile_identity]
    ):
        raise error("loan_setup_preview_invalid")
    try:
        data = json.loads(preview.manifest)
        event_id = "review:origination:" + digest([preview.manifest, preview.basis_sha256, preview.reason])
        _validate_preview_fields(preview, data, event_id)
    except (KeyError, TypeError, ValueError, AttributeError):
        raise error("loan_setup_preview_invalid") from None
    store._require_writable()
    require_transaction_start(store, "loan_setup_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        existing = next((e for e in history(store) if e.event_id == event_id), None)
        if existing:
            if existing.status != "active":
                raise error("origination_event_retired")
            # Field equality is checked even on idempotent retries.
            return existing
        fresh = build_preview(
            store,
            preview.setup_id,
            preview.bank_row_id,
            expected_basis_sha256=preview.basis_sha256,
            reason=preview.reason,
        )
        if fresh != preview:
            raise error("loan_setup_preview_changed")
        data = json.loads(preview.manifest)
        bank = TransferMovement(**data["bank"])
        receipt_id = preview.receipt_event_id or insert_leg(
            store, bank, reason=preview.reason, basis=preview.basis_sha256
        )
        store._ensure_transfer_clearing()
        created = now(store)
        for entry in preview.entries:
            store._insert_source_journal(entry)
        versions = json.dumps([[e.key, digest(_journal_payload(e))] for e in preview.entries], separators=(",", ":"))
        values = (
            event_id,
            bank.row_id,
            preview.loan_source_sha256,
            preview.loan_account_id,
            bank.account_id,
            bank.row_id,
            preview.manifest,
            versions,
            preview.reason,
            preview.basis_sha256,
        )
        _insert_event_record(store, values, created)
        items = transfer_legs(store) + loan_items(store) + origination_items(store)
        outgoing = next(i for i in items if i.id == event_id)
        incoming = next(i for i in items if i.id == receipt_id)
        insert_link(
            store,
            event_id,
            receipt_id,
            outgoing.version,
            incoming.version,
            basis=preview.basis_sha256,
            reason=preview.reason,
        )
        links(store, items)
        result = next(e for e in history(store) if e.event_id == event_id)
        return result


def _validate_preview_fields(preview, data, event_id):
    bank, proof = data["bank"], data["proof"]
    if (
        type(preview.principal_minor) is not int
        or type(preview.accounting_date) is not date
        or preview.setup_id
        != _setup_id(proof["source_sha256"], proof["source_identity"], proof["account_id"], proof["evidence_sha256"])
        or preview.loan_source_sha256 != proof["source_sha256"]
        or preview.loan_account_id != proof["account_id"]
        or preview.principal_minor != proof["principal_minor"]
        or preview.bank_row_id != bank["row_id"]
        or preview.bank_account_id != bank["account_id"]
        or preview.accounting_date != date.fromisoformat(bank["posting_date"])
        or preview.date_provenance != bank["date_provenance"]
        or preview.receipt_event_id != data["receipt_event_id"]
        or preview.entries != entries(data, event_id, preview.reason)
    ):
        raise error("loan_setup_preview_invalid")


def _bank_binding_current(store, bank):
    return (
        next((b.ledger_account_id for b in store.account_bindings(bank.source_sha256) if b.row_id == bank.row_id), None)
        == bank.account_id
    )


def withdraw(store, event_id, *, expected_version, reason):
    """Correct the whole confirmed setup while respecting an existing receipt.

    An independently posted receipt belongs to the bank review workflow. A receipt
    leg created with this setup belongs to this operation and is retired with it.
    Independently changed links require explicit correction rather than silent loss.
    """
    from parsetrail.core.journal_reads import journal_index
    from parsetrail.core.origination import history
    from parsetrail.core.resolution import validate_history

    reason = reason_text(reason)
    store._require_writable()
    require_transaction_start(store, "loan_setup_requires_committed_snapshot")
    with transaction_scope(store, write=True):
        try:
            event = next((e for e in history(store) if e.event_id == event_id), None)
            if event is None or event.mode != "bank_funding" or event.version != expected_version:
                raise error("origination_event_changed")
            prior = store.connection.execute(
                "SELECT a.reason FROM LoanOriginationActions a JOIN LoanOriginationEvents e ON e.event_id=a.event_id "
                "WHERE e.key=?",
                (event_id,),
            ).fetchone()
            if prior:
                if prior != (reason,):
                    raise error("origination_event_changed")
                return
            manifest, request_basis = store.connection.execute(
                "SELECT manifest,request_basis FROM LoanOriginationEvents WHERE key=?", (event_id,)
            ).fetchone()
            data = json.loads(manifest)
            from parsetrail.core.clearing_allocations import require_unallocated

            require_unallocated(store, event_id)
            receipt_id = data["receipt_event_id"] or "review:unresolved:" + digest(
                [canonical(data["bank"]), request_basis, event.reason]
            )
            require_unallocated(store, receipt_id)
            items, saved_links = validate_history(store)
            receipt = next(i for i in items if i.id == receipt_id)
            original_link_id = "resolution:" + digest(
                [
                    event_id,
                    receipt_id,
                    event.version,
                    receipt.version,
                    request_basis,
                    event.reason,
                ]
            )
            active_links = [link for link in saved_links if link.status == "active"]
            if any(
                event_id in (link.outgoing_id, link.incoming_id) and link.link_id != original_link_id
                for link in active_links
            ):
                raise error("loan_setup_borrowing_link_changed_unlink_before_correction")
            owned_receipt = data["receipt_event_id"] is None
            if owned_receipt and any(
                receipt_id in (link.outgoing_id, link.incoming_id) and link.link_id != original_link_id
                for link in active_links
            ):
                raise error("loan_setup_owned_receipt_link_changed_unlink_before_correction")
            basis = store._source_overlap_basis()
            created = now(store)
            original_link = next((link for link in active_links if link.link_id == original_link_id), None)
            if original_link:
                number = store.connection.execute(
                    "SELECT COALESCE(MAX(action_id),0)+1 FROM TransferResolutionActions"
                ).fetchone()[0]
                values = (number, original_link.link_id, original_link.version, reason)
                store.connection.execute(
                    "INSERT INTO TransferResolutionActions VALUES (?,?,?,?,?,?)",
                    (
                        number,
                        entity_ids(store.connection, "transfer_resolution", (original_link.link_id,))[
                            original_link.link_id
                        ],
                        original_link.version,
                        reason,
                        digest_bytes(digest([*values, created])),
                        created,
                    ),
                )
            store._origination_mutating = True
            for key in event.entry_keys:
                entry = journal_index(store).entries[key]
                store._retire_journal_entry(entry, reason=reason)
            if owned_receipt and receipt.status != "withdrawn":
                for key in receipt.entry_keys:
                    entry = journal_index(store).entries[key]
                    store._retire_journal_entry(entry, reason=reason)
                number = store.connection.execute(
                    "SELECT COALESCE(MAX(action_id),0)+1 FROM UnresolvedTransferActions"
                ).fetchone()[0]
                values = (number, receipt_id, receipt.version, reason, basis)
                store.connection.execute(
                    "INSERT INTO UnresolvedTransferActions VALUES (?,?,?,?,?,?,?)",
                    (
                        number,
                        entity_ids(store.connection, "unresolved_transfer", (receipt_id,))[receipt_id],
                        receipt.version,
                        reason,
                        basis,
                        digest_bytes(digest([*values, created])),
                        created,
                    ),
                )
            number = store.connection.execute(
                "SELECT COALESCE(MAX(action_id),0)+1 FROM LoanOriginationActions"
            ).fetchone()[0]
            values = (number, event_id, expected_version, reason, basis)
            store.connection.execute(
                "INSERT INTO LoanOriginationActions VALUES (?,?,?,?,?,?,?)",
                (
                    number,
                    entity_ids(store.connection, "origination", (event_id,))[event_id],
                    expected_version,
                    reason,
                    basis,
                    digest_bytes(digest([*values, created])),
                    created,
                ),
            )
            store._origination_mutating = False
            validate_history(store)
            store._validate_common_journal_read()
        finally:
            store._origination_mutating = False

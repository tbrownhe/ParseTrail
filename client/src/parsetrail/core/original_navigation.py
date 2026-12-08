"""Bounded, read-only navigation from retained identities to original locations.

This projection grants neither evidence admission nor financial write authority.
It never opens originals, definitions, manifests, or complete extraction graphs.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from typing import TypeAlias

from pydantic import TypeAdapter, ValidationError

from parsetrail.core.evidence_reference import (
    ExtractionNodeRef,
    decode_source_allocation,
    encode_source_allocation,
)
from parsetrail.core.extraction_storage import FIELD_CODES, decode_location
from parsetrail.core.source_evidence import SourceLocation
from parsetrail.core.storage_ids import digest_bytes
from parsetrail.core.transactions import transaction_scope

MAX_REQUESTS = 128
MAX_TARGETS = 1024
_LOCATION = TypeAdapter(SourceLocation)


class OriginalNavigationError(ValueError):
    """Redacted invalid request, resource limit, or cancelled read."""


@dataclass(frozen=True, slots=True)
class OriginalRowRequest:
    row_id: str
    source_sha256: str | None = None
    context: str = ""


@dataclass(frozen=True, slots=True)
class OriginalNodeRequest:
    reference: ExtractionNodeRef
    context: str = ""


@dataclass(frozen=True, slots=True)
class OriginalJournalRequest:
    entry_id: str
    context: str = ""


@dataclass(frozen=True, slots=True)
class OriginalDocumentRequest:
    source_sha256: str
    context: str = ""


OriginalRequest: TypeAlias = OriginalRowRequest | OriginalNodeRequest | OriginalJournalRequest | OriginalDocumentRequest


@dataclass(frozen=True, slots=True)
class OriginalTarget:
    source_sha256: str
    suffix: str
    location: SourceLocation | None = None
    row_id: str | None = None
    context: str = ""
    printed_date: str | None = None
    printed_description: str | None = None
    printed_amount_minor: int | None = None
    qualifications: tuple[str, ...] = ()
    primary_location: SourceLocation | None = None
    whole_document: bool = False


@dataclass(frozen=True, slots=True)
class OriginalResolution:
    profile_id: str
    targets: tuple[OriginalTarget, ...]
    unavailable: tuple[str, ...] = ()


def _check(cancelled):
    if cancelled is not None and cancelled():
        raise OriginalNavigationError("original_navigation_cancelled")


def _digest(value):
    try:
        return digest_bytes(value)
    except ValueError:
        raise OriginalNavigationError("original_navigation_invalid_source") from None


def _context(value):
    if type(value) is not str or len(value) > 4096:
        raise OriginalNavigationError("original_navigation_invalid_context")
    return value


def _locations(suffix, locations):
    """Retain exact locators; format disagreement never becomes a page guess."""
    valid, qualifications, seen = [], [], set()
    for location in locations:
        try:
            location = _LOCATION.validate_python(location.model_dump(), strict=True)
            compatible = (
                suffix == ".pdf"
                and location.kind.startswith("pdf_")
                or suffix == ".csv"
                and location.kind.startswith("csv_")
                or suffix in {".ofx", ".qfx"}
                and location.kind == "structured_span"
                or suffix == ".xlsx"
                and location.kind.startswith("xlsx_")
            )
            if not compatible:
                raise ValueError
            key = location.model_dump_json()
            if key not in seen:
                seen.add(key)
                valid.append(location)
        except (ValueError, AttributeError, TypeError, ValidationError):
            qualifications.append("A retained location is invalid or does not match the document format.")
    if not valid:
        qualifications.append("No usable recorded location; showing the full original document.")
    if suffix not in {".pdf", ".csv", ".ofx", ".qfx"}:
        qualifications.append("This document format has no in-app location viewer.")
    return tuple(valid) or (None,), tuple(dict.fromkeys(qualifications))


def _primary_location(suffix, locations):
    """Select in retained evidence order, never by page number or printed text."""
    return _locations(suffix, locations)[0][0]


def original_document_targets(source_sha256, suffix, locations, *, context="", primary_locations=None):
    """Build direct targets after the caller verifies a selected file and hash.

    CSV row numbers are logical records: header 1, first data record 2; quoted
    newlines do not increment the record number. Cells and PDF pages are 1-based.
    This pure builder makes no claim that the document is saved in a profile.
    Optional primary locations must be actual row fragments supplied by the
    caller. Unclassified supporting locations do not establish a row anchor.
    """
    _digest(source_sha256)
    _context(context)
    if type(suffix) is not str or suffix not in {".pdf", ".csv", ".xlsx", ".ofx", ".qfx"}:
        raise OriginalNavigationError("original_navigation_invalid_suffix")
    if type(locations) is not tuple or len(locations) > MAX_TARGETS:
        raise OriginalNavigationError("original_navigation_location_limit")
    if primary_locations is not None and (type(primary_locations) is not tuple or len(primary_locations) > MAX_TARGETS):
        raise OriginalNavigationError("original_navigation_location_limit")
    values, qualifications = _locations(suffix, locations)
    primary = _primary_location(suffix, primary_locations) if primary_locations is not None else None
    if primary_locations is not None and primary is None:
        qualifications += (
            "No usable transaction-row location is recorded; supporting locations may refer to other pages.",
        )
    return tuple(
        OriginalTarget(
            source_sha256, suffix, value, context=context, qualifications=qualifications, primary_location=primary
        )
        for value in values
    )


def _read(connection, sql, args=(), *, cancelled=None, limit=MAX_TARGETS):
    _check(cancelled)
    cursor = connection.execute(sql, args)
    try:
        names = tuple(field[0] for field in cursor.description)
        rows = cursor.fetchmany(limit + 1)
        if len(rows) > limit:
            raise OriginalNavigationError("original_navigation_result_limit")
        _check(cancelled)
        return tuple(dict(zip(names, row, strict=True)) for row in rows)
    finally:
        cursor.close()


def transaction_original_targets(store, requests, *, cancelled=None):
    """Resolve selected identities in one pinned snapshot without cold BLOB reads."""
    if type(requests) is not tuple or not 0 < len(requests) <= MAX_REQUESTS:
        raise OriginalNavigationError("original_navigation_request_limit")
    refs, documents, journals = {}, {}, {}
    for index, request in enumerate(requests):
        if type(request) not in {
            OriginalRowRequest,
            OriginalNodeRequest,
            OriginalJournalRequest,
            OriginalDocumentRequest,
        }:
            raise OriginalNavigationError("original_navigation_invalid_request")
        _context(request.context)
        if type(request) is OriginalRowRequest:
            try:
                reference = decode_source_allocation(request.row_id)
            except ValueError:
                raise OriginalNavigationError("original_navigation_invalid_row") from None
            if request.source_sha256 is not None:
                _digest(request.source_sha256)
                if request.source_sha256 != reference.source_sha256:
                    raise OriginalNavigationError("original_navigation_source_mismatch")
            refs[index] = reference
        elif type(request) is OriginalNodeRequest:
            try:
                encode_source_allocation(request.reference)
            except ValueError:
                raise OriginalNavigationError("original_navigation_invalid_node") from None
            refs[index] = request.reference
        elif type(request) is OriginalDocumentRequest:
            _digest(request.source_sha256)
            documents[index] = request.source_sha256
        else:
            if type(request.entry_id) is not str or not 0 < len(request.entry_id) <= 4096:
                raise OriginalNavigationError("original_navigation_invalid_journal")
            journals[index] = request.entry_id
    _check(cancelled)
    with transaction_scope(store):
        connection = store.connection
        profile = store.profile_identity()
        nodes, unavailable, journal_qualification = {}, [], {}
        if refs:
            selected = json.dumps([(i, r.source_sha256, r.extraction_sha256, r.logical_id) for i, r in refs.items()])
            for row in _read(
                connection,
                "WITH q AS (SELECT value FROM json_each(?)) "
                "SELECT json_extract(q.value,'$[0]') AS request_index,n.node_id,n.kind FROM q "
                "JOIN Sources s ON s.sha256=unhex(json_extract(q.value,'$[1]')) "
                "JOIN SourceExtractions x ON x.source_id=s.id AND x.canonical_sha256=unhex(json_extract(q.value,'$[2]')) "
                "JOIN SourceFactNodes n ON n.extraction_id=x.id AND n.logical_id=unhex(json_extract(q.value,'$[3]'))",
                (selected,),
                cancelled=cancelled,
            ):
                i = row["request_index"]
                if type(requests[i]) is OriginalRowRequest and row["kind"] != "observation":
                    continue
                nodes.setdefault(i, []).append(row["node_id"])
        if journals:
            selected = json.dumps(tuple(journals.values()))
            entries = _read(
                connection,
                "SELECT j.key,j.entry_id,f.origin,EXISTS(SELECT 1 FROM JournalCorrections c "
                "WHERE j.entry_id IN (c.original_id,c.reversal_id,c.replacement_id)) OR "
                "EXISTS(SELECT 1 FROM JournalRetirements r WHERE j.entry_id IN (r.original_id,r.reversal_id)) AS corrected, "
                "EXISTS(SELECT 1 FROM OpeningDecisions o WHERE o.entry_id=j.entry_id AND o.origin='source') OR "
                "EXISTS(SELECT 1 FROM OpeningDecisionRevisions o WHERE o.entry_id=j.entry_id AND o.origin='source') AS source_opening "
                "FROM JournalEntries j JOIN JournalEntryFacts f ON f.entry_id=j.entry_id "
                "WHERE j.key IN (SELECT value FROM json_each(?))",
                (selected,),
                cancelled=cancelled,
            )
            by_key = {row["key"]: row for row in entries}
            links = _read(
                connection,
                "WITH selected AS (SELECT entry_id FROM JournalEntries WHERE key IN (SELECT value FROM json_each(?))), "
                "support(selected_id,entry_id) AS (SELECT entry_id,entry_id FROM selected UNION "
                "SELECT s.entry_id,c.original_id FROM selected s JOIN JournalCorrections c "
                "ON s.entry_id IN (c.reversal_id,c.replacement_id) UNION "
                "SELECT s.entry_id,r.original_id FROM selected s JOIN JournalRetirements r ON s.entry_id=r.reversal_id), "
                "links(entry_id,row_id) AS (SELECT a.entry_id,a.source_observation_id FROM support p "
                "JOIN JournalPostingAllocations a ON a.entry_id=p.entry_id WHERE a.source_observation_id IS NOT NULL "
                "UNION SELECT a.entry_id,d.row_id FROM support p JOIN JournalPostingAllocations a ON a.entry_id=p.entry_id "
                "JOIN DerivedFinancialObservations d ON d.observation_id=a.derived_observation_id "
                "UNION SELECT a.entry_id,a.row_id FROM support p JOIN JournalAllocations a ON a.entry_id=p.entry_id "
                "UNION SELECT a.entry_id,a.row_id FROM support p JOIN LoanSourceUses a ON a.entry_id=p.entry_id "
                "UNION SELECT a.entry_id,a.row_id FROM support p JOIN LoanOriginationSourceUses a ON a.entry_id=p.entry_id "
                "UNION SELECT a.entry_id,a.loan_row_id FROM support p JOIN LoanDirectSchoolUses a ON a.entry_id=p.entry_id "
                "UNION SELECT a.entry_id,d.row_id FROM support p JOIN JournalDerivedAllocations a ON a.entry_id=p.entry_id "
                "JOIN DerivedFinancialObservations d ON d.observation_id=a.observation_id), "
                "all_links(entry_id,row_id) AS (SELECT entry_id,row_id FROM links UNION "
                "SELECT p.entry_id,e.row_id FROM support p JOIN OriginationTransferEntries m ON m.entry_id=p.entry_id "
                "JOIN LoanOriginationEvents e ON e.event_id=m.event_id "
                "WHERE NOT EXISTS(SELECT 1 FROM links l WHERE l.entry_id=p.entry_id) UNION "
                "SELECT p.entry_id,e.bank_row_id FROM support p JOIN OriginationTransferEntries m ON m.entry_id=p.entry_id "
                "JOIN LoanOriginationEvents e ON e.event_id=m.event_id WHERE e.bank_row_id IS NOT NULL "
                "AND NOT EXISTS(SELECT 1 FROM links l WHERE l.entry_id=p.entry_id)) "
                "SELECT DISTINCT s.selected_id,l.row_id FROM support s JOIN all_links l ON l.entry_id=s.entry_id "
                "ORDER BY s.selected_id,l.row_id",
                (selected,),
                cancelled=cancelled,
            )
            by_entry = {}
            for link in links:
                by_entry.setdefault(link["selected_id"], []).append(link["row_id"])
            for i, key in journals.items():
                entry = by_key.get(key)
                if entry is None:
                    unavailable.append("The retained journal entry is unavailable.")
                else:
                    nodes[i] = by_entry.get(entry["entry_id"], [])
                    if entry["corrected"] or entry["origin"] == "reversal":
                        journal_qualification[i] = (
                            "Supporting original for a correction or reversal; reviewed dates and amounts may differ from printed values.",
                        )
                    if not nodes[i]:
                        if entry["source_opening"] or entry["origin"] in {"imported", "reversal"}:
                            unavailable.append("This source-derived journal entry has no retained original link.")
                        else:
                            unavailable.append("This manual journal or opening entry has no source document.")
        for i in refs:
            if i not in nodes:
                unavailable.append("The exact retained source/extraction location is unavailable.")
        node_ids = tuple(dict.fromkeys(node for values in nodes.values() for node in values))
        facts, locators, fragment_locations, description_locations = {}, {}, {}, {}
        if node_ids:
            selected = json.dumps(node_ids)
            for row in _read(
                connection,
                "SELECT n.node_id,n.logical_id,n.kind,x.canonical_sha256,s.sha256,s.suffix,"
                "EXISTS(SELECT 1 FROM SourceOriginals z WHERE z.source_id=s.id) AS has_original,"
                "o.observed_date,o.date_provenance,o.amount_minor,o.amount_provenance,"
                "o.description_text,o.description_provenance "
                "FROM SourceFactNodes n JOIN SourceExtractions x ON x.id=n.extraction_id "
                "JOIN Sources s ON s.id=x.source_id LEFT JOIN SourceObservations o ON o.row_id=n.node_id "
                "WHERE n.node_id IN (SELECT value FROM json_each(?))",
                (selected,),
                cancelled=cancelled,
            ):
                facts[row["node_id"]] = row
            structured_members = (
                " UNION ALL SELECT s.node_id,f.field_id,3,f.ordinal FROM selected s "
                "JOIN SourceStructuredFields f ON f.fact_id=s.node_id"
                if any(value["kind"] == "structured_fact" for value in facts.values())
                else ""
            )
            for row in _read(
                connection,
                "WITH selected(node_id) AS (SELECT value FROM json_each(?)), members(parent,node_id,kind_order,ordinal) AS "
                "(SELECT node_id,node_id,0,0 FROM selected UNION ALL "
                "SELECT s.node_id,f.fragment_id,1,f.ordinal FROM selected s JOIN SourceObservationFragments f ON f.row_id=s.node_id "
                "UNION ALL SELECT s.node_id,c.component_id,2,c.ordinal FROM selected s "
                "JOIN SourceObservationComponents c ON c.row_id=s.node_id" + structured_members + ") "
                "SELECT m.parent,m.kind_order,l.* FROM members m JOIN SourceFactLocations l ON l.node_id=m.node_id "
                "ORDER BY m.parent,m.kind_order,m.ordinal,l.field_code,l.ordinal",
                (selected,),
                cancelled=cancelled,
            ):
                _check(cancelled)
                try:
                    location = decode_location(row)
                except (ValueError, TypeError, AttributeError):
                    location = None
                locators.setdefault(row["parent"], []).append(location)
                if row["kind_order"] == 1 and row["field_code"] == FIELD_CODES["location"]:
                    fragment_locations.setdefault(row["parent"], []).append(location)
                elif row["kind_order"] == 0 and row["field_code"] == FIELD_CODES["description"]:
                    description_locations.setdefault(row["parent"], []).append(location)
        document_facts = {}
        if documents:
            for row in _read(
                connection,
                "SELECT sha256,suffix,EXISTS(SELECT 1 FROM SourceOriginals z WHERE z.source_id=s.id) AS has_original "
                "FROM Sources s WHERE sha256 IN (SELECT unhex(value) FROM json_each(?))",
                (json.dumps(tuple(documents.values())),),
                cancelled=cancelled,
            ):
                document_facts[row["sha256"].hex()] = row
        targets, seen = [], {}

        def append(target):
            key = (
                target.source_sha256,
                target.row_id,
                target.location.model_dump_json() if target.location is not None else None,
            )
            if key not in seen:
                seen[key] = len(targets)
                targets.append(target)
                if len(targets) > MAX_TARGETS:
                    raise OriginalNavigationError("original_navigation_result_limit")
            else:
                index = seen[key]
                prior = targets[index]
                targets[index] = replace(
                    prior, qualifications=tuple(dict.fromkeys((*prior.qualifications, *target.qualifications)))
                )

        for i, request in enumerate(requests):
            _check(cancelled)
            if i in documents:
                source = documents[i]
                row = document_facts.get(source)
                if row is None or not row["has_original"]:
                    unavailable.append("The retained original document is unavailable.")
                    continue
                append(OriginalTarget(source, row["suffix"], context=request.context, whole_document=True))
            for node in nodes.get(i, ()):
                row = facts.get(node)
                if row is None or not row["has_original"]:
                    unavailable.append("The retained original document is unavailable.")
                    continue
                source = row["sha256"].hex()
                reference = encode_source_allocation(
                    ExtractionNodeRef(source, row["canonical_sha256"].hex(), row["logical_id"].hex())
                )
                locations, qualifications = _locations(row["suffix"], locators.get(node, ()))
                if row["kind"] == "observation":
                    primary = _primary_location(row["suffix"], fragment_locations.get(node, ()))
                    if primary is None and row["description_provenance"] == "observed":
                        primary = _primary_location(row["suffix"], description_locations.get(node, ()))
                    if primary is None:
                        qualifications += (
                            "No usable transaction-row location is recorded; supporting locations may refer to other pages.",
                        )
                else:
                    # A selected component/fragment retains its own locator,
                    # rather than acquiring a different anchor from its parent.
                    primary = locations[0]
                qualifications += journal_qualification.get(i, ())
                if journals.get(i):
                    qualifications += (
                        "Source values are printed evidence; the journal may contain reviewed or derived amounts.",
                    )
                for location in locations:
                    append(
                        OriginalTarget(
                            source,
                            row["suffix"],
                            location,
                            reference,
                            request.context,
                            row["observed_date"] if row["date_provenance"] == "observed" else None,
                            row["description_text"] if row["description_provenance"] == "observed" else None,
                            row["amount_minor"] if row["amount_provenance"] == "observed" else None,
                            qualifications,
                            primary,
                        )
                    )
        _check(cancelled)
        return OriginalResolution(profile, tuple(targets), tuple(dict.fromkeys(unavailable)))

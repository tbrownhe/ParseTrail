"""Typed immutable transfer-side records and specialist endpoint facts.

Cold loan/origination manifests retain reviewed proof. Matching reads these
complete, independently audited SQL records and never decodes those manifests.
Canonical movement JSON exists only transiently for historical hash verification.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import date

from parsetrail.core.evidence_reference import decode_source_allocation
from parsetrail.core.settlements import TransferMovement, validate_movement
from parsetrail.core.storage_ids import entity_ids, observation_ids

_MOVEMENT_FIELDS = """
    account_name TEXT NOT NULL CHECK(length(account_name)>0 AND length(account_name)<=200),
    account_kind TEXT NOT NULL CHECK(account_kind IN ('asset','liability')),
    posting_date TEXT NOT NULL CHECK(length(posting_date)=10),
    date_provenance TEXT NOT NULL CHECK(date_provenance IN ('observed','derived','assumed')),
    date_allowed INTEGER NOT NULL CHECK(date_allowed IN (0,1)),
    amount_minor INTEGER NOT NULL CHECK(typeof(amount_minor)='integer' AND amount_minor<>0),
    description TEXT NOT NULL CHECK(length(description)>0 AND length(description)<=4096),
    tracking_scope TEXT NOT NULL CHECK(tracking_scope IN ('account_total','principal_component','cash_component')),
    source_description_known INTEGER NOT NULL CHECK(source_description_known IN (0,1))
"""
SIDE_FACTS_SQL = (
    "CREATE TABLE PendingTransferFacts (revision_id INTEGER PRIMARY KEY REFERENCES PendingTransferReviews(revision_id),"
    + _MOVEMENT_FIELDS
    + ");\n"
    "CREATE TABLE UnresolvedTransferFacts (event_id INTEGER PRIMARY KEY REFERENCES UnresolvedTransferLegs(event_id),"
    + _MOVEMENT_FIELDS
    + ");\n"
    "CREATE TABLE LoanTransferBankFacts (event_id INTEGER PRIMARY KEY REFERENCES LoanEvents(event_id),"
    "row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id),account_id INTEGER NOT NULL REFERENCES Accounts(id),"
    + _MOVEMENT_FIELDS
    + ");\n"
    """
CREATE TABLE LoanTransferFacts (
    event_id INTEGER PRIMARY KEY REFERENCES LoanEvents(event_id),
    has_bank INTEGER NOT NULL CHECK(has_bank IN (0,1)),
    component_count INTEGER NOT NULL CHECK(component_count BETWEEN 1 AND 32),
    entry_count INTEGER NOT NULL CHECK(entry_count>0),
    manifest_sha256 BLOB NOT NULL CHECK(typeof(manifest_sha256)='blob' AND length(manifest_sha256)=32),
    facts_sha256 BLOB NOT NULL CHECK(typeof(facts_sha256)='blob' AND length(facts_sha256)=32)
);
CREATE TABLE LoanTransferComponents (
    event_id INTEGER NOT NULL REFERENCES LoanEvents(event_id), ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    row_id INTEGER NOT NULL REFERENCES SourceObservations(row_id), account_id INTEGER NOT NULL REFERENCES Accounts(id),
    account_name TEXT NOT NULL, effective_date TEXT NOT NULL CHECK(length(effective_date)=10),
    date_provenance TEXT NOT NULL CHECK(date_provenance IN ('observed','derived','assumed')),
    raw_amount_minor INTEGER NOT NULL CHECK(typeof(raw_amount_minor)='integer'),
    gross_minor INTEGER NOT NULL CHECK(typeof(gross_minor)='integer' AND gross_minor>0),
    principal_minor INTEGER CHECK(principal_minor IS NULL OR typeof(principal_minor)='integer'),
    interest_minor INTEGER CHECK(interest_minor IS NULL OR typeof(interest_minor)='integer'),
    fee_minor INTEGER CHECK(fee_minor IS NULL OR typeof(fee_minor)='integer'),
    PRIMARY KEY(event_id,ordinal), UNIQUE(event_id,row_id)
) WITHOUT ROWID;
CREATE TABLE LoanTransferEntries (
    event_id INTEGER NOT NULL REFERENCES LoanEvents(event_id),ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    canonical_sha256 BLOB NOT NULL CHECK(typeof(canonical_sha256)='blob' AND length(canonical_sha256)=32),
    PRIMARY KEY(event_id,ordinal),UNIQUE(event_id,entry_id)
) WITHOUT ROWID;
CREATE TABLE OriginationTransferFacts (
    event_id INTEGER PRIMARY KEY REFERENCES LoanOriginationEvents(event_id),
    mode TEXT NOT NULL CHECK(mode IN ('acquisition','funding','bank_funding','expense')),
    effective_date TEXT NOT NULL CHECK(length(effective_date)=10),
    date_provenance TEXT NOT NULL CHECK(date_provenance IN ('observed','derived','assumed')),
    principal_minor INTEGER NOT NULL CHECK(typeof(principal_minor)='integer' AND principal_minor>0),
    acquisition_date TEXT CHECK(acquisition_date IS NULL OR length(acquisition_date)=10),
    entry_count INTEGER NOT NULL CHECK(entry_count>0),
    manifest_sha256 BLOB NOT NULL CHECK(typeof(manifest_sha256)='blob' AND length(manifest_sha256)=32),
    facts_sha256 BLOB NOT NULL CHECK(typeof(facts_sha256)='blob' AND length(facts_sha256)=32)
);
CREATE TABLE OriginationTransferEntries (
    event_id INTEGER NOT NULL REFERENCES LoanOriginationEvents(event_id),ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    entry_id INTEGER NOT NULL REFERENCES JournalEntries(entry_id),
    canonical_sha256 BLOB NOT NULL CHECK(typeof(canonical_sha256)='blob' AND length(canonical_sha256)=32),
    PRIMARY KEY(event_id,ordinal),UNIQUE(event_id,entry_id)
) WITHOUT ROWID;
CREATE INDEX loan_transfer_components_source ON LoanTransferComponents(row_id,event_id);
CREATE INDEX loan_transfer_components_account_date ON LoanTransferComponents(account_id,effective_date,event_id);
"""
)
SIDE_FACT_TABLES = frozenset(
    {
        "PendingTransferFacts",
        "UnresolvedTransferFacts",
        "LoanTransferFacts",
        "LoanTransferBankFacts",
        "LoanTransferComponents",
        "LoanTransferEntries",
        "OriginationTransferFacts",
        "OriginationTransferEntries",
    }
)
_OWNERS = {
    "PendingTransferReviews": ("revision_id", "PendingTransferFacts"),
    "UnresolvedTransferLegs": ("event_id", "UnresolvedTransferFacts"),
}
_SCALARS = (
    "account_name",
    "account_kind",
    "posting_date",
    "date_provenance",
    "date_allowed",
    "amount_minor",
    "description",
    "tracking_scope",
    "source_description_known",
)


def _error():
    from parsetrail.core.profile_store import ProfileFormatError

    return ProfileFormatError("transfer_side_facts_integrity")


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _hash(value):
    return hashlib.sha256(_canonical(value).encode()).digest()


def _valid_date(value):
    try:
        valid = type(value) is str and len(value) == 10 and date.fromisoformat(value).isoformat() == value
    except ValueError:
        valid = False
    if not valid:
        raise _error()
    return value


def _movement_values(movement):
    validate_movement(movement)
    _valid_date(movement.posting_date)
    return tuple(
        int(getattr(movement, name))
        if name in {"date_allowed", "source_description_known"}
        else getattr(movement, name)
        for name in _SCALARS
    )


def _reference(node="n", extraction="x", source="s"):
    return f"'source:v1:'||lower(hex({source}.sha256))||':'||lower(hex({extraction}.canonical_sha256))||':'||lower(hex({node}.logical_id))"


def insert_movement(connection, table, owner_id, movement):
    primary, facts = _OWNERS[table]
    connection.execute(
        f"INSERT INTO {facts} VALUES ({','.join('?' for _ in range(10))})", (owner_id, *_movement_values(movement))
    )


def read_movements(connection, table, owner_ids=None):
    primary, facts = _OWNERS[table]
    query = (
        f"SELECT h.{primary},"
        + _reference()
        + ",lower(hex(s.sha256)),a.key,"
        + ",".join("f." + name for name in _SCALARS)
        + f" FROM {table} h JOIN {facts} f ON f.{primary}=h.{primary} "
        "JOIN SourceObservations o ON o.row_id=h.row_id AND o.extraction_id=h.extraction_id "
        "JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id "
        "JOIN Sources s ON s.id=x.source_id JOIN Accounts a ON a.id=h.account_id"
    )
    arguments = ()
    if owner_ids is not None:
        owner_ids = tuple(owner_ids)
        if any(type(owner) is not int or owner <= 0 for owner in owner_ids):
            raise _error()
        if not owner_ids:
            return {}
        query += f" WHERE h.{primary} IN (SELECT value FROM json_each(?))"
        arguments = (_canonical(owner_ids),)
    result = {}
    for physical in connection.execute(query, arguments):
        owner, row, source, account, *values = physical
        scalars = dict(zip(_SCALARS, values, strict=True))
        for name in ("date_allowed", "source_description_known"):
            if type(scalars[name]) is not int or scalars[name] not in {0, 1}:
                raise _error()
            scalars[name] = bool(scalars[name])
        movement = TransferMovement(row_id=row, source_sha256=source, account_id=account, **scalars)
        try:
            _movement_values(movement)
        except (ValueError, TypeError):
            raise _error() from None
        result[owner] = movement
    expected = {
        row[0]
        for row in connection.execute(
            f"SELECT {primary} FROM {table}"
            if owner_ids is None
            else f"SELECT {primary} FROM {table} WHERE {primary} IN (SELECT value FROM json_each(?))",
            arguments,
        )
    }
    actual_facts = {
        row[0]
        for row in connection.execute(
            f"SELECT {primary} FROM {facts}"
            if owner_ids is None
            else f"SELECT {primary} FROM {facts} WHERE {primary} IN (SELECT value FROM json_each(?))",
            arguments,
        )
    }
    if result.keys() != expected or actual_facts != expected or (owner_ids is not None and expected != set(owner_ids)):
        raise _error()
    return result


def canonical_movement_payloads(connection, table, owner_ids=None):
    return {
        owner: _canonical(asdict(movement)) for owner, movement in read_movements(connection, table, owner_ids).items()
    }


def _membership(connection, versions, *, origination=False):
    values = json.loads(versions)
    if type(values) is not list or not values:
        raise _error()
    keys = tuple(item[0] for item in values)
    ids = entity_ids(connection, "journal", keys)
    digests = dict(
        connection.execute(
            "SELECT entry_id,canonical_sha256 FROM JournalEntries WHERE entry_id IN (SELECT value FROM json_each(?))",
            (_canonical(tuple(ids.values())),),
        )
    )
    historical = None
    if origination:
        from parsetrail.core.storage_journals import stored_journal_payloads

        historical = stored_journal_payloads(connection, entry_keys=keys)
    result = []
    for ordinal, item in enumerate(values):
        if type(item) is not list or len(item) != 2 or type(item[1]) is not str or len(item[1]) != 64:
            raise _error()
        actual = digests[ids[item[0]]]
        expected = hashlib.sha256(_canonical(historical[item[0]]).encode()).digest() if origination else actual
        if expected != bytes.fromhex(item[1]):
            raise _error()
        result.append((ordinal, ids[item[0]], actual))
    return tuple(result)


def _row_ids(connection, refs):
    decoded = {ref: decode_source_allocation(ref) for ref in refs}
    resolved = observation_ids(connection, decoded.values(), current=False)
    return {ref: resolved[value] for ref, value in decoded.items()}


def _loan_values(connection, encoded, versions, manifest=None):
    from parsetrail.core.loan_payments import decode_manifest, validate_manifest

    manifest = decode_manifest(encoded) if manifest is None else manifest
    validate_manifest(manifest)
    rows = _row_ids(connection, manifest.row_ids)
    accounts = entity_ids(connection, "account", (component.account_id for component in manifest.components))
    components = tuple(
        (
            ordinal,
            rows[proof.row_id],
            accounts[proof.account_id],
            proof.account_name,
            _valid_date(proof.effective_date),
            proof.date_provenance,
            proof.raw_amount_minor,
            proof.gross_minor,
            None if proof.raw_principal_minor is None else proof.principal_minor,
            None if proof.raw_interest_minor is None else proof.interest_minor,
            None if proof.raw_fee_minor is None else proof.raw_fee_minor * proof.sign_factor,
        )
        for ordinal, proof in enumerate(manifest.components)
    )
    bank = None
    if manifest.bank is not None:
        account = entity_ids(connection, "account", (manifest.bank.account_id,))[manifest.bank.account_id]
        bank = (rows[manifest.bank.row_id], account, *_movement_values(manifest.bank))
    members = _membership(connection, versions)
    manifest_hash = hashlib.sha256(encoded.encode()).digest()
    content = (
        int(manifest.bank is not None),
        components,
        bank,
        tuple((ordinal, entry, digest.hex()) for ordinal, entry, digest in members),
    )
    return content, members, manifest_hash, _hash(content)


def materialize_loan_event(connection, event_id, manifest=None, entry_keys=None):
    encoded, versions = connection.execute(
        "SELECT manifest,entry_versions FROM LoanEvents WHERE event_id=?", (event_id,)
    ).fetchone()
    content, members, manifest_hash, fingerprint = _loan_values(connection, encoded, versions, manifest)
    if entry_keys is not None:
        actual_keys = tuple(row[0] for row in json.loads(versions))
        if tuple(entry_keys) != actual_keys:
            raise _error()
    has_bank, components, bank, _ = content
    connection.execute(
        "INSERT INTO LoanTransferFacts VALUES (?,?,?,?,?,?)",
        (event_id, has_bank, len(components), len(members), manifest_hash, fingerprint),
    )
    connection.executemany(
        "INSERT INTO LoanTransferComponents VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ((event_id, *row) for row in components),
    )
    if bank is not None:
        connection.execute("INSERT INTO LoanTransferBankFacts VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", (event_id, *bank))
    connection.executemany(
        "INSERT INTO LoanTransferEntries VALUES (?,?,?,?)", ((event_id, *member) for member in members)
    )


def _origination_values(connection, encoded, versions):
    data = json.loads(encoded)
    mode = data["mode"]
    if mode == "bank_funding":
        effective_date, provenance, principal, allocation = (
            data["bank"]["posting_date"],
            data["bank"]["date_provenance"],
            data["proof"]["principal_minor"],
            None,
        )
    else:
        effective_date, provenance, principal, allocation = (
            data["proof"]["activity_date"],
            "assumed",
            data["proof"]["principal_minor"],
            data["acquisition_date"],
        )
    _valid_date(effective_date)
    if allocation is not None:
        _valid_date(allocation)
    members = _membership(connection, versions, origination=True)
    content = (
        mode,
        effective_date,
        provenance,
        principal,
        allocation,
        tuple((ordinal, entry, digest.hex()) for ordinal, entry, digest in members),
    )
    return content, members, hashlib.sha256(encoded.encode()).digest(), _hash(content)


def materialize_origination_event(connection, event_id):
    encoded, versions = connection.execute(
        "SELECT manifest,entry_versions FROM LoanOriginationEvents WHERE event_id=?", (event_id,)
    ).fetchone()
    content, members, manifest_hash, fingerprint = _origination_values(connection, encoded, versions)
    connection.execute(
        "INSERT INTO OriginationTransferFacts VALUES (?,?,?,?,?,?,?,?,?)",
        (event_id, *content[:5], len(members), manifest_hash, fingerprint),
    )
    connection.executemany(
        "INSERT INTO OriginationTransferEntries VALUES (?,?,?,?)", ((event_id, *member) for member in members)
    )


def backfill_side_facts(connection):
    for table, (primary, _facts) in _OWNERS.items():
        for owner, payload in connection.execute(
            f"SELECT {primary},movement_payload FROM {table} ORDER BY {primary}"
        ).fetchall():
            movement = TransferMovement(**json.loads(payload))
            if _canonical(asdict(movement)) != payload:
                raise _error()
            insert_movement(connection, table, owner, movement)
    for (owner,) in connection.execute("SELECT event_id FROM LoanEvents ORDER BY event_id").fetchall():
        materialize_loan_event(connection, owner)
    for (owner,) in connection.execute("SELECT event_id FROM LoanOriginationEvents ORDER BY event_id").fetchall():
        materialize_origination_event(connection, owner)


def _specialist_rows(connection, kind):
    prefix, owner_table, actions = (
        ("Loan", "LoanEvents", "LoanEventActions")
        if kind == "loan"
        else ("Origination", "LoanOriginationEvents", "LoanOriginationActions")
    )
    owners = {row[0] for row in connection.execute(f"SELECT event_id FROM {owner_table}")}
    ordering = "h.sequence" if kind == "loan" else "h.created_at,h.event_id"
    facts = connection.execute(
        f"SELECT f.* FROM {prefix}TransferFacts f JOIN {owner_table} h ON h.event_id=f.event_id ORDER BY {ordering}"
    ).fetchall()
    if {row[0] for row in facts} != owners:
        raise _error()
    if connection.execute(f"SELECT count(*) FROM {prefix}TransferFacts").fetchone()[0] != len(facts):
        raise _error()
    members = {}
    for event, ordinal, entry, digest, key, actual, journal_owner, owner_key in connection.execute(
        f"SELECT m.event_id,m.ordinal,m.entry_id,m.canonical_sha256,j.key,j.canonical_sha256,ev.key,h.key "
        f"FROM {prefix}TransferEntries m JOIN JournalEntries j ON j.entry_id=m.entry_id "
        "JOIN JournalEntryFacts jf ON jf.entry_id=j.entry_id JOIN JournalEvents ev ON ev.event_id=jf.event_id "
        f"JOIN {owner_table} h ON h.event_id=m.event_id ORDER BY m.event_id,m.ordinal"
    ):
        if digest != actual or event not in owners or journal_owner != owner_key:
            raise _error()
        members.setdefault(event, []).append((ordinal, entry, digest, key))
    if connection.execute(f"SELECT count(*) FROM {prefix}TransferEntries").fetchone()[0] != sum(
        len(entries) for entries in members.values()
    ):
        raise _error()
    metadata = {
        row[0]: row[1:] for row in connection.execute(f"SELECT event_id,key,reason,record_sha256 FROM {owner_table}")
    }
    retired = dict(connection.execute(f"SELECT event_id,expected_version FROM {actions}"))
    for event, version in retired.items():
        if event not in metadata or metadata[event][2].hex() != version:
            raise _error()
    for row in facts:
        event = row[0]
        entries = members.get(event, [])
        count = row[3] if kind == "loan" else row[6]
        if len(entries) != count or tuple(item[0] for item in entries) != tuple(range(count)):
            raise _error()
    return facts, members, metadata, retired


def _loan_rows(connection):
    components = {}
    for row in connection.execute("SELECT * FROM LoanTransferComponents ORDER BY event_id,ordinal"):
        components.setdefault(row[0], []).append(tuple(row[1:]))
    banks = {row[0]: tuple(row[1:]) for row in connection.execute("SELECT * FROM LoanTransferBankFacts")}
    facts, members, metadata, retired = _specialist_rows(connection, "loan")
    owners = {row[0] for row in facts}
    if set(components) != owners or set(banks) - owners:
        raise _error()
    expected_uses, expected_principal = set(), set()
    for event, has_bank, count, _entry_count, _manifest_sha, fingerprint in facts:
        parts = components[event]
        if (
            len(parts) != count
            or tuple(row[0] for row in parts) != tuple(range(count))
            or (event in banks) != bool(has_bank)
            or len(members[event]) != count + has_bank
        ):
            raise _error()
        content = (
            has_bank,
            tuple(parts),
            banks.get(event),
            tuple((ordinal, entry, digest.hex()) for ordinal, entry, digest, _key in members[event]),
        )
        if fingerprint != _hash(content):
            raise _error()
        for part in parts:
            ordinal, row, account, _name, day, _provenance, raw_amount, _gross, principal, *_ = part
            entry = members[event][ordinal + has_bank][1]
            expected_uses.add((event, entry, row, raw_amount))
            if principal:
                expected_principal.add((event, row, account, principal, day, entry, principal))
    if expected_uses != set(connection.execute("SELECT event_id,entry_id,row_id,amount_minor FROM LoanSourceUses")):
        raise _error()
    principal_rows = connection.execute(
        "SELECT d.event_id,d.row_id,d.account_id,d.amount_minor,d.effective_date,a.entry_id,a.amount_minor "
        "FROM DerivedFinancialObservations d LEFT JOIN JournalDerivedAllocations a ON a.observation_id=d.observation_id"
    ).fetchall()
    if (
        expected_principal != set(principal_rows)
        or len(principal_rows) != len(expected_principal)
        or connection.execute("SELECT count(*) FROM JournalDerivedAllocations").fetchone()[0] != len(expected_principal)
    ):
        raise _error()
    return facts, components, banks, members, metadata, retired


def read_loan_items(connection):
    from parsetrail.core.resolution import ResolutionItem

    facts, components, _banks, members, metadata, retired = _loan_rows(connection)
    references = {
        row: (reference, source)
        for row, reference, source in connection.execute(
            "SELECT o.row_id,"
            + _reference()
            + ",lower(hex(s.sha256)) FROM SourceObservations o JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id WHERE o.row_id IN (SELECT row_id FROM LoanTransferComponents)"
        )
    }
    accounts = dict(connection.execute("SELECT id,key FROM Accounts"))
    result = []
    for owner, has_bank, *_rest in facts:
        if has_bank:
            continue
        parts = components[owner]
        first = parts[0]
        dates = tuple(sorted({(_valid_date(row[4]), row[5]) for row in parts}))
        qualifications = {provenance for _day, provenance in dates}
        key, reason, version = metadata[owner]
        result.append(
            ResolutionItem(
                key,
                "loan",
                tuple(references[row[1]][0] for row in parts),
                references[first[1]][1],
                accounts[first[2]],
                first[3],
                min(day for day, _ in dates),
                sum(row[7] for row in parts),
                "incoming",
                "withdrawn" if owner in retired else "unmatched",
                reason,
                version.hex(),
                "Loan payment: principal and printed interest",
                tuple(row[3] for row in members[owner]),
                True,
                next(iter(qualifications)) if len(qualifications) == 1 else "mixed",
                dates,
            )
        )
    return tuple(result)


@dataclass(frozen=True)
class OriginationSummary:
    event_id: str
    row_id: str
    source_sha256: str
    account_id: str
    account_name: str
    destination_account_id: str | None
    principal_minor: int
    acquisition_date: str | None
    effective_date: date
    date_provenance: str
    mode: str
    entry_keys: tuple[str, ...]
    reason: str
    version: str
    status: str


def read_origination_summaries(connection):
    """Read captured ownership/date facts; the current name is presentation only.

    Earlier origination proofs never captured an account label. Its current label
    therefore stays outside all historical fact and relationship fingerprints.
    """

    facts, members, metadata, retired = _specialist_rows(connection, "origination")
    rows = {
        row[0]: row[1:]
        for row in connection.execute(
            "SELECT e.event_id,"
            + _reference()
            + ",lower(hex(cs.sha256)),a.key,a.name,d.key FROM LoanOriginationEvents e JOIN SourceObservations o ON o.row_id=e.row_id JOIN SourceFactNodes n ON n.node_id=o.row_id JOIN SourceExtractions x ON x.id=o.extraction_id JOIN Sources s ON s.id=x.source_id JOIN SourceExtractions cx ON cx.id=e.extraction_id JOIN Sources cs ON cs.id=cx.source_id JOIN Accounts a ON a.id=e.account_id LEFT JOIN Accounts d ON d.id=e.destination_account_id"
        )
    }
    result = []
    for owner, mode, day, provenance, principal, allocation, _count, _manifest_sha, fingerprint in facts:
        content = (
            mode,
            day,
            provenance,
            principal,
            allocation,
            tuple((ordinal, entry, digest.hex()) for ordinal, entry, digest, _key in members[owner]),
        )
        if fingerprint != _hash(content):
            raise _error()
        _valid_date(day)
        row, source, account, name, destination = rows[owner]
        key, reason, version = metadata[owner]
        result.append(
            OriginationSummary(
                key,
                row,
                source,
                account,
                name,
                destination,
                principal,
                allocation,
                date.fromisoformat(day),
                provenance,
                mode,
                tuple(row[3] for row in members[owner]),
                reason,
                version.hex(),
                "withdrawn" if owner in retired else "active",
            )
        )
    return tuple(result)


def read_origination_items(connection):
    from parsetrail.core.resolution import ResolutionItem

    result = []
    for event in read_origination_summaries(connection):
        if event.mode not in {"funding", "bank_funding"} or event.acquisition_date is not None:
            continue
        day = event.effective_date.isoformat()
        result.append(
            ResolutionItem(
                event.event_id,
                "origination",
                (event.row_id,),
                event.source_sha256,
                event.account_id,
                event.account_name,
                day,
                event.principal_minor,
                "outgoing",
                "withdrawn" if event.status == "withdrawn" else "unmatched",
                event.reason,
                event.version,
                "Loan proceeds: receipt not yet matched",
                event.entry_keys,
                True,
                event.date_provenance,
                ((day, event.date_provenance),),
                event.destination_account_id,
            )
        )
    return tuple(result)


def audit_side_facts(connection):
    for table in _OWNERS:
        read_movements(connection, table)
    facts, components, banks, members, _metadata, _retired = _loan_rows(connection)
    stored = {row[0]: row[1:] for row in connection.execute("SELECT event_id,manifest,entry_versions FROM LoanEvents")}
    for owner, has_bank, _count, _entry_count, manifest_sha, fingerprint in facts:
        content, expected_members, expected_sha, expected_fingerprint = _loan_values(connection, *stored[owner])
        if (
            (
                has_bank,
                tuple(components[owner]),
                banks.get(owner),
                tuple((ordinal, entry, digest.hex()) for ordinal, entry, digest, _key in members[owner]),
            )
            != content
            or manifest_sha != expected_sha
            or fingerprint != expected_fingerprint
        ):
            raise _error()
    facts, members, _metadata, _retired = _specialist_rows(connection, "origination")
    stored = {
        row[0]: row[1:]
        for row in connection.execute("SELECT event_id,manifest,entry_versions FROM LoanOriginationEvents")
    }
    for row in facts:
        owner, *values = row
        content, expected_members, manifest_sha, fingerprint = _origination_values(connection, *stored[owner])
        if (
            tuple(values[:5]) != content[:5]
            or values[6:] != [manifest_sha, fingerprint]
            or tuple((ordinal, entry, digest) for ordinal, entry, digest, _key in members[owner]) != expected_members
        ):
            raise _error()

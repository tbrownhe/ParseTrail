"""Local transaction annotations, independent of financial authority and evidence."""

from __future__ import annotations

import hashlib
import json
import unicodedata
from dataclasses import dataclass
from datetime import date

from parsetrail.core.v2_transactions import authorization_generation

SEED_KINDS = ("Travel", "Business", "Project", "Hobby")


@dataclass(frozen=True)
class TagKind:
    id: int
    name: str
    archived: bool


@dataclass(frozen=True)
class TransactionTag:
    id: int
    kind_id: int
    name: str
    archived: bool


@dataclass(frozen=True)
class TaggedTransaction:
    transaction_id: int
    row_id: str
    tag_ids: tuple[int, ...]


@dataclass(frozen=True)
class TagSnapshot:
    basis_sha256: str
    kinds: tuple[TagKind, ...]
    tags: tuple[TransactionTag, ...]
    transactions: tuple[TaggedTransaction, ...]


@dataclass(frozen=True)
class TagAssignmentPreview:
    transaction_ids: tuple[int, ...]
    add_tag_ids: tuple[int, ...]
    remove_tag_ids: tuple[int, ...]
    basis_sha256: str
    changed_transaction_count: int
    added_count: int
    removed_count: int


@dataclass(frozen=True)
class TagKindMovePreview:
    tag_id: int
    from_kind_id: int
    to_kind_id: int
    basis_sha256: str
    affected_transaction_count: int
    posted_transaction_count: int


@dataclass(frozen=True)
class TagMutationResult:
    snapshot: TagSnapshot
    changed_transaction_ids: tuple[int, ...]
    already_applied: bool = False
    saved_kind_id: int | None = None
    saved_tag_id: int | None = None


@dataclass(frozen=True)
class TagFilter:
    include_tag_ids: tuple[int, ...] = ()
    include_mode: str = "any"
    exclude_tag_ids: tuple[int, ...] = ()
    exclude_kind_ids: tuple[int, ...] = ()
    untagged: bool = False

    def canonical(self) -> TagFilter:
        if (
            type(self.include_mode) is not str
            or self.include_mode not in {"any", "all"}
            or type(self.untagged) is not bool
        ):
            raise ValueError("tag_filter_invalid")
        return TagFilter(
            _ids(self.include_tag_ids),
            self.include_mode,
            _ids(self.exclude_tag_ids),
            _ids(self.exclude_kind_ids),
            self.untagged,
        )

    def validate(self) -> None:
        self.canonical()


@dataclass(frozen=True)
class TaggedCategoryPosting:
    entry_key: str
    posting_ordinal: int
    accounting_date: date
    description: str
    category_id: str
    category_name: str
    amount_minor: int
    transaction_ids: tuple[int, ...]
    tag_ids: tuple[int, ...]


@dataclass(frozen=True)
class TaggedCategoryTotal:
    category_id: str
    name: str
    amount_minor: int


@dataclass(frozen=True)
class TaggedCategoryReport:
    start: date
    end: date
    kind: str
    tag_filter: TagFilter
    categories: tuple[TaggedCategoryTotal, ...]
    total_minor: int
    rows: tuple[TaggedCategoryPosting, ...]
    pending_transaction_count: int
    ambiguous_posting_count: int = 0
    qualifications: tuple[str, ...] = ()
    filter_summary: str = "All transactions"
    kinds: tuple[TagKind, ...] = ()
    tags: tuple[TransactionTag, ...] = ()
    undated_pending_transaction_count: int = 0


def _ids(values):
    if type(values) is not tuple or any(type(value) is not int or value <= 0 for value in values):
        raise ValueError("tag_ids_invalid")
    return tuple(sorted(set(values)))


def _error(code):
    from parsetrail.core.v2_profile_store import ProfileFormatError

    return ProfileFormatError(code)


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _digest(value):
    return hashlib.sha256(_json(value).encode()).digest()


def _name(value, maximum):
    if type(value) is not str:
        raise _error("tag_name_invalid")
    value = unicodedata.normalize("NFKC", value).strip()
    if not 0 < len(value) <= maximum or any(unicodedata.category(c) in {"Cc", "Cs"} for c in value):
        raise _error("tag_name_invalid")
    return value, unicodedata.normalize("NFKC", value.casefold())


def seed(connection):
    connection.execute("INSERT INTO TagState VALUES (1,0)")
    connection.executemany(
        "INSERT INTO TagKinds VALUES (?,?,?,0)",
        ((index, name, _name(name, 80)[1]) for index, name in enumerate(SEED_KINDS, 1)),
    )


def basis(store):
    row = store.connection.execute("SELECT singleton,revision FROM TagState").fetchall()
    if len(row) != 1 or row[0][0] != 1 or type(row[0][1]) is not int or row[0][1] < 0:
        raise _error("tag_state_integrity")
    return _digest((store.profile_identity(), row[0][1])).hex()


def _require_basis(store, expected):
    if type(expected) is not str or expected != basis(store):
        raise _error("tag_basis_stale")


def snapshot(store, *, source_sha256=None):
    connection = store.connection
    kinds = tuple(
        TagKind(i, n, bool(a)) for i, n, a in connection.execute("SELECT id,name,archived FROM TagKinds ORDER BY id")
    )
    tags = tuple(
        TransactionTag(i, k, n, bool(a))
        for i, k, n, a in connection.execute("SELECT id,kind_id,name,archived FROM TransactionTags ORDER BY id")
    )
    args = ()
    where = ""
    if source_sha256 is not None:
        from parsetrail.core.v2_storage_ids import digest_bytes

        try:
            args = (digest_bytes(source_sha256),)
        except ValueError:
            raise _error("tag_source_invalid") from None
        where = " WHERE s.sha256=?"
    memberships = {}
    for draft, tag in connection.execute(
        "SELECT m.draft_id,m.tag_id FROM TransactionTagMemberships m "
        "JOIN DraftTransactions d ON d.draft_id=m.draft_id "
        "JOIN SourceExtractions x ON x.id=d.extraction_id JOIN Sources s ON s.id=x.source_id"
        + where
        + " ORDER BY m.draft_id,m.tag_id",
        args,
    ):
        memberships.setdefault(draft, []).append(tag)
    rows = connection.execute(
        "SELECT d.draft_id,'source:v1:'||lower(hex(s.sha256))||':'||lower(hex(x.canonical_sha256))||':'||lower(hex(n.logical_id)) "
        "FROM DraftTransactions d JOIN SourceFactNodes n ON n.node_id=d.row_id "
        "JOIN SourceExtractions x ON x.id=d.extraction_id JOIN Sources s ON s.id=x.source_id"
        + where
        + " ORDER BY d.draft_id",
        args,
    )
    return TagSnapshot(
        basis(store), kinds, tags, tuple(TaggedTransaction(i, row, tuple(memberships.get(i, ()))) for i, row in rows)
    )


def _selected(store, ids):
    try:
        ids = _ids(ids)
    except ValueError as exc:
        raise _error(str(exc)) from None
    if not ids:
        raise _error("tag_selection_empty")
    actual = tuple(
        row[0]
        for row in store.connection.execute(
            "SELECT draft_id FROM DraftTransactions WHERE draft_id IN (SELECT value FROM json_each(?)) ORDER BY draft_id",
            (_json(ids),),
        )
    )
    if actual != ids:
        raise _error("tag_transaction_missing")
    return ids


def _known_tags(store, ids, *, adding=False):
    try:
        ids = _ids(ids)
    except ValueError as exc:
        raise _error(str(exc)) from None
    rows = store.connection.execute(
        "SELECT t.id,t.archived,k.archived FROM TransactionTags t JOIN TagKinds k ON k.id=t.kind_id "
        "WHERE t.id IN (SELECT value FROM json_each(?)) ORDER BY t.id",
        (_json(ids),),
    ).fetchall()
    if tuple(r[0] for r in rows) != ids:
        raise _error("tag_missing")
    if adding and any(r[1] or r[2] for r in rows):
        raise _error("tag_archived")
    return ids


def preview_assignments(store, transaction_ids, *, add_tag_ids=(), remove_tag_ids=(), expected_basis_sha256):
    _require_basis(store, expected_basis_sha256)
    ids = _selected(store, transaction_ids)
    add = _known_tags(store, add_tag_ids, adding=True)
    remove = _known_tags(store, remove_tag_ids)
    if set(add) & set(remove) or not (add or remove):
        raise _error("tag_assignment_invalid")
    existing = set(
        store.connection.execute(
            "SELECT draft_id,tag_id FROM TransactionTagMemberships WHERE draft_id IN (SELECT value FROM json_each(?))",
            (_json(ids),),
        )
    )
    additions = {(i, t) for i in ids for t in add} - existing
    removals = {(i, t) for i in ids for t in remove} & existing
    return TagAssignmentPreview(
        ids,
        add,
        remove,
        expected_basis_sha256,
        len({i for i, t in additions | removals}),
        len(additions),
        len(removals),
    )


def _request_id(request_id):
    if type(request_id) is not str or not 0 < len(request_id) <= 200 or any(ord(c) < 32 for c in request_id):
        raise _error("tag_request_id_invalid")


def _retry(store, request_id, request):
    _request_id(request_id)
    row = store.connection.execute(
        "SELECT request_sha256,result_payload FROM TagMutationReceipts WHERE request_id=?", (request_id,)
    ).fetchone()
    if row is None:
        return None
    if row[0] != _digest(request):
        raise _error("tag_request_conflict")
    effect = json.loads(row[1])
    if not _effects_current(store.connection, effect):
        raise _error("tag_retry_superseded")
    return _result(store, effect, True)


def _effects_current(connection, effect):
    for table, key in (("TagKinds", "kind"), ("TransactionTags", "tag")):
        if key in effect:
            expected = effect[key]["after"]
            columns = "id,name,name_key,archived" if key == "kind" else "id,kind_id,name,name_key,archived"
            if connection.execute(f"SELECT {columns} FROM {table} WHERE id=?", (expected[0],)).fetchone() != tuple(
                expected
            ):
                return False
    checks = effect.get("checks", ())
    if checks:
        selected = tuple(sorted({draft for draft, _tag, _present in checks}))
        actual = set(
            connection.execute(
                "SELECT draft_id,tag_id FROM TransactionTagMemberships WHERE draft_id IN (SELECT value FROM json_each(?))",
                (_json(selected),),
            )
        )
        if any(((draft, tag) in actual) != present for draft, tag, present in checks):
            return False
    return True


def _result(store, effect, retry=False):
    return TagMutationResult(
        snapshot(store),
        tuple(effect.get("changed", ())),
        retry,
        effect.get("kind", {}).get("after", [None])[0],
        effect.get("tag", {}).get("after", [None])[0],
    )


def _record(store, request_id, request, effect):
    request_hash, result_hash = _digest(request), _digest(effect)
    authorization = authorization_generation(store.connection) or "explicit-tag-metadata"
    checksum = _digest((request_id, request_hash.hex(), result_hash.hex(), authorization))
    store.connection.execute(
        "INSERT INTO TagMutationReceipts(request_id,request_sha256,request_payload,result_payload,result_sha256,authorization_generation,record_sha256) VALUES (?,?,?,?,?,?,?)",
        (request_id, request_hash, _json(request), _json(effect), result_hash, authorization, checksum),
    )
    return _result(store, effect)


def apply_assignments(store, preview, *, request_id):
    if type(preview) is not TagAssignmentPreview:
        raise _error("tag_preview_invalid")
    from dataclasses import asdict

    request = {"operation": "assign", "preview": asdict(preview)}
    retried = _retry(store, request_id, request)
    if retried is not None:
        return retried
    checked = preview_assignments(
        store,
        preview.transaction_ids,
        add_tag_ids=preview.add_tag_ids,
        remove_tag_ids=preview.remove_tag_ids,
        expected_basis_sha256=preview.basis_sha256,
    )
    if checked != preview:
        raise _error("tag_preview_changed")
    connection = store.connection
    before = set(
        connection.execute(
            "SELECT draft_id,tag_id FROM TransactionTagMemberships WHERE draft_id IN (SELECT value FROM json_each(?))",
            (_json(preview.transaction_ids),),
        )
    )
    add = sorted({(i, t) for i in preview.transaction_ids for t in preview.add_tag_ids} - before)
    remove = sorted({(i, t) for i in preview.transaction_ids for t in preview.remove_tag_ids} & before)
    connection.executemany("INSERT INTO TransactionTagMemberships VALUES (?,?)", add)
    connection.executemany("DELETE FROM TransactionTagMemberships WHERE draft_id=? AND tag_id=?", remove)
    effect = {
        "add": add,
        "remove": remove,
        "changed": sorted({i for i, t in add + remove}),
        "checks": [(i, t, True) for i in preview.transaction_ids for t in preview.add_tag_ids]
        + [(i, t, False) for i in preview.transaction_ids for t in preview.remove_tag_ids],
    }
    return _record(store, request_id, request, effect)


def save_kind(store, kind_id, name, *, archived=False, expected_basis_sha256, request_id):
    if kind_id is not None and (type(kind_id) is not int or kind_id <= 0) or type(archived) is not bool:
        raise _error("tag_kind_invalid")
    name, key = _name(name, 80)
    request = {"operation": "kind", "id": kind_id, "name": name, "archived": archived, "basis": expected_basis_sha256}
    retried = _retry(store, request_id, request)
    if retried is not None:
        return retried
    _require_basis(store, expected_basis_sha256)
    connection = store.connection
    before = (
        None
        if kind_id is None
        else connection.execute("SELECT id,name,name_key,archived FROM TagKinds WHERE id=?", (kind_id,)).fetchone()
    )
    if kind_id is not None and before is None:
        raise _error("tag_kind_missing")
    if connection.execute("SELECT 1 FROM TagKinds WHERE name_key=? AND id<>?", (key, kind_id or 0)).fetchone():
        raise _error("tag_kind_name_conflict")
    if kind_id is None:
        kind_id = connection.execute(
            "INSERT INTO TagKinds(name,name_key,archived) VALUES (?,?,?)", (name, key, int(archived))
        ).lastrowid
    elif before != (kind_id, name, key, int(archived)):
        connection.execute(
            "UPDATE TagKinds SET name=?,name_key=?,archived=? WHERE id=?", (name, key, int(archived), kind_id)
        )
    effect = {"kind": {"before": before, "after": (kind_id, name, key, int(archived))}, "changed": []}
    return _record(store, request_id, request, effect)


def save_tag(store, tag_id, kind_id, name, *, archived=False, expected_basis_sha256, request_id):
    if (
        tag_id is not None
        and (type(tag_id) is not int or tag_id <= 0)
        or type(kind_id) is not int
        or kind_id <= 0
        or type(archived) is not bool
    ):
        raise _error("tag_invalid")
    name, key = _name(name, 120)
    request = {
        "operation": "tag",
        "id": tag_id,
        "kind_id": kind_id,
        "name": name,
        "archived": archived,
        "basis": expected_basis_sha256,
    }
    retried = _retry(store, request_id, request)
    if retried is not None:
        return retried
    _require_basis(store, expected_basis_sha256)
    connection = store.connection
    kind = connection.execute("SELECT archived FROM TagKinds WHERE id=?", (kind_id,)).fetchone()
    before = (
        None
        if tag_id is None
        else connection.execute(
            "SELECT id,kind_id,name,name_key,archived FROM TransactionTags WHERE id=?", (tag_id,)
        ).fetchone()
    )
    if kind is None:
        raise _error("tag_kind_missing")
    if tag_id is not None and before is None:
        raise _error("tag_missing")
    if before is not None and before[1] != kind_id:
        raise _error("tag_kind_move_requires_preview")
    if kind[0] and (before is None or not archived):
        raise _error("tag_kind_archived")
    if connection.execute(
        "SELECT 1 FROM TransactionTags WHERE kind_id=? AND name_key=? AND id<>?", (kind_id, key, tag_id or 0)
    ).fetchone():
        raise _error("tag_name_conflict")
    if tag_id is None:
        tag_id = connection.execute(
            "INSERT INTO TransactionTags(kind_id,name,name_key,archived) VALUES (?,?,?,?)",
            (kind_id, name, key, int(archived)),
        ).lastrowid
    elif before != (tag_id, kind_id, name, key, int(archived)):
        connection.execute(
            "UPDATE TransactionTags SET name=?,name_key=?,archived=? WHERE id=?", (name, key, int(archived), tag_id)
        )
    effect = {"tag": {"before": before, "after": (tag_id, kind_id, name, key, int(archived))}, "changed": []}
    return _record(store, request_id, request, effect)


def preview_move(store, tag_id, kind_id, *, expected_basis_sha256):
    _require_basis(store, expected_basis_sha256)
    _known_tags(store, (tag_id,))
    if type(kind_id) is not int or kind_id <= 0:
        raise _error("tag_kind_invalid")
    row = store.connection.execute("SELECT kind_id,name_key FROM TransactionTags WHERE id=?", (tag_id,)).fetchone()
    target = store.connection.execute("SELECT archived FROM TagKinds WHERE id=?", (kind_id,)).fetchone()
    if target is None or target[0]:
        raise _error("tag_kind_unavailable")
    if row[0] == kind_id:
        raise _error("tag_kind_unchanged")
    if store.connection.execute(
        "SELECT 1 FROM TransactionTags WHERE kind_id=? AND name_key=?", (kind_id, row[1])
    ).fetchone():
        raise _error("tag_name_conflict")
    count, posted = store.connection.execute(
        "SELECT count(*),count(CASE WHEN EXISTS (SELECT 1 FROM DraftJournalLinks l JOIN CurrentJournalEntries c ON c.entry_id=l.entry_id AND c.active=1 WHERE l.draft_id=m.draft_id) THEN 1 END) FROM TransactionTagMemberships m WHERE tag_id=?",
        (tag_id,),
    ).fetchone()
    return TagKindMovePreview(tag_id, row[0], kind_id, expected_basis_sha256, count, posted)


def move_tag(store, preview, *, request_id):
    from dataclasses import asdict

    if type(preview) is not TagKindMovePreview:
        raise _error("tag_preview_invalid")
    request = {"operation": "move", "preview": asdict(preview)}
    retried = _retry(store, request_id, request)
    if retried is not None:
        return retried
    if preview_move(store, preview.tag_id, preview.to_kind_id, expected_basis_sha256=preview.basis_sha256) != preview:
        raise _error("tag_preview_changed")
    before = store.connection.execute(
        "SELECT id,kind_id,name,name_key,archived FROM TransactionTags WHERE id=?", (preview.tag_id,)
    ).fetchone()
    after = (before[0], preview.to_kind_id, *before[2:])
    store.connection.execute("UPDATE TransactionTags SET kind_id=? WHERE id=?", (preview.to_kind_id, preview.tag_id))
    changed = [
        i
        for (i,) in store.connection.execute(
            "SELECT draft_id FROM TransactionTagMemberships WHERE tag_id=? ORDER BY draft_id", (preview.tag_id,)
        )
    ]
    return _record(store, request_id, request, {"tag": {"before": before, "after": after}, "changed": changed})


def validate_catalog(connection):
    kinds = {}
    seen = set()
    for identifier, name, key, archived in connection.execute("SELECT id,name,name_key,archived FROM TagKinds"):
        if (
            type(identifier) is not int
            or identifier <= 0
            or (name, key) != _name(name, 80)
            or archived not in (0, 1)
            or key in seen
        ):
            raise _error("tag_catalog_integrity")
        kinds[identifier] = (identifier, name, key, archived)
        seen.add(key)
    tags = {}
    seen = set()
    for identifier, kind, name, key, archived in connection.execute(
        "SELECT id,kind_id,name,name_key,archived FROM TransactionTags"
    ):
        if (
            type(identifier) is not int
            or identifier <= 0
            or kind not in kinds
            or (name, key) != _name(name, 120)
            or archived not in (0, 1)
            or (kind, key) in seen
        ):
            raise _error("tag_catalog_integrity")
        tags[identifier] = (identifier, kind, name, key, archived)
        seen.add((kind, key))
    return kinds, tags


def audit(store):
    """Reconstruct metadata independently from immutable exact-effect receipts."""
    connection = store.connection
    actual_kinds, actual_tags = validate_catalog(connection)
    kinds = {i: (i, n, _name(n, 80)[1], 0) for i, n in enumerate(SEED_KINDS, 1)}
    tags = {}
    memberships = set()
    revision = 0
    try:
        for (
            request_id,
            request_hash,
            request_raw,
            result_raw,
            result_hash,
            authorization,
            checksum,
        ) in connection.execute(
            "SELECT request_id,request_sha256,request_payload,result_payload,result_sha256,authorization_generation,record_sha256 FROM TagMutationReceipts ORDER BY id"
        ):
            _request_id(request_id)
            request, effect = json.loads(request_raw), json.loads(result_raw)
            if (
                request_hash != _digest(request)
                or result_hash != _digest(effect)
                or checksum != _digest((request_id, request_hash.hex(), result_hash.hex(), authorization))
            ):
                raise ValueError
            operation = request["operation"]
            if operation not in {"kind", "tag", "move", "assign"}:
                raise ValueError
            for key, table in (("kind", kinds), ("tag", tags)):
                if key not in effect:
                    continue
                before = effect[key]["before"]
                after = tuple(effect[key]["after"])
                identifier = after[0]
                if table.get(identifier) != (None if before is None else tuple(before)):
                    raise ValueError
                if table.get(identifier) != after:
                    revision += 1
                table[identifier] = after
            for pair in effect.get("add", ()):
                pair = tuple(pair)
                if pair in memberships or pair[1] not in tags:
                    raise ValueError
                memberships.add(pair)
                revision += 1
            for pair in effect.get("remove", ()):
                pair = tuple(pair)
                memberships.remove(pair)
                revision += 1
            revision += 1  # Receipt insertion advances metadata only.
        if (
            kinds != actual_kinds
            or tags != actual_tags
            or memberships != set(connection.execute("SELECT draft_id,tag_id FROM TransactionTagMemberships"))
        ):
            raise ValueError
        if connection.execute("SELECT singleton,revision FROM TagState").fetchall() != [(1, revision)]:
            raise ValueError
        if connection.execute(
            "SELECT 1 FROM TransactionTagMemberships m LEFT JOIN DraftTransactions d ON d.draft_id=m.draft_id WHERE d.draft_id IS NULL LIMIT 1"
        ).fetchone():
            raise ValueError
    except (ValueError, KeyError, TypeError, IndexError, RecursionError):
        raise _error("tag_history_integrity") from None


def _validated_filter(store, value):
    try:
        if type(value) is not TagFilter:
            raise ValueError("tag_filter_invalid")
        value = value.canonical()
    except ValueError as exc:
        raise _error(str(exc)) from None
    _known_tags(store, tuple(sorted(set(value.include_tag_ids + value.exclude_tag_ids))))
    kinds = tuple(
        i
        for (i,) in store.connection.execute(
            "SELECT id FROM TagKinds WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id",
            (_json(value.exclude_kind_ids),),
        )
    )
    if kinds != value.exclude_kind_ids:
        raise _error("tag_kind_missing")
    return value


def filter_summary(tag_filter, kinds, tags):
    kind_map = {k.id: k for k in kinds}
    tag_map = {t.id: t for t in tags}

    def kind_label(identifier):
        k = kind_map[identifier]
        return k.name + (" (archived)" if k.archived else "")

    def tag_label(identifier):
        t = tag_map[identifier]
        return kind_label(t.kind_id) + ": " + t.name + (" (archived)" if t.archived else "")

    parts = []
    if tag_filter.include_tag_ids:
        parts.append(
            ("Any of " if tag_filter.include_mode == "any" else "All of ")
            + ", ".join(tag_label(i) for i in tag_filter.include_tag_ids)
        )
    if tag_filter.exclude_tag_ids:
        parts.append("Without " + ", ".join(tag_label(i) for i in tag_filter.exclude_tag_ids))
    if tag_filter.exclude_kind_ids:
        parts.append("No tag of kind " + ", ".join(kind_label(i) for i in tag_filter.exclude_kind_ids))
    if tag_filter.untagged:
        parts.append("Untagged (including archived memberships)")
    return "; ".join(parts) or "All transactions"


def _candidate_predicate(tag_filter, alias):
    clauses = []
    args = []
    if tag_filter.include_tag_ids:
        if tag_filter.include_mode == "any":
            clauses.append(
                f"EXISTS (SELECT 1 FROM TransactionTagMemberships tm WHERE tm.draft_id={alias}.draft_id AND tm.tag_id IN (SELECT value FROM json_each(?)))"
            )
            args.append(_json(tag_filter.include_tag_ids))
        else:
            clauses.append(
                f"(SELECT count(*) FROM TransactionTagMemberships tm WHERE tm.draft_id={alias}.draft_id AND tm.tag_id IN (SELECT value FROM json_each(?)))=?"
            )
            args.extend((_json(tag_filter.include_tag_ids), len(tag_filter.include_tag_ids)))
    if tag_filter.exclude_tag_ids:
        clauses.append(
            f"NOT EXISTS (SELECT 1 FROM TransactionTagMemberships tm WHERE tm.draft_id={alias}.draft_id AND tm.tag_id IN (SELECT value FROM json_each(?)))"
        )
        args.append(_json(tag_filter.exclude_tag_ids))
    if tag_filter.exclude_kind_ids:
        clauses.append(
            f"NOT EXISTS (SELECT 1 FROM TransactionTagMemberships tm JOIN TransactionTags tt ON tt.id=tm.tag_id WHERE tm.draft_id={alias}.draft_id AND tt.kind_id IN (SELECT value FROM json_each(?)))"
        )
        args.append(_json(tag_filter.exclude_kind_ids))
    if tag_filter.untagged:
        clauses.append(f"NOT EXISTS (SELECT 1 FROM TransactionTagMemberships tm WHERE tm.draft_id={alias}.draft_id)")
    return " AND ".join(clauses) or "1", args


def category_report(store, *, kind, start, end, tag_filter=TagFilter(), category_id=None, cancelled=None):
    if cancelled is not None and cancelled():
        raise _error("tag_report_cancelled")
    if kind not in {"expense", "income"} or type(start) is not date or type(end) is not date or start >= end:
        raise _error("tag_report_scope_invalid")
    validate_catalog(store.connection)
    value = _validated_filter(store, tag_filter)
    connection = store.connection
    categories = tuple(
        TaggedCategoryTotal(key, name, 0)
        for key, name in connection.execute(
            "SELECT key,name FROM Accounts WHERE role='category' AND kind=? ORDER BY name,key", (kind,)
        )
    )
    if category_id is not None and category_id not in {c.category_id for c in categories}:
        raise _error("tag_report_category_missing")
    # Query current effects, never filtered historical originals without inverses.
    scope = (
        " FROM JournalEntryFacts e JOIN JournalEntries j ON j.entry_id=e.entry_id "
        "JOIN CurrentJournalEntries current ON current.entry_id=e.entry_id AND current.active=1 "
        "JOIN JournalPostings p ON p.entry_id=e.entry_id JOIN Accounts a ON a.id=p.account_id "
        "WHERE e.reviewed=1 AND a.role='category' AND a.kind=? AND e.posting_date>=? AND e.posting_date<?"
    )
    args = [kind, start.isoformat(), end.isoformat()]
    if category_id is not None:
        scope += " AND a.key=?"
        args.append(category_id)
    link_count = "(SELECT count(*) FROM DraftJournalLinks dl WHERE dl.entry_id=e.entry_id)"
    ambiguous = connection.execute("SELECT count(*)" + scope + " AND " + link_count + "<>1", args).fetchone()[0]
    predicate, filter_args = _candidate_predicate(value, "dl")
    active = bool(value.include_tag_ids or value.exclude_tag_ids or value.exclude_kind_ids or value.untagged)
    filtered = scope
    if active:
        # Multiple source participants have no reviewed division of this category
        # posting. Refuse attribution rather than assign its full money to each.
        filtered += (
            " AND "
            + link_count
            + "=1 AND EXISTS (SELECT 1 FROM DraftJournalLinks dl WHERE dl.entry_id=e.entry_id AND "
            + predicate
            + ")"
        )
    rows = connection.execute(
        "SELECT j.key,e.entry_id,p.posting_ordinal,e.posting_date,e.description,a.key,a.name,p.amount_minor"
        + filtered
        + " ORDER BY e.posting_date,e.sequence,p.posting_ordinal",
        args + (filter_args if active else []),
    ).fetchall()
    keys = tuple(sorted({row[1] for row in rows}))
    linked = {}
    for entry, draft in connection.execute(
        "SELECT entry_id,draft_id FROM DraftJournalLinks WHERE entry_id IN (SELECT value FROM json_each(?)) ORDER BY entry_id,draft_id",
        (_json(keys),),
    ):
        linked.setdefault(entry, []).append(draft)
    memberships = {}
    for draft, tag in connection.execute(
        "SELECT m.draft_id,m.tag_id FROM TransactionTagMemberships m WHERE m.draft_id IN (SELECT l.draft_id FROM DraftJournalLinks l WHERE l.entry_id IN (SELECT value FROM json_each(?))) ORDER BY m.draft_id,m.tag_id",
        (_json(keys),),
    ):
        memberships.setdefault(draft, []).append(tag)
    direction = 1 if kind == "expense" else -1
    totals = {c.category_id: 0 for c in categories}
    postings = []
    for key, entry, ordinal, day, description, cat, name, amount in rows:
        if cancelled is not None and cancelled():
            raise _error("tag_report_cancelled")
        drafts = tuple(linked.get(entry, ()))
        tags = tuple(sorted({t for draft in drafts for t in memberships.get(draft, ())}))
        amount *= direction
        totals[cat] += amount
        postings.append(
            TaggedCategoryPosting(key, ordinal, date.fromisoformat(day), description, cat, name, amount, drafts, tags)
        )
    pending_scope = (
        " FROM DraftTransactions dl JOIN SourceObservations o ON o.row_id=dl.row_id "
        "JOIN DraftHeads h ON h.draft_id=dl.draft_id JOIN DraftVersions v ON v.version_id=h.version_id "
        "WHERE v.action<>'zero_reviewed' AND NOT EXISTS (SELECT 1 FROM DraftJournalLinks l JOIN CurrentJournalEntries c ON c.entry_id=l.entry_id AND c.active=1 WHERE l.draft_id=dl.draft_id) AND "
        + predicate
    )
    pending = connection.execute(
        "SELECT count(*)" + pending_scope + " AND o.observed_date>=? AND o.observed_date<?",
        filter_args + [start.isoformat(), end.isoformat()],
    ).fetchone()[0]
    undated = connection.execute(
        "SELECT count(*)" + pending_scope + " AND o.observed_date IS NULL", filter_args
    ).fetchone()[0]
    kinds = tuple(
        TagKind(i, n, bool(a)) for i, n, a in connection.execute("SELECT id,name,archived FROM TagKinds ORDER BY id")
    )
    tags = tuple(
        TransactionTag(i, k, n, bool(a))
        for i, k, n, a in connection.execute("SELECT id,kind_id,name,archived FROM TransactionTags ORDER BY id")
    )
    qualifications = [
        "All financial accounts, USD; reviewed current category postings use their accounting dates. "
        "Pending counts use source dates and add no money. Tag membership does not establish complete history."
    ]
    unresolved_rows, unresolved_sources = store._unallocated_activity_counts()
    if unresolved_rows:
        qualifications.append(
            f"Whole profile: {unresolved_rows} activity row(s) across {unresolved_sources} source(s) "
            "lack full allocation; this is not a matching-period pending count."
        )
    if ambiguous:
        qualifications.append(
            f"{ambiguous} category posting(s) have no single transaction attribution; "
            + (
                "excluded from this filtered result."
                if active
                else "included in unfiltered totals but cannot be attributed by tag."
            )
        )
    if undated:
        qualifications.append(
            f"{undated} matching pending transaction(s) have no source date and cannot be placed in this period."
        )
    return TaggedCategoryReport(
        start,
        end,
        kind,
        value,
        tuple(
            TaggedCategoryTotal(c.category_id, c.name, totals[c.category_id])
            for c in categories
            if category_id is None or c.category_id == category_id
        ),
        sum(totals.values()),
        tuple(postings),
        pending,
        ambiguous,
        tuple(qualifications),
        filter_summary(value, kinds, tags),
        kinds,
        tags,
        undated,
    )

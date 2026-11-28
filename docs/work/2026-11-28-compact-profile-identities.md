# Compact relational identities and source provenance

Date: 2026-11-28. Roadmap scope: V2-2/3/4/5/6 persistence and performance.
Components: desktop client store, admission, commands/readers and verification.
Authorization: owner requested an optimized proposal and explicitly authorized
another database reset for this restructuring. This record proposes the work;
implementation, reset and runtime replacement have not begun.
Implementation: proposed.
Automated verification: read-only storage census and original-byte/hash checks;
no replacement-schema or runtime tests yet.
Design verification: no intended navigation or interaction change; existing
import, review, transfer, report and recovery journeys must remain usable.
Independent review: ledger design investigation and integrity review of current
identity, parity, receipt and ownership boundaries; implementation review pending.
Owner acceptance: pending proposal discussion and eventual integrated testing.
Release authorization: not authorized.

## Scope and controlling decisions

Use compact database-local integers for relational identities and preserve
content/stable logical identities as separately constrained data. Apply this
consistently through sources, facts, drafts, authored accounts/categories,
journals, allocations, review/transfer events and their histories. A source-only
conversion would leave repeated long keys in downstream relationships.

Keep exact money, dates, every evidence occurrence and original bytes. Preserve
complete typed SQL facts for routine reads, separate unposted candidates from
posted authority, and retain immutable evidence snapshots for audit/recovery.
No ordinary read, grouping, preflight or report may decode archived evidence to
recover identity or facts. This is a physical identity/storage change, not a
change to financial or parser policy, signing, backend APIs or archive naming.

The owner has authorized a reset rather than conversion of the populated
development profile. Do not copy source/fact/review/account rows into a replacement,
build compatibility views/adapters, or silently reset an incompatible profile.
Keep the currently implemented format-33 contract accurate until replacement.
The new schema has a fresh explicit format and Alembic starting revision; normal
small forward migrations continue from that baseline. Retain historical revision
fingerprints unchanged as historical evidence, not a runnable old-format branch
or reset-on-open fallback.

### Measured reason for the change

The authorized read-only populated census found 946 distinct originals, with
every external and embedded file hash/size matching and no missing/extra files.
Database allocation is approximately 513.3 decimal MB: embedded-original table
220.4 MB, evidence JSON table 30.4 MB, queryable source-fact tables 87.9 MB, draft
tables 26.3 MB, all indexes 147.4 MB, and other storage 1.0 MB. There are no free
pages. These are rounded allocation categories, not projected savings.

The fact store contains 162,776 location associations but only 49,343 distinct
complete typed location values within their source. Raw-value associations total
145,795 but their repeated UTF-8 payload would save only 128,475 bytes through
per-source interning, before dictionary/association overhead. Do not introduce a
raw-string dictionary. Two observation indexes have exactly the same columns and
order; one redundant copy occupies approximately 3.3 MB.

## Proposed storage model

### Entity identity

- Entity tables use a declared `INTEGER PRIMARY KEY`; SQLite supplies a signed
  64-bit ID and stores small positive keys compactly. Avoid `BIGINT PRIMARY KEY`
  (which lacks SQLite's rowid-alias behavior) and avoid `AUTOINCREMENT` unless a
  concrete never-reuse requirement is established.
- Sources and declarations each retain their own `sha256 BLOB NOT NULL UNIQUE`
  with `CHECK(typeof(sha256)='blob' AND length(sha256)=32)` or equivalent strict
  enforcement; a BLOB declaration and length alone do not reject TEXT. Keep the
  digest on its owning entity, rather than adding a generic global hash registry.
  A one-to-one snapshot/fact root
  can use `source_id` itself as its integer primary/foreign key.
- Source nodes retain their stable logical identity once, with its required
  source/kind association, while sections, observations, fragments and components
  reference integer node/parent keys. Actual SHA-256 identities use 32-byte BLOBs;
  meaningful public string keys and UUIDs retain their domain format. Do not
  assume every existing identifier is a SHA-256 value.
- Draft/version, account/category, journal/event and request entities keep a
  stable public/logical key only where their domain, serialized proof or external
  contract requires it. All relational references use their integer storage IDs.
  Do not manufacture a hash for every association or replace a natural small code
  merely to make every table look the same.
- Draft versions use an explicit per-draft version ordinal, with the initial
  candidate at zero, rather than a circular draft/initial-version reference.
  Keep current heads and predecessor relationships constrained to their draft.
- Small composite association tables, such as `(version_id, blocker_code)` and
  `(node_id, field_code, ordinal)`, should use their natural composite primary
  keys and benchmark `WITHOUT ROWID`. Large blob/entity/history tables retain
  rowid storage. Preserve explicit history sequence/ordering; never infer domain
  chronology from unrelated entity allocation or assume implicit rowid exists.

Conceptual shape (other typed columns and ownership constraints omitted here):

```text
Sources(id INTEGER PK, sha256 BLOB UNIQUE, original_bytes, ...)
Definitions(id INTEGER PK, sha256 BLOB UNIQUE, declaration_bytes, ...)
EvidenceSnapshots(source_id INTEGER PK/FK, definition_id INTEGER FK,
                  sha256 BLOB, evidence_json, ...)
SourceNodes(id INTEGER PK, source_id INTEGER FK, logical_id BLOB UNIQUE, kind)
SourceObservations(id INTEGER PK/FK -> SourceNodes, section_id INTEGER FK, ...)
DraftTransactions(id INTEGER PK, observation_id INTEGER UNIQUE FK, ...)
DraftVersions(id INTEGER PK, draft_id INTEGER FK, prior_version_id INTEGER FK, ...)
DraftVersionBlockers(version_id INTEGER FK, code, PRIMARY KEY(version_id, code))
```

### Provenance and relational constraints

Benchmark two compact location layouts before selecting the final DDL: inline
typed values in the integer-key association table, versus source-scoped unique
location entities plus `(node_id, field, ordinal, location_id)` links. Choose
interning only if it reduces net allocated storage with acceptable complete
evidence-read/import costs. Repetition counts alone do not establish savings.

If interned, location equality includes source identity, kind and every typed
field (including sheet, image digest/fingerprint version, region coordinates,
ordinal and null/presence distinctions). Links retain field association, order
and multiplicity. A nullable multi-column UNIQUE constraint is insufficient for
exact deduplication. Use an explicitly canonical comparison/identity strategy
and verify the complete value on any digest-based match.

Remove duplicated source keys when ownership is unambiguously derived. Where
retaining `source_id` materially improves source-scoped reads, enforce coherence
with composite ownership FKs/constraints or equivalent verified guards. Independent
valid references to source A and node B must not permit cross-source attachment.
Enforce draft/version/head and prior-version ownership as well.

Journal posting allocations can currently refer to an imported observation or a
derived financial observation, such as loan principal. Preserve that distinction:
use explicit `source_observation_id` and `derived_observation_id` foreign keys
with a constraint requiring exactly one. Do not turn all allocations into
source-observation FKs or invent synthetic imported rows for derived facts.

Keep exact raw text in the complete SQL facts and evidence archive. Do not add
text interning, JSON compression or lossy provenance reduction to this packet.

### Efficient reads and stable audit boundaries

Resolve source digests/logical keys in bulk at import and service boundaries;
pass integer IDs through internal SQL joins. Fetch required boundary identities
using joins or bounded set queries, never one lookup per row and never through
an always-loaded full-profile identity dictionary. Snapshot-owned reuse retains
the existing connection/generation/revision rules.

Hashes in original evidence, canonical JSON manifests, proposals, request/effect
receipts and recovery proofs remain stable domain identities. Database-local IDs
must not change canonical evidence hashing or become portable IDs. Any deliberately
changed digest recipe requires an explicit domain/recipe version. In-memory local
references require profile/session/revision binding, including across reset.

Rewrite admission/parity comparisons as canonical semantic projections: derive
expected facts independently from the validated envelope, join stored facts to
their logical identities, and compare complete typed inventories. Do not derive
expected facts from the database's own identity mapping. Detect missing/extra
nodes, associations, candidates and histories, corrupted mappings, wrong source
ownership and duplicate occurrences. Identical originals imported in different
orders must produce equivalent logical inventories despite different local IDs.

Original, declaration, snapshot, typed facts and initial drafts still commit
atomically. Unique digests enforce exact retry identity; conflicting saved
evidence/definition/suffix refuses. Never use replacement writes that can silently
replace the previously admitted source. Preserve cancellation, uncertain-commit
receipt reconciliation and append-only financial histories.
Update exact trigger/change-count guards with the revised DML; do not bypass
them because the physical row inventory has changed.

Each index must serve a uniqueness/ownership requirement or a measured query.
Remove the demonstrated duplicate, then check overlap and leading-key coverage
against import, review, transfer, report and audit plans. Do not remove necessary
child/foreign-key or source-scoped indexes merely because integers are smaller.

## Cohesive implementation chunks

| Chunk | Deliverable | Gate before its logical commit |
| --- | --- | --- |
| 1. Identity/DDL foundation | Final key inventory, digest codec, new fresh schema and strict fingerprint; compact source/fact keys, ownership constraints and chosen location layout. One integrator owns shared store/schema files. | Synthetic exact-shape/FK/type checks, null/ownership corruption cases, inline-versus-interned location measurement and unchanged original-byte hashing. |
| 2. Atomic import and independent admission | Bulk logical-to-local mapping, complete SQL fact/candidate insertion, semantic parity, idempotent retry and cancellable full audit. | Different import orders, zero/empty/nonactivity sources, missing/extra/corrupt mappings, rollback/cancellation, conflicting exact retries and bounded query counts. |
| 3. Financial lifecycle and relational consumers | Integer references across accounts, drafts, postings, allocations, review/transfer/specialist histories and service readers; stable canonical manifests/receipts. | Balanced exact journals, unique active consumption, source versus derived allocations, correction/withdrawal/repost, stale bases, category rename, statement/profile bulk operations and uncertain COMMIT reconciliation. |
| 4. Storage/index and integrated verification | One index inventory, cold/warm SQL plans and query counts, no ordinary evidence-blob reads, scale latency/storage census. Update current contracts only when implementation is coherent. | Fresh private full-archive reimport; compare logical source/candidate/accounting results, file hashes, table/index sizes and import/audit/review/transfer/report latency. Independent integrity review plus native import/review/transfer/report/recovery walkthrough and clean process shutdown. |
| 5. Authorized clean reset and handoff | Fresh profile identity and installed signed parsers, verified launcher/runtime, preserved Originals/settings/catalog. No old-row copy or compatibility runtime. | All prior gates pass; old application/services/workers stopped; explicit target and SQLite sidecars handled consistently; Originals pre/post hashes match; new open/save/backup/restore pass. Report exact reset scope and measured result. |

Chunks may involve several focused commits; no broken intermediate schema is
activated in the owner's workspace. Do not treat planning/design review as
verification of the eventual implementation.

## Reset and measurement boundaries

Reset only the explicitly selected development database after verification.
Database-local accounts, bindings, categories, review/posting/transfer decisions
and history are discarded rather than replayed. Preserve the managed Originals
tree, signed parser catalog/trust configuration, application preferences and
managed-import settings. Revalidate preferences against the new profile identity;
do not carry an admission certificate, queued proposal or old local integer ID.
Keep an offline recoverable old database until the replacement has been verified;
it is not opened by the new runtime or used to populate the new profile.

Full-archive development writes use explicitly isolated disposable profiles and
input copies, with private artifacts kept outside Git. The current populated
profile and Originals remain read-only during design/implementation measurement.
Do not consume or reorganize the owner's Originals to run a benchmark. The final
handoff is fresh and parser-ready; a populated disposable verification profile
does not become the owner's workspace by copying its database into place.

Record physical DB/table/index allocation, logical blob sizes, full import time
and batch-progress curve, full startup audit, cold/warm reads and complete save/
refresh/paint timings under equivalent conditions. Confirm zero original/evidence
blob reads on ordinary paths. No fixed percentage saving or latency improvement
is promised before the rebuilt profile is measured; original bytes themselves
remain the same size. Check native Windows behavior and raw process exits;
other-platform results and owner acceptance remain separate.

## Review and remaining work

Ledger/integrity investigation found that public logical identities, canonical
proofs, source/derived allocation targets, semantic parity and ownership need
explicit handling rather than a mechanical TEXT-to-INTEGER replacement. Those
requirements are incorporated above. Implementation and independent diff review
remain pending. Independent review of the written proposal found no material
design blockers; its digest-storage type enforcement clarification is included.
This proposal introduces no new product feature or user approval
gate; the current user request asks for the proposal, not execution of the reset.

SQLite references: [rowid storage and INTEGER PRIMARY KEY](https://www.sqlite.org/rowidtable.html),
[AUTOINCREMENT semantics](https://www.sqlite.org/autoinc.html), and
[WITHOUT ROWID tradeoffs](https://www.sqlite.org/withoutrowid.html).

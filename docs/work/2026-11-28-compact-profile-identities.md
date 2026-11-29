# Compact relational identities and source provenance

Date: 2026-11-28. Roadmap scope: V2-2/3/4/5/6 persistence and performance.
Components: desktop client store, admission, commands/readers and verification.
Authorization: owner requested an optimized proposal and explicitly authorized
another database reset for this restructuring. This record tracks the work;
implementation was authorized on November 28 after the three adjacent cleanups
below were added. Reset and runtime replacement followed integrated verification.
On November 28 the owner also agreed to remove persisted JSON extraction
snapshots, retain complete immutable SQL facts and their canonical fingerprints,
and use explicit original re-extraction for suspected damage/parser upgrades.
Implementation: complete; proposal update committed before source changes.
Automated verification: compact schema, canonical/source/financial controls,
fresh full-archive import, the full combined V2 regression and final pinned
launcher/handoff checks pass. Detailed results and limits follow below.
Design verification: fresh native screenshot discovery and informed rechecks
cover import context, review, transfers, reports and original access. Findings
about target reveal, date qualification and transfer feedback are resolved.
Independent review: source, financial, admission and error-path implementation
reviews pass their focused controls; populated backup/restore matches all 76
tables. The last selection/recovery corrections pass independent rechecks.
Owner acceptance: storage direction agreed; integrated implementation testing pending.
Release authorization: not authorized.

Final handoff: empty format-34 owner profile installed after verification, with
authenticated parsers, unchanged Originals/catalog/settings and a verified
offline format-33 database backup. No previous financial rows were copied.

## Scope and controlling decisions

Use compact database-local integers for relational identities and preserve
content/stable logical identities as separately constrained data. Apply this
consistently through sources, facts, drafts, authored accounts/categories,
journals, allocations, review/transfer events and their histories. A source-only
conversion would leave repeated long keys in downstream relationships.

Keep exact money, dates, every evidence occurrence and original bytes. Preserve
complete typed SQL facts for routine reads, separate unposted candidates from
posted authority, and retain immutable extraction revisions in those SQL facts.
Remove `EvidenceSnapshots.content` rather than retaining or compressing a second
complete parsed representation. Original bytes, declarations, extraction metadata
and canonical fingerprints remain. No ordinary read, grouping, preflight or
report may reparse originals or reconstruct a complete extraction to recover
identity or facts. This is a physical identity/storage change, not a
change to financial or parser policy, signing, backend APIs or archive naming.

The owner has authorized a reset rather than conversion of the populated
development profile. Do not copy source/fact/review/account rows into a replacement,
build compatibility views/adapters, or silently reset an incompatible profile.
Format 33 is refused by the replacement runtime. The new schema has a fresh
explicit format and Alembic starting revision; normal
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
  Each extraction revision has a separate integer identity and fingerprint;
  its one-to-one fact header can use `extraction_id` as its primary/foreign key.
- Source nodes retain their stable logical identity once, with its required
  extraction/kind association, while sections, observations, fragments and
  components reference integer node/parent keys. Namespace logical node identity
  by extraction; the same logical ID may recur in another revision. Actual
  SHA-256 identities use 32-byte BLOBs;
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
Sources(id INTEGER PK, sha256 BLOB UNIQUE, size, suffix, ...)
SourceOriginals(source_id INTEGER PK/FK, original_bytes)
Definitions(id INTEGER PK, sha256 BLOB UNIQUE, declaration_bytes, ...)
SourceExtractions(id INTEGER PK, source_id INTEGER FK, definition_id INTEGER FK,
                  canonical_sha256 BLOB, canonical_version, extraction_versions, ...)
CurrentExtractions(source_id INTEGER PK/FK, extraction_id INTEGER FK)
ExtractionActivations(id INTEGER PK, source_id INTEGER FK,
                      prior_extraction_id INTEGER FK, extraction_id INTEGER FK, ...)
SourceFacts(extraction_id INTEGER PK/FK, complete_typed_header, ...)
SourceNodes(id INTEGER PK, extraction_id INTEGER FK, logical_id BLOB, kind,
            UNIQUE(extraction_id, logical_id))
SourceObservations(id INTEGER PK/FK -> SourceNodes, section_id INTEGER FK, ...)
DraftTransactions(id INTEGER PK, observation_id INTEGER UNIQUE FK, ...)
DraftVersions(id INTEGER PK, draft_id INTEGER FK, prior_version_id INTEGER FK, ...)
AssessmentRuns(id INTEGER PK, extraction_id INTEGER FK, rule_version,
               input_sha256 BLOB, result_sha256 BLOB, ...)
AssessmentFindings(run_id INTEGER FK, ordinal, code, ...)
```

### Provenance and relational constraints

Benchmark two compact location layouts before selecting the final DDL: inline
typed values in the integer-key association table, versus extraction-scoped unique
location entities plus `(node_id, field, ordinal, location_id)` links. Choose
interning only if it reduces net allocated storage with acceptable complete
evidence-read/import costs. Repetition counts alone do not establish savings.

If interned, location equality includes extraction identity, kind and every typed
field (including sheet, image digest/fingerprint version, region coordinates,
ordinal and null/presence distinctions). Links retain field association, order
and multiplicity. A nullable multi-column UNIQUE constraint is insufficient for
exact deduplication. Use an explicitly canonical comparison/identity strategy
and verify the complete value on any digest-based match.

Remove duplicated source/extraction keys when ownership is unambiguously derived.
Where retaining them materially improves scoped reads, enforce coherence
with composite ownership FKs/constraints or equivalent verified guards. Independent
valid references to extraction A and node B must not permit cross-extraction
or cross-source attachment.
Enforce draft/version/head and prior-version ownership as well.

Journal posting allocations can currently refer to an imported observation or a
derived financial observation, such as loan principal. Preserve that distinction:
use explicit `source_observation_id` and `derived_observation_id` foreign keys
with a constraint requiring exactly one. Do not turn all allocations into
source-observation FKs or invent synthetic imported rows for derived facts.

Keep exact raw text in the complete SQL facts and exact original files. Do not
add text interning, JSON compression or lossy provenance reduction to this packet.

### Canonical SQL extraction record

Compute a versioned canonical extraction fingerprint from the independently
validated in-memory parser result before projecting it into SQL. Persist that
fingerprint and complete extraction metadata, not a copy of the JSON bytes.
Reconstruct the complete model from independently read SQL facts during import
and compare the canonical result before admitting the extraction. This gate must
detect omissions in the projection itself, not merely compare rows with the same
incomplete projector's expected rows.

The canonical codec explicitly defines fields/defaults, ordered occurrences,
optional/present/unknown distinctions, text encoding and finite geometry values.
Retain raw text exactly; do not trim or normalize literal source values. Normalize
geometry signed zero consistently before fingerprinting, or preserve its sign
explicitly. A source review confirmed that SQL retains all current model fields,
but SQLite REAL changes permitted `-0.0` to `0.0`; current tuple equality does not
prove canonical-byte equality. Canonical codec/semantic recipe versions must be
independent of incidental Python model/JSON library formatting and local IDs.

Explicit audit reconstructs each complete extraction from SQL and verifies its
recorded fingerprint, ownership, complete inventory and financial histories.
This detects mismatches; it no longer compares two independently retained full
parsed representations. Do not claim that a hash reconstructs missing facts or
proves the parser interpreted a PDF correctly. Ordinary views continue focused
SQL reads without complete-model construction.

Damage recovery first verifies original bytes/declaration identities. An exact
reparse may reproduce a historical extraction only if its full fingerprint and
historical identity bindings can be verified. If the decoder is unavailable or
the result differs, report that limit and stage a new extraction or use verified
backup recovery; do not silently overwrite the old result. Recovery is explicit
and exceptional, not a startup/click fallback. Preserve export/recovery of a
verified intact original even when unrelated parsed facts need repair.

### Supersession boundary

An original file is immutable; an extraction is a versioned interpretation of
that file. Every parsed node/fact belongs to an extraction revision, while
reviewed decisions, journals, allocations, source-value proofs and receipts
retain the exact immutable extraction references used when they were saved.
Changing the current extraction must never retarget historical references.
Serialized references identify the extraction as well as the logical node; a
bare row hash cannot resolve ambiguously across revisions. Namespace derived
candidate/version identities by extraction or include the extraction fingerprint
in their explicitly versioned identity recipe.

A candidate extraction is written and independently verified atomically. It
supplies no live pending candidates, account/binding authority or financial
effects until activated. Initial activation records an append-only activation
event and publishes the source's current extraction together. Future activation
compares the expected current head/profile revision, records the reviewed basis
and updates the head in one transaction; proposals/read models are invalidated.
Rollback is another guarded activation, not deletion or financial reversal.

The immediate cleanup implements revision ownership, canonical reconstruction,
initial activation and head-aware reads. General reparse matching, replacement
activation and its conflict-review UI are a separate future workflow. A reparse
comparison may be reconstructed on demand; replacement activation remains
explicitly unavailable until cross-revision occurrence/consumption semantics
have been implemented and independently verified. Catalog updates and exact-source
retry never implicitly create or activate a new interpretation.

Design that later workflow around durable source transaction occurrences,
separate from extraction-row IDs. Map proven corresponding observations directly
to an occurrence, not through recursive chains of old/new row aliases. Monetary
consumption is checked across revisions for that occurrence; each allocation
still retains its exact historical observation proof. Repeated observations keep
their multiplicity, and a revision cannot map two financial observations onto
one occurrence. The later implementation needs an explicit occurrence entity,
source/extraction-coherent links and ownership/uniqueness constraints; do not
enable replacement activation merely by changing the head in the initial schema.

Current row IDs can depend on extraction/declaration identity, so a different row
ID is not proof of new activity. Equal date/amount/description is insufficient
proof of correspondence. Unique unchanged observations with reliable source
anchors may propose one-to-one matches. Changed amounts/signs/date roles/account
meaning/components or material qualifications, missing consumed rows, unmatched
new rows, duplicate ambiguity and split/merge cases require explicit resolution.
Changed sections/periods/endpoints also affect bindings, opening/value decisions
and completeness. Do not automatically redistribute consumption, change posted
amounts or create balancing entries. All affected decisions must be accounted
for before replacement activation; unchanged correspondence alone grants no new
posting authority.

### Additional structural cleanups approved November 28

1. **Version assessments separately from extraction.** The existing projection
   persists `source_quality_findings()` and `summary_shape_blockers()` outputs
   among immutable source facts, then audits with today's unversioned helpers.
   Separate these derived results from the canonical extraction model. Persist
   assessment-run identity, rule/recipe version, exact extraction/input fingerprint
   and result fingerprint, with findings owned by that run. Candidate derivation
   also binds the extraction identity/fingerprint and recipe version. Rule changes
   must not relabel the retained extraction or require PDF decoding. Preserve
   historical decisions' rule basis; current assessments have explicit heads and
   revision-bound invalidation. Test a changed policy with unchanged extraction,
   stable historical findings, incorrect run inputs and independent result audit.
2. **Derive current draft readiness.** Roughly 93,000 initial blocker rows mostly
   repeat generic requirements. Replace these repeated defaults with the candidate
   recipe and set-based current readiness from facts, binding/purpose/date decisions,
   consumption and relevant assessments/preferences. Preserve actual authored
   interpretations, reasons, consent and history. Historical baseline requirements
   remain reproducible under their recipe; do not present initial defaults as
   current unresolved state. Test bind/unbind, category/purpose/date changes,
   posting/withdrawal and policy/preference revisions. Update mandatory triggers,
   exact DML guards and independent audit together; do not add per-row reads.
3. **Separate original BLOBs from source metadata.** Keep identity/size/suffix in
   `Sources`; a one-to-one immutable `SourceOriginals` table owns bytes in the same
   profile. Import commits complete pairs atomically; audit verifies digest, byte
   length and exact inventory. Ordinary SQL operations cannot read that BLOB table.
   This clarifies and enforces access boundaries; no byte or speed saving is
   asserted before measurement. Viewing/export/reparse/recovery explicitly obtains
   verified original bytes and need not reconstruct unrelated extraction facts.

These are implementation requirements, not additional product features. Retain
confirmed financial request/effect receipts and journal manifests with their
independent verification; retiring journal JSON is outside this packet.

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
expected facts independently from the validated in-memory extraction, join stored
facts to their logical identities, and compare complete typed inventories. Do not derive
expected facts from the database's own identity mapping. Detect missing/extra
nodes, associations, candidates and histories, corrupted mappings, wrong source
ownership and duplicate occurrences. Identical originals imported in different
orders must produce equivalent logical inventories despite different local IDs.

Original, declaration, extraction metadata, typed facts and initial drafts still commit
atomically. Unique digests enforce exact retry identity; conflicting saved
extraction/definition/suffix refuses. Never use replacement writes that can silently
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
| 1. Identity/DDL foundation | Final key inventory, digest/canonical codec, new fresh schema and strict fingerprint; source metadata/original BLOB separation, extraction revisions/current heads, versioned assessment runs, compact fact keys, ownership constraints and chosen location layout. No retained extraction JSON or repeated initial blocker inventory. One integrator owns shared store/schema files. | Synthetic exact-shape/FK/type checks, null/ownership corruption cases, inline-versus-interned location measurement, unchanged original-byte hashing and complete model/SQL/canonical reconstruction across every evidence variant. |
| 2. Atomic import and independent admission | Bulk logical-to-local mapping, complete original/fact/candidate insertion, initial activation, canonical parity, independently versioned assessments, idempotent retry and cancellable full audit. | Different import orders, zero/empty/nonactivity sources, missing/extra/corrupt mappings or BLOB pairs, rollback/cancellation, conflicting exact retries, inactive facts excluded from live work, policy-only changes without reparse, unsupported replacement activation refused and bounded query counts. |
| 3. Financial lifecycle and relational consumers | Integer references across accounts, drafts, postings, allocations, review/transfer/specialist histories and service readers; set-based current readiness and stable canonical manifests/receipts. | Balanced exact journals, unique active consumption, source versus derived allocations, correction/withdrawal/repost, current blocker transitions, stale bases, category rename, statement/profile bulk operations and uncertain COMMIT reconciliation. |
| 4. Storage/index and integrated verification | One index inventory, cold/warm SQL plans and query counts, no ordinary original-blob reads/full extraction reconstruction, scale latency/storage census. Update current contracts only when implementation is coherent. | Fresh private full-archive reimport; compare logical source/candidate/accounting results, file hashes, canonical extraction fingerprints, table/index sizes and import/audit/review/transfer/report latency. Explicit reparse comparison, corruption refusal, verified-original recovery and backup/restore; independent integrity review plus native journeys and clean process shutdown. |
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
refresh/paint timings under equivalent conditions. Confirm zero original-blob
reads/full extraction reconstruction on ordinary paths. No fixed percentage saving or latency improvement
is promised before the rebuilt profile is measured; original bytes themselves
remain the same size. Check native Windows behavior and raw process exits;
other-platform results and owner acceptance remain separate.

## Review and remaining work

Ledger/integrity investigation found that public logical identities, canonical
proofs, source/derived allocation targets, semantic parity and ownership need
explicit handling rather than a mechanical TEXT-to-INTEGER replacement. Those
requirements are incorporated above. Implementation and independent diff review
are recorded below. Independent review of the written proposal found no material
design blockers; its digest-storage type enforcement clarification is included.
Following the owner's removal decision, evidence review identified complete
relational coverage and the signed-zero canonicalization gap. Ledger/integrity
design review identified extraction-scoped uniqueness, immutable historical
references and cross-revision consumption as prerequisites for supersession;
the boundary above incorporates those findings. General replacement activation
is deferred rather than presented as an implemented parser-upgrade feature.
The owner approved the expanded proposal and instructed implementation to begin.
No additional feature approval gate is introduced. The authorized external reset
and parser-ready runtime handoff follow integrated checks; they have not occurred.

### Implementation ownership

- Primary integrator: this record/planning links, lifecycle/migrations,
  service/desktop integration, logical commits and final authorized handoff.
- Ledger: profile store, transaction/resolution schema, draft/financial writers,
  consumers, histories/receipts and focused financial tests.
- Evidence: source facts, canonical extraction codec/reconstruction, versioned
  assessments and focused evidence tests. Freeze shared table/API contracts with
  ledger before integrating writers.
- Integrity: independent staged/integrated persistence and financial review.
  Fresh native usability review follows implemented journeys; implementation
  agents do not attest owner acceptance. Specialists do not recursively delegate.

### Implementation evidence

- Original-byte foundation: `v2_source_originals.read_source_original` reads
  bounded, digest-verified original bytes from the new metadata/BLOB pair without
  extraction/declaration dependencies or write/admission authority. Native runtime
  callers are not rewired yet. Fourteen isolated SQLite tests pass for missing,
  corrupted, incorrectly typed, oversized and cancelled reads and zero writes.
  Independent integrity review found an unbounded TEXT-length evaluation before
  refusal; short-circuit CASE guards and a regression test resolve that finding.
  Focused Ruff checks/format pass on Windows with the locked client environment.
- Portable allocation reference foundation: a finite V2 codec binds source,
  canonical extraction fingerprint and logical observation identity, with a
  separate namespace for derived allocations. It does not change the generic
  ledger kernel or grant posting authority. Thirty-seven focused round-trip,
  malformed/version/namespace tests and independent static integrity review pass.
  Financial constructors/resolvers are being integrated separately.
- Financial schema/identity foundation: integer archive/account/financial/history
  tables and pinned-snapshot bulk identity resolution pass thirteen isolated
  tests. Independent review found claim-owner and journal-version/entry ownership
  gaps; required INSERT guards and cross-owner/candidate-link regression checks
  resolve them. Predecessors enforce chronological append order independently of
  a current financial head. Runtime wiring/mandatory projections remain separate
  integration work; the owner's profile has not been opened or modified.
- Extraction foundation: canonical codec, integer-key complete SQL projection,
  extraction-qualified DTOs, initial heads and separate versioned assessment runs
  pass 86 focused evidence/canonical/layout tests. Independent review verified
  repairs for section-kind and same-valued parent-lineage corruption, unintended
  savepoint commits and raw validation error exposure. Full-audit reconstruction
  uses 29 queries for either one or twenty sources in the isolated scale control;
  whole-profile peak memory and real-archive timing are still unmeasured. A
  synthetic cardinality-matched location comparison measured inline allocation
  at 7,446,528 bytes versus 9,170,944 for an interned dictionary plus ordered links;
  keep compact inline locations. This is a synthetic type mix, not a promised
  populated-profile saving. Parser pilot's focused pure-evidence checks also
  pass (58 tests); signed-catalog/store integration remains pending.
- Journal foundation: immutable canonical manifests materialize integer-keyed
  postings/typed source-or-derived allocations; a required connection-owned
  validator uses exact Python integer balance and fails closed when unavailable.
  Seventeen focused tests cover malformed raw writes, large balanced sums,
  rollback/corrections, normalized parity and exact retry. Independent review
  found sequence/current-head retry omissions and NULL/overflow SQL guards;
  selected reads now verify chronology/activity against history and the validator
  rejects malformed manifests without floating arithmetic. Finite source-use and
  binding readers project portable references; their controls are also exercised
  by the focused financial-read tests. Runtime integration remains in progress.
- Candidate foundation: extraction-bound recipe v2 preserves complete version-zero
  candidates/effects/claims/membership without repeated initial blocker rows.
  Seventeen focused tests and independent review pass. Two-query current summaries
  report interpretation/zero/component/account requirements, while the existing
  ordinary/specialist preflight retains date consent and posting authority. Initial
  inventory audit uses seven queries for either one or twenty sources and verifies
  actual claimed-row identities independently. Public store integration is pending.
- Account/overlap/report helper ports: eight focused checks pass for integer
  binding/history joins, physical-versus-portable pair ordering, exact saved-set
  retry, two-query current report scalars, six-query journal index and exact
  positive `2**63` aggregate fallback. Independent review caught a binary-versus-
  text digest comparison on overlap retry; corrected and covered by the complete
  retry path. Import-account freshness now uses the mandatory profile identity/
  revision rather than serializing eight complete tables. Full store revision
  trigger coverage and native journeys remain integration gates.
- Original access integration: preview, embedded/external opening and recovery
  now use bounded, digest-verified `SourceOriginals` bytes without loading parsed
  facts. The profile actor grants that narrow byte access explicitly; ordinary
  commands retain their BLOB-read denial. Thirty-one focused checks pass,
  independently repeated by integrity review, including damaged extraction
  recovery, cancellation and actor shutdown. Windows Qt checks so far use
  offscreen rendering; native screenshot discovery remains pending. Recovery
  does not turn schema refusal into an admission bypass.
- Review/transfer/report helper integration: 42 focused checks pass for typed
  pending intents, resolution endpoints/actions/receipts, ordinary corrections
  and withdrawals, selected transaction reads and drill-down. Independent review
  verifies exact retry, selected ownership and cancellation/rollback controls.
  Source-count-independent controls retain one coherent read/write snapshot and
  deny archive/proof reads on ordinary paths. Existing whole-store journeys and
  native verification remain separate integration gates.
- Loan/origination integration: 39 checks pass for source landing reads,
  component review, ordinary acquisition and deferred bank-funded setup. Another
  35 task-queue/origination desktop checks pass with Windows offscreen Qt.
  Independent review repeated nine acquisition tests and four setup rollback,
  stale-preview and ownership cases. It found a same-original/different-extraction
  pointer gap; history now verifies the exact saved context fingerprint, with
  regression cases for both normal and bank-funded events. Bank funding preserves
  the distinct bank receipt and loan-statement proof contexts. Native screenshot
  discovery remains pending.
- Initial real-archive scale control imports 946/946 original-document copies
  into a fresh isolated profile in 167.91 seconds, including local managed filing.
  Owner input hashes remain unchanged. Initial DB size is 262,037,504 bytes versus
  the read-only older profile's 513,269,760 bytes; original byte payload remains
  219,458,039 bytes. This run preceded completed statement-value writer ports:
  its 176 automation refusals require a new clean import before final parity.
- Startup profiling on that disposable profile found four full extraction
  fingerprints per source, rather than SQL or original-byte reads, dominated
  compute. Private audit handoff now reuses only the exact frozen verified model
  within the same connection/generation/write count. Public/foreign-object paths
  retain defensive checks. Fixed codec grammar prefixes are encoded once with
  identical v1 fingerprints. Ninety-five focused checks and independent review
  pass, including byte-format goldens, foreign-object refusal and expiry. An
  independent fresh-process read-only audit improved from 19.2234 to 10.1688
  seconds with 946 fingerprints instead of 3,784; 531 read statements and 17
  PRAGMAs remain unchanged. Peak RSS stays about 470 MiB and remains an explicit
  resource limit; reduced repeated CPU does not establish reduced peak memory.
- Integrated financial review: typed Store import/binding/posting, source and
  derived allocations, histories, continuing-account identity, source values,
  openings, reconciliation and backup publication have a targeted independent
  review. Its inherited full-rollback error finding is resolved: vanished
  savepoints no longer mask the original failure, failed scopes invalidate
  caches and a lost COMMIT response remains uncertain for actor reconciliation.
  Independent recheck passes 55 focused error/cancellation/opening tests. Existing
  anchor/value/reconciliation families pass 166 checks together; binding,
  consolidation and settlement families pass 59, plus 13 accountless/binding
  checks. These are targeted controls, not an exhaustive Store attestation.
- Raw audit inventory fetches now check cancellation before and after each
  2,048-row batch and close their cursor explicitly. Thirty-six updated complete
  admission tests preserve every-table corruption, parent ownership, head,
  generation/rollback expiry, cancellation and release-before-financial checks.
- A second clean original-file import completes 946/946 in 298.01 seconds,
  including managed filing and all 176 statement-summary values. Twenty-five
  loan journals post; 47 cases correctly require review (46 unsupported automatic
  cases and one origination). This supersedes the first incomplete automation
  run for integration parity; the two timings are not equivalent workloads.
  Before manual review the database is 262,393,856 bytes, about 49% smaller than
  the original 513,269,760-byte profile with the same original-byte payload.
- Warm actor timings on that second disposable profile: category creation
  0.030 seconds; single review/preview/save/refresh 0.394/0.317/0.387/0.432;
  review/preview/save/refresh of the remaining 1,561 cafe transactions
  0.410/0.475/1.346/0.483 seconds. Exact selected identities are reviewed after
  refresh and the actor closes successfully. These measure backend completion,
  not native paint or the complete screenshot journey.
- A fresh UI reviewer discovers similar-description grouping, creates a category,
  stages a cafe review, cancels without losing choices, confirms and finds the
  posted result. It inspects both sides of a manual transfer match, confirms the
  set, verifies persistence after restart and follows report/source details to
  readable embedded PDFs. Screenshots are inspected inline; the capture API did
  not provide documented persistence, so no saved screenshot artifact is claimed.
  Wrong turn: the reviewer initially looks in More options/Review menus for
  history before finding Reports. No owner acceptance is inferred.
- Native findings and rechecks: explicit source navigation now overrides routine
  scrollbar restoration, reveals the target after layout and preserves ordinary
  refresh position; grouped dates display their full qualification at tested
  widths; transfer saving/saved feedback remains visible above every tab.
  Informed rechecks cover first-load and repeated target reveal, an actual new
  match, retained transfer context and persisted results. Native process exits
  are zero with blank stderr in three retained launch/reopen checks. Tested
  Windows sizes include 1,052 by 721, 1,283 by 804 and maximized 1,920 by 1,032.
  The minimum window remains taller than 700 pixels and far-right table columns
  can require horizontal scrolling. Other platforms, screen readers and full
  keyboard-only traversal are not established by this check.
- Regression modernization uses extraction-qualified fixture references, compact
  SQL assertions, explicit disposable preferences and current staged-review
  commands, without compatibility branches. The async review suite passes all
  15 controls; the integrated navigation/review/transfer/form packet passes 70.
  A broader repeated opening-dialog sequence exposed a native access violation
  during garbage collection. Its original lexical predecessor sequence now
  passes 48 checks, and a repeated combined order passes 107 with raw exit zero.
  Twelve full dialog lifecycles per pass verify GUI-thread destruction, native
  wrapper invalidation and normal GC at the logged request-construction boundary.
  The original violation was not reproduced; no speculative lifetime fix or
  identified crash root cause is claimed. An earlier
  new synthetic test also reused an invalidated QModelIndex: that test defect
  is fixed and its focused reruns pass. Neither failure is counted as a pass.
- Independent audit after 1,562 cafe reviews verifies 946 sources/current
  extractions, 19,169 observations, 176 source-backed values, 1,587 journals and
  3,199 postings. SQL integrity/FKs, canonical journal parity, exact balance and
  per-account totals pass; the reviewed database is 270,749,696 bytes. Supported
  backup and restore match every row in all 76 tables, with unchanged source
  database bytes. Source audit takes 13.20 seconds; verified backup/restore
  publication 29.64/29.77 seconds and their independent reopened comparisons
  15.35/15.86 seconds. This is full verification, not an ordinary read budget.
- Explicit original re-extraction checks one representative source for each of
  the 21 stored parser definitions against its independently reconstructed SQL
  extraction. Every canonical fingerprint matches, in 12.57 seconds; source DB
  bytes remain unchanged. This is representative real-input coverage, alongside
  complete synthetic codec variants, not a second reparse of all 946 documents.
- Broader checks identify and repair mixed identified/unidentified CSV assignment:
  row references use the already-admitted current extraction's SQL fingerprint,
  without another extraction hash or reparse. Fifty import/account checks pass.
  A failed authored-account save now refreshes choices and admission only after
  another explicit Save, retaining the form and stable ID; the retry control
  verifies two outer attempts, one warning, one account and no journals.
- Shared staged confirmation/source details retain HSA cash-only qualifications,
  unknown printed descriptions and register transaction/posting dates with no
  invented principal/interest split. Statement adapters refuse capabilities from
  another review family. A typed card category-date override cannot disappear
  when choosing Transfer: staging requires the explicit statement-date reset.
  Saving the no-money intent does not grant financial assumed-date permission;
  the subsequent financial posting still enforces it. The combined pending,
  correction, card and async GUI packet passes 33 controls with raw exit zero.
- Stale actor refusals in opening and transfer dialogs use readable reload
  guidance. Independent review repeats 13 mixed-import, retry, HSA and stale
  controls without a finding; the institution-removed retry guard is inspected
  statically. Further specialist/legacy-fixture regression work remains in
  progress, so these counts are not a claim of a fully passing client suite.
- Native lifetime follow-up produces causal synthetic reproducers. After a
  closed parentless coverage dialog loses its caller ownership, normal worker
  GC destroys its native hierarchy on the worker; the next workspace's Qt event
  processing faults. The specialized fixture now owns views through GUI-thread
  deletion and native invalidation. Six production one-shot coverage/loan/
  settlement callers also use explicit disposal instead of retaining hidden
  dialogs. The controlled predecessor sequence passes 17 checks with exit zero;
  all observed destructions are on the GUI thread. Ten additional hierarchy/
  caller checks pass with native Windows rendering, as do 12 transfer async
  checks. Closing after an explicit confirmed transfer save truthfully reports
  waiting for its outcome rather than claiming cancellation.
- A second combined run reaches 176 successful loan checks before a native
  failure. A controlled normal-worker-GC probe proves the same ownership gap in
  the loan-setup-task test fixture; its production modal caller already has
  explicit disposal. Corrected fixture ownership, actual destruction-thread and
  native-invalidation assertions pass all nine task checks. The exact 22-file
  predecessor with the injected normal-GC boundary completes 262 passed and one
  Windows symlink-capability skip, exit zero. Nine native Windows checks also
  pass with readable 1,100 by 650 screenshots and 100% scaling. The original
  uninstrumented full combined suite remains a separate final gate; the tests
  neither disable GC nor warm imports to conceal the failure.
- Updated isolated import/demo/tool group passes 141 checks together, exit zero.
  Both profiling scripts also complete fresh small synthetic runs: serial six
  documents with one and two preparation workers have the same portable parity
  digest, three loan events and zero failures; summary import verifies continuous
  and restarted recording, exact duplicate handling and a bounded PDF worker.
- Independent UI design review identifies remaining shared-selection regressions:
  preserve single-row and common-selection drafts separately, retain each authored
  pending-card date, reject noncanonical dates before staging and preserve an
  explicit cleared override without resurrecting the staged value. The repair
  uses the existing controls and headless authority. Seventy-four combined checks
  pass with raw exit zero, including canonical-date validation, explicit cleared
  overrides, per-row/common draft separation and preserving unrelated staged work.
  Exact 1,050 by 700 and 1,280 by 800 geometry retains four cash or three card
  rows with long copyable saved notes. A pending refresh preserves the latest
  actual user selection without carrying the departing row's form to its target.
  Failed reads retain the dirty/discard guard while clearing financial snapshot
  authority; explicit retry restores exact edits. Independent review repeats both
  recovery/inventory controls successfully. The parent stops automatic failure
  retry loops and keeps an already loaded same-profile review inspectable during
  document-inventory failure. The source/date/intent policy does not change.
- Final correction-note/staging packet passes 12 controls, exit zero: seven
  fresh-process journeys and five staging controls. End-of-note keyboard checks
  verify the actual final caret/marker are visible and the full unchanged note
  can be selected and copied; Qt's trailing scrollbar padding is not the outcome.
  Exact retained table-height and supported-window-size gates remain intact.
- Final fresh native discovery uses a separate public synthetic two-card-row
  profile and a hash-verified pinned runtime. An unfamiliar acceptance agent
  discovers Documents to Review activity, authors distinct dates and categories,
  switches rows/filters, returns from category management and applies shared Food
  without losing either date. Confirmation identifies exactly two rows and their
  effects; cancel saves nothing and retains the set. Confirm saves both dates
  correctly, including after navigating away and back. Actual screenshots at
  approximately 1,050 by 700 client size show readable fields/actions and scope,
  preserved source dates and discoverable provenance. Keyboard selection/Tab/
  category typing work; no product blocker or user assistance is observed.
  Tool popup targeting/cache issues require screenshot-based recovery. Long-note
  inspection and cross-process UI persistence are not part of this fresh native
  attempt; automated geometry and earlier real-archive restart checks remain
  separate evidence. The actual child process closes with raw exit zero.
  The earlier candidate's launcher handle reports no raw child exit and is not
  claimed as zero. Final uninstrumented combined V2 regression remains in progress
  before owner reset/handoff. This is agent verification, not owner acceptance.
- Independent fresh read-only audit of that closed native synthetic profile
  verifies exactly two current balanced journals and two qualified raw-source
  allocations, the two authored dates, Food expense of 1,300 USD minor units,
  original byte digest/size and independently reconstructed current extraction
  fingerprint. Foreign-key checks pass and the database hash remains unchanged.
  Scoped elevated read is needed for the host-created temporary artifact; no
  permissions, content or ACLs are changed. Latest-selection scope restoration
  also receives independent static review without a new finding.
- The first uninstrumented whole-V2 attempt collects 3,332 cases but is
  interrupted at an outdated modal-interception fixture after six assertion
  failures. No native fault is observed in this attempt; it is not a passing
  combined result. Account-position fixtures still used raw source IDs and
  invented journal keys; they now resolve qualified references and saved keys.
  Global-review race probes target the current ordinary-change snapshot and
  confirmation helper, retaining committed-row suppression, stale-delivery and
  single-refresh assertions. Sixteen focused position/race controls pass.
  Original-browser race fixtures use the original-byte DTO/API and guarantee
  release of delayed reads; both supported-size checks and cleanup pass in
  separate fresh processes. The original 160-pixel collapsed PDF viewport gate
  remains: compact document-page margins/spacing reclaim space instead of
  increasing the window or relaxing the assertion. Compatible global-review
  category creation receives the same direct Add mode as statement review.
- Native Windows long-note verification exposes a further real small-window
  fit difference: 105-pixel cash and 87-pixel card viewports at 1,050 by 700.
  Compact decision-card padding/margins/spacing retains the original 120/90-pixel
  gates and full saved-note/reason access; all 11 native geometry/correction-note
  checks and the 74-check offscreen packet pass with raw exit zero. Window
  reactivation after an external replacement can correctly queue a read before
  confirmation reaches the actor. The regression recognizes only that exact
  same-profile changed-context guard or an explicit stale-facts actor refusal,
  while requiring unchanged commit count, identical staged selections, exact
  journal/source inventories and successful recovery. Financial guards are
  unchanged; this is not an arbitrary-warning allowance.
- The second whole-V2 attempt exits normally with 633 passed, 20 failed and two
  platform skips in 168.79 seconds; no native fault. Failures are confined to
  legacy category-purpose fixtures (raw IDs, old confirmation/locking assumptions
  and integer-key predicates) and old core-journey navigation. Current source
  references and staged report/correction journeys pass 11 focused integration
  checks; three report-display/export checks also pass after qualified-reference
  fixture updates. Remaining fixture repair and the final combined gate continue.
- One-time handoff script remains outside shipped code and defaults to read-only.
  Its actual owner dry-run verifies unchanged 946 Originals, catalog/settings and
  old database, with authenticated 23-format installed catalog. Supported synthetic
  empty creation verifies baseline 34 and zero financial data. Independent static
  cutover review covers exact nonlinked paths, offline backup/rollback, stopped
  owner processes and manifest-last activation. Findings about dangling sidecars
  and truthful preserved-public-trust provenance are corrected and rechecked.
  Neither apply nor owner runtime activation has occurred at this point.
- The remaining category-purpose fixture module passes 22 checks and its combined
  boundary packet passes 54; core/report routes pass 11, drilldown 17 and report
  disposal/display/export three. These retain exact financial effects and replace
  old one-step/locked-purpose assumptions with the current atomic staged workflow.
  Normal-GC destruction-thread/native-invalidation checks cover newly modernized
  parentless dialog fixtures. A third combined attempt passes the earlier failure
  region and reaches 20% without an assertion failure, then is deliberately
  interrupted after discovering that the shared fixture redirects HOME/USERPROFILE
  but leaves Windows APPDATA/LOCALAPPDATA at their normal defaults. The fixture
  now redirects both to its temporary tree as well; 52 preference, preflight and
  workspace controls pass with exit zero. The sandbox restricts external writes;
  the stronger test setup also prevents personal settings from influencing reads.
  The final combined run uses this fully isolated environment; interrupted runs
  are not counted as a completed combined gate.
- Fourth isolated combined attempt reaches profile-wide review after the previous
  failure region passes, then is interrupted at another obsolete heading assertion
  whose failed fixture leaves a staged-work close prompt. Remaining 203 files
  after that module run separately to expose further failures before the final
  combined rerun; neither partial run substitutes for that gate. Two CSV-preview
  controls are repaired and all six module checks pass: retain synthetic input
  bytes before successful managed filing moves the input, and inject preview
  setup failure at the current actor-backed institution-list boundary. Failed,
  skipped and cancelled inputs remain verified unchanged. A funding journey
  fails only in the interrupted combined context; its fresh two-case module and
  exact 33-case nearby predecessor pass, so its combined result remains open
  rather than being attributed to a speculative production cause.
- The 203-file remainder reaches 53% before an old zero-review confirmation
  assertion leaves another staged-work teardown prompt; it is interrupted, not
  counted as complete. Later 94 files continue separately with an output-only
  hook that prints failures before a subsequent teardown could hide their trace.
  It does not change assertions, retries, source code, GC or event delivery.
  Pending-transfer fixture bodies now match independent-scope reset and saved-
  identity invalidation; all seven checks pass with frozen staged notes and
  manifests, exact zero-money inventories and explicit cancelled retry recovery.
  Workbook export uses qualified source references and returned journal keys;
  both export controls pass with all financial totals/formula-escaping assertions
  retained. Repeat-recovery and zero-review fixture modernization remains in
  progress. All earlier partial/failing runs remain separate from the final gate.
- Source-repair selection failures recur only after earlier UI cases: the first
  coherent combined attempt exits normally with 2,631 passed, 20 failed, five
  skips and no native fault. A minimal two-case sequence proves the cause:
  QtTest's simulated Ctrl+Shift+D shortcut leaves Shift active, so later
  programmatic selectRow calls clear their initial selection. The owning test
  now releases just its simulated modifier keys in a finally block and verifies
  the prior state is restored. No production selection/financial guard changes.
  The exact two-case sequence and full 33-case Similar/source-repair/overlap order
  pass with raw exit zero and normal GC. The Windows native account-edit
  unintended-window check also passes separately; its offscreen skip does not
  imply an unperformed native check. The final full combined gate is rerun with
  this isolated input lifecycle before any reset.

### Final integrated gate and authorized handoff

- The final coherent run covers all 287 selected V2 test files in one Windows
  process: **3,329 passed, five skipped, 11 deprecation warnings in 1,131.21
  seconds; raw process exit 0**. Python 3.13.15/PySide6 6.11.2, offscreen Qt,
  normal GC and isolated HOME/USERPROFILE/APPDATA/LOCALAPPDATA are retained.
  An output-only pytest hook prints failure details early; it changes no
  assertions, retries, GC or event delivery. Earlier failed/interrupted runs
  above remain distinct evidence. Platform-specific skips are not platform
  attestations; the account-edit unintended-native-window case also passes
  separately on the actual Windows desktop.
- The other four skips are two Windows symlink-capability controls and two
  unsigned installer-compiler controls unavailable in this environment. They
  remain explicit limits; this client-development handoff is not an installer
  build, cross-platform validation or release authorization.
- Independent financial/evidence review, complete populated backup/restore
  comparison, fresh screenshot-based discovery and native correction/lifetime
  rechecks are complete. Fresh discovery covers row-specific review proposals,
  filtering/category creation, staging/cancel/confirm, persistence, transfer
  resolution and report-to-original navigation. The integrated fixes preserve
  exact source references, dates, amounts, immutable history and explicit
  confirmation. Other OS/scaling/accessibility, owner acceptance and release
  gates remain separate.
- After a stopped-process/sidecar check, the independently reviewed one-time
  handoff script applies the explicitly authorized reset. Its reviewed SHA256
  is `03697123d5fbf599e6eeacc1cf198a10bbacb31413617cf16356327ce9b3bd0f`.
  The installed runtime identifies source commit
  `bb8c11cb7740b6fd3a4ba21b20d0a41b78d41462`; all **397** pinned runtime/control
  files and the locked interpreter match their manifest hashes. The one-time
  scripts remain ignored development artifacts, outside the shipped product.
- Final owner profile: format **34**, Alembic **v2_0034**, **770,048 bytes**,
  15 catalog institutions, one built-in category, **zero financial accounts,
  sources, journal entries or other authored financial rows**. Full admission,
  exact schema fingerprint, SQLite integrity and foreign keys pass using the
  actual installed runtime. The authenticated installed catalog retains all
  **23 parser formats**. No compatibility layer, migration of old rows or
  old-runtime fallback was added; general reparse replacement remains deferred.
- All **946 Originals / 219,458,039 bytes**, all three catalog files and all four
  settings files retain their exact pre-reset path/content hashes. The old
  513,269,760-byte format-33 database is moved to a clearly named offline backup
  below the owner workspace; its original hash is verified. Backup and activation
  provenance stay private outside Git. No owner documents were reimported as part
  of handoff, and no prior account names or decisions were transferred.
- The actual `Open-ParseTrail.cmd` launches the new pinned runtime. Native
  screenshot/AX inspection at approximately 1,052 by 732 confirms readable empty
  Documents, enabled file/folder import actions, the existing Originals
  destination and an empty Accounts page. The exact native child handle is held
  through normal close: **raw exit 0**, no remaining ParseTrail window/process.
  Subsequent read-only verification again validates every runtime hash, catalog,
  empty profile and preserved filesystem inventory; database bytes are unchanged
  by the launch. The owner can now import the Originals tree and categorize.

SQLite references: [rowid storage and INTEGER PRIMARY KEY](https://www.sqlite.org/rowidtable.html),
[AUTOINCREMENT semantics](https://www.sqlite.org/autoinc.html), and
[WITHOUT ROWID tradeoffs](https://www.sqlite.org/withoutrowid.html).

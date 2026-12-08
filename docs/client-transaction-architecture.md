# Transaction architecture and implementation roadmap

Status: **implemented and agent-verified, with a native-latency qualification**.
The starting runtime was format 31; this architectural cutover introduced fresh
format 32. The subsequent [optimization remediation](work/2026-11-27-v2-optimization-audit.md#remediation-plan)
used format 33 for indexed journal dates. Format 34 is now the forward migration
baseline, and the current schema is 39. Structural cutover, populated verification
and the earlier empty development handoff are recorded historical steps; the
sole-client checkout cutover continues the existing profile in place. Native
five-sample save/refresh/paint p95
is 2.028 seconds against the two-second target; that narrow miss remains explicit.
This document owns the target model,
implementation sequence and completion criteria. The
[work record](work/2026-11-24-transaction-review-transfers.md) owns measurements,
dated decisions and subsequent verification. [ROADMAP](../ROADMAP.md) owns product
scope; [TODO](../TODO.md) points to this selected work.

The owner agreed this direction on November 25, 2026. It supersedes the earlier
conditional-fact/cache-first proposal and its per-operation archive hashing
requirement. The [single-store](client-unified-store.md) and
[accounting](client-ledger-contract.md) contracts still describe current behavior;
their affected sections must be updated as the corresponding chunks land. This
plan does not claim a shipped release or owner acceptance. Actual measurements
and platform limits belong in the linked work record.

## Agreed outcome

Import validates extraction once and materializes complete, queryable source
facts and durable transaction candidates. Ordinary Review, Transfers, registers
and reports query SQL records and current financial state. They do not reconstruct
every statement's evidence or replay the complete journal history for each click.

Draft transactions and posted journals remain separate. They can appear together
in an account register, with clear state and totals, while posted books contain
only valid balanced entries. Current source/date/provenance and accounting
restrictions remain; schema capability alone adds no new accounting workflows.

```mermaid
flowchart LR
    A[Originals and full evidence] -->|Validate import| B[Complete typed SQL source facts]
    B --> C[Durable candidates and saved interpretations]
    C -->|Stage, confirm and preflight| D[Atomic posted journals and allocations]
    B --> E[Pending Review: SQL only]
    C --> E
    D --> F[Posted accounting totals: SQL only]
    B --> G[Source metadata, register detail and coverage: SQL only]
    C --> G
    D --> G
    A -.->|Explicit inspection or audit| H[Full evidence access]
```

The consumer boxes are different read models, not one universal join. Posted
amounts come from journals. Pending Review needs unposted candidates and facts.
Registers can join source descriptions/provenance by stable ID; completeness
views compare statement facts, pending state and posted effects. Those are
ordinary indexed SQL joins, including after posting. They never imply reading
the original evidence object. Explicit import/open/audit/recovery/detail commands
have the separate verification boundary defined below.

### Progressively distilled representations

Every ingestion/review phase produces durable data that the next phase can use
directly. Preserve a traceable chain to the original objects while making normal
downstream work independent of their object graphs.

| Phase | Durable result | Normal downstream use |
| --- | --- | --- |
| Extraction and admission | Retained originals/declarations/evidence plus complete typed source sections, observations, components, summary facts and location references | Query literal descriptions, exact amounts, dates/roles/provenance, source account identifiers, periods, printed balances and capture qualifications from SQL. |
| Candidate materialization | Versioned transaction candidates with source membership and explicit unknowns/blockers | Find/filter/group pending work without rebuilding statement evidence. |
| Confirmed review | Saved interpretation versions, authorizations, relationships and current heads | Read assigned accounts, purpose/category, accounting-date decisions and review state through indexed current records. UI staging remains transient. |
| Posting and correction | Balanced entries/postings, exact allocations, receipts and original/reversal/replacement history | Calculate posted books directly; join typed source facts only for required metadata or qualifications. |
| Derived views | Set-based query results and bounded revision-bound memory | Serve UI/reports quickly from the appropriate current representation without replaying earlier phases. |

Contextual tags are an orthogonal authored metadata layer on stable transaction
candidates. Their own revision/receipts retain auditability without changing
financial interpretations, journals or reconciliation dependencies. Category
correction and journal replacement preserve assignments. Queryable kind/tag/
membership rows support SQL existence filters; tag multiplicity must never
multiply money. Context report drilldown/export retain the displayed immutable
scope. See the [tag contract](client-unified-store.md#contextual-transaction-tags)
and [implementation evidence](work/2026-11-29-transaction-tags.md).

Review display configuration is another independent layer. Profile-backed
presentation settings preserve layouts and kind colors through verified backups,
with their own revision outside financial and tag authority. Shared semantic
columns and bounded immutable tag projections support cheap header changes and
delegate painting. Actor-proven display-only file changes preserve financial view
freshness hints while unknown mutations keep their normal invalidation. Exact
selection, money/date ordering, qualifiers and all financial preflights remain
governed by their existing authoritative records. See the
[presentation contract](client-unified-store.md#review-table-presentation) and
[work record](work/2026-11-29-review-columns-tag-colors.md).

Commonly needed evidence belongs in queryable columns/child tables, including
original description, signed minor amount/currency, all relevant source dates
and provenance, row/component roles, section/account identifiers, period/endpoints,
capture qualifications and lightweight page/row/location references. Authored
account associations, categories, effective dates, readiness and current review
state remain separate, joined current data. Do not duplicate mutable decisions
into immutable source facts or cache a stale readiness flag as source truth.

Retained evidence and SQL facts deliberately contain some of the same values.
Import creates them atomically and binds them through stable source/evidence/
section/row/version identities; admission/audit verifies exact correspondence.
Posting preserves links through draft versions and allocations to those facts.
Drill-down can follow that chain to the exact original location without requiring
the normal view to deserialize evidence or synchronize copies on every read.
Distillation must preserve material unknowns, scope and provenance; it cannot
turn an unsupported fact into certainty or grant posting authority.

**Self-sufficient consumer contract:** ordinary Review, Transfers, registers,
reports and posting/correction/matching preflight obtain their required data
from relational records and admitted proof indexes. They read zero archive
content blobs and construct zero evidence objects. A missing commonly needed
field is an import/schema/query-contract gap to fix; a consumer must not silently
fall back to evidence JSON extraction, parser invocation or statement replay.
Reusing a full evidence object cached during admission is also outside this
boundary. Normal in-memory data consists of distilled SQL facts, current read
models and proof references, not the retained evidence envelope/object graph.
Full evidence access is an explicit inspection/verification operation, not a
hidden prerequisite for rendering a row or confirming its financial effects.

Format 34 is the owner-adopted Alembic baseline. Small forward changes
migrate existing work; difficult restructuring/reset requires explicit owner
authorization. There is one current implementation, with no pre-baseline adapter,
aliases, dual writes to an old store or legacy-runtime fallback. The retired
1.x implementation is in Git history at `b23c841^`, not the current import tree.
The original structural implementation's authorized reset is dated history; it
does not authorize another reset. Current source cutover preserves the same
format-37 file, accounts, evidence, decisions, receipts, tags and styles, along
with existing configuration and managed Originals. Run the editable checkout
directly, without runtime copies or code-bearing workspace manifests. Develop
with public synthetic profiles; live-profile adoption remains separately scoped.

Schema 38 extends this distillation to immutable journals, complete transfer-side
facts and new posting receipts. Ordinary matching reads typed loan/origination
endpoints instead of cold proof manifests. Migration preserves current financial
meaning, identities and all historical authorization proofs; transfer eligibility
and matching policy are unchanged. See the [normalization record](work/2026-12-01-recordkeeping-normalization.md)
and [schema contract](client-unified-store.md#profile-format-and-lifecycle).

The [complete transfer phase](work/2026-12-01-transfer-resolution.md) extends
this boundary with typed selected relationship changes and protected decision
history. All saved pending intentions remain visible; complete connected graphs
produce proposals for one confirmation. Later evidence never silently changes
saved links, and rematching posted sides never reposts their money. Acknowledgment
binds selected evidence while remaining stable across unrelated revisions.
See the [transfer contract](client-unified-store.md#complete-transfer-workspace-and-changed-evidence).

## Data and authority model

These are logical table groups; chunk 1 freezes exact DDL and module ownership.
Existing names should be extended where appropriate rather than duplicated.

| Records | Responsibility and required shape |
| --- | --- |
| `Sources`, `SourceOriginals`, `Definitions`, `SourceExtractions` | Small indexed metadata, one embedded original-byte copy, exact declarations and immutable extraction revisions. Complete SQL facts reconstruct to an independently computed canonical fingerprint; no evidence JSON is retained. Source/extraction/engine/recipe identities remain discoverable. |
| Current extraction heads, activation and assessment runs | Initial extraction activation only; replacement/supersession refuses until its history/correspondence workflow exists. Evaluation policy runs are versioned separately from immutable extraction facts. |
| `SourceSections` and complete `SourceObservations` | Stable source/section/occurrence identity; extracted source account identity/scope, separate from authored bindings/canonical accounts; row role; literal description; exact signed minor units/currency; typed source and alternate dates with separate provenance; statement endpoints and explicit absence/unknowns. Preserve empty sections and unsupported content. |
| Observation components and evidence locations | Ordered component roles/amounts, source locations and contextual/supporting proof. Link full details to their exact saved evidence. Parent gross and components are a proof tree, not separately spendable copies. |
| `DraftTransactions`, immutable draft versions/effects | Stable proposed-event identity, current interpretation head and versioned proposed dated effects. Incomplete effects are allowed here. Import-created candidates have no posting authorization. |
| Draft/source links | Many observations can support one event; an observation can support admitted portions. Separate monetary claims from supporting/contextual proof. Preserve every source occurrence. |
| Review actions and current heads | Append-only saved decisions/authorizations/exclusions/supersessions and small indexed current-state rows. Resolve canonical account identity without rewriting source ownership history. |
| Occurrence groups and membership | Explicit retained/supporting membership with append-only decisions/current heads. Preserve current same-day eligibility and direct-edge correction restrictions. Aggregate financial consumption across supporting aliases and parent/component proof trees. Supporting members add no capacity. |
| Structured records and evidence authority | Exact typed noncash/cash source records, append-only effective/supporting sets and current SQL projections. Preserve stable financial roots and saved work; supporting detail creates no second capacity. See the [effective-evidence contract](client-evidence-selection.md). |
| Journal entries, normalized postings and allocations | Authoritative posted money: nonzero signed integer postings, balanced entries, distinct dates, accounts, exact source consumption and immutable provenance. Complete typed SQL is authoritative and independently reconstructs canonical financial proofs; no duplicate journal JSON is stored. |
| Posting requests, corrections and retirements | Durable typed selected-intent/result receipts, unchanged historical proofs and original/reversal/replacement relationships. Current active heads update atomically with immutable history and effects. |
| Transfer relationships | Versioned matching/unmatching between separately dated sides. Linking existing posted sides creates no journals. Posting a missing side requires explicit authorization. |
| Openings, dated values, lifecycle and reconciliation | Separate claim types with existing scope/coverage qualifications. Printed endpoints and market/period summaries do not become draft spending or balancing transactions. |
| Profile identity and commit revisions | Stable profile identity plus a distinct file/session instance, rule/recipe versions and transactional revisions. A separate reconciliation input revision excludes saved reconciliation outputs; global financial/matching revision remains conservative. |

Relational primary and foreign keys are integers. Actual SHA-256 identities are
strict 32-byte values at their owning records. Portable proofs use stable domain
keys and extraction-qualified source references, never local storage IDs. The
canonical codec preserves exact money, unknowns, ordered duplicate occurrences
and source locations. Raw parser objects exist transiently during import and
explicit verification; common consumers query the distilled fields they need.

### State and cardinality rules

- Candidate identity binds source/evidence/recipe/occurrence identity, not equal
  descriptions, dates or amounts. Identical import retries create no extra
  candidates or saved decisions. Revised/overlapping sources remain separate.
  Changing the derivation recipe requires a fresh format/reimport; ordinary
  reads cannot regenerate another candidate set for already admitted evidence.
  Every activity occurrence has durable candidate/group membership or a typed
  recorded noncandidate reason. Unsupported monetary activity gets a blocked
  candidate; it cannot disappear into an observation-only side path.
- Keep saved interpretation state, posting ownership and current blockers as
  distinct dimensions. Readiness is derived from current facts/decisions. An
  unbound account, missing purpose, unapproved date or conflict remains explicit.
  A single `posted` boolean cannot represent these distinctions.
- Import persists the candidate. Form edits, row selection and Stage selected
  remain unsaved UI proposals. Existing confirmation can save the interpretation
  and post atomically; no extra Save draft action is required. A future explicit
  draft-save command must never post or silently grant date/automation consent.
- Supported activity becomes the appropriate ordinary or specialist candidate.
  Unsupported activity remains discoverable with a blocker. Summary, opening,
  closing, market-value and other nonactivity evidence cannot acquire ordinary
  expense/income candidates merely because it has a date and amount.
- Several observations can support one payment or settlement. Parent gross and
  principal/interest components cannot be consumed twice. A category split
  consumes its financial source effect once; several category postings do not
  imply several source consumptions. Do not expose new split shapes in this work.
- Grouping or replacing drafts atomically supersedes prior current proposals;
  alternatives do not become several independently available money movements.
  Supporting duplicate evidence adds no monetary consumption.
- Zero observations receive durable nonfinancial review decisions, not zero
  journal entries. Withdrawal returns an eligible candidate to review while
  preserving its posting/correction history; it does not delete posted money.
- Existing bounded automation uses the same posting engine and records its
  standing authorization truthfully. Preserve current preferences/introduction
  and eligibility semantics; do not reset their defaults based on older docs.

For example, importing a cafe outlay of `-500` minor units creates a candidate
and no journal. Confirming Expense/Restaurants produces asset `-500`, expense
`+500`, one source consumption and a posting receipt. For an owned outflow on
January 5 and receipt on January 7, retain two dated clearing movements. Matching
their relationship adds no expense or journal and does not erase the intervening
clearing balance or establish an unknown opening.

## Verification and in-memory lifetime

The accepted change moves archive-wide corruption detection away from every
ordinary click. It does not promise the old per-operation detection timing.

| Boundary | Required verification |
| --- | --- |
| Import | Hash selected originals/declarations, strictly validate extraction, verify complete relational facts/candidate derivation, and commit source/facts/candidates together. Parser workers return data; they do not own the profile connection. |
| Profile open/admission | Default full startup audit verifies format/DDL/constraints, retained hashes, strict evidence-to-fact equality, complete inventories and authored histories/proofs, including empty/unbound sources. The owner-requested default-on Settings option may disable complete parity on initial open; that mode pins structure/SQLite/FK/metadata checks and explicitly trusts stored relational facts. Complete the selected checks before publishing the session, without presenting structure-only admission as a full audit. Neither mode reruns extraction. |
| Normal browsing/preview | Read admitted SQL facts/current state in one snapshot; reuse immutable facts and revision-bound read models. No archive-wide blob read, hash sweep, JSON decode or complete history replay. |
| Confirmed mutation | Acquire `BEGIN IMMEDIATE`, verify profile/session/revisions and current selected effects plus all competing dependencies. Enforce accounts, dates/consent, ownership, allocations, lifecycle and supported accounting shape. |
| Selected evidence access | Verify the selected saved source/declaration/evidence and its fact correspondence before exposing its content. Show provenance/unknowns and source locations. |
| Explicit audit, backup and restore | Independently validate complete evidence/facts and financial histories. Validate the copied/restored artifact itself. Never inherit another file's session authority or silently repair financial history. |
| Unexpected change | Stop authorization and fully re-admit or refuse on an unknown outside commit, file replacement, restore, version mismatch or uncertain write outcome, irrespective of the initial startup setting. |

One headless service thread per open profile owns its persistent connection,
admitted fact/proof indexes, command queue and memory. GUI adapters submit data
and identifiers; they never pass widgets or connections across threads. Pure
parser/CPU work may remain bounded workers with data-only handoff.

Use the same persistent connection's `data_version` to detect ordinary outside
SQLite commits, together with file-instance checks. Own commits use explicit
durable revisions. Fresh connections' version integers are not interchangeable;
a stored revision or `verified` flag alone cannot certify an outside commit.
Bind admission/preflight to the operation's actual snapshot or write lock.

Read results carry profile instance, session and revision tokens. Caches contain
bounded derived data and clear on invalidation/close; no process-global archive
cache or cached raw originals. Known writes update persistent state first, then
publish the corresponding memory generation and acknowledgment. Failed commits
publish neither. A committed write followed by lost delivery/failed refresh is
reconciled through its durable receipt and remains a saved outcome.
If commit succeeds but publishing the memory generation fails, invalidate and
rehydrate the session before accepting another command. Its own `data_version`
cannot detect that missed transition; never attach the new revision to old memory.

Start with one durable commit revision, incremented atomically by every profile
mutation. Finer domain revisions are optional later optimizations, not a reason
to miss a dependency. File-backed preferences require a separate current
fingerprint/generation; database revisions do not detect `preferences.json`
changes. Include authorization-affecting preferences in result/command tokens
and reread them during preflight. Serialize application preference changes through
the service; a confirmed command's authorization generation is recorded in its
receipt. Unknown external preference changes invalidate dependent preparations.

| Change | Minimum freshness consequence |
| --- | --- |
| Import or source/candidate change | Advance commit revision; invalidate Review, document/value scope and all matching preparations, including newly introduced competitors. |
| Account/binding/consolidation change | Advance revision; recompute canonical ownership, eligibility, affected positions and competing graphs. |
| Draft/review/occurrence decision | Advance revision; invalidate candidate readiness, consumption and matching scope. |
| Post/correct/withdraw/retire | Advance revision; update active heads, totals, consumption and relationship readiness. |
| Match/unmatch/replace relationship | Advance revision; invalidate transfer graph, clearing qualifications and relevant review ownership. |
| Opening/value/lifecycle/reconciliation/budget mutation | Advance revision; invalidate affected claims/reports; conservative financial preparations may reload. |
| Preference change | Advance preference generation; recheck consent, date permission and automation conditions before confirmation. |
| UI search/sort/tab/selection | No persistent financial revision; change only the view request generation. |

Audit failure/cancellation cannot publish authority. Profile switching and
shutdown stop producers, preserve confirmed-write completion, release readers
and connections on their owning thread, then dispose Qt adapters on the GUI
thread. Current financial state is never trusted merely because its source
facts were admitted. Direct file damage can remain undetected until the next
open/audit/recovery/relevant evidence access; session tokens do not authenticate
arbitrary filesystem modifications.

## Implementation chunks

Each chunk can contain multiple logical commits, gated by focused checks.
Dependency changes to required tables/writers/audits must land together; do not
leave an authoritative projection unmaintained or add a runtime compatibility
bridge between chunks. Intermediate development is not owner/release readiness.

C1–C8 are implemented in the current runtime. C9 financial/query growth,
independent integrity, native functional, fresh screenshot and empty handoff
checks are verified. Native repeats are complete with the timing qualification
above; the two-second target is not claimed as passed.
The linked work record distinguishes measured results from platform limits.

| Chunk | Depends on | Primary ownership | Deliverable |
| --- | --- | --- | --- |
| C1. Fresh schema and complete import | Agreed contracts | ledger schema writer; evidence import writer | Typed facts, candidates, indexes, atomic admission and independent full audit |
| C2. Profile service and revisions | C1 | ledger; desktop bridge | Owned session, command lifecycle, invalidation and verification boundaries |
| C3. Set-based read models | C1; C2 for session reuse | ledger | Review/transfer/register/report query contracts and one bulk financial context |
| C4. Ordinary draft-to-post lifecycle | C1–C3 | ledger | Confirmed category posting, zero review, corrections, withdrawal and receipts |
| C5. Specialist events and transfer resolution | C4 shared writer; C3 queries | ledger; evidence proof support | Existing loan/settlement/origination shapes and complete counterpart graph |
| C6. Remaining consumers and recovery | C4–C5 | ledger; desktop adapters | Values/anchors/reconciliation, reports/exports, backup/restore and all write entry points |
| C7. Integrated desktop journeys | C2–C5 interfaces; C6 for completion | desktop; ui_ux design/recheck | Existing global Review/Transfers behavior on the new model, lazy refresh and honest saved state |
| C8. Remove reconstruction paths and converge contracts | C6–C7 | primary; assigned module owners | One runtime path, no old development codecs/adapters or hidden source replay |
| C9. Populated verification and disposable handoff | C8 | acceptance/integrity; fresh ui_ux | Financial/query parity, performance, native lifetime and fresh screenshot journeys |

### C1 — Fresh schema and complete import

Freeze DDL, candidate identities, claim/portion rules and audit format with
independent integrity review. Add the two measured indexes:
`SourceObservations(source_sha256, row_id)` and
`JournalAllocations(row_id, entry_key)`. Add other indexes from actual new query
plans, not speculation. Use evidence envelope 3 as the single current producer/
reader format; reimport instead of relabeling old snapshots in place.

Atomically create complete sections/rows/components/summary facts and appropriate
candidates from each admitted import. Preserve empty sections, all unsupported
observations, exact provenance and existing account-setup associations. Central
persistence must maintain every required new record for all existing writers;
combine dependent schema/writer changes in one passing vertical slice.
The foundational atomic persistence/revision/audit primitives belong here; C4/C5
add the domain posting protocols on top. A development command not yet ported
must refuse before a financial write, rather than omit required rows/heads or
fall back to an old path. Such intermediate profiles are not owner-ready. Import
automation can retain an actionable candidate when its posting command refuses.
Inventory every public reader/writer and its target route here; C6 completes
their conversion. C1 is a non-user-ready import/audit slice. C3 can test query
fixtures independently; later gates must compare against actual C4/C5 writers.
Create a consumer-field matrix covering display, filters, sorting, matching,
preflight, totals and qualifications: identify each field's authoritative SQL
column, type/provenance, stable join key and extraction/derivation version. Every
ordinary consumer requirement must have a relational source before cutover.

Exit: fresh creation/refusal, every supported parser family, exact retry,
cancel/failure at each import stage, standalone audit, missing/extra/changed facts
and source corruption pass. Imports add no ordinary posted money. Standing
automation preserves saved settings and routes through the foundational command
boundary; full posting parity belongs to C5. Refusing an unported financial
command retains the import/candidate and does not silently change preferences.
Every exposed mutation preserves the required records and passes independent
audit; every not-yet-ported command refuses before writing. Later chunk gates
must restore all currently supported workflows before final handoff.

### C2 — Profile service and revisions

Create open/audit/read/preview/write/close commands and immutable result tokens.
Implement own-commit revisions, same-connection outside-commit detection,
replacement/restore invalidation, bounded memory and cancel/close protocols.
Adapt ordered import commits to the service; parser workers stay data-only.

Exit: barriers at admission/snapshot/write boundaries prove no stale authority;
failed/cancelled audits admit nothing; known commit versus uncertain outcome is
distinguished; repeated close/switch/confirmed-write completion has raw process
exit evidence. No fresh worker connection silently inherits a session token.
Inject failure after successful COMMIT and before memory publication: saved
receipts survive, stale memory is invalidated, and retry creates no duplicate.

### C3 — Set-based read models

Query candidates, canonical bindings, current decisions, active posted effects,
overlap and ownership using indexed joins/CTEs. Build current financial context
once per snapshot, with explicit invalidation after any DML/savepoint rollback.
Support exact sorting, current compatible queues, description grouping, filter
counts and the full prepared transfer scope. UI filters never define the graph
used for financial validation.

Exit: complete DTO parity for pending/posted/withdrawn/zero/supporting/unsupported
cases; selected provenance is recoverable; no source loop issuing one query per
statement; query count remains bounded as sources grow. A single linear scan
for a full-scope query is acceptable. Normal reads touch no archive blobs or
evidence models and cannot count drafts in posted totals.
Enforce the boundary after session admission with SQL column-access/trace guards
and evidence-decoder spies: fail if an ordinary view reads archive content or
constructs an evidence object, even for a posted row's description or provenance.
Also guard full-evidence loader/cache access; zero decoder calls alone must not
permit reading a previously cached evidence object instead of the SQL read model.
Positive-control audit/detail tests must still exercise and verify full evidence.

### C4 — Ordinary draft-to-post lifecycle

Use immutable draft versions/effects and existing exact ledger rules for cash,
card and admitted liability-register purposes. Confirmation captures the exact
set/reason/date consent, then freshly checks revisions and consumption under
the write lock. Commit saved decisions, balanced entries/postings, allocations,
current heads, receipts and revisions atomically. Zero review is nonfinancial.
Preserve category/date corrections, withdrawal and posted-repeat repair.

Exit: exact money/date examples, all-or-nothing batch failure, hidden competing
drafts, changed bindings/preferences, overconsumption and parent/component
double-use refuse. Full/partial/changed/retired retry cases are distinguished.
Canceling a preview writes no draft revision or posting; failed refresh does not
undo a confirmed result. Independent integrity review covers this writer.
An import introducing another matching counterpart must stale a prepared set
even if none of its selected row versions changed. Preference-file changes must
likewise invalidate stale authorization.
Apply the same zero-evidence-object/zero-archive-blob guard to confirmed posting,
correction and matching preflight. Needed component/provenance proofs must be
available in typed facts or admitted proof indexes, not fetched by replaying a
statement after confirmation.

### C5 — Specialist events and counterpart relationships

Use separate focused hunks for existing loan component payments/standing
automation, settlements with explicit fees, borrowing/origination/setup and their
corrections. Preserve product/scope restrictions and existing specialist routes;
do not infer interest/principal, balancing adjustments or missing receipts.
Include current tangible-asset creation/acquisition behavior; C6 owns its dated
valuations/optional annual-rate read behavior and category budget-rate history.

Build the complete transfer graph from posted unresolved sides and admissible
unposted alternatives. Include date-disabled and undesignated/manual competing
edges when computing degrees; they must not disappear merely because they cannot
be posted automatically now. Readiness considers every competing edge before
choosing automatic pairs. Existing-side linking writes relationships only; selecting an
unposted counterpart explicitly posts only its missing side. Keep manual/date
consent, separate source dates, expected destinations and clearing qualifications.

Exit: supported specialist parity, gross/component/fee exactness, no duplicate
money, all-date span rules, conflicts/missing sides, match withdrawal/replacement
and retired retries pass. Failed automation retains the imported candidate with
an actionable reason. Grouping source facts never invents a second available
financial effect. Independent integrity review covers graph closure and proofs.

### C6 — Remaining consumers and independent recovery

Inventory every public store/workspace mutation and reader, then move openings,
dated statement values/automation, lifecycle, consolidation/binding correction,
reconciliation and interpretation ownership to the same authority/revision
protocol. Update Documents/Accounts browsing, registers, positions, budgets,
reports, exports and drill-down to relational facts and posted effects.
Use C1's entry-point inventory to prove completeness rather than discovering
unported public commands only at cutover. Include tangible-asset values/annual
rate behavior and effective-month category budget rates.

Exit: summary-only families produce dated values/qualifications, not transactions;
drafts do not affect posted spending/net-worth/reconciliation arithmetic. Pending
drafts and source evidence still affect completeness warnings, readiness, pending
counts and drill-down. Current scope/date/
opening qualifications survive all reports. Backup/restore independently audits
the resulting file, refuses incompatible development formats and never repairs
financial history silently. No direct mutator can bypass session invalidation.

### C7 — Integrated desktop journeys

ui_ux reviews the journey before substantial widget changes. Preserve compatible
tabs below filters, grouping and common staged sets, immediate category return,
source inspection/return, repeat batch/history/corrections and one transfer-set
confirmation. Durable candidate state must look distinct from unsaved staging
and posted money; no additional draft-save step is required.

Only the visible view requests a fresh heavy read after a write. Hidden views
retain drafts, become dirty at the commit revision and reload on activation.
Coalesce identical requests, reject obsolete results and preserve exact saved
acknowledgments. Preview cancellation does not trigger a financial refresh.
Selection/filter/scroll recovery must not re-enable stale confirmation.

Exit: native two-size journeys exercise empty/pending/failure/cancel/save/reopen
and combined orders with normal GC. Verify actual query starts and rendered
revision, not merely submitted jobs. A fresh UI-focused reviewer discovers each
implemented journey from screenshots without a control walkthrough; significant
findings are fixed and rechecked before completion.

### C8 — Converge the runtime and contracts

Remove per-document reconstruction loops from ordinary reads, per-click archive
hash/decode/history replay, redundant connections/refresh owners and superseded
development codecs. Keep explicit independent audit/detail paths. Do not retain
an old/new runtime switch to make tests pass. Frozen public expected outputs and
independent current validators provide test oracles; tests do not import the
retired application as a compatibility dependency.

Update current single-store, ledger, occurrence, parsing, cutover, menu and user
guides to implemented behavior. C1–C7 must update their affected contracts when
they land; this chunk checks completeness, not deferred documentation debt.

Exit: all current consumers and mutation entry points are accounted for; ordinary
reads demonstrably use SQL/current models; full audit is independently callable;
no new feature or old-format migration has slipped into scope.

### C9 — Populated verification and disposable handoff

The original architecture's empty-profile handoff is dated work evidence, not a
current requirement to replace the authoritative profile. The sole-client source
cutover instead verifies the same format-37 file and all existing authored work,
preserving path/inode-bound authority and exact successful receipt retries. Its
public golden fixture freezes schema/data/IDs/digests and restored-copy refusal
separately. New test profiles and screenshot journeys remain synthetic and
disposable. Owner-profile access or adoption requires its explicit scope; it is
not implied by development verification.

Compare current-format outputs and effects with isolated full-validation oracles,
including correction, overlap and incomplete-history scenarios. Use synthetic
counterexamples and larger public histories; private data produces aggregate
counts/timings only. Independent integrity, native/acceptance and fresh screenshot
review must resolve significant findings before an integrated checkout result
is handed off. Owner acceptance, daily-profile activation and release remain
separate from agent verification.

## Integrated completion criteria

- On the frozen-input scale (946 sources, 19,169 observations, roughly 1,755
  test journals), target warm Review/Transfers reads and previews below one
  second at p95; target confirmed 1,562-row writes plus visible refresh below
  two seconds at p95. These are acceptance targets, not measured promises.
- Record repeat count, cold admission, SQL/query count, financial preflight,
  commit, memory, result delivery and native rendering separately. Exercise
  a larger synthetic history to detect source-count-times-history growth.
- Ordinary views and confirmed financial preflight access/decode zero full
  evidence objects and read zero archive content blobs. This applies even when
  displaying source metadata after posting. Runtime guards enforce the boundary,
  with audit/detail positive controls.
  No hidden heavy read launches after a commit. Import/open/audit/recovery/detail
  retain their separate thorough verification and honest progress feedback.
- Every derived representation retains stable audit links through source facts,
  draft/review versions, journal allocations and corrections to the original
  objects. Independently check common field values, unknowns and provenance
  across that chain; no routine consumer repairs a missing field from raw JSON.
- Financial parity includes source roles/unknowns, dated clearing, signs,
  principal/interest/fees, ownership/consumption, corrections, standing policy,
  source values and incomplete coverage. Counts alone do not establish parity.
- Full audit versus normal-query results agree on a valid profile. Corrupt or
  unexpected changes fail at their documented boundaries. Test WAL outside
  commits, replacement, canceled audits, rollback/savepoint, uncertain commits,
  exact receipts and independently validated backups/restores.
- Run actual supported Windows/Intel macOS checks when available; record platform
  limits honestly. Normal GC, destruction/connection ownership, repeated shutdown
  and raw exits are required. Agent screenshots do not attest owner acceptance.

One primary integrator owns scope/contracts and the integrated result. Assign
one writer per shared schema/store/generated output. Parallelize only disjoint
work after DTO/command contracts are fixed; serialize shared-file dependencies.
Use focused-test-gated commits and independent financial/evidence review, with no
new per-feature owner approval gates. No service, dashboard, contribution/privacy,
production-signing or release change is selected by this client roadmap.

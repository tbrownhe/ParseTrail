# V2 optimization-rule audit and remediation plan

Date: 2026-11-27. Scope: active V2 desktop runtime and its shared dependencies.
Reviewed baseline: `34c8ca31389dc5dec6b6386fd2f937bd37e48f91`.
Original authorization: owner requests a whole-V2 review against the new root
optimization rules. The initial audit identifies findings and recommendations;
application changes were outside that initial phase.
Implementation: all fifteen fixes committed; focused, scale, financial and native automation verified with limits below.
Follow-on: owner-approved P0–P10 implementation includes a fresh format-33 reimport
and isolated test runtime; no daily-profile activation performed.
Original audit verification: three targeted synthetic probe scripts complete, raw exits 0.
Implementation verification: focused/core/native checks and independent financial,
evidence and UI review are recorded below; broad-suite/discovery limits remain explicit.
Owner acceptance: not requested or attested.
Release authorization: not applicable.

## Scope and method

This section and the findings describe the initial read-only audit at the reviewed
baseline. The subsequently approved write scope, ownership, data permissions and
verification are recorded in [Remediation plan](#remediation-plan) and
[Implementation progress](#implementation-progress).

The controlling criteria are the twelve
[performance and optimization rules](../../AGENTS.md#performance-and-optimization).
Follow the current [single-store](../client-v2-unified-store.md),
[accounting](../client-ledger-contract.md),
[parsing](../client-v2-parsing.md) and
[profile lifecycle](../client-v2-cutover.md) contracts. Required admission, explicit
audits, recovery, selected-evidence inspection and financial mutation checks are
not violations merely because they are expensive.

Inventory V2 entrypoints, named V2 modules and materially used shared modules,
including worker, diagnostic, export and packaging boundaries. Separate active
paths from retained 1.x-only code. Backend/dashboard/website functionality is
outside this client audit unless directly reached by a V2 integration boundary.
Report coverage and dynamic/static limits rather than claiming every path was
benchmarked or that a clean search establishes correctness.

The primary owns scope, lifecycle/command/cache/export review, the integrated
report and all tracked documentation writes. Read-only specialists cover financial
services/read models, ingestion/evidence/workers and desktop interactions. A
scoped inventory explorer establishes the coverage map; specialists do not recurse,
edit production/tests or commit. Independent cross-checking challenges material
findings before final prioritization.

Use public synthetic disposable profiles for operation-count and scaling probes.
Existing frozen-reference authorization remains bounded to the current format-32
baseline; any reference probe is coordinated by the primary, uses a disposable
copy and retains aggregate/redacted output only. Owner profiles, original archives,
credentials, root `.env` and signing material are not discovered or modified.
No GUI input or live-profile performance run is required merely to flag a code
pattern. Classify confirmed reproductions separately from static findings and
unmeasured risks.

Each accepted finding records priority, violated rule(s), active call chain,
precise source locations, user-visible impact, supporting probe or static evidence,
and a concrete correction preserving authority, exact values and provenance.
Group shared root causes while identifying affected consumers. Record benign
exceptions and remaining verification limits. Proposed work is not authorization
to implement or activate it.

## Coverage and findings

### Coverage

| Boundary | Inventory / review |
| --- | --- |
| Named V2 runtime | 187 modules, 80,350 physical lines: 128 core / 47,194 lines; 59 GUI / 33,156 lines. All module families received breadth review; candidate paths received deeper tracing. |
| Ordinary workspace roots | Static closure: 185 modules / 79,372 lines, including 177 V2 modules and eight shared modules. Static reachability includes conditional imports; it does not measure startup execution. |
| All `main.py` branches | 201 modules / 82,325 lines, including explicit worker and diagnostic branches. All seven fixed worker entrypoints are included. |
| Finance / persistence | Ledger, transaction schema/facts/reads/posting, profile and single-source review, loans/origination, transfer/resolution, settlements, overlap/binding guards, accounts/openings/lifecycle, reconciliation, reports and drilldown. |
| Ingestion / extraction | Recognition, signed catalog admission/cache, preparation/import/automation, source materialization, account association, bounded queue/decoders, finite parser families and output adapters. A follow-up covers 61 parser/worker files / 12,220 lines: 30 full-body reads and 31 structural scans with selected body tracing. |
| GUI | All 59 V2 modules: workspace/profile lifecycle, documents/originals, import/account setup, ordinary/global review, loans/transfers/settlements, categories, reports and source checks. Imports, signals, read/refresh paths and file I/O were scanned; candidate bodies were traced. |
| Shared / external boundaries | Main dispatch; profile service/commands/preferences/serialization; original recovery/session handling; description clustering; workbook export; shared exact ledger, evidence, cancellation, search/classification/trust helpers; explicit smoke/fixture diagnostics and catalog/build entrypoints. |

The ordinary shared closure includes `analysis`, `english_stopwords`, `ledger`,
`parser_classification`, `release_trust`, `search_expression`, `source_evidence`
and `version`. The all-branch closure additionally reaches diagnostic build,
target, credential, profile, runtime-smoke, utility and versioning helpers.
Credential values and private signing material are not accessed.

`core/v2_bounded_xlsx.py` has no current source/test caller; the worker/adapter
remain explicit diagnostic infrastructure. `gui/v2_external_document.py` is
test-only; integrated originals use `gui/v2_original_document.py`. Both were
classified rather than mistaken for ordinary slow paths. `v2_legacy_citi_*`
implements a supported older statement layout, not old-database compatibility.
No ordinary V2 route into the independent 1.x database/bootstrap was found.

This is a breadth audit with targeted deep review and reproductions, not a claim
of line-by-line correctness proof, exhaustive dynamic execution, regex fuzzing or
latency/RSS measurement for every module. Retained 1.x-only modules and standalone
backend/dashboard/website behavior are outside this V2 client scope.

### Summary and priority

Fifteen supported findings follow: thirteen P2 operational/scaling issues and two
P3 lower-reach opportunities. P2 means worthwhile normal-priority correction,
not an observed financial corruption or measured owner-facing outage. Ordering
below reflects selection safety, shared reach and demonstrated scaling; actual
latency budgets and cold/warm populated baselines remain implementation work.
Counts from overlapping call chains must not be added as independent costs.

| ID | Priority | Gap | Rules |
| --- | --- | --- | --- |
| F01 | P2 | Statement Review filters change explicit transaction selection | 6, 9 |
| F02 | P2 | Account positions/reconciliation repeat per-account histories and scans | 2, 3, 4 |
| F03 | P2 | Narrow period reports/drilldown construct complete journal graphs | 2, 3, 4, 6 |
| F04 | P2 | Reconciliation fingerprints 33 full inventories per new transaction | 4, 5, 12 |
| F05 | P2 | Single-document batches omit existing shared preflight reuse | 2, 4, 7, 12 |
| F06 | P2 | Import account review repeatedly hashes growing profile inventories | 2, 4, 5, 12 |
| F07 | P2 | Account suggestion/association lookups rescan bindings per account | 2, 4, 12 |
| F08 | P2 | Equal-amount transfer search rejects dates after Cartesian comparison | 2, 8, 10 |
| F09 | P2 | Transfers rendering repeats set unions and conflict scans | 4, 6, 8 |
| F10 | P2 | Grouped Review recomputes all aggregates for each cell/role | 4, 6, 8 |
| F11 | P2 | Report painting/selection reconstructs unchanged lookup indexes | 4, 6, 8 |
| F12 | P2 | Cancelled unchanged dialogs discard report caches and reload inventory | 4, 6, 7 |
| F13 | P2 | Citi matching duplicates coarse peer tuples quadratically | 4, 8, 12 |
| F14 | P3 | Citi output splits complete pages for individual line lookups | 4, 12 |
| F15 | P3 | Headless routing/import can decode the same PDF twice | 4, 12 |

### F01 — Filtering changes the explicit selection

Location: [ReviewNavigation._filter](../../client/src/parsetrail/gui/v2_review_navigation.py#L202).
Active consumers: Statement review's cash/card/register ordinary views.
The helper remembers only `current()`, restores it with `selectRow`, and selects
row zero if that current row disappears. It conflates inspection focus and the
batch selected-ID set.

Observed using the production helper and a three-row synthetic model: IDs `[0,1]`
selected → search `alpha`, matching both → only `[0]` remains; search `beta` →
previously unselected `[2]` becomes selected. Staging and final confirmation still
apply, but the next action targets an implicitly changed set. Preserve all explicit
selected IDs intersected with visible rows, and keep current/keyboard focus
separate. Global Review already implements the safer selection model.

### F02 — Per-account history/query work in positions and reconciliation

Locations: [positions](../../client/src/parsetrail/core/v2_profile_store.py#L7734),
[reconciliation](../../client/src/parsetrail/core/v2_profile_store.py#L10812),
[opening histories](../../client/src/parsetrail/core/v2_profile_store.py#L11651)
and statement comparisons around line 10670. These paths repeatedly read opening,
review and retirement histories and scan journal entries per account/section.

With the same forty posted entries and 1 / 10 / 20 financial accounts, positions
performs **143 / 368 / 618 SELECTs**, **81 / 810 / 1,620 canonical-account calls**
and **3 / 30 / 60 retirement-table reads**. Twenty-account reconciliation performs
290 SELECTs on each repeated request. Positions invokes complete observation
readers three times, reconciliation twice, through distinct consumers.

Bulk-read opening/review/lifecycle heads and group postings by canonical account
and date once. Use exact SQL aggregates or an equivalent indexed scalar model
while preserving missing/stale/future/conflicting openings, pending evidence and
reconciliation cutoffs. Canonical identity lookup is already cached inside the
snapshot: its call count is CPU work, not that many SQL queries. Source scope is
already established by `_store_transaction`; this is not a missing-wrapper bug.

### F03 — Complete journal objects for narrow reports and empty drilldowns

Locations: [_journal_entries_in_period](../../client/src/parsetrail/core/v2_profile_store.py#L7583),
[JournalIndex](../../client/src/parsetrail/core/v2_journal_reads.py#L87) and
[related drilldown entries](../../client/src/parsetrail/core/v2_report_drilldown.py#L142).
The period helper builds the full normalized journal object graph before Python
date filtering. Drilldown reads the complete graph again to choose related keys.

Forty October entries with an empty one-day November expense report produce
**40 JournalEntry / 80 Posting / 40 Allocation objects and 22 SELECTs**, on both
first and unchanged repeated calls. Empty drilldown produces **80 / 160 / 80
objects and 62 SELECTs**. This is reconstruction from SQL, not reparsing original
statement blobs.

Obtain scoped monetary entry keys before detail construction, use the existing
`entry_keys` reader for related history, and aggregate scalar reports directly.
Preserve profile-wide pending qualifications and the complete related correction/
event closure, which can lie outside the displayed period. A date restriction on
the monetary projection cannot simply narrow those other responsibilities.

### F04 — Whole-profile reconciliation digest rebuilds across transactions

Location: [_reconciliation_rule_and_version](../../client/src/parsetrail/core/v2_profile_store.py#L10747).
It SELECTs, JSON-serializes and sorts inventories from **33 tables**, including
observations, journal facts/postings/allocations and authored histories. Original
PDF bytes are not hashed here. Memoization avoids duplicate work inside one
unchanged owning snapshot/write epoch, but a new transaction token rebuilds it.

The synthetic reconciliation trace repeats those full inventories on unchanged
successive requests. Reuse an appropriately certified input identity or digest
under the admitted revision, retaining rollback/external-change invalidation.
The existing saved reconciliation contract uses profile-wide input versions;
a narrower digest is not automatically equivalent. Update/prove the contract
before changing its dependency set or stale-decision semantics.

### F05 — Single-document ordinary batches rebuild shared preflight inputs

Locations: single-source preview/post around
[8429](../../client/src/parsetrail/core/v2_profile_store.py#L8429) and
[8709](../../client/src/parsetrail/core/v2_profile_store.py#L8709),
[_ordinary_batch_entries](../../client/src/parsetrail/core/v2_profile_store.py#L8198),
cash/card source helpers around 3261/3325, and
[insert_leg](../../client/src/parsetrail/core/v2_resolution.py#L477).

A forty-row category preview invokes `_ledger_accounts` **41 times / 192 SELECTs**;
posting invokes it **41 times / 204 SELECTs**. Source helpers construct the complete
account map although this caller discards that return. Eight pending-transfer
posts invoke full consumption reads **19 times**, account construction nine times,
and issue 199 SELECTs.

Use the existing `OrdinarySourceContext` and complete-set preflight/append pattern
already implemented by [profile review](../../client/src/parsetrail/core/v2_profile_review.py#L333).
Keep its certified transaction boundary, release preflight authority before writes,
validate saved history afterward, and retain exact retries, complete competitor/
overlap checks and atomicity. Reusing inputs is not permission to skip entry or
allocation validation.

### F06 — Growing import inventories hashed repeatedly

Location: [_basis](../../client/src/parsetrail/core/v2_import_accounts.py#L104),
called when building initial review around 253, at the explicit commit freshness
check around 571, and again in the rebuilt commit review around 573. Seven whole
inventories include Sources metadata, bindings, assignments and accounts.

Three actual `_basis` calls on 1,000 sources, 1,000 bindings, 1,000 assignments
and ten accounts perform **21 SELECTs / 9,030 fetched rows**. Batch work therefore
grows against all previously imported sources. Initial-review versus confirmation
freshness checking is required; the immediately adjacent duplicate inside the same
unchanged pre-write transaction is the clearest avoidable instance.

Memoize/reuse that certified basis within the transaction, then consider an
equivalent dependency revision rather than whole-content sorting. Preserve exact
profile/catalog/account-plan binding and stale refusal. The compact identity/
revision guard in [batch assignment](../../client/src/parsetrail/core/v2_batch_account_assignment.py#L127)
is an existing design reference, not proof of interchangeable dependencies.

### F07 — Missing snapshot-wide account/number lookup indexes

Locations: account suggestion loops around
[195–204](../../client/src/parsetrail/core/v2_import_accounts.py#L195),
[numbers](../../client/src/parsetrail/core/v2_account_consolidation.py#L153),
and remembered associations around import-accounts line 137. Each eligible account
lookup rereads financial accounts and scans all source bindings, for each group.
The same pattern appears in batch assignment around line 356 and the
`source_binding_workspace` compound command. Account-name compound queries also
perform per-account name lookups despite already having the account inventory.

Ten actual `numbers()` calls on ten accounts / 1,000 bindings perform at least
**20 SELECTs / 10,100 iterated rows**, excluding canonical/member-map costs.
Matching work scales roughly as groups × eligible accounts × saved bindings.
`EXPLAIN QUERY PLAN` for the remembered identity/form predicate reports
**SCAN SourceAccountBindings**; its primary key begins with source hash.

Build canonical/member/number/name maps once per owning unchanged transaction
snapshot/write epoch and use an identity/form index or scoped join. Invalidate on
local writes, rollback and outside changes. Preserve trusted institution/class/scope,
consolidation and abbreviated-identity restrictions; prior association alone must
not turn opaque text into verified bank identity.

### F08 — Date-disjoint transfers still traverse equal-amount pairs

Locations: [candidate loop](../../client/src/parsetrail/core/v2_profile_store.py#L5130)
and the related resolution amount buckets around
[443](../../client/src/parsetrail/core/v2_resolution.py#L443).
Amount buckets are Cartesian-scanned before date rejection; canonical identity
lookup occurs before the cheap date gap check.

Forty outflows in Jan–Feb 2025 against forty equal receipts in Oct–Nov 2026 yield
zero candidates but **1,600 pair comparisons / 3,200 canonical-account calls**.
These are function calls, not 3,200 SQL queries. Range-search dates inside amount/
account buckets and bound candidate construction explicitly, preserving every
eligible in-window competitor and deterministic output. The exact solver's
64-leg/512-edge bound applies after this construction. Any candidate limit must
produce explicit refusal or an honest degraded fallback, never silently truncate
eligible competitors.

### F09 — Transfers presentation repeats quadratic membership work

Locations: [_in_tab](../../client/src/parsetrail/gui/v2_transfer_workspace.py#L437),
[_render_prepared](../../client/src/parsetrail/gui/v2_transfer_workspace.py#L460)
and selected-side candidate scans around 648. The render comprehension computes
`ready_keys | manual_pairs` separately for every candidate. Needs-attention
membership scans all conflict edges for each unmatched side.

Production-method probes: 1,000 candidates/ready pairs cause **1,000 unions copying
1,000,000 members**; 1,000 unmatched sides against 1,000 nonmatching conflicts cause
**1,000,000 conflict visits**. Rendering also recreates table cells.
Build the union once and retain conflict membership/candidate adjacency indexes
for the prepared revision. Preserve current inclusion choices, complete competitors
and the authoritative service preflight/confirmation.

### F10 — Group summaries recomputed on every model cell/role request

Locations: [ProfileReviewModel.data](../../client/src/parsetrail/gui/v2_global_review.py#L231)
and group invalidation on selection around 1141. Each request constructs all account,
date, description and kind sets, total amounts, selected counts and staged counts,
even when only one displayed cell is requested.

One 10,000-row exact group queried for seven columns × display/tooltip/accessibility
roles causes **1,890,042 row-attribute reads for 21 requests**. This measures model
work, not native paint latency. Search/sort also rebuild grouping structures through
`_filter`/`model.replace`; Similar's expensive clustering correctly does not refit.

Prepare immutable aggregates once per shown group/snapshot and update only affected
selection/staging counters. Cache totals for the currently shown projection, not
the full hidden fit scope; retain exact money, unknown totals, partial-group counts
and explicit selected-ID semantics.

### F11 — Report cells and selection rebuild unchanged snapshot indexes

Locations: [drilldown data](../../client/src/parsetrail/gui/v2_report_drilldown.py#L80),
selection around 283–290, and cash-movement selection around
[306–328](../../client/src/parsetrail/gui/v2_cash_movement.py#L306).
Each displayed drilldown cell rebuilds all report accounts and computes the entire
column tuple. Each selection rebuilds accounts/category/source lookups and scans
event inventories already available in its immutable snapshot.

Four displayed cells of one entry with 1,000 report accounts perform **4,000 account
visits** before other detail work. Retain indexes when accepting the report and
render the requested column/detail only. This is separate from the underlying
SQL/journal projection cost in F03; no native selection latency was measured.

### F12 — Unchanged dialog exits invalidate broad views

Locations: [workspace refresh](../../client/src/parsetrail/gui/v2_workspace_window.py#L1538),
anchor/source-value exits around 3215/3223 and Reports' account-review return at
[1032](../../client/src/parsetrail/gui/v2_reviewed_reports.py#L1032).
`refresh()` computes `revision_changed`, gates Transfer/Global Review invalidation,
but unconditionally invalidates account/report views and requests full inventory.
Cancelling an unchanged anchor/value dialog reaches this path. Active report data
is requeried; inactive cached data is discarded for the next navigation.

This is a traced static finding, not a measured query/latency reproduction.
Separate explicit forced reload from return-after-possible-mutation and invalidate
by actual data/preferences dependencies. Retain forced external-change/admission
checks and necessary failure invalidation; closing a modal is not itself a write.

### F13 — Quadratic peer inventories before the final evidence budget

Locations: [occurrence matcher](../../client/src/parsetrail/core/v2_channel_occurrences.py#L126)
and exact-copy consumption in [Citi channels](../../client/src/parsetrail/core/v2_citi_channels.py#L59).
The matcher creates a fresh tuple of the same coarse primary bucket for each
secondary occurrence, including exact copies whose consumer only needs the matched
primary index. This parent-side work has no cooperative cancellation callback.

For 100 / 500 / 1,000 occurrences per channel, the actual matcher retains
**10,000 / 250,000 / 1,000,000 peer references** in 100 / 500 / 1,000 distinct tuples;
all statuses remain exact_copy. Independent 100/200 probes confirm the pattern.
At the admitted 10,000 combined-candidate limit, a 5,000/5,000 bucket implies
25 million references, about **191 MiB of pointers alone** on 64-bit Python.
That maximum is an estimate, not a maximum-PDF/RSS test; the algorithm is finite,
not unbounded. Decoder process limits do not cap this parent intermediate, and the
32 MiB evidence check occurs after construction.

Share immutable coarse inventories or omit unnecessary peers for exact matches,
retain one-to-one occurrence identity and all ambiguity/additional-occurrence
semantics, and add parent-side cancellation/budget checks before large allocation.

### F14 — Repeated whole-page splitting in recent Citi output

Location: [_raw_line](../../client/src/parsetrail/core/v2_citi_source_output.py#L40),
called per text/fee fragment around 101 and again for dispositions around 183/191.
Every individual line lookup calls `page.splitlines()` over the complete page.

Requesting 100 / 500 / 1,000 lines from equally sized synthetic pages materializes
**10,000 / 250,000 / 1,000,000 line strings**, using a separate page split for every
lookup; returned text is unchanged. Index bounded page lines once per adapter
operation, preserving exact raw strings, source locations and hashes. This is a
helper allocation probe, not complete-PDF latency.

### F15 — Duplicate decoder work in the headless import boundary

Locations: [import_catalog_source](../../client/src/parsetrail/core/v2_source_import.py#L198),
[PDF routing](../../client/src/parsetrail/core/v2_pdf_routing.py#L84),
[source parsing](../../client/src/parsetrail/core/v2_source_pipeline.py#L97)
and [fixture verification](../../client/src/parsetrail/core/v2_fixture_verification.py#L324).
The headless route/parse sequence lacks the `pdf_decode_operation()` scope already
provided by interactive preparation. The archive audit utility has the same pattern.

A real Windows fixed-worker probe with a public synthetic Capital PDF, ephemeral
in-memory signed catalog and memory-only fake persistence invokes **two simple-text
workers** for headless import versus **one** for PreparedImportSession. Both capture
the expected row. The fake store establishes decode reuse only, not financial or
profile admission acceptance. The active main entry is the explicit
`--v2-verify-fixtures` diagnostic, so this is lower priority than interactive work.

Reuse the existing operation-local decoder scope with source/mode/limit keys and
clear it before return. Distinct layout/table/annotation modes must remain distinct;
this finding does not justify a persistent decoded cache or skipping trust checks.

### Contract-constrained opportunity, not a straightforward violation

Routine report qualification reaches full resolution/origination history validation
before displaying period-specific data (`v2_resolution.py:115–221,340–359` and
`v2_origination.py:403+`). Eight off-period October unresolved legs cause eight
source-movement checks and eight entry validations in an empty November report.
That cost is observed, but simply date-filtering first or removing checks is not
supported: current contracts require mutable-history checks, malformed-history
refusal and global match/link context. They allow complete-result reuse within the
unchanged owning transaction and require fresh checks after writes/rollback.

Investigate admitted immutable metadata, per-pass mutable indexes and permitted
reuse; a broader current-state projection/certificate needs a contract/accounting
design with parity, stale-state and corruption-refusal evidence. This is excluded
from the fifteen straightforward findings rather than labelled unnecessary audit.

### Unmeasured candidates

- Import nickname edits revisit detached group/account matching and summaries on
  each keystroke (`gui/v2_import_account_review.py:823–907`); no hidden SQL/decoder
  was found in that helper. Measure large multi-account inputs before ranking it.
- Source-account review prepares matching per binding on the GUI thread
  (`gui/v2_source_account_review.py:170–189`). Its populated responsiveness is unmeasured.
- Older transfer review invokes unique-plan construction/digest serialization on
  the GUI thread (`gui/v2_transfer_review.py:658,1160`). Measure actual graph sizes.
- Selected-original viewing repeats a bounded SHA-256 on the GUI thread
  (`gui/v2_document_viewer.py:334–338`, maximum source 16 MiB). Verification and
  explicit inspection are legitimate; no measured freeze was established.
- Selected-source loan setup constructs broad inventories before applying the
  source filter (`core/v2_loan_setup_tasks.py:41–156`); establish the populated cost.
- Parent CSV preparation/evidence construction can exceed the simple per-slot
  memory estimate; decoder bounds do not directly measure parent RSS. No parent
  memory-budget failure was reproduced in this audit.
- Workbook export retains output lists and a normal openpyxl workbook and scans
  columns for widths. Row/cell limits and atomic publication exist; the confirmed
  write runs in an external worker. Measure output/RSS before choosing streaming.
- Single-source receipt-ID serialization still uses `asdict` in
  `core/v2_profile_commands.py:468`; compare immutable command serialization while
  preserving independent receipt derivation and exact request bytes.

### Initial audit recommendation

1. Fix explicit selection preservation (F01) with focused search/status/multi-select
   regressions. Separate current focus from authorizing selection.
2. Build/reuse snapshot-wide account/opening/number indexes and share single-source
   batch preflight (F02, F05, F07), preserving transaction certificates and append
   validation. These are repeated-work fixes with existing implementation patterns.
3. Push period monetary projections into indexed SQL and remove complete detail
   construction where only totals/keys are needed (F03). Redesign reconciliation
   input identity only with full dependency/stale-status equivalence (F04).
4. Remove the adjacent duplicate import-basis pass and measure growing batches;
   then design any replacement dependency revision (F06).
5. Range-index transfer dates and retain prepared adjacency/membership indexes
   across GUI renders (F08, F09). Preserve every eligible competitor and honest limits.
6. Cache presentation summaries/indexes and stop unchanged dialog exits from
   invalidating unrelated views (F10–F12), including explicit forced-reload behavior.
7. Share Citi peer/page inventories and apply headless decode reuse (F13–F15).
   Put parent intermediate limits before allocation and preserve exact occurrence
   semantics and all raw source locations.

This was the audit's initial correction order. The owner's subsequent planning
request is addressed by the concrete [remediation plan](#remediation-plan) below.
Synthetic operation counts demonstrate structural cost, not seconds saved on the
owner's dataset.

## Remediation plan

Status: **approved, implementation in progress**. Requested and approved 2026-11-27 after the audit.
This section is the single implementation plan and future verification record
for these fifteen findings; do not create competing per-finding plans. The audit
evidence above remains the before-state. Approval selects implementation and
isolated verification, not owner-profile activation or release. Follow the chunks
below and record actual outcomes here.

### Outcome, data and ownership

Make routine Review, Transfers, Accounts and Reports consume indexed/distilled
facts and revision-bound results with predictable work. Preserve every explicit
selection and confirmed effect. Admission, explicit audit, recovery and selected
evidence inspection keep their deeper checks. Do not bypass mutable financial
history checks to obtain a timing result.

The primary owns integration, shared contracts, this record and planning status.
Assign one ledger writer to `v2_profile_store.py` and shared schema/read helpers;
serialize chunks touching that write set. Desktop owns GUI models/refresh paths;
evidence owns parser/import decoder work. Assign import-account helpers explicitly
between ledger/evidence rather than giving both write ownership. Integrity reviews
financial/persistence/evidence diffs independently. UI design review precedes any
substantial changed interaction; a fresh UI-focused reviewer discovers the final
integrated journeys from screenshots/native interaction without a walkthrough.
Specialists do not recursively delegate or commit independently.

Use public synthetic profiles first and the authorized frozen reference only as
read-only input to disposable, same-format test copies. Never run mutation probes
against the baseline or owner profile. If a new index/table/projection requires a
format change, update the schema/lifecycle contracts and create a fresh database
by reimporting authorized original documents; recreate only explicit synthetic
review histories for posted-state tests. Do not copy old DB rows, accounts,
preferences or authored decisions into the new format, migrate it, or add an
old-workspace adapter. Same-format disposable copies are test isolation, not a
schema-upgrade mechanism. Implementation verification follows these boundaries.

### Sequence and finding coverage

Each implementation row is a cohesive commit boundary after focused checks pass;
split larger rows into tested logical commits rather than combining unrelated work.
P0 establishes measurements and proof boundaries; P10 closes the integrated result.
All findings retain their existing financial guarantees and rule 9. Rules 1 and
11 apply to every chunk; the table lists additional principal rules.

| Chunk | Findings / principal rules | Dependencies | Primary writer / outcome |
| --- | --- | --- | --- |
| P0. Baselines and cache contracts | All; 4, 5, 8, 12 | None | Integrator + ledger/desktop/evidence: reproducible scale and invalidation criteria |
| P1. Explicit selection | F01; 6, 7 | P0 | Desktop: filters never authorize a new target |
| P2. Shared account/history indexes | F02, F07; 2, 3, 4, 12 | P0 | Ledger: bulk reads, snapshot indexes and indexed remembered identities |
| P3. SQL report projections | F03; 2, 3, 4, 6 | P2 | Ledger: scoped money/detail reads with complete qualifications |
| P4. Reconciliation input identity reuse | F04; 4, 5, 12 | P2 | Ledger + integrity: reuse the exact digest across certified unchanged read snapshots |
| P5. Single-source atomic batches | F05; 2, 4, 7, 12 | P2 | Ledger: shared preflight and complete-set append |
| P6. Import basis reuse | F06; 2, 4, 5, 12 | P2; coordinate P4 certificate design | Assigned import-account writer: one basis per unchanged commit snapshot |
| P7. Transfer candidate and presentation indexes | F08, F09; 2, 4, 6, 8, 10 | P2, P5 | Ledger then desktop: indexed dates and prepared adjacency |
| P8. Presentation and refresh dependencies | F10, F11, F12; 4, 6, 7, 8 | P1; report portions after P3; transfer integration after P7 | Desktop: constant-cost cells and revision-gated refresh |
| P9. Bounded evidence intermediates and decoding | F13, F14, F15; 4, 8, 10, 12 | P0 | Evidence: shared peers, page indexes and operation-local decoding |
| P10. Integrated verification and convergence | All; 1–12 | P1–P9 | Integrator + integrity + fresh UI reviewer: parity, scale, native journeys and current contracts |

P1 and P9 can proceed independently after P0. Serialize the shared ledger writer
through P2, P3–P6 and the service half of P7; their logical dependencies need not
force unrelated GUI/evidence work to wait. Assign a separate writer only to disjoint
files. No optional candidate in the audit becomes a new feature in this plan.

### P0 — Establish measurements and ownership contracts

Promote the useful scratch recipes into small committed synthetic fixtures and
operation-count regressions beside the affected suites, avoiding a new general
benchmark framework. Record the source/runtime revision and actual profile counts.
Exercise account count, source count, posted history, group size and equal-amount
transfer density independently; include 1x/2x/4x synthetic growth and adversarial
same-amount/date-disjoint and duplicate-description inputs.

Measure the complete journeys: open Accounts/positions; reconciliation preview;
narrow period report and related detail; single-document and global batch preview/
confirm/save/paint; account-association import and sustained batch; transfer prepare/
confirm/refresh; group search/select/stage; dialog Cancel and reopen. Attribute SQL
count/plans/rows, object construction, digest/decode calls, worker queue/run/delivery,
GUI refresh/paint and peak process memory. Separate cold admission and warm reuse;
use at least five cold runs and twenty warm runs for final comparison, reporting
sample count, warm p50/p95, cold range and memory high-water. Keep deterministic
work-count checks in CI; use same-machine native latency as integration evidence.

For each cache, record owner/thread, immutable value, complete dependency token,
population boundary, DML/savepoint/rollback invalidation, external WAL/file-change
handling, preference/profile/session changes, size bound and disposal. Verify the
token after acquiring the owning read/write snapshot; a pre-snapshot token is not
proof of snapshot contents. Presentation caches never certify a financial write.

Exit: fixtures match the audit's counts/semantics, baseline timings are recorded
without promising savings, and integrity agrees the invalidation matrix before
cross-transaction reuse is implemented. Make the earliest schema/index decision
here; consolidate known schema needs in P2 rather than adding compatibility code.

### P1 — Preserve authorizing selection (F01)

Change `ReviewNavigation._filter` to capture all explicitly selected row IDs and
restore only their intersection with shown rows. Preserve a visible current row
as keyboard/inspection focus independently; when it disappears, no automatic row
selection may authorize staging. Keep existing staged decisions keyed by ID when
temporarily filtered out, with accurate shown/selected/staged counts. A sole-row
convenience must never replace an existing explicit set during filtering.

Extend `test_v2_multirow_review.py`, `test_v2_review_advance.py` and ordinary cash/
card review coverage. Reproduce `[0,1] -> alpha -> [0,1]`, then `beta -> []`; cover
sort/status filters, clear search, keyboard focus, empty results, staged hidden
rows and changed-source reload. Exit: no new target is selected implicitly, batch
effects exactly match explicit IDs and native keyboard/mouse inspection agrees.

### P2 — Read account state once (F02, F07)

Create a transaction-owned immutable account/read index from bulk current accounts,
canonical membership, effective names, retained numbers and source bindings.
Bulk-read complete opening/review/lifecycle heads and index postings/history by
canonical account and date. Keep authority-sensitive history validation at its
required boundary, then share the validated result within that unchanged epoch.
Use it across positions, reconciliation, import suggestions, batch assignment and
compound account/name commands; avoid one independent cache per consumer.

Add the remembered identity/form lookup index or equivalent indexed projection
and verify `EXPLAIN QUERY PLAN` selects it on realistic cardinality. If this changes
the profile schema, bump its fresh-format identity and require reimport; update
[single-store](../client-v2-unified-store.md) and
[cutover](../client-v2-cutover.md) contracts in the same tested schema hunk.

Extend account positions, anchors, consolidation, matching, import-account and
statement-reconciliation suites. Assert bulk query families stay constant as
account count increases (returned rows may grow), each relevant inventory is
scanned once per epoch, and account × bindings rescans disappear. Preserve exact
balances, scope, missing/stale/future/conflicting openings, all-date pending rows,
consolidated IDs, masked identities, live/saved cutoff distinctions and unknowns.
Test local writes, rollback/savepoints, external commits and profile switching.
Exit: measured positions/reconciliation and suggestions improve without moving
the same work into a hidden eager refresh.

### P3 — Query monetary scope before constructing detail (F03)

Introduce explicit set-based scalar projections and scoped entry-key queries for
period/account totals. Read detail with `entry_keys` only when requested. Build
complete related correction/reversal/replacement/event closure by stable keys,
including off-period records, without rereading the whole journal graph. Retain a
separate complete qualification/history path where required; never date-filter
away pending evidence or malformed-history refusal.
Use checked integer aggregation; if valid exact totals exceed SQLite `SUM`'s
integer capacity, fetch scoped integers into an exact accumulator. Never use
floating `TOTAL` or casts as a performance shortcut.

Extend category/report, reviewed-journal, report-drilldown, cash-movement and
reporting-service tests. Compare the new projections with an independently
computed exact ledger oracle over dated originals/inverses/replacements, mixed
scopes and unknowns. Empty-period totals must construct zero monetary detail
objects; empty detail must not load the journal twice. Test indexed date/account
plans, related off-period provenance, full pending disclosures and required corrupt
history refusal. Exit: returned financial values/qualifications match, and work
for narrow monetary reads follows selected rows plus required qualifications,
rather than total journal object count. Do not promise all global checks become O(1).

### P4 — Reuse the exact reconciliation digest safely (F04)

Keep the current profile-wide input set, canonical digest bytes, rule/version and
saved-decision stale semantics. First compute the exact digest in a verified owned
snapshot. Permit a bounded profile-service certificate to carry that exact value
across subsequent read transactions only when admission/file identity, connection
continuity, external-change guard, persistent mutation revision and local write/
rollback epoch prove the same dependencies. Update the currently snapshot-local
contract with this proof before enabling reuse. Do not replace the digest with a
revision number or quietly narrow its 33-table dependency set.

Relevant input DML, rollback/savepoint, outside commits, replacement, switch and
failed admission invalidate the certificate conservatively. Full audit recomputes
independently. Preserve the existing exclusion of reconciliation saves from their
own input version; only proven input-neutral writes may retain an equivalent
certificate. If continuity cannot be established, recompute rather than reuse.

Extend reconciliation-history, statement-reconciliation, profile-service and
common-journal-integrity suites. Compare exact digest bytes with the uncached
implementation; enumerate every included table's insert/update/delete and rollback,
unrelated saved-decision writes, WAL changes, file replacement and audit bypass.
Exit: an unchanged second read performs zero full digest inventory passes, while
every relevant change produces the same current/stale/refused result as before.
Independent integrity must review certificate failure paths, not only cache hits.

### P5 — Share complete-set single-source preflight (F05)

Route single-document preview/post through `OrdinarySourceContext` and the existing
profile-review complete-set preparation/append pattern. Build accounts, active
consumption and selected history once for the whole confirmed set; eliminate
unused full-account return construction in per-row cash/card helpers. Apply the
same set-oriented approach to pending-transfer consumption inserts.

The confirmed write still starts a fresh authoritative transaction, validates
request/source/account/decision revisions and the complete competitor set, checks
intra-batch overlaps, and appends atomically. Retire preflight authority before DML;
perform the required complete post-write validation once, with no stale result
surviving a write or rollback. Preserve exact receipt/retry/uncertain-commit behavior.

Extend cash/card activity, multirow, pending-transfer, profile-review-preflight
and common-journal-integrity tests. Assert account/consumption inventory reads are
per batch rather than per row for 1/40/large sets. Inject failure mid-append,
overlapping selections, stale confirmation, already-consumed rows and exact retry;
verify all-or-none effects and balanced money. Native review must show only exact
committed IDs removed immediately, with no obsolete follow-up table publication.

### P6 — Reuse import review basis within certified context (F06)

Let commit review construction accept the basis already computed by its explicit
freshness check, bound to the same unchanged transaction. Share P2's account index
and a single identity/matching context while rebuilding the complete review.
Initial review and later confirmation remain distinct verification boundaries.
Do not treat the earlier UI basis as commit authority.

First remove the adjacent duplicate: one seven-table basis pass per unchanged
commit snapshot, not two. Then measure sustained import after P2. If full hashing
still dominates, reuse the exact basis under the P4-style dependency certificate,
with an explicit import-table/catalog/plan dependency set and equivalent stale
refusal. Do not introduce an unproved generation-only substitute or cache reuse
after each import mutation; growing batches must be measured with real writes.

Extend import-accounts, batch-account-assignment, catalog-import, prepared-import
integration and import queue/automation tests. Cover source/binding/assignment/
account mutations between preview and confirm, catalog drift, nickname edits,
rollback, cancellation, exact duplicates and stale refusal. Exit: the duplicate
pass is absent, account suggestions preserve meaning, and the 300/600/900-source
import segments have attributed costs with no unexplained repeat scans. A remaining
linear full-basis cost is recorded explicitly, not declared fixed by memoization.

### P7 — Index transfer candidates and prepared membership (F08, F09)

Service: canonicalize sides once, bucket compatible amounts/accounts, sort dated
sides and range-search the configured eligible date window before expensive pair
validation. Keep unknown/assumed-date rules explicit; retain all competitors,
dismissals, exclusions, expected destinations, the complete multi-leg date-span
rule and deterministic solver input. Dense genuinely eligible
graphs remain potentially quadratic: check parent candidate budgets/cancellation
before large allocation and explain refusal/fallback without silently truncating
competitors or calling a partial graph unambiguous.

GUI: compute ready/manual union, conflict-side membership and side-to-candidate
adjacency once per immutable prepared result. Separate those indexes from the
small mutable inclusion set. Reuse through selection/tab changes; rebuild on new
preparation revision or relevant manual-pair changes. Preserve focused side/pair,
explicit exclusions and return position. Worker preparation carries data only;
stale or cancelled preparation completions cannot replace current choices or be
presented as a save. Confirmed-write outcomes still reach delivery/reconciliation
after cancellation or supersession; preserve their exact historical acknowledgment.

Extend transfers, transfer-planning/batch/history-performance and transfer-workspace
tests. The 40-by-40 date-disjoint case must avoid visiting all 1,600 equal-amount
pairs; count bucket-pair visits/date checks, not just surviving candidates. Compare
all resulting candidates with an exhaustive small-input oracle, including date
boundaries, unknown dates, conflicts and dense same-day matches. GUI work for the
1,000-item probes must use one union and linear membership construction, not a
million revisits. Test limits, cancel, reprepare, profile/preferences changes,
prepare-all/confirm-once, stale confirmation and exact receipt. Exit: candidate
completeness and user inclusion survive, and prepare/confirm/refresh meet the
recorded native budget or remain explicitly incomplete.

### P8 — Cache presentation and refresh by dependency (F10–F12)

Prepare immutable shown-group aggregates and account/category/source/event lookup
maps when accepting a result. Model `data()` reads only the requested column/role
in constant time; selection/staging changes update counters for affected groups.
Search/sort projects existing exact/Similar results and preserves staged/selected
IDs, shown totals, unknowns and partial-group counts; it must not refit NLP or
count hidden members as selected. Bound retained presentation state to the active
profile/result, clearing it on failure or invalidation.

Split explicit forced refresh from modal-return reconciliation. Use actual data,
preferences and view-scope dependency tokens to invalidate only affected views;
unchanged Cancel neither reloads inventory nor discards good report snapshots.
Confirmed effects update exact rows immediately and coalesce background reads;
late completions never restore saved rows. Explicit reload still checks external
changes/admission; uncertain writes reconcile before claiming success.

Extend global/similar-description review, bulk-review-followup, report-drilldown,
reports-responsiveness, accountless-workspace-refresh and reporting-service tests.
Assert no group-member/account inventory traversal in repeated model cell calls,
one-time linear group/index creation, accurate delta counts, no query on unchanged
modal Cancel, required reload after writes/preferences/external changes, and shared
failure clearing. Exercise long labels, 10,000-row groups, keyboard navigation,
filter/remove/clear, staged hidden rows and reopening Reports. Exit includes actual
native paint/selection measurements and fresh review of any changed interaction.

### P9 — Bound intermediate evidence work (F13–F15)

Occurrence matcher: retain shared immutable bucket inventories or compact matched
references, avoiding a new identical peer tuple for each secondary row. Keep exact
one-to-one matching and all ambiguity/additional-occurrence semantics. Check a
parent memory/work budget before materializing dense intermediate state and add
cooperative cancellation; a limit returns explicit refused/qualified work, never
silently drops evidence rows. Finite input size alone is not a memory bound.

Citi adapter: split each bounded page once per operation and reuse a line index,
preserving raw strings, hashes, page/line locations and dispositions. Headless
import/fixture verification/archive audit: wrap route/parse in the same operation-
local `pdf_decode_operation()` scope as interactive preparation; retain distinct
mode/limit/source keys, trust checks and deterministic cleanup on failure/cancel.

Extend parser-engine channel-occurrences, Citi-channels/source-output/dispositions,
source-pipeline and client source-import/pdf-decode-operation/prepared-import tests.
Compare complete evidence output, duplicates/ambiguities and raw provenance, not
only transaction counts. At 100/500/1,000 same-bucket occurrences, peer storage must
grow linearly rather than N²; exercise the maximum admitted shape with measured
parent RSS and cancellation. A page splits once and a same-mode route/parse invokes
one worker; different modes remain separate. Exit: no evidence drift, leaked worker,
late callback or hidden unbounded parent allocation; limits are truthful.

### P10 — Verify the integrated result and converge contracts

Re-run the P0 journeys on the same input shapes and hardware. Carry forward the
[existing performance targets](../client-v2-transaction-architecture.md#integrated-completion-criteria):
warm Review/Transfers reads/previews below 1s p95 and a 1,562-row confirmed batch
through visible refresh below 2s p95. Proposed companion targets are warm Accounts/
positions and common narrow Reports below 1s p95, and search/selection/tab changes
below 100ms p95 on the recorded populated native fixture. Record cold audit/import
separately; do not hide admission time inside a warm number or promise a fixed
whole-archive rate before measuring decoding versus database work.

These are completion targets, not current measurements. If they are missed, profile
the remaining stage and keep the affected performance outcome incomplete. Record
peak memory and growth ratios; the targeted N² patterns must disappear even if a
small-input stopwatch passes. Exercise sustained import through at least the
900-source scale, larger posted histories and dense transfers, not just unposted
data. If a new format is introduced, reimport originals to reach the equivalent
input scale; do not populate it by copying reference rows.

Independently compare exact money, postings/allocations, current consumption,
review/decision histories, reconciliation digests/staleness, pending/unknown
qualifications and provenance. Routine views/preflight must access zero raw source
blobs or full evidence decoders, with audit/detail positive controls. Exercise
rollback/savepoints, stale reads, outside WAL commits, file replacement, receipt
retries, uncertain writes, cancellation and independent backup/restore. Full
audits remain default-on optional startup behavior and independent verification.

Run affected client and parser integration suites after focused chunk checks;
broaden only for changed consumers or unresolved risks. Native Windows combined
sequences must confirm GUI-thread object disposal, joined workers, normal GC and
raw process exit. A fresh UI-focused reviewer gets goals and disposable data,
uses screenshots to discover Statement/Global Review, filters/groups, Transfers
and report return/recovery, and records wrong turns or assistance separately.
Resolve significant findings and recheck; offscreen passes are not usability proof.

Update current single-store, accounting, parsing and lifecycle contracts only for
actual implemented changes; retire superseded helpers/caches and avoid parallel
query paths. Map every F01–F15 to its implementation commit, focused evidence and
integrated result in this record before marking it resolved. Keep remaining limits
explicit. Commit logical hunks only after their focused checks pass. A disposable
handoff, owner acceptance, daily-profile activation and release are distinct:
this plan does not activate or replace the owner's runtime/profile.

## Implementation progress

P0 baseline artifacts are captured from the pre-change synthetic probes. Desktop
warm20 p50/p95 for 21 grouped model requests: 312.86/326.57 ms; 1,000 prepared
transfer items: 50.62/56.50 ms; million conflict visits: 88.20/96.22 ms. These are
instrumented helper/model timings, not native painting or populated journey results.
Ledger before-state reproduces the audit counts. Evidence retains a complete
synthetic Citi output digest for byte-for-byte comparison.

P1 / F01 implemented: filtering retains explicit visible selected IDs independently
of current focus; it never selects a replacement. Hidden staged IDs remain staged.
Focused multirow/advance/input-boundary/new optimization checks: **22 passed**;
changed-file Ruff passes. A pre-existing queued scrollbar layout is settled in the
input-boundary test before measuring the actual press/release geometry boundary.
Native integrated discovery and final performance verification remain pending.

P2/P4/P6 foundation (F02/F04/F06/F07) is implemented; populated F02 follow-up is
still in progress. The cache ownership
matrix implemented for this boundary is:

| Value | Owner / boundary | Invalidation and authority |
| --- | --- | --- |
| Complete account/opening/review/lifecycle reads, canonical number/binding/name indexes | Store on its owning thread; current owned transaction snapshot | Local write count, savepoint rollback, new snapshot or audit namespace replaces the dictionary. Failed builders publish nothing. No preferences-dependent policy or write authority retained. |
| Import-account exact content basis | Same transaction/read-index cache | Initial review and confirmation remain separate. Within confirmation its explicit freshness check and complete rebuilt review share one seven-table pass before DML. |
| Exact reconciliation content digest | One store value; optional profile-actor certified read identity | Actor certificate is supplied only after snapshot/admission checks and only for read-only commands. Exact ProfileToken plus local write count distinguishes state. Writes get snapshot-local reuse only; rollback/readmission/replacement clears state; full audit bypasses it. |
| Presentation summaries and prepared adjacency | GUI result owner | Per accepted result plus manual-pair/shown-projection changes; no financial write authority. P8 implementation and native checks pending. |

P2 synthetic positions now issues **97 SELECTs at 1/10/20 accounts**, versus
143/368/618, with one retirement read and 1/10/20 canonical calls. Twenty-account
reconciliation falls from 290 to 77 SELECTs. Ledger focused core/consolidation
checks: **90 passed**, one known coverage-dialog setup test awaiting its explicit
preferences fix. Root read-reuse/import/matching/batch-assignment/consolidation/
service checks: **96 passed**. Additional certificate audit-mode bypass and
failed-write/rollback recomputation checks pass in the seven-test reuse module.
Independent integrity checks pass (17 financial/cache and 16 evidence/cancel).
These counts precede scoped report and batch changes; integrated claims remain pending.

P9 / F13 implemented and independently reviewed: shared immutable occurrence peer
tuples, exact-description membership and indexed fee overlaps remove repeated
copies/scans. The active pipeline propagates cooperative cancellation and the fixed
safe work-limit reason; neither imports a partial source. Initial focused parser/
client checks: **48 passed**; complete synthetic Citi evidence is byte-identical
(3,438 bytes). At 10,000 candidates, dense 5,000/5,000 matching retains 5,000
physical peer references with 925,432-byte traced matching peak; unique primary
rows use 11,374,764 bytes. Instrumented Windows process peak working sets are
32.27/51.20 MB respectively. The 64 MiB work reservation is conservative matcher
allocation accounting, not a measured total-process or OS memory guarantee.

P0's committed `client/scripts/v2_read_benchmark.py` measures explicit read-only
profile inputs through the actor and emits only timings/query counts/result-hash
cardinality, never financial values or SQL text. Its isolated privacy/read-only
regression passes. Five cold admissions and twenty warm samples per case on the
frozen format-32 reference expose positions p95 **11,924.5 ms / 13,435 SELECTs**
and reconciliation **8,632.5 ms / 12,038 SELECTs**. Other concurrent synthetic/
import work qualifies these timings; they are diagnostic baselines, not uncontended
release benchmarks. No raw source blob read is introduced by the benchmark.

P3 / F03 implements scoped monetary SQL and exact related-key detail reads in
fresh format **33**, with a required date/key index and strict format-32 refusal.
Exact integer overflow falls back to scoped arbitrary-precision accumulation.
Global pending/source qualifications and complete off-period origin/resolution
validation remain. Focused core/schema/report/history checks: **159 passed**;
additional statement/cash/reconciliation checks: **73 passed**; independent
integrity boundary/refusal subset: **12 passed**. Empty-period category and
drilldown checks construct zero unrelated journal/posting/allocation objects.
Both previously incomplete statement-dialog test setups now supply explicit
disposable preferences and pass. Full populated F02 and batch/transfer work remain.

A fresh disposable format-33 profile reimports **946/946 originals successfully**
in **281.233 seconds** through the last import (**289.126 seconds** including final
inventory/count verification), retaining **19,169 observations and 176 source-derived
dated values**. All account choices and default preferences are new test intent;
no reference rows, accounts, preferences or authored decisions are copied. The
new defaults enable import automation; the fixture has zero journals versus 27
automation journals in the frozen reference, so exact authored-state or latency
parity is not claimed. Its initial actor probe still exposes 5,290 repeated account
scope checks and 2,116 per-source/account binding queries: F02 remains open until
those populated paths are corrected and remeasured. The frozen reference byte
hash still matches its original manifest and its read-only attribute remains set.

P9 / F14–F15 implements one exact bounded page-line index per Citi adapter and
operation-local headless/archive decode reuse, including success/refusal/cancel
cleanup and distinct modes. Focused F14 checks: **56 passed**; F15: **61 passed**
including all 23 public fixture families, plus two cached/uncached complete-output
parity checks. Independent integrity subset: **37 passed**. Headless simple-text
worker count falls from two to one; exact retries decode zero times. Synthetic
Citi output remains byte-identical. Maximum bounded line index uses 6.56 MB traced
allocation; these helper counts/allocations are distinct from journey latency.

P7 GUI / P8 (F09–F12) implements revision-bound conflict/adjacency indexes,
shown-group aggregates and delta counters, prepared report display maps and
unchanged-modal-return refresh suppression. Explicit reload and external changes
still invalidate; true data changes conservatively invalidate financial reports.
The view owns only its current presentation/indexes and bounded sort orders;
snapshot replacement/failure clears them, and no cached value grants write authority.
Focused groups pass **34**, **36** and **35** checks respectively; independent
integrity offscreen subset passes **16**. Native Windows journeys pass **11**
checks and a further **11** targeted rechecks, with readable captures at both sizes.
Twenty warm instrumented method samples reduce grouped-cell p95 from 326.57 ms
to 0.37 ms, conflict membership from 96.22 ms to 0.358 ms, and drilldown cells
from 0.259 ms to 0.024 ms. Prepared table creation remains 43.32 ms p95 versus
56.50 ms; cell creation now dominates that helper. These are not full query-to-paint
or confirmed-save journey timings; P10 native measurement remains pending.

A fresh UI-focused reviewer inspects native synthetic screenshots independently.
Three findings—ambiguous transfer-tab selection, selected status offscreen at
900 pixels and a pending-only heading over Reviewed results—are fixed and
visually rechecked at 900/1280 widths. The reviewer finds no remaining material
visual issue in that targeted scope. Live uncoached input is **not verified**:
the reviewer's CUA inventory cannot attach to the synthetic window, and root's
Computer Use Node runtime is 22.13.1 versus the tool's required 22.22.0 minimum.
No unsafe custom input fallback is used. Screenshot review and scripted native
journeys remain separate from discovery, owner acceptance and other platforms.

The populated F02 follow-up replaces remaining account/scope/binding/review
queries with shared metadata indexes. CPU profiling also identifies 1,120,422
overlap comparisons / 2,244,053 canonical-account calls and two full printed
observation graphs. Canonical account coverage grouping and the existing complete
overlap index without display locations remove that waste; distinct typed scalar
report facts retain every relevant date/money/component claim and audit key.
Selected-source/proof/audit readers remain complete. Nullable/presence/role/
provenance errors refuse rather than being repaired or treated as zero.

On the same new 946-source / 19,169-observation / 176-value profile, the preliminary
three-warm-sample positions result is **608 ms p95 / 90 SELECTs**, reconciliation
**485 ms p95 / 37 SELECTs**. Before this follow-up that same profile used 7,862 /
7,452 SELECTs and roughly 5.75 / 6.30 seconds in its initial one-sample probe;
query reduction alone still took about six seconds until CPU/materialization work
was removed. A read-only oracle compares every projected scalar claim and the
complete final positions/reconciliation results with the full-reader path: equal.
Focused checks: **126 passed**; independent scalar/helper/history subset:
**47 passed**; root cache/helper checks: **37 passed**. Final twenty-sample and
posted-history/native budgets remain separate P10 gates.

The pure transfer-date index is also independently reviewed with **26 focused
tests**: it preserves the exact cross-endpoint date rule, duplicates and original
pool order. Disjoint 40-by-40 inputs visit zero peer records; dense eligible pairs
remain complete.

P7 / F08–F09 now integrates the date index into both candidate paths. Amount-wide
date-window lookup precedes canonical-account exclusion, so distinct-account,
date-disjoint inputs perform one lookup per outgoing item rather than a lookup
for every account pair. Ten/twenty/forty-account regressions assert linear lookup
counts and zero peer visits. Dense eligible matches remain complete: a 40-by-40
fixture retains all 1,600 edges. A shared 100,000-peer-visit budget and periodic
cancellation checks bound enumeration; exceeding it publishes no partial graph or
ready/missing/conflict classification. Input/index construction still uses linear
memory and is not a whole-process memory limit.

Limited snapshots retain posted history and validated pending transfer IDs. The
workspace explains the limitation, disables candidate-dependent actions, retains
explicit included/excluded choices for a subsequent complete result, and offers
reducing the date window and retrying. Source/history inspection remains available.
New saves refuse incomplete candidate authority; already-confirmed receipt retries
retain their saved-result semantics. Focused integrated/core checks: **119 passed**;
GUI checks: **27 passed**; native limited-state checks: **5 passed**, raw exit 0.
A fresh reviewer inspects four native screenshots at 900/1280 widths, closes the
material visual findings and requests precise retained-selection wording, which
is fixed and rechecked. Live uncoached discovery retains the tool limitation above.

P5 / F05 implements complete-set single-source category/transfer/zero preflight,
shared exact pending-context inventories and independent selected-ID receipt reads.
The context exits before DML; complete saved transfer legs are validated once
after append, with exact requested IDs/consumption. Focused tests: **135 passed**;
independent financial subset: **28 passed**. Cases include 1/40/400 rows, card/
register dates, competing sources, exact retries, stale/missing/tampered records,
original context-digest parity/order, cancellation and complete post-append rollback.
Forty-row category preview falls from 192 to **25 SELECTs**, posting from 204 to
**38**, with one account catalog construction instead of 41. Eight transfer rows
fall from 199 to **106 SELECTs**, with five consumption reads instead of 19 and
two catalogs for independent pre/post checks instead of nine. Request identities,
financial policy and the schema are unchanged.

P10 integration also corrects explicit dependencies in standalone account/source
review entrypoints and isolated tests: settings paths are supplied by the caller,
never inferred and never bypassed through a global test hook. Category/report
tests distinguish the pre-existing standard loan-interest category and unknown
budgets from custom categories and known zero. Native service-reopen checks wait
for actual termination rather than racing the existing closing guard.

Independent review of failed category refreshes catches two recovery defects.
The final dialog retains separately confirmed category/save results, clears
unavailable budget targets/history, and offers **Retry current state**. A fresh
successful read restores the selected category and unsaved draft. Amount/month
controls stay disabled through delayed or repeatedly failed recovery; no new write
is made by retry. Integrity failures clear category authority as well. Focused
category/anchor integration: **27 passed**; native failure/retry groups: **6 + 2
passed**, raw exits 0. Earlier account/settings focused groups pass **15** and
**27**, with native account checks **5 passed**. Root rechecks corrected review,
action and correction-note fixtures: **22 passed**; category-purpose integration:
**6 passed**. Existing financial, corruption and saved-outcome assertions remain.

The initial 2,820-node V2 run is not a passing suite: it exposes older missing-
settings/seeded-category fixtures and stalls during GUI cleanup. A bounded
independent diagnostic identifies the exact stop: the negative-card funding test
expects one staged row immediately after a queued selection change, then failed
test teardown opens an unanswered discard-draft confirmation. The profile worker
is idle. Its test/staging/close code is AST-identical to the approved-plan base
`43ee648`; that revision's runtime was not rerun, so this is source parity rather
than a baseline runtime pass. Owned test trees are stopped after identity checks;
the owner application is untouched. Further integration runs separate headless
modules from process-contained GUI wrappers and retain failures/timeouts explicitly.

The completed isolated headless/wrapper groups cover **118 modules**: 411, 365,
300, 337 and 257 passes, with three skips. One obsolete register UI key
(`repayment` versus the existing `transfer`) initially fails; the corrected
seven-case correction-note wrapper passes within the 22-test root recheck above.
This gives **1,671 distinct passing nodes after targeted rerun**, without counting
the interrupted duplicate groups. The separate old four-case general Qt journey
wrapper has three failures and a timed-out cancellation child; its aggregate group
is stopped at the external 240-second bound and its remaining headless modules
are rerun successfully. No full 2,820-node passing result is claimed. Targeted
native journeys, cleanup and measurements are recorded separately. The independent
final category recheck passes both delayed recovery cases with no material finding.

Read-only acceptance diagnosis retrieves those three general-journey child logs:
both spending sizes and refused import stop at an unhandled `V2GettingStarted`
dialog, each with normal failed-test exit 1 after roughly 21 seconds. Their fresh
fixture, scenario functions and first-import/introduction guards are AST-identical
between `43ee648` and `78a88bd`. Static control-flow comparison establishes the
older fixture/first-use-guide mismatch before optimized review is reached. The
cancellation child contains only its started node: its exact blockage remains
unclassified, rather than being asserted to have the same cause. The permitted
synthetic logs are under `pytest-of-tbrow/pytest-3274` process-log directories.

### Final populated actor measurements

At application-source commit `78a88bd`, the read-only actor benchmark runs five
new service admissions and twenty warm samples per case on the newly reimported
946-source / 19,169-observation / 176-value format-33 profile. Other test/import
workers are stopped. Windows / CPython 3.13.15; SQL tracing is included, native
painting is excluded. Five default-on full-audit admissions range from **6,426 to
6,544 ms**; these are new services in one process, not OS-cache-flushed process
starts. Full audit remains an optional Settings policy, not a routine-click cost.

| Actor operation | Warm p50 | Warm p95 | SELECTs |
| --- | --- | --- | --- |
| Global Review | 344.8 ms | 356.0 ms | 29 |
| Transfers preparation | 288.6 ms | 300.3 ms | 31 |
| Account positions | 504.1 ms | 530.0 ms | 90 first, 57 subsequent |
| Reconciliation | 472.2 ms | 514.9 ms | 37 |
| Empty-period category report | 5.7 ms | 7.5 ms | 20 |
| Empty-period entry detail | 152.7 ms | 168.1 ms | 58 |

Each case has one result hash across twenty samples. Peak process working set is
**415.3 MiB** across admission/audit and the complete measured series, not a
steady-state retained-object count. The artifact is
`scratch/v2-optimization-audit-ledger/fresh-final-actor20.json`, raw exit 0.
The old pinned-reference diagnostic numbers above use a different authored state
and concurrent load; they are not a controlled financial-state latency comparison.
Complete scalar/full-reader output parity and query-growth assertions establish
the structural correction independently of that before/after stopwatch.

### Native journey measurements and presentation follow-up

The first complete native series at `78a88bd` uses five fresh-process cold
admissions, twenty warm samples and twenty independent 1,562-row confirmed saves:
**28/28 child exits are 0**. At 1280×800 on native Windows Qt, warm Review p95
through paint is 144.1 ms for 1,562 rows and 332.3 ms for 10,000; Transfers is
188.0 ms, transfer tabs 16.6 ms. Exact-set preview through modal paint is 136.7 ms;
confirmation through saved inventory/current queue/native paint is **945.5 ms**.
Every saved clone has 1,562 exact journals/consumptions and 231,891 minor units of
expense, with unknown opening positions preserved. Ordinary timed reads/saves
select zero archive contents and perform zero full-evidence verification; admission
positive controls remain. Workers/services finish, native objects invalidate on
the GUI thread, normal GC stays enabled, and all processes exit normally.

This first series also exposes missed 100 ms companion targets: group selection
p95 **112.4 ms** at 1,562 rows / **347.8 ms** at 10,000, and 10,000-row equivalent
search p95 **138.1 ms**. A separate bounded native profile identifies ten
`selectedRows()` calls producing roughly 402,000 model-index callbacks across
five clicks; those calls dominate selection cost. Equivalent-result searches
also reset/re-layout the same model. P10 keeps these performance outcomes open
and selects a narrow exact-selection-range / unchanged-projection follow-up;
the saved series remains unchanged evidence, not a final-source claim after that
follow-up. Artifact: `scratch/v2-optimization-audit-desktop/performance-final-01`.

The follow-up projects full-column selection ranges against current immutable
shown nodes, reuses unchanged table projections and coalesces only the identical
group-header/child representation of one explicit scope. Accepted snapshots,
changed item objects, groups/clusters, sort, category labels and staged sorting
invalidate presentation reuse. Form dependencies still refresh independently.

Independent review initially finds disagreement with Qt's `selectedRows()` API.
Further per-cell checks in an offscreen Qt model show that API omits fully selected scope:
the range reader matches all seven `isSelected()` cells for every header/child
across **1,500 mixed Select/Deselect/Toggle checks**, while `selectedRows()` differs
in 45 cases. The primary deliberately defines authority as complete Qt cell
selection plus the existing explicit shown-group-header meaning. This corrects
those omissions; it does **not** claim API parity or authorize hidden cluster
members. The current model has seven all-selectable columns. Independent review
finds no material authority/cache defect under that criterion; **10 focused
checks pass**. Caches retain data/items, never Qt indexes or posting authority.

A new test's QObject monkeypatch initially restores after its native owner has
been deleted, producing an access-violation report and raw exit 1. Restoring that
instrumentation inside a local context before disposal fixes the test lifetime;
the same ordered **15-case native combined sequence passes**, raw exit 0, with
normal GC and lifetime guards preserved. Production runtime lifetime is unchanged.

At final application-source commit **`4a8c670`**, the additional minimized partial/
full-row cases and an actual native mouse/Ctrl-deselect/filter journey pass.
They preserve exact visible selected IDs and independently staged choices without
database writes. Final focused group: **55 passed**; native projection group:
**9 passed**, raw exit 0, in addition to the earlier combined 15-case recheck.

The official repeated series is then rerun on that committed source with a single
stable core/GUI fingerprint: five fresh-process cold samples, twenty warm samples
per case and twenty independently confirmed 1,562-row batches. **28/28 child exits
are 0**. Timings include actual worker delivery, presentation and exposed Windows
Qt repaint/window grab at 1280×800; they do not measure compositor presentation.

| Final native operation | Warm p50 | Warm p95 |
| --- | --- | --- |
| Review read through paint, 1,562 rows | 100.9 ms | 148.7 ms |
| Review read through paint, 10,000 rows | 270.8 ms | 334.2 ms |
| Description filter, 1,562 rows | 50.9 ms | 53.0 ms |
| Group selection, 1,562 rows | 73.3 ms | 80.6 ms |
| Description filter, 10,000 rows | 63.0 ms | 67.2 ms |
| Group selection, 10,000 rows | 91.0 ms | 94.2 ms |
| Transfers read through paint | 173.4 ms | 186.5 ms |
| Transfers tab change | 11.4 ms | 17.1 ms |
| Exact 1,562-row preview through modal paint | 134.6 ms | 137.9 ms |
| Confirm 1,562 rows through saved/current queue paint | 906.1 ms | 919.9 ms |

All measured p95 budgets pass. Samples are retained, including one 10,000-row read
at **1,604.4 ms**; p95 is the nearest-rank nineteenth of twenty, not a maximum
guarantee. Cold admission/window paint ranges **3,154–3,315 ms** on the synthetic
10,000-row profile, including **2,529–2,691 ms** explicit admission. OS file caches
are not flushed. The real 946-document actor audit remains the separate 6.4–6.5
second measurement above.

A separate current-source read-only actor check uses the final saved public clone
with **1,562 posted journals** and a nonempty February period containing exactly
**28 entries / 4,046 minor units**. Across twenty samples, category summary p95 is
**6.6 ms / 20 SELECTs**, selected entry detail **12.8 ms / 59 SELECTs**. Every result
retains the exact total/count and selects zero archive content. These are actor
reads, not native report-table paint measurements. Artifact:
`scratch/v2-optimization-audit-ledger/posted-report-final20.json`, raw exit 0.

Reference-fixture working set moves from **180.6 to 181.9 MB**, 10,000-row from
**320.9 to 321.5 MB**, and transfer from **294.3 to 294.6 MB** (decimal MB).
Peak working sets, including admission and harness metadata, are **186.0 / 426.7 /
427.2 MB** respectively; batch maximum peak is **205.0 MB**. These are observed
high-water measurements, not a strict total-process memory guarantee. The transfer
fixture has six posted sides and one ready/two conflicting/one missing case;
dense-graph resource/cancellation behavior has the separate P7 scaling checks.

All twenty saved clones retain exact 1,562 IDs/journals/consumptions, 231,891 minor
units of expense and unknown opening/absolute positions. There are zero ordinary
archive-content/evidence-verification events, zero store operations on the GUI
thread, 208 Qt-exposed paint markers, and successful GUI-thread destruction,
zero-job/service and normal-GC assertions in every child. Representative final
captures are inspected and readable with truthful saved/current counts. Artifacts:
`scratch/v2-optimization-audit-desktop/performance-final-02/{summary,detailed-summary}.json`.

The public synthetic harness is retained as `client/scripts/v2_native_benchmark.py`
for reproducibility, with repository formatting/import normalization and unchanged
application behavior. A further confirmed 1,562-row native smoke run passes its
exact-money/ID/consumption/unknown/zero-evidence/cleanup assertions, raw exit 0.
Its single timing is not mixed into the twenty-sample official series. On Windows,
using new scratch directories and the locked interpreter:

```powershell
client/.venv/Scripts/python.exe client/scripts/v2_native_benchmark.py prepare --directory scratch/new-native-inputs
client/.venv/Scripts/python.exe client/scripts/v2_native_benchmark.py orchestrate --inputs scratch/new-native-inputs --output scratch/new-native-results --cold 5 --warm 20 --batches 20 --size 1280x800
```

This helper uses only explicitly prepared public synthetic templates and closed
same-format clones; it does not discover or copy reference/owner data.

One fresh acceptance agent retries uncoached discovery after the final interaction
checks on a new public synthetic profile. Two supported CUA inventories expose
only VS Code/File Explorer and no targetable synthetic ParseTrail window; the
installed-app entry incorrectly reports no running window. Root independently
verifies the live owned process/window title, then closes only that helper:
application/process exit **0**, native window invalidated, jobs/services **0**,
normal GC enabled. No fresh discovery input or screenshot occurs. Thus task
discovery/comprehension remains **unverified**, separate from earlier fresh visual
critique and scripted native checks. Host artifacts:
`scratch/v2-optimization-audit-desktop/public-final-discovery-03`.

### Isolated handoff and remaining limits

`scratch/v2-remediation-fresh-20261127/Open-ParseTrail.cmd` now opens only the
original-document reimport in that directory using public source pinned to
`4a8c670d46cf31f8d3873222cafc9b8e123a90fa`. Its manifest pins **348 public files**,
including the explicitly declared existing public development trust asset and
signed installed catalog. The repository production trust asset is unchanged.
Headless verification checks all hashes, catalog signatures/configuration, strict
format 33 and the 946-source/19,169-observation/176-value/zero-journal inventory;
the profile's byte hash is unchanged by that read-only check. No database is
copied by packaging. Account choices/preferences remain newly created test intent,
not copied owner state. The launcher is prepared, **not launched or activated**.

All fifteen implementation findings are addressed and the stated p95/scaling
targets pass. The full legacy GUI suite is not claimed green; its identified
first-use/deferred-selection fixture mismatches and unclassified cancellation
child remain recorded above. Live uncoached discovery is blocked by the tool
surface. These limits, other supported-platform native checks, owner acceptance,
daily-profile activation and release remain separate from implemented/automated
verification. The frozen reference, owner's current launcher/profile/settings and
original documents are unchanged; no compatibility layer or reference-row
transfer is introduced.

### Finding-to-implementation coverage

| Finding | Implementation commits | Verified correction |
| --- | --- | --- |
| F01 | `1f0f0ea`, `4a8c670` | Filters preserve explicit visible selected IDs; focus cannot authorize a deselected row; full-cell selection matches actual Qt selection state. |
| F02 | `70aa2f6`, `ec6fee4` | Bulk snapshot metadata, scalar financial facts and canonical coverage grouping; full-reader parity oracle. |
| F03 | `9edc7bb` | Format-33 indexed SQL period projections and selected detail; exact overflow and related-history checks. |
| F04 | `70aa2f6` | Exact reconciliation digest reuse only under a verified read certificate; audit/rollback invalidation. |
| F05 | `2df6017` | Shared complete-set preflight and independently read saved effects; atomic rollback/retry checks. |
| F06 | `70aa2f6` | One unchanged-snapshot import basis inventory per confirmation; separate stale confirmation checks. |
| F07 | `70aa2f6`, `ec6fee4` | Shared canonical identity/binding lookup removes account-count query growth without weakening context checks. |
| F08 | `ae72b19`, `25c5a9f` | Exact amount/date indexes, linear disjoint-account lookups and bounded complete-graph refusal/cancellation. |
| F09 | `9f376ed`, `25c5a9f` | Prepared membership/adjacency indexes and truthful incomplete-workspace state; native limited-state checks. |
| F10 | `9f376ed`, `4a8c670` | Shown-group aggregates, selection/staging deltas, exact range projection and unchanged-model reuse; final native interaction budgets pass. |
| F11 | `9f376ed` | Snapshot-owned report/detail lookup and display preparation; exact financial output retained. |
| F12 | `9f376ed` | Unchanged modal returns retain views; explicit reload/external or real writes invalidate current dependencies. |
| F13 | `0cf0b0d` | Shared occurrence peers, exact indexes, conservative allocation reservation and cancellation; no partial import. |
| F14 | `ec8a334` | One bounded page-line index; complete-output parity including line-boundary variants. |
| F15 | `ec8a334` | Operation-local headless/archive PDF decode reuse with distinct modes and failure/cancel cleanup. |

Integrated dependency/recovery follow-ups are `e99e159` and `78a88bd`. Focused
test counts, independent review, native checks and measurement qualifications are
recorded above; this table does not replace the remaining P10 limits.

### Checks that already follow the rules / rejected suspicions

- The profile-owned service retains a thread-owned connection, a bounded page
  cache, physical identity/data-version guards and data-only outcomes. Its normal
  factory does not perform a full audit for every command. Default-on optional
  startup audit is an explicit policy; strict public open/recovery remain distinct.
- Service stale reads raise `profile_read_obsolete`. `current=False` completed
  confirmed writes preserve historical saved acknowledgments intentionally; a
  generic completed signal is not evidence of obsolete read publication.
- Global Review retains explicit row IDs and checks current profile/preferences.
  Similar computation is lazy, separate, cancellable, resource-capped and has a
  complete visible fallback. Search does not refit its NLP scope.
- Normal source facts and current consumption are SQL-backed. `_store_transaction`
  establishes source scope. Finding F02's multiple observation reads have distinct
  consumers; they are not five independent evidence reparses.
- Prepared import joins producers, owns/clears decoder caches, accounts for slots
  through consumption and preserves confirmed imports during cancellation.
  Fixed workers retain source/output/time/memory bounds and cleanup.
- Explicit audit, backup/recovery, source-detail inspection and artifact signature
  verification are legitimate deep-check boundaries. Date-scoped reports may
  deliberately retain whole-profile qualifications and related event history.
- A suspected one-shot dialog retention leak did not reproduce: three close
  cycles each for anchor and coverage dialogs leave zero native dialogs after
  reference release and normal GC, with data jobs stubbed.
- Export writes use a separate file worker and wait for confirmed publication;
  no GUI-thread workbook construction was found. Display-dollar numeric columns
  coexist with exact minor-unit text columns under the export contract.
- Older statement-layout code and versioned parser operation names do not imply
  an old-profile compatibility layer. No such active V2 fallback was demonstrated.

## Original audit verification and limits

All three consolidated probes were run by the primary from the repository root
using the locked Windows client interpreter, sequentially, with raw exit **0**:

```powershell
client/.venv/Scripts/python.exe scratch/v2-optimization-audit-desktop/probe_gui.py
client/.venv/Scripts/python.exe scratch/v2-optimization-audit-evidence/reproduce.py
client/.venv/Scripts/python.exe scratch/v2-optimization-audit-ledger/probe.py
```

The GUI script is offscreen and uses production models/methods with synthetic
objects, not native paint timing or fresh user discovery. The evidence script uses
in-memory subset tables, actual helper functions, real fixed PDF workers and a fake
memory-only persistence boundary. The ledger script creates disposable synthetic
format-32 profiles and traces actual SQL/object construction. It asserts forty
balanced −401/+401-minor entries, exact consumption and 16,040-minor October
spending, zero empty-period spending and unresolved transfers without expense
classification. There is no owner/reference database access or statement replay.

Independent integrity review inspects code/probes/results and independently
reproduces peer-tuple growth. It confirms structural findings while constraining
recommendations on full qualifications, scoped authority, rollback invalidation,
exact retries and saved reconciliation input versions. The primary reruns the
consolidated probes above; individual findings state static versus reproduced
evidence. The original audit did not assert a broad test suite, populated latency/
RSS benchmark, native GUI session, other-platform check or owner acceptance.

Ignored local artifacts: `scratch/v2-audit/inventory.json`, parser/worker
`scratch/v2-optimization-audit-evidence/coverage.json`, the three probe scripts,
ledger `results.jsonl` and synthetic SQL traces. These aid local reproduction;
the source locations, compact recipes, counts and limits above are the durable
committed report. Optional future private-reference probes require the existing
authorization and disposable-copy boundaries; none was necessary for these findings.

The original audit changed only this work record, its index and selected-work
status; planning also updated the roadmap pointer. Those phases did not change
application code or financial data. The subsequent approved implementation is
recorded above, including fresh format 33 and an isolated original-document
reimport. The owner's pinned launcher/profile, frozen reference and originals
remain unchanged. Approval never permits bypassing financial verification or
activating a new daily profile implicitly.

At audit close, documentation checks confirmed fifteen unique ordered findings, existing
relative link targets and in-bounds source line anchors, UTF-8 integrity and clean
diff whitespace. That audit diff contained only three documentation files.
Follow-on planning checks covered four documentation
files, all fifteen finding-to-chunk assignments, dependency order, source/test
targets and internal/relative links. Planning receives independent financial and
desktop review. Implementation evidence and remaining measurement/native limits
are recorded separately in the progress section above.

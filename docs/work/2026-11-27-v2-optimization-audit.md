# V2 optimization-rule audit

Date: 2026-11-27. Scope: active V2 desktop runtime and its shared dependencies.
Reviewed baseline: `34c8ca31389dc5dec6b6386fd2f937bd37e48f91`.
Authorization: owner requests a whole-V2 review against the new root optimization
rules. This task identifies findings and recommendations; application fixes,
schema changes, profile resets and runtime activation are outside this audit.
Implementation: audit complete; production code unchanged.
Automated verification: three targeted synthetic probe scripts complete, raw exits 0.
Design verification: code-path review; no new UI implementation selected.
Independent review: financial/evidence findings challenged independently; qualifications incorporated.
Owner acceptance: not requested or attested.
Release authorization: not applicable.

## Scope and method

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

### Recommended correction order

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

This is a proposed order for discussion, not a newly selected implementation
roadmap. Before fixing a group, establish a representative populated end-to-end
baseline and budget, including actor/worker delivery, model/paint and cold/warm
behavior. Synthetic operation counts demonstrate structural cost, not seconds
saved on the owner's dataset.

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

## Verification and limits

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
evidence. No broad test suite, populated latency/RSS benchmark, native GUI session,
other-platform check or owner acceptance is asserted.

Ignored local artifacts: `scratch/v2-audit/inventory.json`, parser/worker
`scratch/v2-optimization-audit-evidence/coverage.json`, the three probe scripts,
ledger `results.jsonl` and synthetic SQL traces. These aid local reproduction;
the source locations, compact recipes, counts and limits above are the durable
committed report. Optional future private-reference probes require the existing
authorization and disposable-copy boundaries; none was necessary for these findings.

Only this work record, its index and selected-work status are changed. Application
source, schema, catalog, pinned launcher/runtime, owner preferences, original
archives and financial databases remain unchanged. Findings are not authorization
to bypass financial verification or implement/activate a new database.

Documentation closeout checks confirm fifteen unique ordered findings, existing
relative link targets and in-bounds source line anchors, UTF-8 integrity and clean
diff whitespace. The diff from the reviewed baseline contains only these three
documentation files.

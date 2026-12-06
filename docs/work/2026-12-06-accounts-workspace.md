# Accounts workspace: overview, history charts and activity

Date: 2026-12-06. Branch: `feature/client-financial-insights`. Client only.
Authorization: owner agreed to the Accounts workspace design and requested this
implementation plan. Payoff estimates were explicitly deferred.
Plan: ready. Implementation: not started. Runtime verification: not performed.
Design review: source-based journey review complete; integrated native review pending.
Independent data review: source/API assessment complete; implementation review pending.
Owner acceptance/release: not performed or inferred.

## Outcome and scope

Make Accounts the workspace for understanding and maintaining one selected account.
Keep the existing statement/original drilldown, add useful observed and reviewed
history, and make tangible assets first-class. Reports retains cross-account totals,
comparisons and analysis; new data/chart components should be reusable there later.

Included:

- Persistent searchable account selection and Overview / Activity / Documents tabs.
- Account identity/type/institution, applicable status and contextual existing actions.
- Latest observed balance/value with date/source, separately labelled reviewed book
  position and dated-value facts, coverage/conflicts/pending qualifications.
- Financial history charts with discrete observations and an optional distinct
  reviewed-ledger series, plus accessible underlying point/row details.
- Tangible acquisition/ownership/cost facts, active valuation observations, existing
  exact annual-rate projection segments and ownership-event markers.
- Selected-account activity, original/review handoffs, and existing value/event/
  opening/account-management workflows with their current confirmation authority.

Explicitly deferred: payoff estimates, amortization engines, APR/payment assumption
editors, repayment schedules, projected debt/cashflow, payoff placeholder cards and
new forecast configuration/schema. There is no payoff implementation chunk. Existing
tangible valuation-rate projections remain in scope; no rate fitting or new market
forecast model. Also excluded: a Reports redesign, cross-account dashboard/budget
plots, securities-lot tracking, FX conversion, new parsers, attachments or a general
evidence store. Do not import data or modify the daily profile for planning.

## Agreed journey and presentation

Use one selected-account workspace, not a document browser with a separate balances
mode. A resizable account list/search stays on the left on wide windows; narrow
layouts use a clearly labelled account selector without duplicating selection state.
The right header always names the account, its actual classification, institution
where applicable, and inspection cutoff. Do not infer vehicle/home subtypes from names.

| Surface | Financial accounts | Tangible assets |
| --- | --- | --- |
| Overview | Observed balance/value, reviewed position when available, chart, qualifications and next action | Ownership/acquisition facts, recorded cost, observed/estimated value, chart and next action |
| Activity | Account-scoped source/reviewed activity and balance/lifecycle events; filters and existing original/review routes | Purchases, valuation observations and ownership events; existing correction/history routes |
| Documents | Existing account-scoped statement/original browser, review and import actions | Hidden: tangible accounts cannot own statement bindings; purchase evidence opens from Activity |

Default to Overview on first entry. Preserve the selected tab when switching to an
account supporting it. Documents stays present for statement-capable accounts with
zero documents and offers the supported import action; absence of documents is not
a reason to remove it. Documents → tangible selects Overview. Returning from an
original, review or child dialog restores account, tab, cutoff/range and relevant row.
Use canonical account identity after consolidation and preserve valid selection on
rename/refresh. Never select a newly visible hidden/grouped transaction implicitly.

Replace the crowded bottom action strip and Accounts-only “Balances and history”
toggle with contextual header/section actions and a small account menu. Keep the
existing edit dialog rather than creating an empty Details tab. Profile-level tools
(setup import/export, consolidation, categories) remain discoverable in the appropriate
account/app menu, with honest scope. Preserve statement review, selected-original
viewing, opening/dated-value review, valuation management and asset-event recovery.
Remove replaced Accounts-only adapters/calls rather than keeping hidden compatibility
buttons for tests. Reports/Budget remain independently usable.

### Dates, scope and financial meaning

- Inspection **As of** is an inclusive calendar cutoff, initially today. Latest
  observed means the latest eligible observation through that cutoff. The chart's
  visible range is separate: changing its start/range must not silently change the
  headline facts or account. Use explicit `[start, end)` intervals in query APIs;
  chart data ends at the inspection cutoff in this phase, with no new future-horizon
  controls. Existing separate valuation inspection capabilities are not removed.
- Display date, source/basis, currency and balance scope beside important values.
  Principal-only is not total debt; account-total, cash-component and principal
  series cannot be spliced into one balance line. Store signed debit minor units;
  present liabilities consistently as amounts owed across cards, chart and table.
- Separate imported statement observations, reviewed source/manual dated values,
  recorded journal movements and valid opening-based positions. A raw source balance
  does not mean it was reviewed. Equal manual/other-source amounts do not complete
  review of that particular source. Latest observed balance is not today's balance.
- Use only supported sign/date/scope proofs for comparable plotted observations.
  Preserve blocked or unknown raw facts in document details; never guess a sign,
  month-end date, zero, account scope or coverage interval to make a chart complete.
  Same-date agreeing observations retain provenance without being added together;
  conflicting active financial values remain visibly conflicting, not newest-import wins.
- Missing/withdrawn/stale/future/conflicting openings leave opening-based positions
  unknown. A valid zero opening stays known zero. Value-only statements can supply
  a useful observed/reviewed value history without invented transactions or openings.
  Coverage, captured source cutoff, latest activity, pending activity and successful
  reconciliation cutoff remain distinct. Closed status does not invent a zero settlement.
- Existing pending-activity counts cover **all saved dates**, independently of the
  inspection cutoff/chart range. Label that scope explicitly. Any through-cutoff or
  in-range pending count is a separately named fact, not a redefinition of the
  existing all-dates count; supporting-repeat semantics remain intact.
- Corrections restate current accounting-date history. This is not a reconstruction
  of what the owner knew then. Original/reversal/replacement provenance remains
  inspectable; same-day order does not assert intraday timing.

### Tangible-specific meaning

Show confirmed ownership/acquisition dates separately from earliest recorded
activity or purchase evidence. Multiple funding/acquisition dates and unknown actual
acquisition remain explicit. Gift receipt and inheritance notes do not establish
purchase cost. Recorded carrying cost, complete-cost qualification, entered value
and estimated value are separate facts. Known financing links may be shown; do not
infer a loan relationship from an account name.

Default valuation dots use active eligible observation heads, with existing
same-date `(value_date, revision_id)` selection rules. Corrected/withdrawn/excluded
points stay discoverable through a labelled audit-history control and do not feed
the active curve. Projection uses the existing Decimal annual-rate rule and cent
rounding. Each new active observation starts another segment; do not smooth away
jumps. A blank rate leaves later estimates unknown; explicit zero is flat. Do not
back-project before the first eligible point or carry excluded gift descendants.

Ownership starts inclusive and ends exclusive. End curves/ownership bands at sale,
gift given, theft/loss or retirement; do not draw a fabricated zero market valuation.
Explain exclusion from net worth separately. A genuine entered zero remains a real
observation. Preserve existing pre-disposition end-date inspection as a separate
workflow, without changing ordinary holding eligibility.

## Current code and architecture findings

- `gui/workspace_window.py` builds Accounts around `AccountDocuments` and toggles
  to a report view for balances. `gui/account_documents.py` already supplies search,
  a splitter and a compact selector. Retain its useful responsive behavior while
  making selection independent of the document tab.
- `account_positions` / `_account_positions`, `account_anchor_snapshot` and its
  `source_dated_value_snapshot` alias currently construct profile-wide journal and
  history data. `journal_reads.account_journal_index` is also built from the global
  index. Do not call these per chart point or blindly reuse their constructors for
  every account change. Reuse/extract their financial rules, not repeated full graphs.
- Durable normalized source observations, journals, openings, dated values,
  acquisition/ownership facts and valuation action chains already exist. Start with
  query-only scoped readers. Existing posting account/entry and date/entry indexes
  are a reasonable baseline; inspect EXPLAIN plans and measure before proposing an
  additive index. No new durable snapshot tables or migration is presumed.
- `journal_reads.exact_grouped_postings` supplies the exact SQL aggregation/overflow
  fallback pattern. SQLite SUM overflow must fall back to scoped Python integer
  accumulation, never REAL/TOTAL or floating window sums. Exact numbers stay in core;
  conversion to plotting coordinates is a presentation boundary only.
- Local `find_spec` confirms QtCharts is installed, but upstream marks it
  [deprecated since Qt 6.10](https://doc.qt.io/qt-6.11/whatsnew610.html). Do not select
  it for this new component merely because the module is present. Prefer a small
  [PyQtGraph](https://www.pyqtgraph.org/) 2D adapter: its official project supports
  PySide6/NumPy and uses an MIT licence, matching this repository's distribution
  model. C0 verifies a stable compatible version; C3 adds the locked client dependency,
  required notice and packaging checks. No installation is performed during planning.

## Cohesive implementation chunks

### C0 — Scope contract, baseline and acceptance fixtures

Root coordinates UI/UX and ledger to finalize DTO/route boundaries and a concise
screen/state contract before substantial GUI division. Establish representative
synthetic fixtures plus an authorized read-only SQLite backup into system temp when
real scale is useful. All preferences/catalog/home scopes must be isolated; private
rows, amounts, descriptions, paths and database copies stay out of Git/routine logs.
No reset or mutation of the daily profile.

Capture existing document drilldown/return behavior and admission versus selection/
query/decode/construction/paint costs. Include cash, card, principal-only loan,
value-only investment, consolidated accounts, unvalued/valued/disposed tangible,
empty/closed/conflicting and incomplete-history examples. Define benchmark budgets
and exact oracle examples before implementation; do not treat old display bugs as
financial requirements merely to obtain parity.
Confirm the supported 2D renderer against the locked Python/PySide6/NumPy versions
without upgrading the runtime stack as a side effect. Keep renderer-specific types
out of core DTOs and exercise native/offline package discovery in C3/C6.

Gate: agreed data semantics and routes, fixtures, measured baseline, explicit owned
files and observable outcomes. No runtime feature completed by this chunk.

### C1 — Lightweight scoped identity and overview facts

Ledger owns new `core/account_workspace.py` / data types (names may be refined),
`profile_store.py` endpoint adapters and `profile_commands.py` read registration.
Proposed `account_overview_snapshot(account_id, as_of=...)` returns immutable,
data-only identity/member IDs, currency/scope, capabilities, source/reviewed balance
facts and qualifications, latest relevant dates, pending counts and type-specific
ownership/acquisition/value facts. It must not include full history or full evidence.
Name the existing pending fact as an all-dates count; optional date-filtered counts
must have separate names/scopes and meaningful unknown-date handling.

Resolve canonical/member account IDs before relational grouping. Fetch selected
facts together, not per source or row. Preserve original owners in provenance.
Recompute combined member coverage relationships across consolidated periods;
mapping already-calculated per-member gap/overlap labels is insufficient. Attention
items are typed data with existing route targets, not widget callbacks. Balance
conflicts, unsupported values and no applicable data have explicit states.
Do not launch transfer matching or full-profile reconciliation/audits to populate a
card. Use indexed saved check/freshness facts and explicit existing deep-check routes;
any new live check must be genuinely scoped and independently measured.

Gate: financial/anchor/valuation semantics with exact hand-computed examples; selected
account isolation, zero versus unknown, conflicting/agreeing values, canonical aliases,
scopes and acquisition qualifications. Normal reads decode no originals or full
printed-evidence objects; account metadata remains usable if optional chart work fails.

### C2 — Exact selected-account series and activity projections

Same ledger writer owns the dependent data work. Proposed
`account_history_snapshot(account_id, start=..., end=..., as_of=..., point_budget=...)`
returns versioned separate observation/value/ledger/tangible series, full extents,
coverage/ownership gaps, source/event references, counts and limit status. Activity
uses a distinct paged selected-account reader with stable row identity and filters;
do not inflate the overview DTO to carry all source descriptions/journal objects.

SQL scopes postings to physical member IDs, computes the prefix before the range
once and grouped dated changes once. Reuse pure position/date/correction rules or
extract shared scalar helpers rather than maintaining competing accounting policies.
Only selected detail requests construct complete journal/source objects. A range or
sample change cannot trigger one profile-wide query per day or historical point.

Build tangible segments from eligible heads plus the existing projection/ownership
helpers. Calculate exact selected extents before display reduction. Preserve endpoints,
extrema, discontinuities, observation/opening/ownership/conflict/correction boundaries
and reference identities. Regular samples can reduce; if mandatory events exceed a
budget, page events or return an explicit limited/refused scope. Do not silently drop
important points, hide spikes or draw across unknown/gap intervals. Counts and an
accessible underlying table must make reduction honest. Fix numeric limits from C0
measurements and record them beside the tested scale.

Owned immutable caches are keyed by profile identity/revision, canonical scope,
cutoff/range and relevant presentation policy. Writes, corrections, consolidation,
binding changes, external mutations and profile switches invalidate appropriately.
Cached results grant no write authority. Expensive optional work supports cooperative
cancellation, and stale completions cannot overwrite a newer selected account/range.

Gate: parity with correct existing position semantics at selected cutoffs; independent
correction-across-month examples; overflow fallback; source/value conflicts and
consolidated coverage; same-date tangible ties, backwards corrections, withdrawals,
blank/zero/extreme rates, gift exclusion and ownership cutoffs; truthful reduction/
limits; bounded query/decode growth and snapshot invalidation. No new payoff path.

### C3 — Reusable accessible chart presentation

Desktop owns `gui/account_charts.py` (or equivalent) against the frozen C2 DTOs.
The chart adapter receives data only; queries, financial math and projection policies stay
headless. Create/mutate/dispose Qt objects on the GUI thread with explicit ownership;
prepare/reduce data in workers and replace series in bounded batches.

Show observed points without connecting lines implying continuous observation;
reviewed-ledger series is independently labelled/toggleable, with qualified scope.
Tangible estimates use a distinct dashed style and visible base/rate/day convention.
Colour is supplementary to markers/line styles/text. Preserve calendar dates through
axis conversion without timezone/day shifts or invented intraday resolution.

Offer useful range presets/custom range, fit-to-data, and point details showing exact
amount/date/basis/source/status. Mouse hover cannot be the only access: provide
keyboard selection and an equivalent sortable/paged table. Open evidence/history
through explicit point actions. Loading/empty/error/limited states stay distinct;
hide an unavailable optional series without blanking usable facts.

Gate: exact labels despite plotting conversion (including values above 2^53), signs,
gaps, liabilities, high-density extents and event detail; readable fonts, long labels,
keyboard/focus, resize and native cleanup. Add only the required locked chart package
and notices; do not introduce another Qt binding, Qt Quick/WebEngine or a mandatory
OpenGL path. Module import success is not proof of Intel macOS or installed/offline
packaging; record actual tested platforms.

### C4 — Accounts shell, Overview and preserved Documents

Desktop owns `gui/account_workspace.py`, `gui/account_overview.py`, adaptations of
`account_documents.py` and the Accounts integration in `workspace_window.py`. Keep
one writer for this shared integration file. Reuse the actual statement browser /
original viewer, preserving selected source, PDF page, filters and review return.

Build the persistent identity/selection and three-tab capability behavior, then
overview facts, type-specific summaries, attention actions and C3 chart. Retire the
old Accounts-only balances toggle. Use existing presentation/preferences scopes for
profile-specific IDs/tab/range and machine layout; no new generic settings store.
Lazy-load inactive charts/documents; coalesce refreshes after confirmed writes and
invalidate only relevant dependencies. Use latest result generations on rapid selection.

Gate: wide/narrow navigation and exact scope; tab retention/fallback; empty financial
Documents versus tangible purchase links; rename/consolidation/profile switch; no
stale or cross-account flashes; source/PDF/resource ownership and close-pending checks.
Unrelated Reports/Budget navigation and existing original viewing remain functional.

### C5 — Type-specific Activity and existing workflow handoffs

Desktop integrates C2 paged activity in `gui/account_activity.py` and existing routes.
Financial accounts expose reviewed/pending rows with meaningful filters and original/
review actions. Value-only accounts show applicable value/lifecycle history without
inventing security trades or transaction activity. Tangibles combine clearly labelled
purchases, ownership events and valuation observations; corrections/withdrawals stay
inspectable rather than being added to current totals.
Use the effective date appropriate to each row kind: source/accounting date, value
date or that asset's ownership start/end. Show nominal event date and recorded time
separately in details; a shared event date cannot replace individual ownership dates.

Route to existing previews/confirmations for review, openings, dated values, account
edit, valuation history and asset events. Preserve unsaved review sets and filters;
an account/row handoff must state its scope and explain if current filters hide it.
Return to the caller's account/tab/row. Opening originals uses existing selected
provenance/page targeting and a separate viewer, without reconstructing all evidence.
Do not create a second staging/classification engine in Activity; reuse existing
review components/routes and their confirmed mutation contracts.

Gate: first-use and repeated handoffs at statement/profile level, cancellation,
stale/refused/uncertain saves, hidden rows, retired/corrected facts, purchase proof and
no accidental extra postings or source consumption. Exact existing write authority
is independent of chart/presentation cache.

### C6 — Integrated scale, native discovery and closeout

Root integrates; integrity independently reviews financial claims/read semantics,
UI/UX checks the actual rendered result, and a fresh acceptance agent attempts goals
without source/plan/control walkthroughs. Significant discovery/comprehension/recovery
findings remain open until fixed and rechecked, irrespective of automated counts.

Native scenarios: identify latest observed versus reviewed balance/date/source;
explain a gap/conflict; inspect and return from its original; review an account row
without losing caller state; browse financial documents while switching accounts;
find tangible cost/ownership and correct a valuation; inspect disposed-asset history
without a fabricated zero-value curve. Include empty/many accounts, long names,
no data, closed accounts, missing openings/rates, unvalued assets and rapid switching.
Exercise 900×700 and 1280×800 (or available native equivalents), keyboard/focus,
pending work, repeated views and actual process shutdown/raw exits.

Initial engineering budgets, to validate/refine against C0 on stated hardware:
selection/loading feedback within 100 ms; admitted first overview/chart within 1 s;
warm overview p95 within 300 ms; default chart preparation/render within 500 ms;
widest tested chart within 1 s or an explicit cancellable/limited state. Separate
startup admission, query, decoding, DTO construction, reduction, GUI construction
and paint; record cold/warm latency, query/decode counts, peak memory and tested
limits. Query counts must not grow with plotted sample count or unrelated accounts;
normal reads perform zero original-BLOB/full evidence decodes. Diagnose structural
misses rather than masking them with spinners or arbitrary dropped rows.

Update current ledger/store/getting-started/menu contracts when implemented, and
this record with actual results/limits. Update ROADMAP/TODO only for this scope.
No release/signing/deployment or daily-profile mutation follows from agent checks.

## Dependencies, ownership and commits

Dependency order: C0 → C1 → C2 → C3; C4 can begin after C1 interfaces are stable and
integrate C3 afterward. C5 follows C2/C4; C6 evaluates the complete journey. Core C1/C2
share one ledger writer; chart/shell/activity can be disjoint desktop assignments
only after interface/ownership boundaries are fixed. Use the smallest useful team;
specialists do not recurse or commit, and never revert others' edits.

Commit cohesive data/series/chart/shell/handoff hunks after their focused checks,
then integrated closeout. Test selection should include existing account positions,
anchors, consolidated reads, statement/document browser, valuation/ownership,
source/review original and profile-service lifetime suites plus new meaningful
scoped-reader/chart/navigation cases. Do not create parallel acceptance/handover logs.

Current schema46 and forward Alembic baseline34 are preserved. Query/index evidence
must justify any small additive migration; no reset or compatibility layer. Runtime
implementation begins only under its requested scope, with the normal source app
closed before editing its checkout as README requires. This planning task changes
documentation only; no shutdown, data copy, private-data inspection, new dependency,
runtime code, schema or owner acceptance is claimed.

## Planning verification

UI/UX reviewed the written plan and found no material journey/product contradiction.
Independent ledger review found one clarification: existing pending counts span all
saved dates. That is now explicit in the financial meaning and C1 DTO requirements;
range/cutoff counts cannot silently redefine it. No other material data-plan finding.
The locally locked QtCharts module is available, but official upstream deprecation
changed the preferred adapter to PyQtGraph; primary project sources support its
PySide6/NumPy fit and licence. All four new root/index links resolve and whitespace
checks pass. These are planning checks, not feature tests or
evidence of native behavior. No financial or UI regression suite was run for this
documentation-only task.

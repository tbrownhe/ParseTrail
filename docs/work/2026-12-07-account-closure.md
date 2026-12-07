# Evidence-assisted account closure

Date: 2026-12-07. Owner approved discussion shape and implementation; client closed.
Scope: shorten chart action first, then guided financial-account closure with
queryable provenance, qualified terminal balance and correction/later evidence.
Implementation: planned. Automated/native/independent verification: pending.
Owner acceptance: pending. Live-profile migration/activation: not performed.
Release authorization: not applicable.

## Decisions and observable journey

Accounts > Close account opens a selected-account dialog with three steps:
1 Find evidence, 2 Closure details, 3 Review and save. Selected account/type/scope,
last source evidence date and last known balance/date remain visible. Reuse original
viewing and source SQL; do not decode PDFs or reconstruct raw evidence for search.
Tangible ownership changes remain in their existing workflow.

Search other canonical financial accounts from last evidence minus seven days
through plus sixty days by default; dates, description and ranking are editable.
Rank by exact amount difference and date distance; show account/date/description,
signed amount, differences, date derivation and reviewed/ownership state. Correct
direction and currency apply. Allow multiple explicit linked rows and no-match
manual closure. Filters/sorts cannot implicitly select rows; retain selected IDs
across result pages. Show linked total and unexplained difference without guessing
interest/fees. Coverage qualification stays concise beside results.

Default closure date to latest linked transaction date, labelled inferred; allow
known or approximate date with required reason. User explicitly chooses remaining
tracked balance zero (inferred) or unknown; neither choice starts selected. For
principal-only accounts, show remaining principal and unassessed other components.
Final tabular preview shows account/date/basis/evidence/remaining balance/residual
books and states no transactions will be created or reclassified. One explicit
confirmation saves atomically; cancellation/back preserve draft accurately.

Saved Overview shows Closed/date/inference and Review closure near account facts.
Inferred zero can serve as a labelled reviewed terminal reference in charts;
original source observations stay immutable and residual reviewed books remain
separate. Unknown never becomes zero. Closure does not assert settlement of debt
components outside the tracked scope. Later activity or nonzero balance after an
inferred closure produces an actionable contradiction notice, without rewriting
the saved choice. A later zero statement alone does not contradict closure.
Correct closure supersedes only its own prior inferred terminal assertion;
actual reopening retains valid historical closure evidence and zero point.

## Cohesive implementation chunks and ownership

1. Root: shorten single-document chart action to Show document; retain titles for
   multiple originals. Focused checks and commit before closure plan. Completed
   as f92a8a9; eight navigation checks pass.
2. Ledger specialist: frozen closure DTO/service API, indexed SQL discovery,
   scoped stale/revision guards, append-only closure/evidence relations and
   optional reviewed terminal zero. Add preserving Alembic schema47 migration
   from46 with exact old-row preservation and audit support. Reuse existing
   lifecycle/dated values, never a parallel store or JSON snapshots. Own all core
   integration, schema and core tests; no GUI edits.
3. Desktop specialist: implement guided dialog, explicit selections/defaults,
   async worker jobs, concise review and result/recovery states; integrate Accounts
   menu/More/Overview and existing evidence/history routes. Own GUI and UI tests;
   no core/schema edits. Start after committed plan, UI design review and DTO API.
4. Root: integrate lasting contracts/docs, resolve findings, run focused and
   relevant combined native regression, commit logical verified chunks. Independent
   integrity review covers persistence/inference/correction and financial boundaries.
   Fresh UI reviewer discovers the integrated journey by screenshots on synthetic
   data, without control-by-control coaching. Design reviewer rechecks findings.

One writer per file; specialists do not delegate/commit. Plan commit precedes
substantive closure edits. Preserve current source-runtime and database work.

## Verification and data boundaries

Only synthetic/disposable profiles/catalog/preferences/keyring scopes for changes.
No live profile reset, migration, financial decisions or Originals mutation.
Core checks: cash receipts vs payoff outflows; date/amount ranking, exact money,
component/currency/alias scope; reviewed/unreviewed links; multiple/no match;
unknown vs zero; idempotency, stale drafts, atomic rollback, correction/reopening,
later evidence and source/journal preservation; migration46 to47 and audit.
Measure search/query/decode counts on a populated synthetic profile. Keep heavy
reads and confirmation off the GUI thread with explicit cleanup and shutdown.

UI checks: 900x700 and1280x800, real native clicks/keyboard, original navigation,
all three steps/back, selection persistence, no-match path, validation guidance,
confirm/save/refresh and correction/reopen, pending/cancel/failure/shutdown. Use
stock isolated pythonw for screenshot discovery; distinguish widget-event tests,
fresh discovery, owner acceptance and other-platform evidence. Retain actual raw
process exits and meaningful screenshots under ignored scratch artifacts.

## Result and remaining work

Preimplementation design review completed: prominent saved closure summary,
scope-aware zero wording, explicit no-posting preview and concise coverage context.
Implementation and verification pending.

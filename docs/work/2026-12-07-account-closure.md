# Evidence-assisted account closure

Date: 2026-12-07. Owner approved discussion shape and implementation; client closed.
Scope: shorten chart action first, then guided financial-account closure with
queryable provenance, qualified terminal balance and correction/later evidence.
Implementation: complete.
Automated verification: broad core, focused migration/guard and combined native
checks pass, including final refinement checks.
Independent verification: design/integrity reviews and fresh stock-client
screenshot discovery pass; no unresolved findings.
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
Short menu option committed first as f92a8a9; plan committed as b909eef before
closure implementation. Core adds preserving schema 47 and typed closure services.
GUI implements the three-step journey and saved Overview status; unknown and
inferred-zero terminal references stay separate from source evidence and journals.

Independent findings resolved: source-section scope mismatches; reliable
transaction-date fallback and later independent nonzero value conflicts; retained
evidence owner/order integrity; batching terminal integrity reads; consistent signed
net linked totals between Find and Review. Linked originals remain accessible after
filtering, no-match is disabled while links exist, and Overview explicitly states
zero inferred or unknown. Native tests caught and fixed a 900x773 dialog expansion;
final layout assertions verify 900x700 and 1280x800 after rendering.

Final populated synthetic measurement: 16,000 candidate rows, complete ranked
search with 100-row pages in 0.364s cold/0.319s warm; 19 SELECTs and zero original
reads. Scope of 20,000 candidate rows and 200 linked rows is explicit, with no hidden
automatic selection. All counts/timings are local Windows development evidence.

## Completed verification

Windows x64, locked Python 3.13.15 / Qt 6.11.2 / PyQtGraph 0.14.0; synthetic profiles,
isolated settings/catalog/keyring, normal GC and native lifetime assertions.

- Core specialist: **172** relevant core/schema/anchor/position/daily checks passed
  in 72.31s; report integration **16** passed in 8.04s. Final lifecycle-boundary change:
  **64** closure/migration/anchor checks passed in 29.24s, followed by two ownership/
  guard checks passed in 2.07s. Raw exits 0.
- Independent integrity: **16** closure/migration checks passed in 7.67s, with append-
  tamper and altered-retry probes refused. Final dedicated closure module **15**
  passed in 11.47s, raw 0, including generic correction refusal for zero and unknown,
  and owned private-append enforcement. No unresolved findings.
- Native combined closure/chart/original/account/browser/anchor regression:
  **103 passed in 61.18s**, raw 0. Final GUI refinements, conflict recovery and anchor
  dialogs: **26 passed in 18.37s**, raw 0. Artifacts: `scratch/closure-integrated-native`
  and `scratch/closure-final-native`. Windows COM diagnostic 0x8001010d printed;
  successful processes exited 0 through shutdown, without suppressed assertions/GC.
- Independent UI design inspection of 900x700 and 1280x800 native evidence/review
  screens passed. Its two polish findings (no-match action while linked; inspecting
  retained originals) were fixed and exercised in final tests and discovery.
- Fresh reviewer used unmodified stock pythonw via documented CUA; discovered
  Accounts/More action, inspected originals, linked savings Feb 5 $195, chose
  inferred closure/zero, supplied reason and confirmed. Reopened review retained
  all fields. With zero search results, retained link/total persisted and Show
  linked original opened the correct highlighted PDF row. Overview showed closed
  Feb 5 inferred, remaining zero inferred and reconstructed 0, while latest imported
  Jan 31 balance remained $195 and reviewed books remained unknown/opening missing.
  No blocking discovery/comprehension issue or control-level coaching. Main window
  1052x732; closure outer frame 902x732 (900x700 client); readable/usable controls.
  Long reasons are available via field/tooltips/accessibility despite table-cell
  truncation. Fixture includes a separately nicknamed checking 9999 section needed
  by the finite two-account parser; reviewer distinguished it from old checking
  5678 and used only the savings receipt as closure support.
- Stock app closed normally; raw exit 0. Reopening the synthetic profile and full
  audit confirmed saved closure/evidence persistence with unchanged source count
  and journal rows. No live profile, preferences or Originals opened/modified.
- Final schema 47 is additive and preserving; migration adds no decisions or
  values. Exact 46 migration, cancellation/rollback, restore/audit and counterfeit
  refusal are covered. No database reset, data-copy adoption or compatibility layer.

The final boundary review reproduced a tracking-only same-state date correction
erasing an unknown terminal boundary. Public generic correction now refuses when
the active closed phase has a guided review and directs the user to this workflow.
Guided correction uses a private owned-transaction append; actual reopening stays
allowed and preserves historical facts. Exact rows/revision/EOD remain unchanged
on refusal. Supported source-family/component limits remain visible; closure does
not infer settlement journals or reclassify transactions.

Changed-file Ruff, formatting, whitespace and commit hooks pass. Core/migration
committed as df63869 after passing checks; guided UI/docs follow as a separate hunk.
Owner acceptance, other platforms/native scaling and live-profile migration or
activation remain separate. Implementation work in this task is complete.

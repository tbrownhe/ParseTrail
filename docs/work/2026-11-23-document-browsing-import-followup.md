# Document browsing and sustained import follow-up

Date: 2026-11-23. Baseline: `3359869`.
Implementation: complete under the owner's six follow-up requests.
Design, integrated verification and independent review: complete within limits below.
Owner acceptance/release: not claimed.

Code commits: `80b0bca` (statement-value validation and public profiler),
`0c8030f` (desktop browsing, import cues and loan setup recovery).

## Scope

Investigate slowdown after several hundred imports, restart behavior and slow
Vanguard summary imports with representative public mixed-history measurements.
Resolve why Wells initial borrowing is absent from the owner's setup handoff;
do not mistake a present Capital-only button for a completely missing handoff.
Shade incomplete/complete draft import-account groups pale red/green with text.
Add original previews to Documents and an Accounts → associated Documents →
Original browser, retaining account management and optional balances/history.

Use authoritative bindings/canonical account associations, immutable evidence,
typed sortable document columns and the existing retained-original loader/viewer.
No parser re-decode populates these browsers. Documents and Accounts keep separate
filters/sort/selection, explicit Review navigation and return context. Wide layouts
use resizable panes; narrow layouts stack content and use a compact account selector.
Only active-page previews load, and stale loads/hidden views release explicitly.

## Ownership and data

Primary owns workspace navigation/inventory/account management integration,
contracts/record and cross-component resolution. Desktop owns the shared browser,
table compact mode, import group colors and focused tests. Ledger first measures
mixed summary-history scaling and restart comparisons. Evidence investigates the
45 already authorized Wells originals in RAM/in-memory SQLite only. Design reviews
the journey before implementation and actual integrated native UI afterward.
Independent integrity review follows material persistence/financial changes.

The previously delivered, now populated disposable workspace was inspected for
task-relevant Wells retained-evidence, binding and setup-state metadata, using
SQLite URI `mode=ro`, `query_only=ON` and an explicitly rolled-back read transaction.
After those metadata checks, the actual `loan_setup_tasks()` service was executed
through the normal read-only store. Its ordinary evidence/history validation reads
retained originals and dependent history in memory; output was restricted to task
kind/status counts. No original bytes, financial records or private identifiers/
amounts were logged; no owner profile was changed or copied. The Wells originals and ignored
audit metadata are read-only; private bytes stay in process RAM and no journals
are posted. Profiling, UI, mutation and regression data are synthetic
in fresh disposable profiles. No root environment, credentials or signing authority.

## Initial investigation

Owner clarified that the completed-batch button lists Capital origination but no
Wells personal loans. All 45 authorized Wells PDFs, grouped by exact full identity
and correctly bound in memory, produce four waiting-for-funding tasks, including
batch-scoped discovery. Each empty-register candidate is earliest for its account;
all source proof predicates pass, no journals, source hashes unchanged. This
rules out the current originals/parser/earliest-date rule under those bindings;
retained profile/runtime/account evidence remains to distinguish.

The populated workspace also contains all four eligible Wells sources with correct
bindings, no consolidation redirects and no openings/borrowing events suppressing
setup. The actual read-only task service returns four funding-setup groups: three
ready and one waiting for a receipt. The reported Capital-only batch presentation
was not reproduced as lost source data or a discovery defect. Improve recovery:
Documents retains a Loan setup action while summary inventory reports unfinished
funding setup; scoped queues identify their import-account scope and offer Show all
outstanding setup. No synthetic borrowing date or journal is added.

Static summary automation shows repeated all-account dated-value proof validation.
Compare the same NEW suffix under continuous/fresh sessions; restarting a whole
directory also skips an imported prefix and cannot alone demonstrate recovery.
Do not claim a leak or bypass validation without measurements and exact parity.

The public mixed prefix has 350 sources and 250 recorded statement values. A new
Vanguard summary made 2,610 saved-import loads and 11 dated-history reads before
optimization. Equivalent NEW suffixes take about 1.22 seconds continuously and
after a fresh session/forced GC; duplicate retries take about 0.0005 seconds.
No worker leak or session accumulation was reproduced. Re-importing an existing
prefix can appear fast because it skips duplicates. History validation remains
proportional to retained history; additional workers do not parallelize SQLite's
ordered financial writes.

## Implementation and integrated review

Shared page-owned statement browsers use retained originals, active-page loading,
source-generation guards, explicit cancellation/disposal and independent table
presentation. Documents retains its inventory, filters and typed sorting beside
the original. Accounts uses authoritative associations and canonical consolidated
IDs, a compact account list/selector, its own statement table and original. Add/
Edit remain visible; More holds less frequent management, and balances/history
is an explicit alternate view. Import groups shade all cells pale red/green with
text/tooltips, including returning to red when a required nickname is cleared.

Native integration found and fixed account-review drafts being discarded on
Back, stale completion banners, global Documents selection changing on account
review refresh, and return-context conflicts with report review. Opening a
different review still requires explicit draft discard. Profile changes and
shutdown stop preview producers before disposing resources.

Design review found a 30-pixel Accounts PDF viewport at 1050×700. Replacing the
account list with a selector while keeping document/original panes horizontal
above 700 available pixels restores a useful preview. Repeated title/date text,
success text and preview action rows were reduced; overlap warnings and account/
date/source qualifications remain visible. The duplicate page-level original
action moved to More; the preview retains Open separately. At 1050×700 expanded
Documents filters temporarily leave about 80 pixels for the PDF; closing filters
restores at least 160, verified by tests. Other scaling/platforms and screen-reader
operation remain untested; no owner acceptance is inferred.

Root inspected the final scoped queue capture after correcting its empty-state
wording: it explicitly limits the result to accounts in the import and directs
the user to Show all outstanding setup. The subsequent all-workspace read reveals
the existing task with byte-identical profile. Public artifacts include
`scratch/browser-integrated-combined-native-final`,
`scratch/account-browser-combined-native-final` and
`scratch/root-loan-discovery-native`.

Independent integrity review found two refusal regressions in the initial
optimization: target hints skipped corrupt unrecorded sources/invalid section
bindings, and an early binding guard skipped corrupt recorded history. Both are
fixed. Every prior source/section admission precedes target-only candidate
construction; binding guards again validate full dated history. Independent
reproductions confirm all three corruption variants refuse without extra values
or journals. Transaction/write-epoch/deferred-context caches also pass rollback,
WAL snapshot, unrelated-account stale/corrupt history and consent checks.

Final integrity-preserving timings on the same 350-source/250-value prefix are
0.576/0.587/0.622 seconds for three new summaries, versus 1.219/1.219/1.238 before
optimization (about half the time). A real bounded-PDF workspace import with
automatic value recording takes 0.999 seconds. Exact evidence, bindings, value and
proof parity holds for 353 sources/253 values, with zero journals. These final
measurements supersede the earlier more aggressive intermediate timings.
Artifact: `scratch/summary-value-final-admission-20261123-a/results.json`.
The public profiler is `devtools/local_statements/profile_v2_summary_imports.py`.
No schema, persistent index or financial rules change.

## Verification and limits

- Independent financial review: 139 focused tests pass on the final core code.
- Root financial integration: 54 positions/report/export/store/import tests pass.
  One old report expectation omitted the already seeded zero-value Loan interest
  category; its identical failure was reproduced with the baseline store module,
  then the expectation was corrected without changing report behavior.
- Combined Windows native browser/workspace/import-pane/viewer/loan/review-return/
  lifetime sequence: 109 pass, raw process exit 0. The known external Windows
  clipboard-lock case is excluded by exact name and passes separately offscreen.
  An initial combined run hit that COM clipboard failure; no Qt assertion was
  disabled and normal GC remains enabled.
- Actual native maximized Documents/Accounts at 1920×1009: rendered retained
  originals, visible account list and 609-pixel Accounts PDF viewport, raw app/
  process exit 0 with normal GC. Artifacts `scratch/browser-maximized-0168e7`.
- Independent desktop component/integrated checks: 29 native browser/table tests
  pass; no blocking final design finding. Root inspected the corrected scoped
  empty-state screenshot, not only its code.
- Fresh goal-directed acceptance inspection completes Documents originals,
  account-scoped browsing, reason-draft return, persistent waiting loan setup and
  scoped Show all. Two completed loan runs have raw app/process exit 0, zero
  journals and unchanged waiting status. Two earlier aid runs were interrupted
  with exit 1 because a connector could not target sandbox windows and the aid
  blocked itself on a draft-close modal; these are not clean-shutdown evidence.
  Root's combined native tests separately cover draft and browser destruction.

Acceptance artifacts: `scratch/browser-acceptance-task-a2f57131`,
`scratch/browser-acceptance-task-bb350334` and
`scratch/browser-acceptance-task-d6851d14`. These are agent screenshot/Qt software
input checks with fixture/criteria knowledge, not uncoached human discovery.
Windows AMD64, Python 3.13.15, Qt 6.11.2, native windows plugin, Segoe UI 9pt,
DPR 1. Other platforms/scaling, screen readers, installed release behavior and
owner archive timing/acceptance remain separate. No release is authorized.

## Fresh disposable handoff

Prepared `scratch/v2-owner-fresh-20261123-browsing-2ba6cf/` from exact code
`0c8030f`, profile schema 30, 338 hash-verified public runtime files and 23
development definitions. All source, financial-account, budget, value, journal,
transfer, origination and consolidation counts are zero; only the protected Loan
interest category exists. The ephemeral local catalog signing key was discarded.
Prior populated tests remain unchanged.

The actual pinned Windows startup passes with raw app/process exit 0: empty
Documents, enabled import, six navigation destinations, Auto workers, original
preview and both automation defaults enabled, with first-import introduction
still pending. The profile is byte-identical before/after startup. The launcher
is `Open-workflow-test.cmd`; reuse it to retain future test imports. This is an
isolated development runtime/catalog, not installation or daily-profile activation.
After owner imports, its profile/folder become private financial data.

## Observable checks

- Multi-account setup: red/red → green/red → green/green, invalidating a nickname
  returns its group to red; drafts/colors survive selection and cancellation.
- Documents: select/sort/filter/refresh preserves SHA identity or clears stale
  preview; full original scope qualification, password/error/retry/popout and
  keyboard actions remain usable.
- Accounts: authoritative multi-account and consolidated membership, no invented
  filename/name associations; independent compact sortable document list, empty
  states and selected account editing/analysis remain discoverable.
- Native 1050/1280/maximized, active-page switching, rapid selection, profile switch,
  Review draft guards/return, cancellation, normal GC/native destruction and raw
  process exit. Agent verification stays separate from owner acceptance.

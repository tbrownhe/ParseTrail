# Import closeout and post-import reference

Date: 2026-11-23. Baseline `708fe80` (code `a6ff143`).
Implementation, verification and independent review: complete within limits below.
Final integration/handoff continues on November 24, America/Los_Angeles.
Code commits: `23a0209` (loan validation), `a3d6972` (complete review/folder action).

## Scope and owner feedback

Owner reports imports are now fast, the Accounts browser works well and red/green
account setup feedback improves clarity. This is owner feedback on those tested
journeys, not financial/release acceptance. Close this import-focused pass with
first-class Import folder, all extracted rows in interactive import review and
investigation of remaining slow period-summary imports. Account-name revisions
and transfer resolution are the next phase, not selected implementation here.

## Reference and privacy

Owner designated the current full historical-import state as a future reference.
Captured a verified SQLite snapshot at
`scratch/reference-post-import-20261123-f2b49a/reference.db` from the previously
delivered browsing workspace. Source opened read-only; SQLite backup includes a
consistent committed WAL state. The ignored reference is read-only and includes
946 sources, 30 accounts, 25 journal entries, 176 dated values, zero borrowing
events and zero transfer-resolution links at capture. It is the owner-designated
post-import state, including decisions present at capture, not an evidence-only
fixture. Source database and older runtimes remain untouched.

Private preferences, public development catalog/trust and a manifest are retained
beside the reference for isolated replay. Private bytes, identifiers, amounts,
rows and screenshots stay out of Git/routine logs. Future mutating tests require
new disposable SQLite copies; never remove the reference's read-only attribute.
The reference filename is local development evidence, not a production profile.

## Ownership and design

Root owns workspace toolbar, core workspace callback integration, read-only lazy
preview table, GUI wiring, records/contracts and runtime handoff. Evidence owns
complete active-file presentation projection in recognition/import/prepared types
and focused core checks. Ledger investigates remaining summary costs against the
authorized reference read-only and public synthetic cases; agree production writes
before implementation. Integrity independently checks material evidence/performance
changes. No service, schema, financial policy or parser extraction change.

Import folder belongs next to Import statement. The review table shows all extracted
rows from the selected candidate, scrollable/read-only, with exact amounts, date
provenance and locations. Period-summary components remain source evidence rather
than individual posted transactions. Preserve fixed-size authoritative recognition
samples, candidate equality, explicit assignment/confirmation and bounded worker
lookahead. Expand presentation only before an interactive callback, using retained
validated evidence without PDF re-decoding. Lazy table cells avoid allocating a
widget/item for every cell; large raw diagnostic dumps remain bounded, with full
row values available through row metadata/tooltips.

## Result and performance

Import folder is visible beside Import statement under the same busy/catalog
guards. Interactive account-first review receives separate `FormatReviewRows`
DTOs only after automatic planning fails. They contain every extracted row from
retained, digest-checked canonical evidence with exact source/declaration/engine
identity. No decoder/source reread or speculative queue inflation. The private
recognition candidate and plan still use their bounded five-row sample and
unchanged equality/trust checks; presentation rows cannot authorize a write.

The table is a lazy read-only Qt model. Full strings, exact dates/money and source
locations are available; raw diagnostic text is limited to 16 rows while tooltips/
accessible descriptions retain per-row raw values. Queue completion clears the
expanded review, table and diagnostics. A 100,000-row model check formats only
requested cells; this does not claim 100,000-row decode/import speed.

Independent native inspection found the nested preview scroll could select row 61
while its parent clipped rows 60–61 at 1050×700. An owner-timer now reveals the
current cell through the outer scroll, including inner-scroll tail/wheel changes.
Model resets cancel queued scrolling. Final keyboard/scrollbar/wheel screenshots
show the last row with the original still visible at 1050×700 and 1280×800.

Reference profiling found shared validation rather than a particular summary
parser: completed loan history was validated twice by a summary read. Manifest-
local already-verified evidence reuse and initial-unchanged-transaction loan
history reuse reduce owner-reference summary-read medians to 0.492–0.504 seconds
from about 0.860 seconds (three-run HSA baseline). Source loads fall 305 → 230,
loan-history passes 2 → 1. Any DML, including savepoint rollback, mutation context,
deferred-proof change, failure or operation exit prevents reuse. Full current
binding/correction, source-inventory and unselected-source refusals remain.

Public synthetic import benchmark: 350 mixed sources/250 recorded values plus
25 reviewed lender-only loans (375 sources total). Three new automatic-summary
totals 0.665/0.638/0.641 → 0.601/0.629/0.591 seconds: approximately 6% median import
gain, 8% automation gain, distinct from the larger summary-read gain. Exact source,
binding, dated-value and journal facts match; no extra journals. Artifact:
`scratch/summary-loan-read-reuse-71cedaac/results.json`. No owner-profile writes
or new private imports were timed. General account-anchor reads measured around
21 seconds and remain a next-phase profiling lead; that older path is outside
this narrow change. No schema, parser extraction or financial-policy change.

## Verification and limits

- Evidence owner: 95 relevant client, 61 pilot and 27 parallel checks pass.
- Financial owner: 107 focused checks pass, including 12 new loan-reuse cases.
- Independent integrity: 83 focused checks pass across presentation authority,
  cancellation, canonical tampering, stale decisions, rollback/deferred contexts,
  corrupt unselected source/current bindings and concurrent WAL retirement.
- Root combined native: 65 import preview/account/original/queue/table/workspace/
  lifetime tests pass, process exit 0. Explicit configured-first-run test fixtures
  replace stale assumptions that import had no onboarding; source/product copy
  expectations now reflect the already implemented identified OCCU section types.
  One initial test run was interrupted on the unhandled guide; offscreen-only
  geometry/focus checks are not treated as native evidence.
- Root final core integration: 86 checks pass, including automatic imports that
  forbid full-row materialization, manual callbacks with every candidate's tail
  row, exact retries, account drift and loan/value automation.
- Independent integrated acceptance: three native checks pass, raw exit 0/normal
  GC. Full 61-row CSV tail values/location/identity match, editing is refused,
  Back/Next keeps drafts, mismatched bundles fall back without stale row IDs and
  folder-picker cancellation starts no import. A 50,000-row view adds no per-cell
  widgets. Root inspected the final original-visible tail and folder captures.

Artifacts: `scratch/import-closeout-native-final`,
`scratch/import-closeout-independent-wheel-final`,
`scratch/import-tail-real-regression-2`. Public synthetic UI/input data only.
Windows AMD64, Python 3.13.15, Qt 6.11.2/native windows plugin, Segoe UI 9pt,
DPR 1. Scripted Qt events/helper knowledge are not uncoached human, screen-reader,
other-platform or release acceptance. Owner-reported speed/Accounts/colors are
recorded separately from these agent checks.

## Updated same-workspace handoff

Prepared `scratch/v2-owner-runtime-20261124-import-closeout-d33d2e/`, exact code
`a3d6972`, schema 30, 339 hash-verified public runtime files. Its
`Open-current-workspace.cmd` opens the existing browsing workspace, preserving
all imports, reviews, catalog and preferences. It neither copies nor migrates
that working profile; preparation only reads its schema in SQLite read-only mode.
Old launchers/runtimes remain intact. The frozen reference's manifest digest and
read-only attribute were rechecked after profiling and remain unchanged.

Actual pinned Windows startup passes on the bundle's fresh synthetic validation
workspace: ready, six destinations, visible folder action, full-row/funding APIs
present, profile byte-identical, raw app/process exit 0. That validation fixture
has no signed catalog and import is intentionally disabled; the owner launch
target retains its installed catalog. The owner workspace was not launched for
this check. Close its old test window before using the updated launcher.

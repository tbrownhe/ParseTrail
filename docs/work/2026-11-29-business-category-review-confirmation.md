# Business-category review confirmation failure

Date: 2026-11-29. Scope: V2 ordinary transaction review and recovery.
Status: shared presentation fix committed and independently reviewed; focused,
integration, native and fresh discovery checks pass. Owner-confirmed runtime
handoff is verified complete. Owner acceptance is not claimed.

## Outcome and authorization

The owner created an Expense:Business category, staged transactions from a
defunct business account, and repeatedly receives "Review could not be confirmed.
Saved work is retained. Reload and retry." Reload does not resolve it. Diagnose
and fix the actual failing path without changing the intended accounting choices
or losing staged/saved work.

Use public synthetic/disposable fixtures for mutations. The current daily profile
and its runtime logs may be inspected read-only for task-relevant diagnostics;
keep private descriptions, amounts, identifiers and originals out of Git/routine
output. Do not post, recategorize, reset, migrate or close the owner's app.
Existing authorization permits a verified runtime-only update once the owner app
is stopped; it does not authorize financial writes or discarding unsaved work.

## Investigation and cohesive plan

1. Establish the complete error suffix, failing step and staged count. Trace the
   new-category refresh/basis invalidation and ordinary-change preflight. Inspect
   only needed current metadata/logs; do not infer that category creation caused
   the failure merely because it happened beforehand.
2. Reproduce the actual defect with a minimal synthetic case, including the
   reported category/account/batch shape. Preserve exact money, dates, source
   provenance, current-head/basis guards and all-or-none confirmation.
3. Assign one writer per affected module. Fix the structural cause and present
   actionable recovery if confirmation legitimately refuses a row/set. A failed
   preflight must preserve staged choices and must not silently skip rows or
   claim a saved result. Independent financial/evidence review checks material
   headless changes; the primary owns integrated UX and contracts.
4. Focused regressions cover the failing shape, category refresh, reload/retry,
   stale state, exact effect/atomic rollback and preserved drafts as relevant.
   Run relevant integration checks and proportionate native UI verification;
   use fresh discovery if recovery/navigation changes substantially. Commit
   logical hunks only after focused gates.
5. Record the actual fix, verification and limits here; update affected contracts
   and the task's planning entry. Runtime handoff preserves the current database,
   originals, catalog, preferences and launcher controls and requires the normal
   app stopped. No schema change/reset is presumed.

## Initial findings

The reported generic text is emitted by the profile Review failure handler and
has the underlying error appended. That handler is shared by queue reads,
previews and saves; the user-visible prefix alone does not identify the failing
operation. The GUI and headless request both cap review sets at 2,000 rows;
normal staging already refuses an oversized set. Selected-row SQL uses JSON
parameters, so a classic per-row SQL-placeholder limit is not established.
Category closure refreshes the full financial snapshot when its revision changes;
reload preserves staged choices. Further evidence is required before choosing a
fix. No implementation or owner-data mutation had occurred at this point.

## Established failure and bounded implementation

The normal app is not running, so no live window could supply the missing suffix.
Stopped-profile diagnostics instead use immutable/query-only SQLite, audit the
profile, preview only, and verify zero SQL changes plus exact database bytes/file
identity before/after. The Business expense category is valid. Matching business
account rows include existing saved Business choices and other saved choices.
Previewing the 93 compatible outlays that need a change succeeds; including all
171 compatible outlays, including 78 already matching Business, reproduces
`ordinary_change_no_change`. These are diagnostic previews, never financial saves.
Private row content/identifiers/amounts are not published or copied into fixtures.

The same failure reproduces with three public synthetic rows: one saved Business,
one saved Food and one pending. The shared GUI proposes all three, the headless
preview refuses the already-matching row, and proposing only the two changes
succeeds without any preview DML. Artifact:
`scratch/business-review-repro-s9v4uhsc/reproduction.json`. The owner's exact
clicked set was not observed, but the reported account-wide shape reproduces the
error and explains why Reload alone does not cure it.

Implement the bounded shared presentation fix, retaining the headless exact-set
and receipt contracts unchanged:

- Desktop owns `v2_ordinary_change_presentation.py`, `v2_global_review.py`,
  `v2_ordinary_review.py` if its caller integration needs changes, and focused
  presentation/statement/profile/note UI regressions. One writer updates all
  callers of the internal proposal API; no tuple-compatibility shim.
- Return an explicit typed proposal containing changed selections, already-matching
  IDs and blockers. Validate every selected capability/type/destination/date under
  current rules before partitioning. Blocked/incompatible rows still prevent the
  complete staging action. Match normalized purpose/category/asset/return values,
  resolving Keep each saved type; category equality alone is insufficient.
- Before Stage, show changed/already-matching counts and retained saved-note
  behavior. Explicit Stage adds/replaces actual changed choices and removes any
  selected contrary staged override for an already-matching saved choice. Preserve
  unrelated drafts; do not prune or rebind staging automatically on Reload/preview.
- Compute correction-note requirements from actual changes. All matching rows
  disable financial staging/confirmation unless selected drafts need removal.
  A removal-only action is labelled accordingly, needs no new financial note,
  and preserves unrelated staging and its shared reason.
- Confirm exactly the staged changed set, including hidden rows. Already-matching
  rows get no new journal, reversal, correction or note. Explain legitimate
  no-change/stale-staging refusals with removal/re-staging guidance rather than
  claiming another Reload will cure an unchanged choice. Preserve uncertain-save
  reconciliation and expose useful diagnostic detail without replacing drafts.

Agent design review approves reuse of existing selection/stage/status controls,
with no new modal workflow. Observable examples: "2 changes will be staged; 1
already matches the saved review. Its saved note will be kept"; all matching:
"Nothing to stage; saved notes kept"; removal-only: "Remove 1 staged choice".
The primary integrates independent financial/presentation review, meaningful
mixed-set/atomicity/reload tests at both scopes, native inspection and a fresh
synthetic discovery check. No schema change, source mutation or headless financial
policy relaxation is planned. Commit this concrete plan before implementation.

## Owner confirmation and review findings

The owner subsequently supplied a screenshot confirming the exact
`ordinary_change_no_change` suffix, Expense/Business selected, a nonblank explicit
new note, and **166 staged / 0 hidden / not saved**. The note is not the cause.
Do not copy the private source-reference suffix into repository evidence. The
earlier 171-row read-only diagnostic considered a broader compatible scope than
the owner's actual selection; the fix must use only the explicit selected IDs
and must not adopt other account rows or pending transfer designations.

Independent review of the in-progress UI found and reproduced a shared-note edge:
an unrelated saved correction staged with a valid reason was followed by a
pending-only change plus an already-matching saved row. Automatic Initial Review
could overwrite the complete staged set's correction reason, causing another
headless refusal. Both scopes now calculate note validity against the resulting
entire staged set (after explicit selected matching removals and changed updates),
preserve a valid existing shared reason, and refuse an explicitly typed Initial
Review if any resulting saved correction still needs a new reason. This remains
presentation validation; the headless guard is unchanged. Independent final
probes confirm both scopes preserve the shared correction reason and pass actual
headless preview without DML.

The public fresh fixture is `scratch/business-review-practice-q3b_ze5z`: one CSV,
three outlays, one original Business journal/note, one Food journal/note and one
pending row. It has an isolated home, preferences and public test-signed catalog;
no owner data was copied. The fresh reviewer receives only the business-review
goal and permitted fixture, without implementation/test/record knowledge.

## Implementation and verification

Plan commits `5b64001` and `08c589d` preceded source implementation. Commit
`6c955f6` changes only the three shared/statement/profile presentation modules
and their five focused test/scenario files. Core accounting, source facts,
schema, strict no-change refusal and exact-set receipts remain unchanged.

- The desktop integration run passes **141 tests** across presentation, both
  scopes, notes, multirow/assets, headless ordinary changes and commands (93.71s,
  process exit 0). The focused run passes **44 tests**, including all seven
  process-isolated correction-note scenarios, exit 0. Changed-file Ruff format,
  lint, diff checks and commit hooks pass.
- Independent integrity review passes **23 focused checks** (two intentionally
  deselected), plus both-scope synthetic mixed-set/actual-core-preview and
  removal-only probes. Profile digest remains unchanged in those preview probes;
  no actionable finding remains after the correction-reason fix.
- **Four native Windows scenarios** pass with raw exit 0 at 1050×700,
  Segoe UI 9, DPI 96/DPR 1. Screenshots under
  `scratch/business-review-desktop-native` cover mixed selection, cancel/reload,
  hidden staged members, exact save and repeated all-matching behavior. Primary
  screenshot inspection confirms readable counts, clear saved-note retention and
  enabled Stage for actual changes. Those native captures precede the final
  narrow reason-preservation change; final focused/integration/probe checks cover
  that change, and fresh discovery uses the final committed source.
- The public practice app pins source `6c955f6` and uses isolated synthetic data.
  Its first launch failed because the sandbox-created fixture ACL was unreadable
  by the host; no native success is claimed for that attempt. Enabling inherited
  permissions on this exact public fixture processed 439 files successfully;
  the subsequent native process is tracked separately for actual shutdown/exit.

Owner screenshot error identifiers and private source contents are excluded from
repository evidence. The three stopped-profile diagnostic previews verify exact
database bytes/file identity, absent sidecars and zero SQL changes. No owner
financial write or automatic selection expansion has occurred.

## Fresh native discovery

An independent fresh agent used screenshots of the pinned public practice app at
1282×832, without reading source/tests/work records or receiving control coaching.
The goal brief disclosed fixture states and expected invariants; this is agent
discovery evidence, not owner/human acceptance.

The reviewer discovered Documents → Review activity → Statement review, changed
Needs review to All and selected all three outlays. Expense/Business disclosed
two changes and one saved match. A new reason was required for the actual saved
correction. Staging and confirmation included only the two changes, with one
reversal and two new entries, saved accounting date preserved. Cancel retained
both drafts and explicitly saved nothing. Switching to profile review revealed
its independent empty set; returning retained the statement drafts. Confirmation
then reported two saved changes and all three rows showed Posted: Business. The
matching row still displayed `Original business note`. Repeating all three
showed nothing to stage, three matches, saved notes kept, with Stage/Review
disabled. No material task-completion blocker was found.

Evidence: `scratch/business-review-fresh-ui/unchanged-note-after-save.png`,
`all-matching-repeat.png` and `close-after-no-change-selection.png`. One accidental
Blocked-filter selection was recovered; intermittent popup screenshot capture
errors required exact-window reselect. The reviewer used screenshot interaction
when UIA focus/index behavior was inconsistent. Full-profile mixed batching is
covered by scripted native/integration checks, not this fresh discovery attempt.

One minor existing editor-lifetime friction remains: after saving and repeating
the all-matching selection, selecting all restored the prior custom common reason
and normal close asked to discard edited choices despite no staged financial
change. The prompt explicitly preserves saved entries/evidence; authorized fake
editor discard closed normally. This conservative close guard does not block
the task or change saved results; it is not claimed resolved by this patch.

The actual native child process exits **0**, with empty stderr. A subsequent
immutable/query-only SQLite postcheck verifies integrity/foreign keys, exactly
five total journals (two originals plus one reversal/two new entries), three
current Business postings, original Business entry/reason still active and
unchanged, prior Food entry inactive, no extra no-op journal, zero postcheck
DML and unchanged database digest. Artifact:
`scratch/business-review-practice-q3b_ze5z/postcheck.json`.

## Runtime handoff and limits

The owner explicitly replied **Closed—update after verification**. Host process
inspection confirmed no normal app process remained. The unchanged reviewed
runtime-only helper first passed read-only preparation, then activated committed
source `1db482427d4c94b680f446a991b892286eddda67`. Its 405 public files plus three
unchanged launcher controls are independently hash-verified after activation.
All 23 installed parser formats remain available. The existing schema-35 database
has identical bytes and file identity before/after; originals, catalog, settings
and launcher controls are unchanged. No migration/reset, financial write, owner
row selection or normal app launch occurred. Inert prior-manifest/report backup:
`runtime-update-backups/asset-rates-20261129T223227Z-ea9412be`.

Postcheck: `scratch/business-review-owner-runtime-postcheck.json`. The owner can
reopen the usual launcher, explicitly select the intended business transactions
and stage Expense/Business with the authored correction reason again. The old
166-row set was unsaved editor state, not persisted work to migrate or silently
post. Matching saved reviews/notes remain untouched and only actual changes
appear in confirmation. Windows native evidence and agent discovery are recorded;
macOS, alternate DPI/scaling, owner acceptance and release authorization are not
established. The minor conservative close prompt above remains qualified.

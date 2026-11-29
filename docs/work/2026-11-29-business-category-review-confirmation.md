# Business-category review confirmation failure

Date: 2026-11-29. Scope: V2 ordinary transaction review and recovery.
Status: mixed unchanged/changed batching defect reproduced; implementation plan
and agent interaction review complete. Owner acceptance is not claimed.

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

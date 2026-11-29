# Business-category review confirmation failure

Date: 2026-11-29. Scope: V2 ordinary transaction review and recovery.
Status: investigation; no cause or owner acceptance claimed.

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
fix. No implementation or owner-data mutation has occurred.

# Import progress, reusable account configuration and loan setup

Date: 2026-11-28. Scope: V2 desktop import/review usability and performance.
Implementation: selected; focused investigation in progress.
Owner acceptance and release authorization: not claimed.

## Outcome and authorization

The owner reports a batch-progress panel that resizes between files, requests a
portable account-configuration design for future fresh-profile imports, and asks
whether initial borrowing review should be compulsory or optional asset tracking.
Loan setup matching/save/refresh is slow. The owner explicitly authorizes a
disposable copy of the current format-34 profile and leaves two Wells loans
unresolved for measurements. The live database, catalog, preferences and Originals
remain read-only; do not reset, import into or resolve the owner's accounts.

Use one coherent SQLite backup snapshot, then independent disposable copies per
comparison. Keep private data, profiling scripts and raw traces outside Git and
report aggregate timings/counters only. No service, parser signing, deployment or
release work. Runtime activation requires a clean stopped owner app and its
authorized scope; preserve the ongoing import and authored work.

## Cohesive work

1. Stabilize progress geometry across short/long filenames and paths, statuses
   and decision/progress handoffs. Retain readable progress, accessible/copyable
   full paths and results, existing cancel behavior and supported window sizes.
   Desktop owns the progress module and its focused regressions. No accounting
   behavior changes.
2. Measure loan tasks, candidate selection/preview, confirmed save and subsequent
   funding/task refresh separately on the authorized snapshot. Attribute SQL,
   parsing/object construction, repeated history and refresh costs before changing
   code. Ledger owns narrow headless loan changes/tests after the measured cause
   is established; the primary integrates shared APIs/UI only as needed.
3. Independently review material financial/persistence changes and exercise
   stale revisions, rollback, exact financial effects, no duplicate consumption,
   saved history, cancellation and worker/native lifetime. Native inspection
   uses disposable profiles, with fresh discovery for any substantial new journey.
4. Propose portable account configuration, including matching/defaults needed to
   avoid repeated account setup, preview/conflicts, exact data exclusions and any
   small forward migration. This request selects design, not implementation of
   the new import/export feature yet.
5. Inspect why Yamaha creates no origination task. Distinguish supported evidence
   of initial borrowing from an arbitrary purchase/asset decision. Present the
   recommended policy and any accounting/product choice to the owner before
   implementing broader recognition or asset-classification behavior.

The primary owns this record, contracts/status and integrated commits. Specialists
have disjoint write sets and do not commit or delegate recursively. Commit logical
fixes after focused tests; record complete-journey timing and native checks rather
than infer performance from synthetic unit tests alone.

## Verification

Pending baseline capture, focused implementation and independent/native checks.

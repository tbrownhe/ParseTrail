# Asset event confirmation performance

Date: 2026-12-05. Branch: `feature/client-financial-insights`. Desktop client only.
Authorization: owner reports theft/insurance Confirm and save exceeded a minute
after correcting a valuation. Existing permission allows disposable profile copies;
normal app closure confirmed before runtime edits.
Implementation: investigation active; no runtime change selected yet.
Verification: representative measurement pending. Independent review: pending.
Owner acceptance/release: not performed or inferred.

## Scope and plan

Measure the complete save journey: queued/read admission, fresh preview validation,
atomic mutation, post-write validation, completion delivery, saved-state refresh,
dated value reload and painting. Separate instrumentation overhead, cold admission
and warm operations. Use a SQLite read-only backup of the named current profile
into an ephemeral system-temp directory; mutate only that disposable copy. Reproduce
a real saved loss/claim correction, not merely an already-saved request retry.
Only aggregate timings, row/query counts and code-function stacks may enter routine
logs or this record; private rows, names, amounts, IDs and SQL parameters stay local
to the disposable process. Synthetic regression fixtures are the only committed data.

1. Profile and identify dominant costs, including post-confirmation refresh and
   worker/service serialization. Prefer set-based SQL and verified-revision reuse
   over repeated graph construction, per-row lookups or evidence reconstruction.
2. Fix the measured structural waste with exact dependency invalidation and bounded
   scope. Preserve original receipts/provenance, active ownership/valuation semantics,
   source/capacity proof, stale refusal, exact correction inverses, atomicity and
   uncertain-outcome recovery. No live mutation, reset, weakened audit or schema
   change unless measurements justify and the existing migration contract permits it.
3. Verify focused correctness and populated cold/warm journey latency/query/decode
   counts; independently review material financial/persistence changes. Native-check
   actual completion, refresh and cleanup. A new interaction model is not selected.

Root owns conversation, GUI/service investigation, integration and docs. Ledger
specialist owns the measured core fix and headless tests after root selects it.
Independent integrity reviews the actual diff. One writer per file; no recursive
delegation or specialist commits. Commit the plan before runtime edits and logical
fix hunks only after passing focused checks.

## Findings and verification

Pending. The existing editor submits a confirmed preview to the profile-owned
service, then reloads event/acquisition snapshots and dated values on completion;
the measurement must distinguish the actual write from that subsequent work.

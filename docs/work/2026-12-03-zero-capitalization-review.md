# Review explicit-zero capitalization notices

Date: 2026-12-03. Component: desktop profile and loan review. Baseline: `45dc0f2`,
schema 41. Owner requests a way to finish reviewing zero-dollar MOHELA CAPITALIZED
INTEREST lines while retaining concern that prior-servicer history had nonzero
amounts. The owner closed the source-running app before edits.

Implementation: planned. Automated, independent integrity, native and fresh UI
verification: pending. Owner acceptance and daily-profile migration/activation
remain separate. Live sources stay read-only; use synthetic and authorized
disposable profile copies for changes. No reset or alteration of past accounting.

## Outcome and boundaries

Provide an explicit, reversible **Reviewed zero-value notice — no posting**
decision for finite admitted MOHELA capitalization rows whose total, principal,
interest and fees are explicitly observed USD zero. Unknown/missing/nonzero
components and unsupported activities remain unresolved. This acknowledges the
imported notice; it does not certify historical capitalization, correctness of the
servicer record, complete capture, opening balance or reconciliation. Keep that
qualification beside the decision and retain an editable review reason.

The existing ordinary ZeroAmountReviews require a category and exclude loan
components/principal-only accounts. Preserve that boundary. Add typed, queryable
nonposting notice history through a small preserving forward migration. Do not
fabricate a category, journal, source consumption, transfer or interest amount.
Bind decisions to exact immutable source facts/account; later source versions do
not inherit old decisions. Preserve history and explicit return-to-review.

Support compatible notice batches with explicit selected IDs and one atomic
confirmation. Inspect saved reasons/history and reopen explicitly. Integrate
source-hub, profile review and document pending counts without calling a reviewed
notice posted. Routine reads use SQL facts and set-based projections; do not decode
source objects or reparse documents to render reviewed state.

## Ownership and verification

Primary owns shared store/service integration, GUI, integration tests and docs.
Ledger owns explicitly assigned notice core/schema/migration/unit tests after the
design boundary is agreed. UI/UX supplies read-only interaction criteria and native
rechecks. Integrity independently reviews source admission, history, atomicity,
migration and exact no-money effects. Specialists do not recurse or commit.

Tests cover explicit-zero admission/refusals, stale selection/account/evidence,
duplicate retry, atomic batches, reopen/history, source supersession, no journal or
source-use mutation, preserving migration and restart. Verify pending/full-profile
read models and actual native source-to-review journey with cancellation, saved
inspection and reopen. Use a fresh reviewer for discovery and record actual
native process exits. Commit cohesive hunks gated by focused checks.

## Result and remaining work

Implementation and verification pending. Daily migration is not part of isolated
test authority; prepare a concrete verified result before requesting that step.

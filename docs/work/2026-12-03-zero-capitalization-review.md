# Review explicit-zero capitalization notices

Date: 2026-12-03. Component: desktop profile and loan review. Baseline: `45dc0f2`,
schema 41. Owner requests a way to finish reviewing zero-dollar MOHELA CAPITALIZED
INTEREST lines while retaining concern that prior-servicer history had nonzero
amounts. The owner closed the source-running app before edits.

Implementation: complete (`02690e4`). Automated, independent integrity, native
and fresh integrated discovery verification pass. Owner acceptance and daily-profile migration/activation
remain separate. Live sources stay read-only; use synthetic and authorized
disposable profile copies for changes. No reset or alteration of past accounting.

## Outcome and boundaries

Provide an explicit, reversible **Reviewed zero-value notice — no posting**
decision for finite admitted MOHELA capitalization rows whose total, principal,
interest and fees are explicitly observed zero, bound to a USD principal account.
Source currency remains undeclared; do not claim the export printed USD.
Unknown/missing/nonzero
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

The typed append-only table and preserving 41-to-42 migration are implemented.
Acknowledgment/reopening is atomic, revision-guarded, idempotent and nonposting.
Source/profile/Documents/candidate states share the typed disposition. Ordinary
zero reviews retain their category/account restrictions. Active acknowledgments
protect bindings, with an explicit reopen requirement visible before save.

- 73 combined notice/MOHELA/accounting/store checks passed; the final 11 notice
  checks passed after final cancellation/action-type safeguards.
- 78 migration, profile-service and notice checks passed (42.15s), including frozen
  synthetic format-41 preservation and failed-migration byte rollback.
- 17 native Windows notice/source/follow-through checks passed (21.08s), raw exit
  0. Final wording plus uncertain-outcome and failed-read checks passed a further
  6 native tests (5.74s), raw exit 0.
- Uncertain acknowledgments reconcile requested action/prior/basis/reason against
  saved history without replay. Failed reads retain choices and disable mutations.
- Independent integrity ran 14 checks and found one binding-preview gap: save was
  protected but preview did not explain the lock. Fixed projection, correction
  hard blocker and GUI recovery text; the independent recheck found no outstanding
  material issue. No money/source/DraftVersion mutation was observed.
- Independent native screenshot review at 900x672 and 1280x800 found one stale
  source-state label (amount not quantified). Eligible rows now say reported zero,
  and the final native assertions verify it. Independent final recheck closed the
  finding with no significant visual issue remaining.
- Changed-file Ruff/format and whitespace checks pass. Native pytest retains the
  previously documented Windows COM `0x8001010d` input-synchronous diagnostic;
  tests continue and raw exits are 0. Preserve raw logs under ignored scratch.

An additional 27 ordinary/profile-review and preflight regressions passed (17.18s).
Fresh discovery used the normal stock pythonw entry on a verified, migrated copy
of the current profile, with isolated settings/catalog/Originals. Without coaching,
the reviewer found the source, acknowledged both eligible notices together with a
test-qualified concern note, inspected history, then reopened only one with a new
reason. They understood that imported zeros do not establish zero historical
capitalization. The long document selector and initial Shift-selection attempt
were minor discovery friction; the explicit select-all control was found and the
goal completed. No significant completion/recovery finding remains. No additional
confirmation popup is needed: the named count/scope and Acknowledge button are
the explicit nonfinancial confirmation.

Normal pythonw exited 0 (234.529s), stderr empty. The full reopened-copy audit
verified every prior financial/source record unchanged, exactly three new notice
revisions and only their expected profile-revision metadata increments. The owner
file identity, size, mtime and hash stayed unchanged. The preserving backup and
activation helper also passed on the frozen synthetic format-41 profile, creating
zero notice decisions and preserving all earlier records and ProfileState.

Source extraction identity/current-head behavior is inspected. Current import
refuses actual extraction replacement; no claim is made that archived-extraction
supersession was executed. Actual owner acceptance, other-platform/full assistive
technology checks and release remain separate. A concrete verified backup plus
41-to-42 daily migration has been offered for explicit owner authorization; no
daily notice decisions will be made on the owner's behalf.

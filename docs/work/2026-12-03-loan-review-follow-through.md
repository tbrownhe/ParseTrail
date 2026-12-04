# Clear next steps and school-expense entry

Date: 2026-12-03. Component: desktop client. Baseline: `271e49d`, schema 41.
Authorization: owner approved implementation of the five discussed follow-through
and school-expense refinements.
Implementation: complete; plan `6fa342e` committed before runtime edits.
Automated verification: focused and native checks pass; details below.
Design verification: independent code and integrated native screenshot review pass.
Independent review: fresh populated-profile discovery completed; final rechecks below.
Owner acceptance: previous loan workflow positively received; new changes pending.
Release authorization: development and isolated tests; no daily-profile writes,
schema changes or publication.

## Scope and controlling decisions

The source-running client was checked and no process was running before edits.
Use the current schema/accounting model, authorized read-only inputs and disposable
test profiles. Original evidence, source consumption, exact money/date semantics,
correction consent, reasons/references, explicit confirmation and saved history
remain unchanged. This record owns this follow-up; earlier completed records
remain evidence rather than active plans.

1. After a verified save and current-state reconciliation, highlight **Next
   unresolved loan activity** with the normal pale-blue action style when another
   unresolved activity is actually available. Do not advance automatically or
   imply unexplained remainders are resolved. Provide accurate end-of-list/filter
   wording when no other eligible visible row remains.
2. School expense includes **Manage categories**, refreshes expense choices and
   the current preflight basis after category writes, selects a newly created
   expense category and preserves amount/reference/note/loan inputs. A new form
   defaults to the full disbursement when available, or remaining unexplained
   capacity after other draft uses. Existing edits retain their amount; source
   changes and provisional corrections must not silently overwrite typed values.
3. Fix transient title bars at construction: attach the form/fields to their
   intended dialog before applying row visibility. Verify no parentless fields
   become visible top-level windows and preserve GUI-thread disposal/normal GC.
4. Place candidate actions below the results/inspector, above the draft table,
   keeping the selected-row relationship and compact-window visibility clear.
5. An explicit attempt to enter Review with no meaningful draft explains the next
   action and returns to Evidence. Wording depends on payment/disbursement; a
   related-evidence-only link counts. Reasons/context-only selections do not.
   Saved results, keep/withdraw previews and uncertain-outcome inspection remain
   accessible without creating a new draft. An unmatched activity can remain
   unreviewed; missing bank evidence is not proof of school spending.

## Ownership and verification

Primary owns runtime changes, tests, integration and documentation. UI/UX supplies
read-only criteria and native rechecks. Use a fresh reviewer for the integrated
journey without navigation instructions. No specialists write shared files or
commit independently.

Focused tests cover construction show events and native lifetimes, defaults for
full/partial/edited/provisional allocations, real category CRUD/read refresh with
input retention, next-step availability/style and empty-review exceptions.
Run relevant existing guided/source/native sequences, inspect actual school and
category dialogs plus toolbar at 900x672/1280x800, and record raw exits. Interactive
Windows launches use the existing pythonw interpreter in the authorized user
context, with isolated settings/catalog/Originals. Keep private fixtures out of Git.

## Result and remaining work

The five changes are implemented without schema or accounting changes. Category
CRUD uses the existing profile actor and expense-only choices; changed categories
trigger a fresh basis read after draft mutation, retaining typed form values.
Form parenting precedes visibility changes. Empty Review attempts defer their
modal until native tab handling returns and recheck after pending reads. Saved,
lifecycle and uncertain-result inspection stay available. Next excludes the
current/hidden activities and waits for successful child and hub reconciliation;
failed reads leave it disabled.

- Final 46 focused UI/category/source checks passed offscreen (31.69s).
- 33 combined native Windows guided/refinement/follow-through checks passed
  (31.43s), raw process exit 0. Final next-read guards and repeated opens passed
  a further 7 native follow-through checks (6.34s), raw exit 0.
- Instrumented construction/repeated opens observed no stray top-level field
  Show events; disposable dialogs became invalid after GUI-thread deferred
  deletion with normal collection. Exact service preview/audit assertions pass.
- Independent UI/UX inspected school/category dialogs, toolbar and both completion
  states at 900x672 and 1280x800. No significant visual findings remain.
- Native pytest retains the previously recorded Windows COM `0x8001010d`
  diagnostic during input-synchronous test waits; tests continue and processes
  exit 0. Raw logs/screenshots remain under ignored `scratch/loan-follow-through-*`.
  This is not described as a diagnostic-free native run.

Fresh normal-pythonw discovery used a verified read-only backup of the current
owner profile, with isolated settings, catalog and Originals. The unfamiliar
reviewer found MOHELA through Documents without coaching, recovered from an empty
Review attempt, discovered school/category entry, and inspected a synthetic $1,000
school proposal against a $1,167 source with $167 unexplained. Automatic preview
and exact journals were understood. New-category creation was discovered and
canceled under the no-save scope; actual CRUD/reselection and saved next-step
states are separately covered by service-backed native checks. No arbitrary
financial judgment or category was saved. Normal pythonw exit was 0 (291.448s),
stderr empty. Full audit/reopen confirmed all existing copied records and the
owner file identity/size/mtime/hash unchanged.

Discovery found two minor ambiguities: the secondary exact disbursement entry
was tried first, and the header's stored capacity could be mistaken for the
unsaved draft remainder. The secondary label now explicitly says full-disbursement,
with a single-destination tooltip, and the header says capacity before this draft.
The reviewer recovered independently before these refinements. This is agent
discovery evidence rather than proof of human comprehension.

A final regression reproduced withdrawn-receipt re-entry being intercepted by
the empty-draft guard. A strictly presentational verified-result flag now preserves
receipt inspection across tab/scope/refresh activity, while new authored choices
or reasons clear it. It cannot grant confirmation/retry authority. Tests cover
withdrawal, reconciliation, re-entry/refresh and a newly empty authored review;
independent code review found no remaining issue. Explicit provisional-school
default/consent tests also pass without releasing saved capacity on cancellation.

Final 15 native Windows follow-through, withdrawal and source-navigation checks
passed (11.84s), raw exit 0; this includes provisional-school consent, repeated
dialog opens and receipt re-entry. Changed-file Ruff and whitespace checks pass.
Implementation commit `ccdf60f` contains the main changes; the final receipt guard,
regression additions and discovery wording are test-gated commit `a3cca79`.
Independent UI/UX rechecked the final capacity wording at both native sizes and
the secondary entry caption/tooltip; no significant findings remain.
The work is implemented and agent-verified. Actual owner acceptance, other
platform/accessibility checks and release are separate.

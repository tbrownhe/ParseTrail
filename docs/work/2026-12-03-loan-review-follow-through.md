# Clear next steps and school-expense entry

Date: 2026-12-03. Component: desktop client. Baseline: `271e49d`, schema 41.
Authorization: owner approved implementation of the five discussed follow-through
and school-expense refinements.
Implementation: active; plan committed before runtime edits.
Automated verification: pending implementation.
Design verification: source-informed criteria; integrated native inspection pending.
Independent review: proportionate UI/financial-boundary verification pending.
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

Implementation and verification pending. Actual owner acceptance, other platform/
accessibility checks and release are separate.

# Review search, saved classifications and working-state feedback

Date: 2026-12-02. Baseline: `4faa381`, schema 39.
Authorization: owner selected implementation of discussion items 1–3. The
source-running app was checked and is stopped. Live profile data stays read-only;
development uses synthetic profiles and authorized disposable copies.
Implementation: complete; final combined native verification and independent
finding rechecks pass. Logical commits follow the focused checks below.
Owner acceptance and platform/release authorization remain separate.

## Scope and decisions

- Default transaction search to Description. Offer explicit other field scopes
  and All fields, so a merchant query does not match an account nickname unless
  the selected field permits that match.
- Add saved Type and Category filters distinct from the staging editor. Category
  identity follows saved IDs, not display names. Combine them with account,
  review state, date, kind, tags and search. Reviewed browsing offers one combined
  list across statements and directions; pending review retains compatible queues.
- Show an indeterminate animated busy bar in the profile request/check dialog,
  without invented progress percentages. Preserve cancellation, confirmed-write
  completion and GUI-thread cleanup.
- MOHELA loan activity stays unreviewed. There is no Defer state, new loan-event
  handling, schema migration, owner-data mutation or change to posting authority.

## Journey and observable criteria

An REI description search finds merchant rows without selecting every transaction
from an REI-named account. Users can deliberately select Account or All fields.
Reviewed plus a saved category shows current matching expenses and refunds in one
list. Filters describe saved decisions, never unsaved staged replacements, and
renamed categories remain selectable by ID. Empty results explain the active scope.
Grouping, sorting and filtering preserve only explicit visible selected IDs and
retain hidden staged work. Search projects the admitted snapshot without database
rereads or unnecessary description-cluster refitting.

At native 900x672 and 1280x800, filter controls remain readable and separate from
the New choice editor. Keyboard and accessible names identify search field,
saved classification filters and combined reviewed scope. Busy dialogs visibly
animate during real background work; cancellation and shutdown retain truthful
outcomes and release resources normally.

## Cohesive implementation and ownership

1. Root owns this record, design integration, current contract/index updates and
   final commits. UI/UX agent reviews the interaction model before implementation
   and inspects the integrated native result. No additional product approval gate.
2. Desktop agent owns `gui/profile_request.py` and dedicated progress tests.
   Root owns `gui/global_review.py`, any small shared filter helper needed, and
   dedicated review-filter tests. A second desktop agent owns the shared
   `gui/review_navigation.py` column-search counterpart and its dedicated tests,
   so statement and profile search have the same usable default. One writer per
   file; no recursive delegation.
3. Focused isolated checks gate each logical implementation hunk. Verify exact
   saved classification semantics, mixed expense/refund scope, search-field
   isolation, category rename/reload, hidden staging, no read/refit regressions,
   cancellation and native lifetime. Inspect actual native screenshots.
4. Fresh acceptance verifies task discovery from screenshots/native surfaces
   without an implementation walkthrough, within tool policy. Independent code
   review checks that filtering cannot grant posting authority or mutate data.
   Record any interactive automation limits explicitly.

## Verification and disposition

Implemented behavior follows the scope above. Saved type families are Expenses &
refunds, Income & adjustments, Transfers / card payments, and Asset purchases &
returns. No saved type/category is distinct from All and does not imply ordinary
classification eligibility. Saved pending transfers remain discoverable as saved
and not posted. Category choices use current category IDs; a missing selection
remains visibly unavailable instead of silently broadening the filter. Switching
to combined Reviewed/All browsing preserves the last pending queue and draft;
description clustering keeps each row's actual direction/eligibility cohort.

Focused verification during implementation: 25 existing global/correction cases,
four then five new profile-filter cases, ten statement-search cases, three busy
dialog cases, 28 native request/command/
account-edit/lifetime cases, and 18 statement-search/reveal/GUI cases pass. The
initial combined native run passes **75 cases in 48.67 seconds, raw exit 0**.
After the width correction, seven targeted native cases pass in 9.86 seconds.
The final combined run after width and Review choice corrections passes **76
native cases in 47.31 seconds, raw exit 0**. Ruff checks and formatting pass;
the final statement-search formatting adjustment only joins an equivalent
conditional expression onto one line. Normal GC, fault reporting, explicit
GUI-thread deletion and cancellation/write assertions remain enabled.

Scale uses another disposable copy of the authorized populated baseline, with
18,606 admitted review rows. No owner database or settings are written. Search
and saved-filter changes issue **zero additional ordinary snapshot reads**.
Aggregate measurements (native Windows, 1280x800, Segoe UI 9) include event
processing; first projection means the first sample after admission, not cold
application startup:

| Filter change | First projection | Warm median | Observed maximum |
| --- | ---: | ---: | ---: |
| Description query | 102.13 ms | 54.53 ms | 102.13 ms |
| Account/Description field switch | 76.05 ms | 55.55 ms | 84.70 ms |
| Saved type | 57.97 ms | 92.70 ms | 264.27 ms |
| Saved category | 53.87 ms | 92.79 ms | 112.25 ms |

Private copy and aggregate diagnostics remain ignored under
`scratch/review-filter-scale/98dc0823/`. This is a six-sample alternating-scope
check per operation, not a statistical latency guarantee or a full memory study.
It ran before the later display/search Review choice parity extraction; measured
Description/Account/filter behavior was unchanged by that extraction.

## Design findings and independent disposition

Preimplementation UI/UX review established two filter rows, visible saved-vs-new
labels, combined browsing, remembered pending drafts and coherent field search
at both scopes. Native inspection found the first toolbar version expanded the
main window to 921px when 900px was requested. Minimum-content dropdown sizing
resolved that regression without shrinking fonts. Actual main-window widths are
now asserted at 900, 1050 and 1280px. Long renamed categories with expanded date
controls also remain at 900px; selected text may elide, with full options available
in the dropdown. Footer actions, selected-row shading and hidden-staging counts
remain visible. UI/UX recheck reports no significant remaining visual finding.

Fresh acceptance saw task goals and synthetic native screenshots before reading
implementation/tests. Static comprehension correctly identified the REI field
distinction, combined reviewed Food purchases/refunds, saved-vs-staged scope,
empty results with hidden staging, animated request feedback, read cancellation
and confirmed-write waiting. This is static screenshot comprehension, not
observed uncoached interaction or human acceptance. Interactive app control was
not attempted through an alternative channel to bypass the previously explicit
tool policy restriction. Native scripted keyboard interaction is separate passing
evidence; screenshot review alone does not establish keyboard accessibility.

Independent source review found Review choice search initially omitted visible
status words such as Unreviewed and Posted. The model now supplies one shared
`choice_text()` projection for the display and column search. Exact searches for
Unreviewed, not posted and Food/Posted have a passing regression. The reviewer
rechecked and closed the finding, with no other material issue in selection,
classification identity, staging authority, grouping or QObject ownership.

Native evidence uses Windows AMD64, Python 3.13.15, Qt 6.11.2 Windows plugin,
Segoe UI 9, 96 DPI/DPR 1. Artifacts are ignored beneath
`scratch/review-filter-integrated/`, `scratch/review-filter-width/`,
`scratch/statement-search-verification/` and `scratch/request-progress-native/`.
Some early native agent runs emitted the previously recorded first-chance Windows
COM diagnostic `0x8001010d` during activation/event dispatch; their raw process
exits were 0 and cleanup assertions passed. No exception/GC suppression was used.
Other platforms/scaling, screen readers, hands-on fresh discovery and owner
acceptance remain unverified. There is no schema migration, new Defer option,
loan-policy change, owner-data mutation, signing, publication or deployment.

## Follow-up: reset browse filters

Owner requested a Reset filters control after trying the new filtering. Add it
beside the profile search/status controls. Clear the query, restore Description
search, and clear account, saved type/category, date, kind and tag restrictions
as one local projection. Preserve the current review mode, pending queue,
grouping, explicitly visible selection and staged work. The tooltip describes
that scope. Verify empty/invalid filters, tag reset, no implicit new selection,
one final projection without new reads, and native fit at the existing sizes.
Implemented beside the search/status controls. Reset batches control and tag
predicate changes with scoped signal blockers, then applies one projection of
the loaded snapshot. It neither reloads facts nor changes saved tag assignments.
Date/kind controls collapse after clearing; review mode, queue and grouping stay
as selected. Existing visible selection survives; newly revealed rows are not
selected and staged choices remain intact.

Verification: seven focused offscreen checks pass; **44 combined native review,
filter and transaction-tag UI checks pass in 26.64 seconds, raw exit 0**. New
keyboard reset cases assert every narrowing filter clears, reviewed/pending
scope is retained, invalid dates recover, no profile/tag request is submitted,
exactly one projection runs and the staged/selected IDs remain correct. The
900x672 and 1280x800 screenshots plus the actual 900px main-window screenshot
were inspected; the control fits and the review footer remains reachable.
Artifacts remain ignored under `scratch/reset-review-filters/`. Ruff and commit
hooks pass. This small local interaction received proportionate integrator
inspection; it is not a new fresh-discovery or owner-acceptance claim.

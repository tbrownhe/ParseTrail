# Review search, saved classifications and working-state feedback

Date: 2026-12-02. Baseline: `4faa381`, schema 39.
Authorization: owner selected implementation of discussion items 1–3. The
source-running app was checked and is stopped. Live profile data stays read-only;
development uses synthetic profiles and authorized disposable copies.
Implementation: planned. Verification and agent review: pending.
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
   dedicated review-filter tests. One writer per file; no recursive delegation.
3. Focused isolated checks gate each logical implementation hunk. Verify exact
   saved classification semantics, mixed expense/refund scope, search-field
   isolation, category rename/reload, hidden staging, no read/refit regressions,
   cancellation and native lifetime. Inspect actual native screenshots.
4. Fresh acceptance verifies task discovery from screenshots/native surfaces
   without an implementation walkthrough, within tool policy. Independent code
   review checks that filtering cannot grant posting authority or mutate data.
   Record any interactive automation limits explicitly.

## Verification and disposition

Pending implementation. This record will contain actual results, scale timings,
design findings/rechecks and untested limits; no parallel handover logs.

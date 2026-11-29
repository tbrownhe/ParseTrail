# Transaction tags and reporting context

Date: 2026-11-29. Branch: feature/client-financial-insights. Components: V2
desktop, local persistence and reviewed reporting. Implementation: planned.
Automated/native/independent verification: pending. Owner acceptance: pending.
Release authorization: not granted.

## Scope and controlling decisions

Implement the owner's approved contextual tagging proposal. Categories retain
their accounting meaning; tags annotate whole transactions independently of
financial review and posting. Each tag belongs to exactly one validated kind.
Transactions may have arbitrarily many tags, including multiple of one kind.
Kinds start with editable Travel, Business, Project and Hobby suggestions; no
built-in kind has special accounting behavior. Stable identities preserve
assignments through rename, category correction, withdrawal and repost.

Names are Unicode-normalized, trimmed and case-insensitively unique: kinds
within the profile and tags within their kind. Show kind-qualified labels where
ambiguous. Support creation, rename, archive/restore and explicit move-to-kind
with a preview explaining historical kind-filter effects. Archived definitions
remain on saved assignments and available to historical filters, but are absent
from normal new-assignment choices. No hierarchy, inferred assignments, watcher,
percentage allocation, tax interpretation or automatic refund/transfer propagation.

Tag edits use explicit Add/Remove operations against exact selected transaction
IDs; unrelated memberships, staged financial choices, notes and dates survive.
Already-present adds/absent removes are successful no-ops. Batch changes commit
atomically with current-state guards and accurate recovery, without journals or
reconciliation-input changes. Pending tags never contribute posted money.

Filters support included tags Any/All, excluded tags/kinds, Untagged and No tag
of kind. The visible scope and drilldowns/exports preserve predicates. Current
posted category effects count once through relational existence predicates;
never join tag multiplicity into money or omit inverse effects from a historical
aggregate. Individual tag subtotals overlap. Travel exclusion does not establish
complete baseline coverage unless tagging and source coverage are complete.

Use only synthetic/disposable fixtures for mutation and scale/native checks.
Current owner profile, originals and catalog remain untouched. A small forward
Alembic 35→36 migration preserves the immutable format-34 baseline and existing
financial work; no reset or compatibility layer. Activation of a changed owner
schema/runtime is a distinct controlled action after verification and stopped-app
confirmation, not part of ordinary test execution.

## Cohesive implementation chunks and ownership

1. **Plan/design:** primary commits this record before source implementation.
   ui_ux reviews the existing review/report entry points and defines the shared
   picker/editor/manager, states and observable criteria. No source writes.
2. **Persistence/headless services:** ledger owns all changed core modules,
   migration/schema/fingerprint/admission/revision plumbing, commands/services,
   typed tagging/filter/report read models and focused core tests. Define the
   public GUI-facing API before desktop depends on it. Use normalized indexed
   kinds/tags/memberships on stable transaction identities; keep routine reads
   SQL-only and batch writes set-oriented. Verify populated 35→36 migration,
   rollback/refusal/backup/audit, no financial changes, correction retention and
   filtered exact report parity, overlap/refund/transfer/zero/pending cases.
3. **Desktop journeys:** desktop owns all changed GUI modules and focused GUI
   tests. Shared Edit tags action from statement/profile selections and posted
   drilldown; searchable Add/Remove editor with selection/coverage counts and
   inline management; visible tag context and filters in both review scopes and
   reviewed expense/income reporting. Keep metadata save independent from Stage/
   Review and preserve drafts/selection. Worker-owned data/connection lifetimes,
   stale completions and exact committed refresh follow existing contracts.
4. **Integration/review:** primary owns docs/planning, integration and synthetic
   practice/measurement helpers. Independently review core money/identity/audit/
   migration boundaries, run relevant integrated regressions, measure populated
   cold/warm tag reads/batch writes/filter/report behavior, inspect native UI and
   obtain fresh goal-only screenshot discovery. Resolve material findings before
   completion. Logical source hunks are committed only after focused checks.
5. **Closeout:** update current contracts and this record with actual results,
   tested limits, owner acceptance and any separate handoff. No private fixture,
   signing authority, runtime/service publication or owner financial write.

One writer per shared file; specialists do not commit or delegate. They are not
alone and must preserve other changes. Serialize shared dependencies and hooks.

## Journey and observable criteria

From a filtered statement or full-profile selection, discover Edit tags without
changing categories. Create Travel / Japan 2026 and Business / Aiku Apothecary,
add both to selected pending/posted rows, then remove only the requested tag.
Coverage and result counts distinguish changed/already-matching rows. Cancel
changes nothing; a failed save preserves intended input and explains recovery.
Return to unchanged financial staging and notes, then verify tags survive posting
and correction. Rename/archive retain historical memberships; kind moves disclose
their effect before Save.

In reviewed spending, filter Japan 2026 and break down Restaurants/Transportation;
exclude Travel for baseline analysis. Any/All, Untagged and No tag of kind have
predictable summaries and exact drilldown/export parity. Overlapping tags never
double-count a transaction. Pending and internal transfers retain existing report
qualifications and accounting treatment. Native inspection covers empty/mixed/
archived/invalid/stale states, keyboard/focus, long names and a useful small window.
Fresh reviewers receive only a goal and permitted synthetic profile, without
source/test walkthrough or control coaching. Agent checks do not attest owner
acceptance or another platform.

## Result, verification and remaining work

Implementation and verification pending. Contracts to update:
`docs/client-v2-unified-store.md`, `docs/client-v2-transaction-architecture.md`
and affected current lifecycle/schema descriptions. This task does not authorize
unrelated changes or clear other TODO entries.

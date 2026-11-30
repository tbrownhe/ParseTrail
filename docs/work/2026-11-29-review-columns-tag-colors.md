# Review columns and visible transaction tags

Date: 2026-11-29. Branch: feature/client-financial-insights. Implementation and
verification: active. Owner acceptance: pending; release authorization: not granted.

## Scope and decisions

Implement the approved shared review-table presentation. Default visible order:
Date, Description, Source amount, Review choice, Account, Tags. Transaction kind,
Review state and relevant additional source/posting dates are optional. Preserve
date meaning and assumed/derived qualifications. Essential blocked/staged/posted
information remains visible with Review choice when State is hidden.

Columns supports visibility, order, remembered widths/sort and Restore defaults,
from an existing control row and header context menu. Date and Description remain
visible row-identity/hierarchy anchors. Layouts persist per profile/statement view
family using stable semantic IDs; model indices remain logical and header order
is visual. Column changes never expand/clear exact transaction selection, change
financial staging/notes, or authorize a write. Search still includes hidden facts.

The Tags column renders compact name-only kind-colored badges with bounded
single-line overflow and keyboard/hover access to full kind-qualified labels.
Optional Show kind names supports accessibility and duplicate names across kinds.
Group summaries show coverage over currently shown members, never an unqualified
union. Unknown/unavailable metadata is distinct from known untagged rows. Kind
colors are editable in kind management with readable defaults, contrast treatment
and reset; badges do not replace selection/staging/status row colors.

Rename Edit tags to Add/remove tags and expose Create tag directly in the editor,
while preserving explicit Add/Remove and independent Save confirmation.

Current backups are verified database snapshots, not containers for sidecars.
Persist these display preferences in separate profile-owned presentation tables
through an additive 36→37 migration so backup/restore preserves them automatically.
They remain outside financial V2Preferences, financial revision/authentication
dependencies, tag membership revisions and immutable tag receipts. Stable kind
IDs key colors; names do not. No reset, reimport, historical receipt rewrite,
pre-baseline migration or compatibility alias is authorized.

## Cohesive work and ownership

1. Primary commits this plan before source writes. ui_ux rechecks the approved
   journey, compact layout, color and accessibility criteria.
2. Ledger owns presentation storage, validation, independent revision/atomic
   updates, schema37/migration/admission/command plumbing and focused persistence
   tests. Preserve all schema34/35/36 domain rows and frozen fingerprints. Verify
   backup/reopen, rollback, stale refusal, unchanged financial/tag revisions and
   financial-preparation validity across display-only changes.
3. Desktop owns shared semantic column definitions/controller/dialog, review
   model adapters and staging/navigation fixes, tag delegate/color editor/tag
   discovery and relevant GUI tests. No cell widgets, per-cell SQL or evidence
   reads. Use immutable cached metadata/row projections, precise repaint/search/
   sort invalidation and GUI-owned native resources.
4. Primary owns integrated contracts, work/planning records, public synthetic
   native practice/scale fixtures, cross-feature checks and controlled handoff.
   Independent integrity review covers persistence, selection authority, exact
   money/date sorting, financial invariance and native disposal.
5. Verify actual native UI and fresh goal-only screenshot discovery after
   integration. Commit logical hunks after focused passing checks. The final
   runtime update requires a stopped owner app; never interrupt unsaved work.

Writers are not alone, must not revert others or switch branches, and do not
delegate/commit. One writer per shared file; coordinate interface changes through
the primary. Tests mutate only public synthetic/disposable profiles. Current
owner data remains untouched until a separately controlled preserving handoff.

## Observable journey and checks

At profile and statement scopes, discover the default six columns and identify
tags without selecting a row. Select multiple rows; hide/reorder columns, change
sort and tag styles, then verify exact selection/stages/notes remain. Configure
Kind/State/additional dates, resize, reopen and restore defaults. Inspect blocked
rows with State hidden, unknown/assumed dates, negative/positive/unknown amounts,
long descriptions, many tags, same-named tags across kinds, archived tags and
group coverage. Empty/error metadata cannot imply a known empty assignment.

Create a tag, apply/remove it explicitly, adjust its kind color, and verify all
visible views update without financial reload or changed report totals. Reopen
and restore a backup with the same style/layout. Native checks include compact
900×672 / 1050×700 layouts, readable fonts/selection contrast, keyboard details,
normal GC, GUI-thread native disposal and raw process exits. A fresh reviewer
receives only goals and a public profile; record wrong turns/assistance and keep
owner acceptance/platform/release authorization separate.

Measure a populated public synthetic profile (approximately16k rows): metadata
projection/paint preparation, tag-save repaint, layout changes and style changes.
No repeated source decoding or per-row database reads. Report tested scale and
limits rather than claiming universal native safety.

## Result and verification

Plan approved by the owner's implementation request; source work follows this
committed record. Results, findings, commits, native/fresh evidence and any
preserving handoff will be recorded here through completion.

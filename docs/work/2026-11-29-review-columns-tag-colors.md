# Review columns and visible transaction tags

Date: 2026-11-29. Branch: feature/client-financial-insights. Implementation and
verification: implemented and Windows agent-verified. Owner acceptance: pending;
release authorization: not granted. Preserving installed handoff is recorded below.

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

Measure a populated public synthetic profile (approximately 16k rows): metadata
projection/paint preparation, tag-save repaint, layout changes and style changes.
No repeated source decoding or per-row database reads. Report tested scale and
limits rather than claiming universal native safety.

## Result and verification

The plan was committed as `0ccadd7` before source writes. ui_ux reviewed the
approved journey and confirmed the two view families, required identity columns,
compact badges/overflow, kind colors, explicit tag operations and independent
presentation persistence. Implementation is committed in logical focused hunks:

- `95a579a`: separate profile presentation tables, forward migration 36→37,
  validated scoped CAS patches, independent revision and known display-only
  physical-hint proofs. New public actual-format-36 fixture includes reviewed
  money and authored tags/memberships/receipts. Existing format-34/35/36 frozen
  fingerprints and domain rows remain unchanged. Small bounded canonical JSON
  stores layout configuration; color overrides use typed kind-ID rows.
- `5d374af`: shared semantic columns/header configuration, cached tag data,
  delegate badges, kind palette/custom/reset and label mode, direct tag creation,
  Add/remove naming, precise tag-only repaint, recovery and close lifetimes.
- `da86820`: informed review caught selected badges losing their kind hue after
  the native contrast correction. Selected badges retain readable system text
  and a small kind-colored stripe; actual high contrast keeps system colors and
  explicit kind labels. Eleven focused badge checks pass; subsequent native
  integrated validation remains separate below.

### Persistence, authority and independent review

The first core/regression batch passes **143 tests**. Additional proof/actor
regressions pass **84 tests**, including 39 presentation cases and existing tag,
financial-command and service cases. These counts overlap; they are not summed.
New cases cover all default/scoped/reset/reopen settings, literal DB backup and
restore, invalid anchors/order/widths/colors, stale CAS, atomic rollback, actual
36→37 preservation and failed migration with original bytes retained. Existing
financial and tag preparations are actually applied after successful, stale and
failed/rolled-back display saves using their unchanged old financial token.

Lost commit acknowledgments remain explicitly unconfirmed and reconcile through
a read; display preferences introduce no receipt-history compatibility layer.
Unknown external writes, changed file instances, corrupt layout data and schema/
preference changes after commit preserve their admission/refusal boundaries.
Independent integrity review passes **47 focused tests** and additional actual
actor scope probes. It reports no remaining material persistence findings.

Native cross-view testing exposed a broad refresh caused by treating any database
mtime change as a financial change. The actor now reports only verified,
contiguous presentation-only intervals within the same complete financial token,
tag revision and file instance, checked again after the final file observation.
A cumulative interval supports out-of-order GUI acknowledgments. The GUI retains
a bounded exact-token-scoped canonical hint; unknown financial/tag/external
changes still invalidate, and hints never authorize commands. Eight actual-actor
GUI-hint tests verify successive/no-op-reset/out-of-order intervals, re-admission,
intervening tag/financial changes, external changes before delivery, replacement
and WAL changes. Independent composition probing found an earlier cache-chain
gap; storing before/after plus the complete token resolves it.

### UI and native integration

Desktop focused regressions pass **73 tests** before final close-recovery work;
the final new column/recovery suite passes **12**. Tag/editor/badge offscreen
checks pass **30**. Native column/height checks pass **14**, with unchanged
compact row-height assertions. Actual Windows font metrics required tighter
embedded review spacing to retain the existing four-cash/three-card row minima;
assertions were preserved. Existing account autosize checks now verify explicit
interactive widths/full-label tooltips, matching the approved remembered widths.

Native images revealed white badge text against Windows' pale selected gradient.
The delegate now paints an opaque system Base/Text interior while leaving the
row's selection/staging background intact. High-contrast details show kinds;
normal selected chips gain the additional kind stripe in `da86820`.

Two combined native attempts failed with actual Windows **0xc0000374** after
four tests, entering a prior window's deferred Close/discard modal during the
next test. Product close now coalesces onto a parent-owned single-shot timer and
guards reentrant close/closeEvent. Pending display intents flush before financial
controllers are disposed; a declined financial discard cancels retry and retains
live views. The coalescing change alone did not clear the failing sequence.
Investigation also found pytest-qt unconditionally scheduled native deletion
after close() refused a pending asynchronous display write. The affected journey
teardown now drains owned writes before scheduling its exact, parent-scoped
discard acknowledgment and deletion. GC, fault handlers and financial assertions
remain unchanged.

The same integrated native sequence then passes **52 tests**, raw exit **0**:
global compact/grouped review, new column controls/recovery, existing height
criteria, three application-close/freshness tests, tag editing/colors and badges.
Artifact: `scratch/review-presentation-native-integrated-fixed` and its `.log`.
This result precedes the two-file selected-stripe/cache follow-ups and is not
claimed as a final-source native gate. Independent GUI review additionally
passes **33 offscreen checks/probes**, including direct OS-style closeEvent with
a held actual presentation write, bypassing the teardown helper: both controllers
survive refusal, acknowledgment triggers close, and native views are destroyed
on the GUI thread. This separate probe prevents treating the helper as the sole
close-safety evidence.

Informed design review inspected 16 Windows screenshots: Qt 6.11.2, Segoe UI 9,
96 DPI. Default columns, date qualifiers, configuration order/defaults, kind
controls and full tag details are readable. At profile width 900px, Tags requires
horizontal scrolling; it is visible at 1280px. This is the approved narrow-window
scroll tradeoff. Independent screen-reader/alternate native scaling/platform
behavior is not established. Fresh discovery and populated measurements follow.

### Preserving handoff preparation

The new one-time primary-only tools are
`scratch/prepare_review37_owner_handoff.py` and
`scratch/verify_review37_owner_handoff.py`. They default to read-only, require
the owner app stopped before preparation, preserve the same database/identity,
create a verified offline backup before 36→37, update strict runtime/control
files and activate the manifest last. All prior domain rows, including user
tags/memberships/receipts, remain protected; the tools never assume empty tags.
The new display tables must retain their initial defaults at handoff. Existing
Originals, catalog/trust and preferences remain unchanged. No app is launched.

Public-only replay passes **15 cases**, including interruptions/unknown commit,
file-instance replacement, running app/sidecar refusal, changed preferences/
manifest/runtime and guarded rollback. Artifact:
`scratch/review37-handoff-public-_qyj4ljc`. Independent review also migrates an
authored public schema-36 profile (one tag, two memberships, two receipts), passes
the postverifier, refuses running-app preparation before any read, and refuses
coherently rehashed nondefault display data. No owner reads or writes occurred
in these checks. Reviewed SHA256 prepare:
`1c13a273889af27da6c687f7527f18d01ddc4e6b0203e2c9576e693ecc1b1a4d`;
verifier:
`57cd9bb347150e544126d645d01eda8f9badc1ed8c881e1a6464729b4cd32db6`.
Actual owner handoff remains conditional on final integrated verification and
the current stopped-app state; earlier Closed replies predate the owner's use
of the new tag workflow and do not establish a currently stopped app.

### Fresh Windows discovery and refinements

A fresh UI-focused agent used screenshots and goal-only tasks in the public
synthetic practice profile `scratch/review-columns-practice-sqpw7z7q`, pinned to
`5d374af`. Both native sessions closed with raw exit **0**. The reviewer discovered
the profile and statement tables, configured independent layouts and widths,
read full overflow/same-name kind details, interpreted grouped tag coverage,
changed Travel to purple, enabled kind names, and created/applied Project /
Fieldnotes to the sole pending row without posting it. Restart verified all
settings and the assignment persisted. Restore defaults was previewed and
cancelled; successful restoration is covered by scripted checks, not this attempt.

The fixture briefing initially named the wrong pending transaction. The reviewer
identified the actual state correctly; the primary corrected the target only,
without coaching navigation. Discovery was at **1282 x 832**; attempted native
resizing was ineffective, so compact discovery is not claimed. The reviewer
initially searched application menus for tag management before finding it inside
Add/remove tags. `cb80c9d` adds **Review > Manage tags and kinds** with no selection
requirement, widens the default optional Kind header using font metrics while
respecting saved widths, and caches kind colors outside the paint path. These
minor refinements and the selected-kind stripe/cache follow-ups postdate the
fresh pinned walkthrough. Focused integrated tests verify the menu preserves
deselection, existing financial stages and notes, and style-only edits do not
request financial reloads.

Read-only postpractice comparison covers all **88** initial tables: **81** are
exactly unchanged, including all sources, accounts, financial state, saved review
notes and journals. The original 17 tag memberships remain; Fieldnotes is the
only new tag, assigned only to pending Motorcycle exhibition booking. Six
journals and 12 postings remain; no pending posting occurred. Independent
layouts, tag width, purple and label mode persisted. Immutable/query-only SQLite
inspection leaves the database SHA256 unchanged, with integrity and foreign keys
clean. Evidence: `postpractice-verification.json` in the public practice directory.

Latest native combined gate: **58 passed**, raw exit **0**, normal GC and fault
handlers, including grouped staging, columns/recovery, compact heights, application
close/freshness, tag editing and badge interaction. Artifacts:
`scratch/review-presentation-native-final-corrected` and its `.log`. The preceding
attempt passed 54 tests before a paint assertion assumed Windows uses a literal
palette highlight color. `eb8555d` compares the outside-chip background against
Qt's actual native delegate rendering; text contrast and kind-color assertions
remain intact. This was a test expectation correction, not a suppressed failure.

### Populated presentation measurements

`scratch/review-presentation-scale-vnc13zzr/measurements.json` records an explicitly
public synthetic **900-document / 16,200-transaction** profile. Official migration
took 16.457s, full admission 11.736s, and first full review load after admission
3.789s. These are separate operations; warm process/page caches apply, and no
disk-cold claim is made. Presentation reads took 1.806ms first / 1.190ms warm.

Layout/persist/reactivation and color/persist/paint/reactivation settlement took
929ms / 935ms respectively, each including **900ms of deliberate event draining**;
these are not isolated operation latency measurements. Both caused zero financial
snapshot reloads and zero source-read SQL statements. Full tag projection scans
took 246.6ms first / 90.3ms warm; the retained 256-row hot set took 0.108ms.
5,000 delegate paints took 1.055s first / 1.023s warm. Projection and painting
issued **zero SQL**. No original/declaration/journal payload reads were attempted.

The bounded LRU retains at most 4,096 projections with a separate member-reference
budget; eviction was exercised without dropping rows or changing grouping scope.
A separate, untimed tracemalloc pass retained 2.20MB / peaked 2.49MB in Python
projection allocations, excluding native/RSS. Financial and tag revisions,
16,200 journals and 32,400 postings were unchanged; exact selection and an unsaved
note survived. Staging remained an empty set in this measurement (nonempty stages
are covered by interaction checks). Native ownership cleanup occurred on the GUI
thread, services/worker threads ended, normal GC remained enabled and process
exit was **0**. This offscreen measurement precedes the minor kind-color map
cache refinement; it does not substitute for native discovery or owner acceptance.

### Final regression and handoff gate

The full sorted integration run covers 157 GUI test files, adding the four new
presentation suites to the prior tag suite. Its first attempt stopped after 78
passes / one skip when the older asset-purchase fixture asserted immediate view
disposal with a debounced display write still pending. `b31e1be` makes this
test-owned fixture flush/wait display writes before native deletion, preserving
its financial and GUI-thread destruction assertions. All eight affected tests
pass. A subsequent run reached 444 passes / one skip before an old minimal row
fixture lacked date provenance. `3a148fa` supplies its actual observed provenance;
all seven optimization tests pass. That failed Qt-callback run reported its
failure but hung at shutdown; only its exact isolated pytest processes were
terminated using verified CIM identities. It is not recorded as a clean exit.

Continuing coverage found a genuine HSA sorting edge: descriptions can be absent.
`65b5afd` uses an empty sort key without changing the displayed unknown source
text; `02be838` corrects the DTO annotation to nullable. All 28 HSA/column checks
and 13 native HSA checks pass (native raw exit 0). Read-only adapter inspection
found no other genuine-row nullable crash in the semantic columns.

Standalone register review exposed another real close-path issue after 133
passing checks: a layout-save refusal did not retry closing the parentless view,
retaining its service. `12af603` flushes optional display work before financial
discard and resumes the existing standalone close intent using a parent-owned
single-shot timer. Relevant main/tag/presentation write completions all resume
that intent; caller-driven request_cancel remains unchanged. Reentrant discard
is guarded; No cancels retry and preserves live stages/notes/controllers.
Blocked/uncertain settings stay visible for recovery instead of silent disposal.
Window-close supersedes an earlier deferred Accepted result with Rejected.
Independent review found and verified closure of the later-financial-write and
latest-result edge cases. Eight focused application/standalone tests pass,
including actual held style and queued financial writes, both result outcomes,
nonreentrant No and explicit GUI-thread deletion. The older register/async suites
also pass (33 combined checks before the final two result cases).

The final native combined sequence passes **61 tests**, raw exit **0**, including
all eight application/standalone close checks. Artifacts:
`scratch/review-presentation-native-complete` and its `.log`. The final full
157-file suite is running again on the frozen source, fail-fast with normal GC.
Earlier partial runs are diagnostic evidence, not a claim that the whole suite
passed.

Independent final source review clears the menu/default-width/cache follow-up
and native-background assertion correction, with no material ownership,
authority or invalidation finding. It is source review, not another GUI attempt.

The owner app is currently stopped, verified by the process check before an
actual read-only preparation. Schema 36 and profile identity are valid; all
946 Originals and 23 installed parser formats are available, and 415 public
runtime files are ready. No owner write or launch occurred. Existing authorization
for the preserving DB/runtime update remains applicable; completion still waits
for the combined regression and an immediate stopped-app recheck.

The last full attempt reached **721 passes / one skip** before an older assertion
treated the last column as Review choice. `d06d2b5` updates it and the staging
suite to semantic column IDs and the approved default position; all 25 affected
checks pass. No assertion about exact posting, source bytes or notes was removed.

The subsequent suffix diagnostic exposed a real cross-controller race, rather
than merely an unhandled test modal. After a financial save advanced revision
150 to 188, a delayed display save still carried revision 150. Its refusal
invalidated admission, then a fresh admission advanced generation 1 to 2 between
the next financial preview and confirmation. That confirmation correctly refused
the now-stale token, leaving saved work intact. A public-only actor trace and
counterfactual confirmed causality (`ordinary-token-diagnostic-3.jsonl`); no owner
data was involved. Exact synthetic diagnostic processes were stopped after
capturing the unexpected warning and call stack; these are not clean passes.

`2a8cf49` removes this coupling at the registered actor boundary: only an actual
presentation patch may compare a captured token while substituting the current
**financial revision**. Profile UUID, file identity, session, admission generation
and preferences remain exact; all other handlers still require full equality.
The independent profile-owned presentation CAS still governs its content.
Unknown external mutation/readmission still invalidates a captured token. The
broader alternative of dropping the token entirely was investigated but not
shipped, preserving old-view file/session scope.

Independent review clears this bounded exception. **86** focused presentation,
file-hint, service and command-job checks pass, including ten positive/negative
revision/scope/CAS cases. `26a751f` strengthens the compound negative to a valid
category-change request; all ten cases pass. The actual mixed financial journey,
application tests and original presentation checks also pass (**56**). Unexpected
warnings now become explicit assertions in that journey; its test-owned teardown
waits for display writes before native deletion. These strengthen the reproducer
without masking errors or discarding financial intent.

Final-source native integration now passes **70 tests**, raw exit **0**, including
mixed saved/pending retyping, exact cancel/save/return, all nine close/revision
application checks, columns, compact heights, tag editing and badge interaction.
Artifact: `scratch/review-presentation-native-authority-final` and its `.log`.
The remaining sorted GUI coverage is running from the affected ordinary-change
section; passing earlier sections are kept as diagnostic evidence, with final
coverage reported by actual run segments rather than an invented single pass.

The ordinary-change-through-review segment then reached **382 passes** before
the existing compact-tab check detected actual transient window growth from
900 to 965px. The completed layout minimum was below 900; loading briefly showed
both Next unstaged and Cancel loading. Merely hiding one after showing the other
still let Qt expand the parent. `84e59e6` hides the outgoing action **before**
showing its replacement, keeping the same toolbar row and reading area. No
search-policy/label compaction is shipped. All ten compact/tab/saved-height
checks pass both offscreen and native; native raw exit **0**. Evidence:
`scratch/review-presentation-compact-native` and its `.log`.

Informed design recheck of both 900x672 and 1280x800 native statement captures
clears this change: all navigation actions remain visible, the compact table
retains five rows, and financial controls stay inside the window. Search and
rightmost Tags use the documented narrow-window scrolling tradeoff. This is
image-based reinspection, not another fresh discovery attempt.

Final read-only preparation at `84e59e6` again verifies the owner app stopped,
schema/profile identity valid, 946 Originals, 23 parser definitions and 415 public
runtime files. No owner mutation or launch yet. The remaining 43 GUI files are
running from the compact-tab section; no unrelated release/platform gate is
being represented as passed.

The next segment passed **63** checks before an old whole-file SHA assertion in
source-interpretation cancellation encountered a legitimate delayed presentation
save. `fc754f5` replaces that module's physical-page hash with a pinned read-only
logical digest: user version, complete schema and every row of every noninternal
table, excluding row data from exactly the three presentation tables. Original
BLOBs, declarations, accounts, allocations, journals, semantic tags, receipts and
all other revisions remain byte-exact inputs. Independent integrity review
confirms no material weakening of financial/evidence invariants; SQLite page
placement/free-space/allocator state is intentionally no longer compared.
All **19** affected tests pass. The final remaining 34-file segment is running
from that module; the public runtime source is unchanged by this test update.

### Completed verification

The final 34-file segment passes **357 tests**, raw exit **0**, in 136.42s.
Artifact: `scratch/review-presentation-gui-final-remaining.log` / `.xml`.
Collection-only reconciliation confirms **157 files / 1,505 distinct cases**,
covered by nonoverlapping resumed intervals of 706, 382, 60 and 357 cases:
**1,504 passed / one skipped** in total. Evidence:
`scratch/review-presentation-gui-coverage.json`. This is aggregate coverage across
the documented resumed runs and source fixes, not one uninterrupted final-HEAD
process; earlier intervals predate the later bounded actor/compact fixes. The
relevant subsequent core (86), native integrated (70), compact native (10),
source-preservation (19) and final suffix checks cover those changes. Normal GC,
fault handling and financial/provenance assertions remain enabled. No known
financial or significant in-scope usability failure remains.

Focused-test-gated implementation commits and formatter/hooks pass. Current
contracts describe schema 37, separate presentation authority, shared columns,
bounded painting and conservative scope guards. The selected TODO entry is
cleared; owner acceptance, other native platforms/scaling/screen-reader behavior
and release authorization remain separate, unperformed gates.

### Installed preserving handoff

After the final committed gates and an immediate stopped-app check, the primary
applied the previously authorized same-profile **36 -> 37** migration and pinned
runtime update. Both apply and the separate read-only postverifier exit **0**.
The manifest pins `5a37eb7d9e1bf63b7fb67ee7bd0133c33ee844db` and verifies **418**
runtime/control files (415 public runtime files plus three controls).

The postverifier compares every pre-existing protected row with the verified
offline backup: profile identity, sources/original bytes, authored accounts,
saved reviews, journals, tag definitions/memberships/receipts and all other domain
rows are unchanged. The 946 managed Originals, installed catalog/trust and
preferences are preserved. Initial presentation settings are verified at defaults
with independent profile/statement layouts. No reset, reimport, new workspace,
compatibility layer or owner app launch occurred.

Backup:
`C:\Users\tbrow\Documents\ParseTrail\V2-Review\offline-backups\format36-before-review37-20261130T054620Z-c625626f`.
Local evidence: `scratch/review37-owner-apply.log` and
`scratch/review37-owner-postverify.log`. These contain metadata/status, not private
statement content; owner backups and runtime remain outside Git. The subsequent
closeout documentation commit changes no public runtime file. The owner can use
the normal launcher; this verified activation is not owner acceptance or a
production release.

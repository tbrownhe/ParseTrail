# Account comparison and existing-zero closure

Date: 2026-12-07. Owner authorizes implementation through these two workflows,
then owner review before identity continuity, grouped investment transfers or
interest/payoff settlement work. ParseTrail is closed. Initial checkout is clean.
Implementation: implemented; December 8 refinements complete.
Automated verification: core/schema and combined native checks pass.
Independent verification: integrity and design review pass with the findings below;
fresh stock-client discovery completed; its modal original-viewer finding is resolved.
Owner acceptance: user reported this phase settled on 2026-12-08 and selected
identity continuity next. Live-profile migration/activation: not performed by agents.

## Journey and boundaries

One selected account retains Overview/Activity/Documents. Two or more selected
accounts show Compare accounts: compact summary and source-backed balance history.
Ctrl/Shift multi-selection and a visible Select accounts picker work at wide and
compact sizes. Selected IDs survive search/filtering. Opening an account offers
Back to comparison with selection and exact displayed date window retained.

Overlay and Stacked are alternative presentations of the same immutable snapshot.
Date axes stay locked in both modes. Panning/zooming any stacked plot updates every
plot; switching mode preserves the exact visible X range and does not reread data.
Stacked Y scales remain independent and labelled. Overlay has stable account colors
and a legend; stacked panels have matching account labels/colors. Common inspection
cutoff, date preset and Fit charts apply to all. Scroll chart panels at 900x700;
never grow the window to fit every account. Verify also at 1280x800.

Show each measure/scope, source date, balance/status and material limits in the
summary. Principal is not total owed. No combined balance, inferred transfer,
identity merge or money-bearing ensemble is created. Preserve unknown values,
source observations and carried balances. Per-account gaps must not become a shared
overlay band implying every account lacks coverage. Right-click source dots and
keyboard-accessible evidence actions preserve the comparison context.

Use a bounded data-only batch service with one consistent read transaction/revision,
shared existing read caches, cancellation and no original reads. Initially cap
comparison at 12 canonical accounts and 40,000 total points, at most 10,000 per
account, with fair allocation and visible limits. Unavailable members stay explicit;
no new result silently changes selected IDs. Saved named groups are deferred.

For an already-supported zero, skip the transaction-search step entirely. The
headless service declares eligibility and supplies the actual zero date, scope,
source/reference and observed versus reviewed provenance. Reuse the existing zero;
create no inferred duplicate dated value or journal. Require explicit confirmation
that the account is closed, a reason, and actual closure date Known / Approximate /
Unknown. Unknown hides the actual-date editor and records closed status known by
the review date separately. It must not invent a historical closure cutoff or
move the existing zero observation. Component zeros remain explicitly scoped;
untracked components are not asserted zero. Later evidence can invalidate a draft
or qualify a saved assertion without silently rewriting it.

The short review separately lists zero evidence and account status/date. Preserve
the existing dated nonzero closure workflow. In this phase unknown actual closure
date is admitted only for the supported existing-zero path. No rename/provider,
rollover parsing, investment transfer or interest accounting changes are selected.

## Cohesive chunks and ownership

1. Commit this plan before source edits; preimplementation UI design review done.
2. Ledger specialist owns comparison DTO/service, closure eligibility/date facts,
   core history/position integration, preserving schema 48 migration and core tests.
   Expand closure CHECKs and add typed zero-reference facts, retaining every 47 row
   and digest. Freeze historical 47 DDL so forward migrations stay exact. Reuse
   lifecycle effective date only as the explicitly labelled known-by status date
   for unknown actual closure; DTO actual date remains None. No compatibility
   fallback, database reset or live-profile mutation.
3. Desktop specialist owns comparison GUI, Accounts selection/navigation and its
   tests; root owns existing-zero closure GUI/Overview wording, its tests, docs and
   integration. Shared files have one writer. Specialists do not delegate/commit
   or revert other edits. Use the published frozen DTO/API before dependent edits.
4. Independently review financial/date/evidence/persistence guarantees. Inspect
   integrated native UI and have a fresh reviewer discover comparison, both chart
   modes and zero closure from screenshots. Resolve findings before closeout.
5. Commit logical chunks gated by focused tests, with all writers/tests/apps stopped
   for hooks. Stop after these workflows for owner review; later items stay pending.

## Verification

Synthetic/disposable profiles with all settings/catalog/keyring scopes isolated.
Measure cold/warm four-account reads and query/original-decode counts. Check one
revision, cancellation, fair point limits, aliases, unavailable members, scope and
unknowns; compare source values exactly to the existing single-account reads.

Native interaction: Ctrl/Shift and compact picker, filtering, one/many transitions,
drilldown/back and exact date window, overlay/stack switching after zoom, stacked
pan/zoom from nonfirst plot, source evidence/keyboard, repeat/cancel/shutdown.
Zero closure: reported zero/date unchanged, no search invoked, no new value/journal,
known/approximate/unknown actual dates, source/reference invalidation, component
qualifications, stale confirmation, exact retry/correction/reopening, current and
historical status, protected generic tracking boundary, migration47 preservation
and rollback/restore/audit. Keep raw native exits, screenshots and tested limits.

## Result

Plan committed as 349d46a before source edits. Comparison uses one immutable batch
snapshot for both renderings; selected IDs and full date context survive filtering,
refresh, single-account drilldown/back and mode changes. Per-account mutation
actions are disabled in comparison. Existing-zero closure bypasses search, requires
owner closure confirmation and actual-date basis, and reuses the zero's typed proof.
Schema 48 preserves all 47 rows/digests; actual unknown closure is None and the raw
lifecycle date is explicitly status known by the review date. Overview, anchor
history and Activity preserve this distinction.

## Verification to date

Windows x64, locked Python 3.13.15, Qt 6.11.2 and PyQtGraph 0.14.0; synthetic profiles,
isolated preferences/catalog/keyring scopes, normal GC and native lifetime checks.

- Core specialist: 140 broad checks passed in 67.98s; final zero/comparison and complete
  forward-schema checks: 67 passed in 29.61s; final targeted 12 passed in 8.28s and guided
  Activity route check passed in 1.93s. Raw exits 0.
- Independent integrity: selected 26 checks passed in 18.65s; final phase 15 passed in
  9.52s, raw 0. Negative probes verify 12-account fair 3,333 budgets (39,996 total),
  canonical alias rejection and zero-proof audit enforcement. One finding fixed:
  actual reopening had erased earlier unknown closure-date qualification. Active
  closed phases now retain their bounded unknown interval while current status
  correctly shows open after reopening. No unresolved financial findings.
- Root native integrated zero/ordinary closure/comparison/workspace/anchor modules:
  **52 passed in 39.15s, raw 0**. Artifacts `scratch/comparison-zero-integrated-native`.
  Zero tests prove no search invocation, no new dated value/journal, supported
  observation date unchanged, unknown/known correction and stale proof refusal.
- Desktop comparison native 22 passed in 17.39s; final 8 passed in 5.45s after layout
  and cutoff-label polish, raw 0. Actual wheel input on a nonfirst stacked panel
  synchronizes every X axis; normal GUI-thread plot deletion verified. Existing
  browser/source 18 passed in 15.43s. Artifacts `scratch/comparison-native-final2`
  and `scratch/comparison-native-cutoff-final`. Known Windows COM diagnostic
  0x8001010d printed; successful native runs exited 0, without suppressed GC/assertions.
- Representative four-account read: 44 points, 78 SELECTs, no original reads; cold
  16.2ms and warm 1.9ms on the isolated synthetic profile. Mode switching and
  panning are presentation-only and do not reread SQL/originals.
- Independent native screenshot review at 900x700 and 1280x800 confirms readable
  palette/legend/scopes, per-panel coverage captions, compact overlay calendar
  visibility and pale selection. Empty zero-history table and obsolete link
  instructions removed. Historical-cutoff text now uses two lines anchored inside
  the visible band, hides if space is insufficient, and retains a constant
  data-through qualification. Native zoom and both presentation modes checked.
  Independent design recheck confirms the cutoff label is fully visible and clear
  of Today; no remaining visual finding in the inspected screenshot.
- Fresh reviewer selected the stock synthetic workspace but could not interact:
  CUA returned a black 1024x768 image, coordinate input geometry unavailable, and
  failed to activate captured window. No tasks attempted; no usability acceptance
  inferred. Owner asked to restore awake/unlocked visible desktop; response pending.
  Normal close returned false. After verifying the exact owned idle synthetic PID,
  executable and isolated profile arguments, it was force-stopped. Its raw exit
  4294967295 reflects that forced teardown, not successful native shutdown. The
  fresh walkthrough remains unverified; scripted native checks above do not replace it.

No live-profile migration, identity continuity, grouped investment transfer, interest
settlement or saved named group implemented. Owner review follows the completed phase.

Logical commits: plan `349d46a`; core/schema `5c17ab3`; comparison UI `e18ef7e`.
Zero-closure UI and lasting documentation are committed together after their focused
and integrated checks above. All commit hooks run with writers, tests and apps stopped.

## December 8 follow-up plan

Owner has exercised comparison and zero closure, requests these refinements, and
confirms ParseTrail is closed and the desktop ready. Overlay coverage shading will
show only intervals where none of the selected accounts has coverage; stacked
charts retain their own coverage. Selection and chart focus must not alter overlay
coverage. Unavailable/uncertain coverage stays qualified rather than asserting
coverage. Tests cover disjoint, overlapping and fully uncovered intervals.

Financial closures receive provenance-bearing chart events and vertical labels
aligned with their dotted event line, shared with tangible ownership endings.
Known/approximate actual dates remain distinguished. If actual closure date is
unknown, a status-known-by marker must say so explicitly and must not imply an
actual closure date or invent a balance cutoff. Corrections and reopenings must
retain truthful history. No schema change is planned.

Desktop owns chart presentation/tests, ledger owns financial history event facts
and core tests, root owns integration/docs. Use synthetic isolated profiles, focused
tests, native screenshots and independent review. After source freezes, retry the
uncoached stock-client comparison and zero-closure discovery on the now-ready
desktop. Record actual interaction and normal process shutdown separately from
scripted Qt checks. All later identity, rollover and settlement work stays deferred.

Follow-up implementation: overlay intersects merged/clipped uncovered intervals
and no longer follows focused-row coverage. An unavailable member suppresses that
universal gap claim and gets a visible qualification. Financial and tangible ending
events share a dated, amount-free `account_ending` series. Financial facts reuse
the lifecycle read with one join for date basis; consecutive same-state corrections
replace their prior phase while actual reopenings retain earlier closed phases.
No schema, journal, source-original or balance-reconstruction changes.

Follow-up core verification: 60 isolated closure, zero-closure, workspace and
comparison checks passed in 28.48s; Ruff passed. Eleven new cases cover all date
bases/provenance, range and inspection cutoffs, protected-row parity, corrections,
reopening, generic tracking events, and all five tangible ending kinds with
effective-date correction/withdrawal. Gift received is excluded from endings.

Independent follow-up review found no actionable financial-fact issue; its isolated
closure suite passed 26 checks in 16.10s. It found two UI issues before discovery:
literal braces in account/event names were interpreted by PyQtGraph formatting,
and comparison closure evidence hit a single-selection guard. Both are corrected:
captions retain literal braces, and evidence routes validate/drill into the
referenced account while preserving Back to comparison context. The independent
recheck passed 3 targeted offscreen cases in 4.08s with no further narrow finding.

Final follow-up native comparison/chart/workspace regression: **62 passed in
23.87s, raw exit 0**, with normal GC/assertions and the previously recorded COM
startup diagnostic. Ruff check/format passed for all five GUI/test files. Native
artifacts: `scratch/comparison-ending-verified`. Independent screenshot review at
900x700 and 1280x800 found no blocking visual issue: rotated ending captions,
same-date columns, right-edge zoom, unknown actual-date wording and stacked axes
are readable. Dense nearby-date collisions and other scaling remain untested.

Fresh-discovery retry: first isolated stock launch exited 2 (`catalog_cache_shape`)
because a private generated catalog directory was inaccessible to the interactive
user. Regenerated the synthetic fixture in that same interactive context, without
changing permissions or application code, then launched stock `pythonw -m
parsetrail` with every profile/settings/catalog/keyring scope isolated. Source and
tests frozen throughout the walkthrough. No live profile involved.

Additional read-only geometry review identified a near-Today label collision:
on a multi-year range, yesterday and Today occupy nearly the same screen column.
The existing exact-same-date reservation is insufficient. After the stock app
closes, reserve label space by viewport distance and recheck zoom/resize at both
sizes, without changing event dates or rereading data.

December 8 stock discovery now has working screenshots and input. The unfamiliar
reviewer discovered overlay/stacked comparison, identified Practice loan D as last
reaching zero (2026-11-01), verified locked date ticks, and returned from history
with comparison context retained. It found the supported-zero path and unknown
actual-date choice without coaching. Material finding: Show zero reference opens
the document behind the application-modal closure dialog; raising does not expose
it until cancelling closure. A separate desktop specialist owns navigation/lifetime
correction and focused regressions after the stock app closes. This usability
outcome remains incomplete until rechecked.

The first December 8 walkthrough completed both tasks without coaching at native
1052x732 and 1920x1032. Saved closure retains actual date Unknown, status known by
2026-12-08, and existing statement zero dated 2026-02-28. Reviewer inspected saved
history and the qualified chart marker, then closed normally: raw exit 0. Read-only
post-walkthrough audit passed; journal entries/postings/allocations and dated values
match the baseline exactly. The native viewer-behind-modal finding remains open
for correction/retest. Minor repeated unknown wording is being shortened.

Other discovery observations: wheel input over stacked plots zooms (consistent
with chart controls); the reviewer recovered using Fit charts and the page
scrollbar. Long stacks require scrolling, with only the first panel visible in the
smaller viewport. The synthetic statement's printed product name differs from its
saved nickname; this is a fixture qualification, not an inferred identity claim.
No owner comprehension or acceptance is inferred from agent discovery.

The modal-original correction retains profile-session QObject ownership. A queued,
parent-owned timer refreshes native transient ancestry using hide/show when that
ancestry changes, then foregrounds only newly requested/reused windows. It avoids
PDF callback reentrancy and unrelated activation. Independent review found no
actionable lifetime issue; selected offscreen reuse/profile-switch/late-chooser
checks passed 10 cases in 2.23s, while the implementation's full offscreen original
navigation module passed 50 cases. Native verification is explicitly checking
Win32 ownership/hit testing, repeated modal reuse and process shutdown.

Final follow-up chart/closure integration: **77 native checks passed in 37.59s,
raw exit 0**, including zero/ordinary closure modules and overview wording.
Screen-pixel caption layout now runs on owner-bound range/resize callbacks and
keeps Today, yesterday and nearby endings distinct without moving any dates.
Eight-year and 14-day ranges, resize, both modes and both sizes verified; native
artifacts `scratch/comparison-today-final`. An intermediate offscreen closure run
exposed an unlabeled zero-guide attribute assumption in the new helper; fixed
with guarded label access before the final combined pass. Primary inspected the
final 900px single and comparison images and found no label overlap.

Original navigation verification: **103 combined offscreen checks passed in
16.04s**; strengthened native subprocess passed in 1.27s, **raw exit 0**. Native
GW_OWNER and WindowFromPoint checks verify actual owner and hit target rather than
Qt widget-only event delivery. Three modal execution/cancel/delete/reuse cycles
preserve draft and the same independent PDF viewer; native owner detaches after
origin destruction; PDF close/reopen and manager cleanup pass. Artifacts
`scratch/modal-original-verified`. Independent settled-code review found no
actionable lifetime/timing issue. Stock-client finding retest follows separately.

Final stock-client targeted recheck passed at approximately 1913x1041. The original
opens above the still-open closure draft and accepts native input. An unsaved
Approximate date, selected date and distinctive reason survive viewer open/close
unchanged. After cancelling closure with the viewer open, the profile-owned viewer
remains independently usable. Duplicate unknown wording is removed; the chart
still says Closed by 2026-12-08 with actual date unknown. No draft was saved.
Viewer and workspace closed normally, raw exit 0, with no remaining pythonw windows.
Final read-only audit again passed and protected financial rows match the baseline.
This targeted regression is separate from the earlier uncoached discovery and
does not establish owner acceptance or macOS behavior. No unresolved usability
finding remains within these tested journeys. Other native scaling/platforms and
very dense ending histories remain untested.

December 8 commits: plan `a551f3c`, ending facts `4925f44`, chart/coverage/navigation
`4098397`, modal original access `731ed5b`. Focused/native checks gated their logical
hunks, with all writers, tests and source clients stopped for commit hooks. No live
database migration or mutation was needed. The owner can review these refinements
before any deferred identity, provider-continuity, rollover or settlement work.

## Coverage presentation correction

Owner reports that the cutoff caption clips/obscures Today and that Wells Fargo
loan history is hatched individually but solid gray in comparison. ParseTrail
closed confirmation received before editing. Root cause: comparison includes
`uncertain_coverage` in its generic gap set, merging bounded statement history
with genuinely uncovered dates.

Remove the on-plot cutoff captions from both views; retain the subtle cutoff band
and persistent inspected-date qualification. Preserve separate gray gap and
diagonal uncertain-history treatments in stacked charts. In Overlay, gray requires
all accounts to have an ordinary gap. Hatched regions require every account to
lack established coverage but at least one to have uncertain recorded history.
Any established coverage removes both aggregate gap treatments. Unavailable
history keeps the existing explicit refusal to assert shared gaps. Do not change
source period facts, infer full statement boundaries, read original blobs or add
queries during rendering.

Desktop owns both renderers and their focused tests; root owns docs/integration.
Verify synthetic parsed Wells Fargo loan documents against single/stacked/overlay
region bounds and brush patterns, including leading/trailing gaps and coverage
from another account. Inspect native 900x700 and 1280x800 results and raw process
completion. Use proportionate independent review; this is a presentation correction
to the already-discovered journey, not a new workflow or schema change.

Correction completed: both on-plot cutoff captions/state/positioning code are
removed; cutoff bands and adjacent inspection-date qualifications remain. Stacked
charts now match the single chart's solid gray gaps and blue-gray diagonal history
pattern. Overlay intersects true gaps separately from combined unestablished
ranges, subtracting the shared gaps to obtain the hatched regions. Summary rows
and captions preserve the uncertainty qualification. No core, schema, original or
query behavior changed.

Verification: actual synthetic Wells Fargo PDFs and an explicitly bounded OCCU
March statement are parsed/imported/bound before real snapshots are rendered.
Tests compare exact regions, RGBA and brush styles in single/stacked/overlay views,
including leading/trailing gaps and clearing both aggregate treatments during the
OCCU period. Null loan period starts remain null and no journals are created.
Independent review passed 8 focused cases in 5.23s plus 10,000 deterministic range
checks against integer-day set arithmetic; no actionable findings remain.

Final Windows native chart/comparison/workspace/closure/zero suite: **80 passed in
40.49s, raw exit 0**; changed-file Ruff and diff checks pass. The previously recorded
COM startup diagnostic persists without suppressed GC/assertions. Native images
at 900x700 and 1280x800 are under `scratch/comparison-wells-coverage-final`.
Primary inspected the 900px overlay/stacked images: pattern, gray tails, clear
March coverage and unobscured Today are visible. This targeted visual/functional
regression supplements the prior fresh discovery; no new owner/platform acceptance
is inferred. All test apps and writers stopped before commit hooks.

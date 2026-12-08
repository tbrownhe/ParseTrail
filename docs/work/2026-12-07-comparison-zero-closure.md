# Account comparison and existing-zero closure

Date: 2026-12-07. Owner authorizes implementation through these two workflows,
then owner review before identity continuity, grouped investment transfers or
interest/payoff settlement work. ParseTrail is closed. Initial checkout is clean.
Implementation: implemented; fresh discovery pending platform recovery.
Automated verification: core/schema and combined native checks pass.
Independent verification: integrity and design review pass with the findings below;
fresh stock-client discovery blocked by black native screenshots/activation.
Owner acceptance: pending. Live-profile migration/activation: not performed.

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

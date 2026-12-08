# Account comparison and existing-zero closure

Date: 2026-12-07. Owner authorizes implementation through these two workflows,
then owner review before identity continuity, grouped investment transfers or
interest/payoff settlement work. ParseTrail is closed. Initial checkout is clean.
Implementation: planned. Automated/native/independent verification: pending.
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
   core history/position integration, preserving schema48 migration and core tests.
   Expand closure CHECKs and add typed zero-reference facts, retaining every47 row
   and digest. Freeze historical47 DDL so forward migrations stay exact. Reuse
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

Implementation and verification pending. Owner review follows the completed phase.

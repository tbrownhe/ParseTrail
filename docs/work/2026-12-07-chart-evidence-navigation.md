# Open chart evidence directly

Date: 2026-12-07. Scope: chart presentation and existing Accounts Documents route.
Authorization: owner requests an unlabelled zero baseline, CCW90 Today label and
right-click evidence navigation from dots. Main client verified closed by process
inventory; prior closure authorization remains applicable. No profile writes.
Implementation: complete.
Automated verification: 82 relevant checks pass offscreen; native regression and
eight direct navigation checks pass after correcting test event geometry.
Design verification: preimplementation review and native 900/1280 screenshots pass.
Independent verification: implementation review, four focused checks and final
visual recheck pass; screenshot-led direct-chart discovery completed with the
qualification recorded below.
Owner acceptance: pending.
Release authorization: not applicable.

## Journey and decisions

Right-click an actual visible chart marker to see its exact date/amount/basis and
open its supporting document in Accounts > Documents with the original preview
visible. Preserve the selected account, chart range and exact-table alternative.
Reveal a source hidden by the browser's text filter; never silently show a different
document. Coincident markers or multiple originals offer clearly distinguished
choices using existing document titles. No arbitrary nearest-neighbor match from
background, guide or step-line clicks. Manual entered values have an explicit saved
value/history action rather than a fabricated document link.

Hit testing uses rendered marker sizes/device pixels and immutable point metadata.
No new SQL or evidence decoding is needed for menu construction. Reuse the current
inventory for document labels and the existing asynchronous original preview.
Reject stale popup actions after snapshot/profile/account/filter changes. Popup,
timer and graphics lifetimes remain GUI-owned and bounded.

Keep the black zero guide with no text; rotate Today counterclockwise beside the
upper green line, label fully inside the plot. No new legend or financial changes.
Root owns GUI integration/tests/docs. Design reviewer critiques actual native
results; a fresh reviewer attempts evidence discovery without implementation
coaching. Use isolated synthetic profiles/catalog/preferences and screenshots;
no live-profile mutation, schema or original-document edits.

## Verification

Focused actual click/context-menu tests: source dot, overlapping markers, manual
value, hidden series/background, filter reveal, failed source lookup, stale menu,
resize/zoom and parent shutdown. Native account-to-document preview at 900/1280,
rotated Today without clipping and preserved black zero guide. Fresh screenshot/
live discovery remains distinct from scripted tests and owner acceptance.

Windows x64, locked Python 3.13.15 / Qt 6.11.2 / PyQtGraph 0.14.0. All development
used synthetic profiles with isolated preferences/catalog and null keyring;
normal GC and native lifetime assertions remain enabled.

- Chart, source-balance UI, account workspace, account Documents browser,
  StatementBrowser and new evidence navigation modules: **82 passed in 41.02s**
  offscreen, raw exit 0. Final changed navigation tests: **8 passed in 4.60s**.
- Native combined run after implementation: **77 passed**, five standalone
  click tests exposed test geometry rounding a half-clipped marker center 0.2px
  outside the ViewBox. The helper now clicks its visible half one pixel inward;
  the production visible-marker guard remains unchanged. A nested submenu hover
  timeout was corrected to an explicit click. Final new native module:
  **8 passed in 5.55s**, raw exit 0. All 82 distinct selected checks have native
  passing evidence across these runs. The initial pre-review run passed 79 checks.
  Known Windows COM diagnostic 0x8001010d printed; successful final runs exited 0
  through shutdown, with no suppressed assertions/GC.
- Native screenshots at 900×700 and 1280×800, including popup actions and retained
  PDF preview: `scratch/chart-evidence-native-final3`. Independently inspected
  compact zero/Today guides and the final visible right-click caption. Final
  caption screenshots also retained in `scratch/chart-evidence-native-final2`.
- Independent implementation review reproduced and verified the three fixes
  below; **4 focused checks passed in 3.49s**, raw exit 0. No unresolved findings.
- Fresh reviewer used the stock pythonw client and CUA at 1052×733. First, a broad
  goal led them through the existing exact table into the original viewer. A
  follow-up narrowed the goal to the plotted observation, without gesture hints
  or implementation access: after an ineffective left click, they discovered the
  dot context menu, selected the named Jan31 statement and read its $195 ending
  balance in embedded Accounts Documents. Overview preserved account, cutoff and
  chart position. This is screenshot-led agent discovery, qualified by the
  preceding table attempt and narrowed follow-up, not wholly fresh direct-route
  discovery or owner acceptance. A concise visible right-click cue was added to
  resolve the observed discoverability friction; final independent visual recheck
  passed. Existing table scroll/detail density is outside this point shortcut.
- The old `@oai/sky` helper pipe was unavailable; the enabled documented CUA
  surface worked. Both synthetic stock-client sessions closed normally with raw
  exit 0. Protected financial/source rows compare exactly to the pre-walkthrough
  baseline. No live profile or Originals were opened or modified.
- Changed-file Ruff check/format and Git whitespace checks pass. Other platforms,
  alternative native scaling and owner normal-use acceptance remain untested.

## Result and remaining work

The reusable chart carries immutable point references on rendered markers. Its
context menu uses current inventory titles and opens the selected source through
the existing Accounts Documents browser and asynchronous original preview.
Missing/unavailable sources are explicit. No new SQL or source decoding occurs
when constructing the menu. Exact values and table/keyboard navigation remain.

Independent review reproduced and resolved three edge cases: QMenu.clear does
not destroy overlap submenu children, clipped markers remain hit-testable in axis
margins, and queued actions need immediate invalidation at owner scope/lifecycle
boundaries. Submenus now explicitly dispose on the GUI thread; hit tests are
restricted to the ViewBox; account/range/profile/tab/shutdown changes cancel stale
navigation. Deferred dispatch lets the native popup finish hiding before preview.

The black zero baseline remains without a label; Today is vertical CCW90 beside
the upper green line. No legend, financial semantics, schema or profile changes.
Implementation and agent verification are complete. Owner acceptance remains
separate; no further implementation work remains in this task.

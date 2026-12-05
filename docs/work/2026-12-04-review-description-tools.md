# Review description tools and visible activity

Date: 2026-12-04. Scope: approved review items 1–3 only; ML remains outside this
task. Use the owner's Airbnb screenshot to reproduce booking/contact/reference
variation with synthetic identifiers. No financial policy, schema or live-profile
mutation is planned. Stop the source-running owner app before runtime edits.

Implementation: complete (`35cf42e`), verified December 5. Design: UI/UX criteria
established and final native review passed. Fresh interactive discovery is blocked
by unavailable Computer Use infrastructure, as qualified below.
Owner acceptance, other platforms and release remain separate.

## Journey and decisions

1. Copy full original descriptions from the clicked/focused transaction through
   its context menu. Capture before opening the menu, preserve selected IDs, use
   no database read and offer the same action through keyboard context menus.
   Group variants may be copied as distinct original lines. Never substitute a
   truncated cell, normalized description, account nickname or another selection.
2. Provide a stable inline indeterminate activity strip for loading, grouping,
   staging/checking, saving and saved-then-refresh phases. It must actually paint
   and animate during long work. Preserve visible rows/staged choices, read/group
   cancellation, confirmed-write completion and uncertain-outcome reconciliation.
   Do not invent percentages or use reentrant processEvents as a workaround.
3. Matching options contain at most three controls: seven-step Match breadth,
   Ignore recognized booking/reference codes (on), and Match merchant wording
   variants (conservative/off). Preserve the current Standard default. Normalize
   supported phone formatting/contact wrappers without another control. Retain
   ignored text and explanations in Group details. Arbitrary numbers, account/card
   endings, product identifiers and financial qualifiers remain protected.

Apply options to a frozen scope off the GUI thread; do not refit on search/sort.
Regrouping preserves explicit selected transaction IDs and cannot select newly
joined or hidden members. Suggested wording groups remain distinct from payees,
categories and financial authority. All resource/cancellation fallbacks retain
every row and state their limit.

## Ownership and checks

Root owns shared menu/GUI/worker adapter, settings integration, UI tests and docs.
The core specialist exclusively owns description_clustering.py and its tests.
UI/UX owns read-only design/native rechecks; fresh acceptance inspects the native
journey without navigation coaching. No recursive specialists or independent
commits. Use isolated settings/catalog and synthetic or authorized disposable
profiles; no owner-data writes or root .env access.

Focused checks cover Airbnb-like variants and adversarial numeric/financial
qualifiers, options/selection persistence, cancellation and stale results,
clicked-row/full-text clipboard capture, phased busy states and responsiveness.
Inspect actual native 900x672/1280x800 layouts, long text, keyboard operation,
repeated workflows and process/native cleanup. Measure representative grouping
and large-stage costs before choosing additional batching/off-thread work.
Commit cohesive hunks gated by focused checks.

## Result and remaining work

Core normalizes only complete supported Airbnb booking descriptors, including
HM/TA tokens, recognized phone/domain/state wrappers and bounded suffix references.
Originals and ignored-detail explanations remain available. General unknown
numbers, card/product identity and financial qualifiers remain protected; widest
matching additionally protects complete processor/recipient identity. Seven
breadths and two booleans are frozen data-only worker inputs, all validated before
thread handoff. Current settings retain Standard and conservative merchant defaults.

Copy actions capture clicked/focused full original text before the menu opens;
group variants copy as distinct lines. Both profile and ordinary statement review
use the shared action. A fixed-height indeterminate strip uses real request and
grouping lifetimes and distinguishes checking, saving and saved-then-refresh.
Reads/grouping can cancel; confirmed writes retain existing atomic/outcome guards.
No schema, source evidence or financial policy changes were made.

- 102 core clustering checks pass; 2,500 synthetic booking variants form one group
  with one normalized variant, no fallback (0.966s cold / 0.033s warm in the measured
  process). Earlier 5.177s cold baseline used a different import/cache state and is
  not a comparable speedup claim. Warm four-format baseline failed to group.
- A measured 2,000-row staging batch took 0.0101s, selection 0.0456s. A 3,000-row
  attempt correctly refused the existing 2,000-row review-set limit. No asynchronous
  staging machinery was added for this fast path; actual longer workers are visible.
- 171 clustering/controller/navigation/new UI checks passed (16.09s), and 29
  existing global/ordinary/package regressions passed (27.99s).
- 60 native Windows combined copy/options/grouping/PDF/lifetime checks passed
  (15.80s), raw exit 0. Final wider options, named accessible breadth and integrated
  900/1050/1280 workspace/save checks passed 12 native cases (11.64s), raw exit 0.
- Real actor-backed held-operation tests verify checking, saving and saved-refresh
  phases, GUI heartbeat, exact one-row posting and no optimistic saved outcome.
  Group cancellation retains exact rows and waits for producer completion.
- Independent integrity ran 162 checks and found a malformed-config worker-boundary
  gap (a QObject could occupy a limit field). All positive-exact-integer limits and
  option types are now checked before queueing; independent targeted recheck passed.
- UI/UX inspected native 900/1280 grouping and operation states: explicit 1-of-4
  selection remains, originals remain visible, and no significant layout finding.
  Options were widened to 520px and the slider announces its named breadth.

Two test-harness failures were corrected rather than suppressed: popup test owners
now explicitly drain/close/dispose on the GUI thread after native menu events; a
held worker test always completes its Future/releases its gate, including assertion
failure. The latter exposed a cancellation label updated before cancellation state
was set; the final strip refresh now reflects that state. Subsequent combined/native
raw exits are 0. Native pytest still records the previously documented Windows COM
0x8001010d input-synchronous diagnostic; this is not a diagnostic-free claim.

Independent final inspection accepted the 520px dialog and accessible named
breadth at both native sizes, with no significant remaining visual finding.
The captured keyboard Copy description menu passed an additional native test
(0.83s), raw exit 0; actual clicked text/selection assertions still pass.

Fresh discovery was attempted through normal stock pythonw on a 505-row synthetic
profile with explicit isolated settings, UI state, Originals and catalog. Initial
fixture setup exposed a sandbox-owned private temporary catalog directory that
the interactive user could not read; preparing the fixture in the normal user
context resolved startup without changing ACLs, application policy or installed
trust. The resulting app started with empty stderr.

The fresh reviewer could not observe any window: @oai/sky reported native pipe
unavailable (system cannot find the file, os error 2), including prescribed retry
and kernel reset/reinitialization. No UI, clipboard, settings or draft actions
occurred. The untouched synthetic app was stopped by scoped CLI cleanup because
the helper could not close it, raw exit 4294967295; this is not a normal-shutdown
pass. A full reopened audit verified every synthetic database record unchanged.
No owner profile or settings were accessed or changed. Fresh interactive task
completion remains unverified; no owner unlock/acceptance is inferred.

The unfamiliar reviewer separately inspected only actual native screenshots,
without implementation/source/work-record knowledge. They understood the 1-of-4
selection, three matching controls, copy-menu action and distinct save/read phases.
They could not verify clipboard content, animation or task discovery from static
images. Their one ambiguity was the legacy empty-set footer saying not saved
beside a verified Saved message. The footer now says empty/no unsaved changes,
and busy staging guidance names the actual saving or saved-refresh phase.
The final static recheck found that distinction clear. This remains comprehension
evidence, not interactive task completion or human acceptance.

After that final wording fix, all 26 native general-review/new-feature checks
passed (19.22s), raw exit 0. Meaningful assertions still cover captured full-text
clipboard values, explicit selection preservation, actual worker heartbeat and
atomic one-row save followed by a held refresh. Changed-file Ruff/format and 287
existing local-documentation link checks pass. The selected TODO entry is cleared;
ML work remains outside this task.

The implemented outcome is complete and agent functional/visual verified; fresh
interactive discovery remains unavailable with the stated impact. Owner acceptance,
other platforms/full assistive-technology verification and release remain separate.
Raw logs/screenshots stay in ignored scratch/review-description-*.

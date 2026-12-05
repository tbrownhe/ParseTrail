# Review description tools and visible activity

Date: 2026-12-04. Scope: approved review items 1–3 only; ML remains outside this
task. Use the owner's Airbnb screenshot to reproduce booking/contact/reference
variation with synthetic identifiers. No financial policy, schema or live-profile
mutation is planned. Stop the source-running owner app before runtime edits.

Implementation/verification: planned. Design: UI/UX criteria established below.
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

Implementation and verification pending.

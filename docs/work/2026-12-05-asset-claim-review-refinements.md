# Asset claim review: dated values, explicit choice and contextual receipt search

Date: 2026-12-05. Branch: `feature/client-financial-insights`.
Scope: owner's three follow-up observations after the initial asset workflow.
Implementation: planned; commit this record before runtime edits.
Design verification: independent code-level UI/UX review completed; native result pending.
Independent integrity: implementation review pending.
Owner acceptance: initial owner feedback selects these refinements, not final acceptance.
Live-profile migration/release: not performed or authorized by this task.

## Outcome and decisions

1. Show each selected asset's estimated value **at its selected sale/loss date**,
   using the last eligible independent valuation and its exact signed annual-rate
   projection. Rename the column accordingly. Update on per-asset date changes;
   retain base date/value/rate in details. Missing value/rate remains Unknown, never
   cost or zero. Editing a saved loss must inspect its pre-disposition value without
   changing net-worth ownership cutoffs or subtracting an arbitrary day.
2. Require an explicit **Is there an insurance claim? Yes / No** before Review changes
   for theft/total loss. Neither starts selected. Direct tab/button navigation routes
   to the missing choice with clear guidance. No is valid uninsured completion.
   Existing insurance receipts or metadata conflicting with No must remain visible
   and block confirmation, not be silently removed. Gift and sale have no claim choice.
3. Find bank receipts in a visible date/account/description scope, ranked using date
   and amount context. Default reference date is the authored event date, explicitly
   labeled; no claim-filing date is invented. Default window is reference date ±90
   days and is editable/expandable. The owner's September 9, 2025 event and exact
   October 7 payout are the synthetic regression shape (28-day difference).

Default comparison amount comes from agreed compensation, or its clearly labeled
remaining amount after already linked payments when positive. It is editable and
is a ranking reference, not new evidence. Missing agreement leaves amount Unknown
and ranks by date. Suggested order prioritizes exact amount within the selected
window, then comparable amount/date proximity on an insurance-appropriate timescale.
Offer Suggested / Closest date / Closest amount with visible amount/date differences.
Reuse MOHELA's complete-scope preparation and exact rational cost primitives where
appropriate, not its seven-day scoring weights unchanged.

Scope filtering and ordering must precede display limiting. The old newest-600
sample cannot define this search. Return total/count/limit qualifications; page or
explicitly refuse an oversized scope while retaining rows and an actionable refine
route. Never silently omit the known exact match. Every refresh clears selection;
linking always requires an explicit chosen source and current write-time proof.

Strong matching bank rows already assigned elsewhere remain discoverable with
availability/reason and a safe existing-review handoff; unavailable rows cannot link.
This does not add a new cross-workflow correction or weaken source/clearing capacity.
Exact identity validation remains independent of presentation search windows.

## Persistence and ownership

Persist the explicit claim answer in an additive normalized schema44 assertion,
`AssetEventClaimChoices`, linked to the event revision. Preserve every existing
schema43 row/journal/hash; an absent historical assertion is unanswered, not No.
Existing saved financial decisions remain saved. Reopening/reviewing an unanswered
loss asks for the choice, while withdrawal remains supported without inventing an
answer. New/corrected loss confirmation enforces the choice in the headless service,
not only widgets. Claim existence remains separate from open/settled/disputed state.

Use one new dated work record for this follow-up; the completed initial record stays
evidence. Root owns docs and workbook serialization. Ledger specialist owns core
types/services/search/projection/schema/migration/command integration and focused
headless tests. Desktop specialist owns GUI and GUI tests. UI/UX owns design review;
integrity independently checks migration, unknowns, ranking and financial authority.
No recursive delegation or specialist commits; one writer per file.

The owner closed the source-running app and authorized continuation before edits.
Use synthetic profiles and explicitly isolated settings/catalog. No private profile
or originals are needed for this case; no live mutation, reset, runtime copy, parser
change, attachment feature, service or website work is included.

## Cohesive implementation chunks and gates

### C1 — Dated value inspection and durable claim choice

Factor/share the existing exact Decimal rate projection. Add a bulk
`asset_disposition_values` inspection at explicit per-asset dates, bypassing only
the current holding cutoff for this view. Withdrawn/superseded gift values and
missing-rate rules remain authoritative; routine net worth stays unchanged.

Add schema44 and explicit choice request/event facts with old43 preservation and
unknown history. Claim decision must participate in new confirmation/history proof
without rewriting prior hashes. No rejects incompatible receipts/claim metadata;
it does not silently withdraw or recategorize money. Gift/sale are unaffected.

Gate: appreciate/depreciate/flat/unknown/as-of-before-point; same-day pre-loss
inspection and saved-loss editing; net-worth cutoff parity; exact bool validation;
unanswered/Yes/No/new/corrected/withdrawn histories; current43 fixture migration,
rollback, admission, audit/reopen/backup and exact prior-row preservation.

### C2 — Complete contextual bank search

Add typed scope/result models and `search_asset_receipts`, backed by set-based SQL
scope and exact ranking. Separate discoverability from eligibility. Show ownership
and blockers without granting posting authority. Reuse/refactor small MOHELA
comparison helpers rather than copy its entire loan-resolution workflow. Keep
bounded work/cancellation, result count/paging and explicit search limits.

Gate: September 9 → October 7 exact amount ranks first despite closer wrong amounts;
more than 600 newer rows cannot hide it; amount/date ties deterministic; scope
expansion, description/account filters, missing target, multiple payout remainder,
blocked/owned exact match visibility, broad/narrow parity and no implicit selection.
Measure populated cold/warm reads/query counts and zero original-BLOB reads. Confirm
selected sources still get fresh ownership/amount/date validation regardless of
presentation scope. Preserve old loan picker behavior and MOHELA ranking regressions.

### C3 — Guided desktop integration and verification

Use projected per-asset date values and clear base details. Require the claim answer
through every tab/button path and retain staged choices if prerequisites are missing.
The receipt picker carries event/reference date and agreed/remaining amount, clearly
states order, and allows scope expansion. Include concise availability and difference
columns; inspect the selected original/owning review through existing source tools.

Gate: actual native 900/1280 layouts, unknowns, unanswered/No/Yes/conflicts, saved
legacy editing, per-date live value updates, exact 28-day payout discovery, disabled
owned matches, selection reset, cancellation/stale results, explicit correction
effects and native cleanup/raw exit. Fresh UI-focused screenshot discovery after
integration, without a control walkthrough; fix significant findings before closeout.

Commit logical chunks after focused checks. Update current ledger/store/getting-started
contracts and roadmap/TODO status. Record automated checks, independent review,
actual native discovery, owner acceptance and release separately.

## Result and verification

Read-only investigation confirmed the editor loaded today's values, normal value
reads suppress a saved disposition at its cutoff, and the picker used newest-first
sampling before eligibility. MOHELA design review confirmed its date weight needs
different tuning for insurance. No runtime/profile changes made in the planning phase.
Implementation and actual verification will be recorded here through closeout.

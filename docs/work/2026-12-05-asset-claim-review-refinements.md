# Asset claim review: dated values, explicit choice and contextual receipt search

Date: 2026-12-05. Branch: `feature/client-financial-insights`.
Scope: owner's three follow-up observations after the initial asset workflow.
Implementation: complete; focused/integrated checks and native/fresh closeout pass.
Design verification: independent design review and actual native 900/1280 inspection pass;
fresh uncoached stock-client discovery and save/reopen pass.
Independent integrity: actual core/migration/search/GUI review and focused checks pass.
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

The core adds `asset_claim_schema.py`, schema44 migration, shared
`candidate_comparison.py` and complete contextual `asset_receipt_search.py`.
`asset_disposition_values` uses shared exact projection math. Request/event types
retain explicit claim choice; optional fifth typed proof children preserve historical
four-child digests. Frozen synthetic43 data contains earlier gift, uninsured loss
and claimed receipt, preserving every prior row/proof through migration and rollback.
New loss previews display the explicit answer as a nonposting effect; it is not
inferred from metadata absence. Withdrawal and prior saved financial facts remain valid.

The GUI uses each row's date, base details and Unknown explanations. Both Review
paths route to an unanswered required claim field. Conflicting No keeps details and
payouts until explicit clearing/removal. Legacy absence is labeled not specified.
The picker exposes date/account/description scope, editable **Compare amount**, order,
amount/day differences, availability and paging. Comparison edits explicitly leave
the agreement unchanged. Owned matches remain inspectable but cannot link. New
value-read workers reject stale dates and hold their owner until pending producers
finish on close. No compatibility widgets or cached-presentation write authority.

### Verification checkpoints

- Core's 125 focused regressions passed in 48.77 seconds: new claim/value/search/
  migration and existing event, acquisition, origination, schema and MOHELA ranking
  behavior. Latest 18 refinements passed in 7.93 seconds. Frozen43 header/DDL/data
  and all protected hashes are verified; current44 backup/reopen and failed upgrade
  rollback pass. Historical answers stay unknown; explicit reaffirmation creates
  no monetary journal.
- Root's public-service scenario plus export/report integration: 12 passed in
  5.12 seconds. With 700 newer positive rows in the window, the exact October 7
  $1,234.56 ranks first for the September 9 event, ahead of a same-day one-cent
  mismatch. Same-day saved-loss inspection gives $1,800.13 from a $2,000 September
  9, 2024 point at -10%; net worth remains zero from loss. No with an existing
  payout refuses without changing entries; owned exact match stays visible/blocked.
- Independent integrity's combined current selection passed 27 in 16.11 seconds,
  synthetic/offscreen/raw zero. Additional probes cover 802-row complete ranking,
  blocked duplicate ownership, consolidated account filters, old43 unknown history
  and withdrawal. Known liability rows are filtered before complete-search admission;
  empty scopes and Unicode casefold matching are covered. No actionable finding.
- Desktop 22 offscreen checks passed in 19.43 seconds; combined native 20 passed
  18.26 seconds/raw zero; final native refinements10 passed 12.06 seconds/raw zero.
  A final comparison/order wording native check passed in 2.78 seconds/raw zero.
  Actual screenshots at 900×672 and 1280×800 were inspected under ignored
  `scratch/asset-claim-refinements-native-closeout` and `scratch/asset-claim-compare-copy-native`.
  Known Windows COM `0x8001010d` diagnostics remained visible; processes continued
  to raw zero exits. Held value worker/date-change/close/reopen cleanup is verified.

Populated current44 measurement: 16,000 admitted source rows and 25 gift events.
Full contextual search ranks all 16,000 before its 100-row page in 0.568 seconds,
113 SQL statements, zero original-BLOB SELECTs. Event list first/warm 1.754/0.738 ms;
loss preview 1.221 ms, confirm 15.245 ms, refresh 0.837 ms. These are operations after
profile admission, not cold-disk startup. Separate 2,002-row search cold/warm
0.0674/0.0642 seconds, 42 SELECT/WITH queries; 1-versus-700 query-growth regression passes.
No original object decoding is introduced.

### Fresh native discovery and final audit

A fresh acceptance specialist used the stock source client through native Computer
Use screenshots, without reading implementation or receiving navigation coaching.
The isolated signed synthetic catalog, profile and every preferences/home scope
were prepared under ignored `scratch/claim-refinement-usability/5705fcf801`.
No private profile or original was opened. Source stayed frozen throughout.

- Discovered Accounts → Asset history → Record loss. Saved **Keepsake theft** on
  September 9, 2025, with explicit insurance **No**. An attempted Review before
  answering redirected to the red required choice, with Save disabled. Unknown
  valuation stayed unknown; review explained no monetary entry and incomplete cost.
- Saved and reopened **Touring bicycle theft**, September 9, 2025, insurance **Yes**,
  claim **Settled**, agreed $1,234.56. Linked **Home Site Claim Payment** on October 7,
  2025, for $1,234.56; summary difference $0.00. The estimate was $1,800.13 at the
  selected loss date, with $2,000 base/date and -10% rate visible. Reopening retained
  the estimate while explaining pre-disposition inspection and ended ownership.
- Suggested search showed 1–100 of 703. The intended exact payout ranked first,
  assigned exact transfer second, nearer one-cent mismatch third. Assigned receipt
  inspection explained “Posted transfer · awaiting match,” disabled linking and
  opened its existing review without changing it.
- Changed reference date, comparison amount, order, description and account scope.
  Selection cleared and linking disabled after refresh. A custom amount changed
  ranking while the agreement remained unchanged. Empty 0-of-0 results recovered
  to 1-of-1 with description “claim”; the receipt required deliberate reselection.

No significant task discovery, comprehension, completion or recovery finding.
Minor presentation observation: $1,800.13 on an anniversary can surprise someone
expecting exactly $1,800. The existing 365.2425-day annual projection is intentionally
shared with ordinary valuation; its financial correctness is checked headlessly.
The UI shows the dated base/rate and independent-estimate qualification but does not
explain that day-count convention. This did not block either journey.

Capture titles include **Checking missing-decision validation**, **Reviewing uninsured
event effects**, **Inspecting unavailable reviewed receipt**, **Reading receipt review
ownership**, **Checking comparison amount effects**, **Checking empty receipt search**,
**Reading saved event-date valuation**, and **Verifying saved claim decision and payout**.
These are native CUA captures, not committed screenshot files. Windows main window
approximately 1052×732; dialog approximately 1002×792. Fonts, tables, focus, loading,
empty states, date editing, Tab and combo navigation were inspected. Initial AX
geometry failure recovered through refreshed native screenshots/coordinate input;
brief close-animation ghosts cleared in subsequent captures. No desktop lock issue.

The synthetic stock `pythonw.exe` process closed normally, raw exit **0** after
317.214 seconds, with empty stderr. The primary independently reopened read-only:
full audit and immutable source-row preservation passed. Additional assertions
verified explicit Yes/No, settled claim, receipt date/amount consumed once, $1,800.13
saved-loss estimate, Unknown keepsake value, zero tangible net worth from loss and
the independently assigned transfer still active. Ignored artifacts include
`process-result.json` and `closeout-audit.json`.

Commits: documentation plan `73addaa`; core/migration/search `46c3968`; guided desktop
and integration `31d6d38`. Focused checks gated the implementation commits; changed
Python lint/format and commit hooks passed. Planning and current contracts are updated.

Daily profile files remain untouched. On ordinary next startup, the existing
preserving profile-upgrade path applies schema44; this task did not activate or
migrate the daily profile. Owner acceptance, full keyboard/accessibility audit,
other-platform/high-DPI/installed/offline checks and release remain separate.
No new questions or per-feature owner approval gate is introduced.

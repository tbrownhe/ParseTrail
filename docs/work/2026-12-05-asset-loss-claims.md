# Tangible asset gifts, sales, losses and insurance claims

Date: 2026-12-05. Roadmap scope: client asset accounting, review and reports.
Branch: `feature/client-financial-insights`. Components: desktop and local core only.
Authorization: owner requested this implementation plan after approving the bounded
loss/claim/payout shape, then explicitly added whole-asset sales using the same
ownership-ending machinery and optional cash-receipt links. Implementation and
daily-profile migration are not performed by this planning task. Supporting-document
attachments are explicitly deferred.
The owner also specified uninsured losses and gifted assets without payment evidence;
both belong to the finite ownership workflow, with independently authored valuations.

Implementation: planned; no runtime or schema changes.
Automated verification: documentation checks only; implementation checks below pending.
Design verification: code-level UI/UX planning review; actual UI inspection pending.
Independent review: financial/persistence planning review completed; partial-capacity
and reverse-dependency clarifications incorporated. Implementation review pending.
Owner acceptance: agreed feature scope; no implemented workflow to accept yet.
Release authorization: not authorized by this task.

## Scope and controlling decisions

Record sale, theft or total loss of existing tangible assets through one finite
disposition model. A sale ends ownership whether or not a cash receipt is linked.
Losses may have insurance compensation received in bank accounts or paid directly
to lenders. One event can cover several assets and several receipts/payouts.
Disposition, actual money and the user's insurance claim status are distinct;
ending ownership requires neither a receipt nor a claim.
Also record receiving a tangible asset as a gift, with an explicit ownership-start
date/reason and optional independent value estimate. It requires no supporting
payment. Uninsured loss is a complete ownership-ending action; a claim is optional,
not unfinished work. Neither case requires a general manual-journal capability.

Core scope:

- Whole-asset sale/theft/total loss, known recorded balance removal and a holding cutoff.
- Gift received: durable ownership start and optional dated value/annual change,
  with no purchase, payment, borrowing or inferred acquisition cost.
- Uninsured loss with no claim/payout; end its owned-value contribution even when
  there is no supported carrying balance to write off.
- Optional sale receipts, including linkage after a sale has already been recorded.
  Missing receipt/proceeds amount stays unknown; recording a sale never invents cash.
- For losses: optional insurer/reference, agreed compensation and
  Open/Settled/Disputed status. These controls do not apply to ordinary sales.
- Whole incoming bank rows and supported source-backed loan payments, including
  reuse of existing saved payments and explicit correction of wrong classifications.
- Optional attribution of actual proceeds/recovery to affected assets, with other
  compensation purposes for insurance. Unassigned amounts are valid. Asset-attributed
  recovery need not equal acquisition cost, estimated value or total compensation.
- Exact confirmation, appended correction history, account/report integration and
  visible unknowns. Existing source-original navigation remains available.
- A qualified estimated-net-worth read model and concise summary using owned tangible
  estimates once, separately from the existing journal-position reports. This is
  required for gifts and uninsured losses, not a new charts/dashboard project.

Non-goals: supporting-document uploads or a general evidence/event store; parsing,
OCR or indexing new document types; partial damage/repairs; recovered-property or
insurer-clawback workflows; partial-interest sales, barter/trade-ins, installment
contracts or buyer-direct lender settlement; replacement-purchase orchestration;
tax basis or deduction calculations; accrued sale/insurance receivables; arbitrary
manual journals; splitting one source receipt across unrelated events; foreign currency. Replacement
assets use existing acquisition/financing workflows independently. No service,
dashboard, website, parser catalog or import-format changes are planned.

Preserve the current profile with an additive Alembic migration from format 42
(next revision provisionally 43; recheck head at implementation). No reset, reimport,
compatibility layer or rewrite of existing financial decisions. Use synthetic
profiles and, if useful, authorized disposable copies. Keep live profiles and
originals read-only; daily backup/migration/activation needs its own explicit scope.
Stop any source-running owner app before runtime edits as required by README.

## Financial model and invariants

1. **Disposition is independent of receipts.** At each asset's confirmed disposition
   date, remove its exact active recorded carrying balance into a dedicated noncash
   disposition-cost account: asset-loss cost for theft/total loss, sale carrying cost
   for sale. Retain the finite purpose separately. Preserve acquisition journals and
   their provenance. Missing
   full acquisition cost remains unknown; a partial known balance is still removable.
   With no known nonzero balance, save a qualified nonposting disposition rather than
   fabricate a zero journal or assert a complete zero cost. Neither sale nor loss
   repays debt by itself. Missing sale proceeds remain unknown, never zero.
   Permit only one active whole-asset disposition per asset. A second sale/loss
   requires explicit correction; it cannot quietly restore ownership after theft.
2. **Values are estimates, not postings.** Stop positive holding/value projections at
   the disposition date while retaining all earlier values/rates. Exclude the disposed
   holding from later net worth and show it as disposed; zero held value does not
   establish a zero pre-disposition valuation. Do not also post estimated depreciation.
   Reject new incompatible post-disposition acquisitions/value assertions unless the disposition
   is explicitly corrected. Preserve later pre-existing assertions as history with
   a visible conflict, rather than silently treating the asset as owned again.
3. **Proceeds/recovery record actual money.** An incoming bank row debits the bank
   and credits dedicated sale proceeds or insurance recovery according to the event
   kind. Its source amount/date remain exact. Neither is an owned transfer nor an
   expense refund. Both are separately identified in accounting/cashflow and excluded
   from baseline earned-income totals. Linking a later receipt does not repeat the
   disposition. Sale without a receipt creates no bank movement or receivable; any
   authored sale price is metadata, distinct from accounted proceeds. A net sale
   result is unavailable until complete cost and complete proceeds scope are known.
4. **Lender payment is counted once.** A saved lender-only payment already debits
   principal and evidenced interest/fees against transfer clearing. Explicit insurer
   funding debits the complete still-unclaimed gross clearing amount and credits recovery;
   it does not post principal or interest again. An unreviewed supported loan row
   first uses the normal component proof, with payment and payer resolution confirmed
   atomically where offered together. Unsupported/missing payoff evidence stays
   unaccounted for; an expected distribution is metadata, not a debt reduction.
   Partial or zero available capacity blocks this MVP operation until an explicitly
   supported connected correction releases the complete payment endpoint. Do not
   present funding of a remaining fragment as funding the full payment.
5. **Ownership is exclusive and rechecked.** Source rows, saved loan events and
   clearing capacity cannot be used twice. Existing owned-bank matches or other
   allocations require explicit connected correction, never silent detachment.
   Refuse unsupported correction shapes and explain the blocking dependency.
6. **Attribution is nonposting metadata.** Optional allocations reference actual
   receipt/payout capacity, cannot exceed it or double use it, and may span assets
   and, for insurance, concise other-compensation labels. They create no additional
   proceeds, recovery or expense.
   Deductibles/limits/expected amounts are optional explained metadata; a difference
   never becomes a fee, spending or receivable automatically.
7. **Dates and completeness stay separate.** Each disposition/receipt uses its own explicit
   date; claim/event dates never replace evidence dates. Expected-versus-actual is
   available only when expected compensation is known. A cost-based outcome needs
   complete supported cost and identified scope; otherwise show known amounts and
   qualifications. It is not a tax result or an estimate-based economic loss.
8. **Corrections preserve history.** Preview current to proposed effects and recheck
   versions, balances, source bindings, ownership and dependencies inside one write
   transaction. Retire only entries owned by the corrected decision, at their original
   dates, then post replacements. Reused lender payments remain unless their own
   explicit correction is included. Metadata-only changes create no journals.
9. **Gift ownership and value are separate facts.** Confirm the gift's ownership date
   and reason without requiring a source payment. Optionally create its named asset
   and dated estimate/rate atomically. Reuse current valuation rules; an estimate
   supplies neither purchase cost, a book opening nor income. No gift journal or
   purchase-budget usage is created. Unknown original cost is not a zero-cost
   acquisition; label the origin Gift rather than imply a missing bank payment.
   Gift dates are not inferred from valuation dates, and existing assets lacking
   purchase records must not be automatically reclassified as gifts. Duplicate or
   conflicting ownership starts require explicit correction, not another asset value.
10. **Estimated net worth follows ownership.** Compose a separate dated read model
    from qualified non-tangible account positions and eligible owned tangible values.
    Substitute each tangible estimate for its book balance; never add both. A gift
    contributes only from its explicit ownership start and a disposition ends that
    contribution from its effective date. Keep actual books unchanged by valuations.
    Use no assumed flat rate: a missing rate can make later value unknown under the
    current rules. Missing/conflicting values or incomplete account positions yield
    a qualified known subtotal plus explicit unknowns, not a certified complete total.
    A gifted asset with no carrying balance can be lost through a nonposting
    disposition; removal of its estimated value is not an invented expense journal.

Illustrative journal acceptance cases (USD; debit positive):

| Action | Debit | Credit | Result |
| --- | --- | --- | --- |
| Bike loss; complete recorded cost $3,000 | Noncash asset loss $3,000 | Bike $3,000 | Bank and loan unchanged |
| Later bank recovery $2,500 | Bank $2,500 | Insurance recovery $2,500 | Cost-based loss $500; no everyday spending |
| Bike sale; complete recorded cost $3,000 | Noncash sale carrying cost $3,000 | Bike $3,000 | Ownership ends even without a receipt; proceeds unknown |
| Later sale receipt $3,500 | Bank $3,500 | Sale proceeds $3,500 | $500 cost-based gain if proceeds scope is complete; disposal not repeated |
| Existing car lender payment $12,000, all principal | Loan $12,000 | Transfer clearing $12,000 | Existing journal reused unchanged |
| Insurer funds that existing payment | Transfer clearing $12,000 | Insurance recovery $12,000 | Loan is not reduced twice |
| Insurer also pays bank $8,000 | Bank $8,000 | Insurance recovery $8,000 | Total delivered recovery $20,000 |

For a complete $25,000 car cost, the last three rows plus its separate $25,000
writeoff produce a $5,000 cost-based loss. Evidenced payoff interest/fees remain
separate financing costs. Recoveries allocated to individual assets can remain
partial without blocking any of these balanced entries.

Nonposting acceptance case: a watch received as a gift, independently valued at
$2,000 with an explicitly flat annual rate, adds $2,000 to estimated holdings from
its ownership/value date. It creates no purchase, cash, income or opening entry.
If subsequently lost with no insurance, its held contribution becomes zero at the
loss date; with no recorded carrying balance, the loss creates no monetary journal.
Prior history remains available. Without a usable valuation, the change amount is
unknown; ownership and loss can still be recorded.

## Journey and observable usability criteria

Use one finite **Asset history** list with gift, sale and loss editors; no new
general-purpose sidebar area. The list includes claim and receipt-first records.
Add **Record gift received...** within Tangible assets: create/select the asset,
confirm ownership date/reason, optionally use the existing value/rate form. Explain:
**Records ownership without a purchase or payment. Value does not establish cost.**
Show **Owned since [date] · Value unknown** when no usable estimate is supplied.

Entry from Accounts/Tangible assets: visible contextual **Record sale or loss...** or
**View asset history...** with the asset selected. A visible **View asset history...**
route in Tangible assets also lists settled and payout-only events without requiring
an asset selection. Keep existing value/acquisition editing available and link
acquisition history to the saved disposition. Entry from one incoming row in both
statement and profile Review: **Sale proceeds...** or **Insurance recovery...**, then
choose an existing compatible event or start one. Existing lender-only payments offer a
contextual **Paid by insurer...** handoff instead of demanding a bank counterpart.

The workspace has three concise steps:

1. **Sale or loss:** finite kind (Sale, Theft, Total loss), name/reason/date and
   affected-asset table. Show recorded amount
   to remove, cost completeness and last independent estimate. Each asset may retain
   its own date, defaulted from the event. Say directly that ending ownership does
   not repay its loan. Confirm disposition independently of proceeds or compensation.
2. **Sale proceeds** for sales: optional **Link sale receipt...** and actual receipt
   table; no insurer or claim controls. Without a receipt show **Sold · proceeds not
   recorded (Unknown)**. For losses, show **Claim & payouts**: optional claim metadata
   and separate actual-payout table. Make **Add insurance claim...** optional;
   **Loss recorded · No insurance claim recorded** is a valid completed result.
   Do not require claim status, compensation or a No insurance declaration to save
   an uninsured loss. A later claim can be added without repeating the disposition.
   **Link bank receipt...** and **Link direct loan payment...** sit below that table.
   Show reused versus new payments, evidence dates and supported component splits.
   Optional asset/other-purpose allocations show the remaining unassigned amount.
   A receipt-only event may be saved while identifying affected assets remains
   incomplete; never infer a disposition/writeoff or net outcome from a receipt alone.
   Receipt-first entry opens the appropriate proceeds/payout step without mandatory
   asset/disposition fields, with **No sale recorded** or **No asset loss recorded**
   beside its effects. Preview **End holding** separately from **Record receipt**.
3. **Review changes:** automatically prepare tabular before/after effects, separating
   new postings, existing payments reused and nonposting changes. Confirm exactly
   that set. After save, show saved results and an appropriate blue next action:
   link another receipt/payout, finish the claim, or return to the originating review.

Lead with independent summaries: **Sale/loss recorded**, **Proceeds/payouts accounted
for**, and, only for insurance, **Claim open/settled/disputed**. Settled with unassigned compensation is valid;
settled does not certify complete evidence or accounting. Missing amounts remain
Unknown, not zero. Do not use one universal green completion check.

A fresh reviewer must discover and complete a sale with and without a receipt,
link a later sale receipt without repeating disposal, and complete a bike theft followed by a receipt;
a financed car loss with lender payoff and bank remainder; and one payout associated
with several assets without allocating its entire amount. They must distinguish
saved/staged work, missing cost, unchanged loan debt after loss, and reused payments;
correct a wrong receipt; reopen a claim for later evidence; and find the next action.
Changing an already-saved Sale into Theft/Total loss, or the reverse, requires an
explicit correction preview; a kind control cannot silently reclassify journals.
No control-by-control coaching in the discovery attempt.
Also test a gifted watch with/without a value, its later uninsured loss, and the
estimated-net-worth summary. A reviewer must understand why an unvalued gift is not
$0, why a no-claim loss is complete, and why the gift's estimate does not create a
cash transaction, purchase cost or duplicate book balance.

Inspect native 900px and 1280px windows, long labels, keyboard/focus order, empty,
unknown, partial, stale and failed-save states. Preserve pale validation/action
cues with explanatory text, stable layouts and real indeterminate working feedback.
Cancel leaves saved work intact; unsaved changes get a clear discard choice.

## Concrete implementation chunks

Each chunk commits only after focused checks pass. Commit this plan before code.
Root integrates shared contracts/schema/registry and owns the work record; use one
writer per file. Assign narrow ledger and desktop write sets sequentially at shared
seams. UI/UX owns interaction review; integrity independently reviews financial and
persistence changes; fresh acceptance checks discovery after integration. Specialists
do not recursively delegate or commit independently.

### C1 — Typed schema, migration and domain contract

Freeze operation/request/result types and finite journal shapes before widgets.
Add `core/asset_disposition_types.py` and `asset_disposition_schema.py`; tentative normalized tables
cover event identity/kind/revisions, per-asset dispositions, actual receipts/payouts, optional
attributions and typed journal/loan/source links. Keep claim metadata on event
revisions and dispositions/payouts separately versioned: changing a claim note must
not retire financial entries. Use integer PK/FKs, integer minor units, typed dates,
compact digests, FK/check/unique constraints and append-only retirement history.
Claim metadata/state is optional for losses and inapplicable to sales; a sale must
not acquire an implicit Open insurance claim. Optional authored sale price remains
distinct from linked, accounted proceeds.
Add typed nonposting gift ownership-start rows/revisions with asset FK, authored
date/reason and optional valuation-revision link. Keep ownership facts separate from
the dated valuation stream and from monetary `AssetAcquisitions`; do not fake a
purchase, opening or source observation. No generic evidence/event abstraction.
Persist finite nonordinary sale carrying cost, asset loss, sale proceeds and insurance
recovery classification for reporting; do not rely
on account names, ordinary category labels or journal-description matching.
No JSON snapshots, composite hash strings as relational keys, or untyped target IDs.

Register revision/invalidation and audited table ownership through current schema,
store admission, commands and backup contracts. Extend the existing acquisition
validator to recognize separately validated disposition entries; do not fake an
acquisition record for a writeoff or weaken its closed inventory invariant.
Update ledger/store contracts with exact states, semantics and supported corrections.

Gate: fresh initialization equals migrated schema; format-42 migration preserves
every existing row/journal/value/review/tag; empty new tables, immutable/relational
constraint tests, unsupported/newer format refusal, backup/restore and reopen audit.

### C2 — Headless gift/sale/loss recording and historical holdings

Implement narrow preview/confirm/correct operations in `core/asset_dispositions.py` with
store/command adapters. Derive known carrying balance at the loss date; inspect
later/dependent entries, preserve partial-cost qualifications and refuse ambiguous
or incompatible shapes rather than absorb arbitrary residuals. Append exact finite disposition
journals or qualified nonposting dispositions. Corrections check ownership and
restore holding eligibility only through explicit withdrawal/replacement.
Acquisition/return/origination and qualifying-opening correction paths must check
reverse dependencies on saved sales/losses. A later-entered change dated at/before
a disposition cannot silently change its carrying basis: block with a reconsideration
route, or include that dependent disposition in an explicitly supported atomic correction.
Add narrow gift preview/confirm/correct operations using existing account/value
creation services. Persist the explicit ownership start, preserve unknown cost and
allow no-value gifts. Ownership-date corrections must recheck later dispositions
and valuation eligibility; refuse incompatible chronology rather than erase history.

Integrate `origination.values`, account positions, acquisition inventory/history
and lifecycle reads using the same dated disposition rule. Do not treat generic
account closure as financial disposition. New internal disposition/proceeds/recovery accounts must
be explicit initialization/migration facts, not writes performed during reads.

Gate: cash-funded and financed-only assets, multiple assets/dates, known partial
cost, no known balance, prior return, pre/post-sale/loss values, backdating conflicts,
duplicate disposition, stale preview, rollback and correction. Exact totals and
all original acquisitions/financing remain intact.
Include gift creation with/without estimates, historical dates, repeated confirmation,
unknown cost, conflicting starts, date correction and later uninsured disposition.
Assert no gift purchase/cash/income journals or budget usage; no loss journal is
manufactured from its estimate when no recorded carrying balance exists.

### C3 — Sale receipts, bank recovery and external lender funding

Implement `core/asset_proceeds.py` with shared bank-receipt ownership/capacity checks
and finite sale-proceeds/insurance-recovery semantics; keep the insurer-specific
loan funding operation separate within this boundary.
Support whole eligible incoming rows and explicit existing classification changes
through ordinary review's current atomic correction protocol. Preserve tags and
source provenance. Multiple payouts per event retain their individual dates.
Sale receipt linkage is optional and may happen after disposition; it adds only
the evidenced proceeds. Preserve an unknown proceeds state with no bank journal
when no receipt is selected. Sale-funded direct lender settlement remains outside
this MVP; sale does not implicitly authorize insurer funding semantics.

For direct lender payments, integrate `loan_payments`, typed transfer endpoints,
pending-transfer inventory and allocation guards. Reuse the saved component entry;
resolve its complete still-unclaimed gross with an external-insurer funding entry.
Partially allocated or unavailable endpoints block until a supported connected
correction releases the full gross; this MVP does not fund endpoint fragments. The
resolved leg leaves unmatched transfer work without claiming an owned counterpart.
Changes to underlying loan review/binding or transfer ownership must discover and
either explicitly correct or block these dependencies. A later import/match cannot
silently replace insurer attribution or consume the same payment.

Gate: sale with absent/known price and absent/linked/later-linked receipt; receipt
reassignment between sales and loss claims; bank-only, lender-only and combined recovery; principal/interest components;
previously categorized income, unposted loan proof, already owned match, partially
allocated clearing, repeated confirmation, withdrawal/reassignment and later
evidence. No duplicate bank movement, principal reduction or consumed source; no
invented split or payer evidence. Verify all corrections atomically roll back.

### C4 — Claim state, optional attribution and fast read models

Add metadata revisions and bounded exact receipt/payout-attribution operations.
Attribution uses available actual proceeds/recovery, with multiple assets, insurance
other-purpose labels and valid unassigned remainder. Claim state is authored
independently of financial completion; changing authored sale price or expected/agreed
compensation creates no receivable.

Provide coherent event-list/detail/preview snapshots from indexed SQL joins,
explicit projections and owned revision-scoped caches. Materialize needed dates,
amounts, provenance links and qualifications when confirming; routine reads must
not decode source objects, originals or old journal JSON. Candidate lookup uses
existing source facts, finite scope/limits and explicit unavailable results.
Include ownership starts, valuation eligibility and disposed/no-claim state in these
projections. A missing gift valuation or absent insurance claim is not an unresolved
transaction requiring categorization or invented funding.

Gate: incomplete/overlapping/over-capacity attributions, claim reopen/dispute,
metadata-only no-posting assertions, external mutation/stale completion and query
counts. Include sale-price metadata and disposition/proceeds completeness separately.
Measure cold/warm list, detail, preview, confirm and refresh separately on
a representative populated disposable profile; record SQL/decode/paint costs.
Do not add profile-wide reconstruction or per-row queries.

### C5 — Integrated desktop journey

Build `gui/asset_disposition.py` and data-only worker requests after C1–C4 contracts
stabilize. Root assigns shared changes in `tangible_assets.py`, account navigation,
global/statement ordinary review adapters, loan/transfer handoffs and acquisition
history to one writer per file. Use current ProfileJobs/owned service protocol;
database work stays off the GUI thread, with scoped cancellation, stale rejection,
confirmed-write cleanup and accurate saved-then-refresh feedback.
Reuse `asset_value_form.py` for optional gift estimates/rates. Gift entry has no
payment/category/claim fields; uninsured loss does not force a claim wizard. Shared
history shows distinct Gift received, Sold and Lost states with appropriate actions.

Gate: sale with/without/later receipt, conditional claim controls, explicit event-kind
correction, initial loss with no payout, receipt-first entry, later payout, reuse of lender
payment, independent claim status, incomplete allocation, wrong-receipt correction,
failed/uncertain write recovery and restart persistence. Inspect actual native UI
against the journey criteria above; verify repeated open/close/cancel, GUI-thread
destruction and raw process shutdown. Resolve significant design findings.
Exercise gift entry with/without value, uninsured loss, optional later claim and
ownership-history rediscovery as fresh tasks, not merely constructed dialogs.

### C6 — Reports, exports and regression integration

Extend existing read models/drilldowns/export with a focused sale/loss/claim summary,
actual distributions and their supporting links. This is not the deferred reporting
plots/dashboard project. Keep noncash sale carrying cost, asset loss, sale proceeds
and insurance recovery identifiable
in ledger totals but outside ordinary budget spending/baseline income; actual bank
receipts remain visible in cashflow. Asset purchase budget history is unchanged:
sale is not a purchase return and does not reduce prior Asset purchases usage.
Insurer-funded debt service and replacement financing must not count twice.

Show recorded cost/qualification, noncash disposition cost, actual proceeds/recovery, optional attributed
recovery, expected compensation when known, and remaining evidenced debt separately.
Do not label a partial attribution as a complete asset net outcome. Preserve source
scope/date/coverage qualifications in filtered reports and exports. Query backing
facts directly; do not reconstruct events from text descriptions.

Add a finite estimated-net-worth snapshot/summary using current qualified account
positions plus the separately owned tangible estimates. Existing `account_positions`
remains an exact journal-book projection: it currently does not incorporate
`TangibleAssetValues`, so the new estimate composition must be explicit. Show as-of
date, account scope, estimated tangible subtotal, known overall subtotal and missing
or conflicting inputs. A tangible asset contributes once on the estimate basis,
not again through recorded cost. Respect explicit gift ownership dates and dated
disposition cutoffs. Preserve current rate/unknown rules and original value history;
do not silently reuse an old point indefinitely. Export gift origins, ownership
dates, estimates, qualifications and nonposting losses alongside financial history.

Gate: sale $3,000/$3,500 plus no-receipt/unknown-proceeds sale, bike $3,000/$2,500,
car $25,000/$12,000/$8,000, lender interest, several assets
with excess compensation, different loss/payment periods, unknown full cost,
corrections and date/account filters. Assert journal sums, position/net-worth
cutoffs, cashflow, expense/income exclusions, unchanged purchase budgets and export
parity together, including restore/reopen.
Add the $2,000 gift/flat-rate/uninsured-loss case and no-value/no-rate variants;
assert before-start exclusion, after-loss exclusion, zero invented journals,
unchanged budget/earned-income/cashflow, exact one-time valuation contribution and
qualified incomplete totals. Also use a purchased asset with differing recorded
cost/value: its uninsured loss removes the supported book balance and estimated
holding on their separate bases, never adding both reductions to estimated net worth.
This does not add net-worth plots or forecasting.

### C7 — Independent verification and closeout

Integrity reviews the actual integrated diff, migrations, source/clearing ownership,
corrections and failure paths. Fresh acceptance gets scenario goals and isolated
data without navigation coaching; exercise screenshot-based native discovery after
implementation. UI/UX rechecks fixed findings. If Computer Use is unavailable,
record the specific limitation and retain fresh interactive discovery as unmet;
static screenshots and scripted tests are separate evidence, not a substitute.

Run focused asset/loan/transfer/report/migration tests and relevant combined native
lifetime sequences. Measure representative populated journey latency, not just
pure posting cost. Record actual platform, process exits, remaining limits and
owner acceptance separately. Update the getting-started/menu guides and current
ledger/store/report contracts, then close only this task's TODO entry. Do not
migrate the daily profile or infer owner/release acceptance from passing checks.

## Result and remaining work

This record is the implementation roadmap, not an implemented capability. Current
code supports acquisition/whole purchase return but has no sale/loss-event operation;
its tangible-journal validator and indefinite estimate projection require the
explicit extensions above. Existing lender-only payment accounting supplies the
reuse seam; no second loan journal is needed merely to identify insurer funding.
Existing standalone tangible creation/estimates provide the gift-value seam but
do not retain gift origin/ownership starts or compose estimated net worth with
journal positions. Those additions are part of this plan; valuations stay nonposting.

Planning review is code-level only. All C1–C7 implementation, migration, performance,
native UI and fresh discovery evidence remains pending. No private profile was
opened or changed during planning. Supporting-document attachments remain deferred
without quota design, schema hooks or placeholder UI in this work.

Documentation verification: 273 local Markdown link targets across the four affected
documents exist; whitespace checks pass. Code-level independent design and integrity
review completed; event rediscovery, receipt-first entry, whole-payment capacity and
reverse-dependency findings are incorporated. The owner-added sale scope also received
code-level design/integrity review: separate purposes, optional/later proceeds,
single disposition ownership and unchanged purchase budgets are included. No implementation tests were run for
this documentation-only planning task.
Gift/no-claim additions received a subsequent independent design/integrity recheck
with no material findings. Estimated-net-worth composition is explicitly new work;
current account-position reports retain their journal-book meaning.

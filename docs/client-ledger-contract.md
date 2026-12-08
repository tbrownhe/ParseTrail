# Client double-entry ledger contract

The owner-agreed [transaction architecture roadmap](client-transaction-architecture.md)
selects a fresh storage/read redesign around durable unposted candidates and
separate balanced posted journals. Fresh format 34 retains this separation and
indexes journal dates for scoped report reads.
The accounting meaning and scope below remain constraints; schema capability alone
does not authorize additional posting shapes or turn candidates into posted money.

This is the accounting contract for the fresh V2 profile. It preserves the
owner's September 27 ledger decision and October 13 clean-profile decision.
The rules include accounting targets beyond the currently admitted workflows;
a rule or example does not by itself select or implement a feature.

The [roadmap](../ROADMAP.md) owns scope, sequence and release gates;
[TODO](../TODO.md) identifies selected work. The [cutover contract](client-cutover.md)
and [single-store contract](client-unified-store.md) define runtime/profile
boundaries. Work, commands, review and acceptance evidence belong in
[packet records](work/README.md). The
[archived contract](work/archive/2026-10-25-client-ledger-contract.md) retains
superseded migration/audit narrative and its historical evidence links.

The current workspace supports reviewed account-total asset cash/card/register category
movements with explicit expense, expense refund, income, income-adjustment,
asset purchase or linked full asset purchase return
purpose, whole-movement owned transfers/card payments and reviewed multi-receipt
settlements with explicit sending/receiving fees, printed
and reviewed manual openings, separate manual/source closing values and closure metadata.
The finite HealthEquity cash family also supports explicitly reviewed cash purposes,
owned movements, printed openings and reconciliation for asset cash-component
tracking. Summary-only HSA/retirement rows remain nonposting. Fidelity 401(k)
statement Review records the observed closing as a separate dated value; contribution
and market-change totals remain explanatory evidence, with no invented cash movement,
journal income or budget effect. Blank descriptions
stay unknown in evidence; a generic reviewed-entry label does not assert interest
or merchant text. Component reconciliation never claims the whole portfolio.
Cash-category, card-category/date and source/manual opening corrections
are available. Supported ordinary interpretations can be withdrawn, then freshly
reviewed; posted-repeat repair retains one interpretation and retires its
redundant counterpart atomically. Category/date corrections retain the original
category class and exact source effect, which preserve purpose. Changing purpose
requires explicit replacement review; a confirmed ordinary review set may retire
the old interpretation and post its replacement atomically. Whole transfers can be withdrawn
or atomically replaced while retaining every dated leg and allocation history.
The finite Yamaha register supports component-free account-total liability
category movements through a separate review API with explicit purpose. Source
transaction and posting dates stay separate, including derivation from printed
year context; register correction retains the posting date. Owned receipts to
account-total liabilities use neutral liability-payment terminology, covering
cards and loan registers. Their full liability effect is not principal, and no
unprinted principal/interest breakdown or interest category is automatically
created. An explicit category choice remains an authored interpretation.
Bounded evidenced loan payments use printed Capital/MOHELA principal/interest or
explicitly selected Wells components, with an optional observed owned asset outflow,
retaining their separate dates and whole-event correction history. A default-on
standing authorization may post one complete audited Capital payment after a future
eligible import; automatic authorization is recorded truthfully and never inferred
from parsing or account matching. The lender-only gross remains in transfer clearing
until separately resolved in Transfers. The precise eligibility, consent and retry
rules are in the [single-store contract](client-unified-store.md).
Explicitly reported-zero MOHELA capitalization notices can be acknowledged as
reviewed without a financial posting, or reopened while retaining history. This
records inspection of the imported zeros, not agreement that earlier historical
interest was zero. No category, money, accounting date or balance is inferred.
General category splits,
other loan transactions, suspense and securities accounting require their own
admitted workflows; examples below specify financial meaning rather than
availability. Arbitrary manual journals remain outside DEC-1 scope.

## Evidence and books

Ordinary cash/card/register category review admits explicitly staged batches
within a document and across documents/accounts/kinds in a profile-wide set.
Every selected row retains an explicit allowed
purpose/category and its own source/accounting-date meaning; choosing multiple
rows never copies one accounting-date override across them. The authored reason
shown for the batch applies to each exact proposed entry. A final preview and one
explicit confirmation precede an all-or-nothing service transaction. Overlap,
binding, prior consumption, source integrity and stale review guards apply to
every member; an exact retry cannot consume the evidence again. Batching does not
admit new accounting shapes, automate purpose inference, or combine correction
and new-entry operations.
The complete cross-document selection has a durable request identity. Every
member is rebuilt before the first write under the same lock, with no partial
document commits. Description grouping is a presentation aid, not classification
or ownership proof.

Normal preflight queries admitted typed source claims, current ownership and
normalized journal allocations in one locked snapshot. It never reopens original
bytes or complete evidence objects. Admission, import, explicit audit/recovery
and selected evidence inspection retain full independent verification. Exact
request/effect receipts bind confirmed sets, including zero-only decisions;
current revision and preference checks still precede every confirmed mutation.

Source review rows consumed in other workflows expose the owning reviewed event.
They do not require another ordinary category posting. Source date provenance
(including derived dates) remains visible in the batch preview, independently
of an explicit accounting-date override.

Keep three separate layers:

1. Imported evidence: statements, their declared intervals/balances, normalized
   transaction observations, and source membership. 2.x imports retain source
   bytes, hashes, exact money, typed dates, descriptions, locations and the exact
   parser definition/engine versions. Observed, derived, assumed and unknown
   source facts keep their distinct provenance.
2. Accounting interpretation: ledger accounts, economic-event groups, journal
   entries, postings, evidence allocations, and review/correction history.
3. Derived views: spending, account cash movement, net worth, coverage, and
   forecasts. Forecasts, hypothetical valuations, and ML suggestions never enter
   posted historical books merely because they were calculated.

Many statement memberships can support one existing transaction observation.
Many observations can support one economic event (such as two banks reporting a
transfer). One observation can support multiple accounting allocations (such as
principal plus interest). Importing evidence twice must not book an event twice.
The current [occurrence-review contract](client-source-overlap.md) preserves
separate imported rows while explicitly relating supporting repeats; it does
not merge immutable observations or allocate additional money.

Reviewed account-assignment correction changes authored source context only,
after active source consumption has been withdrawn. It retains old journals
under their original accounts and returns affected occurrence/transfer suggestion
decisions to pending or inapplicable state. It does not move postings, clear an
opening anchor or assert settlement. Fresh interpretation review is required.

## Account and journal invariants

- Ledger account classes are Asset, Liability, Equity, Income, and Expense.
  Imported financial accounts map to ledger accounts through explicit identity
  mappings. Category names may map to income/expense accounts; a Transfer
  category does not become an expense account or establish a destination.
- Represent postings with exact signed amounts: debit positive, credit negative.
  Assets/expenses normally have debit balances; liabilities/equity/income normally
  have credit balances. UI display conventions do not alter stored signs.
  Verify source financial-account sign conventions on import; do not infer
  them solely from whether an observed balance is positive or negative.
- Every posted journal entry has at least two nonzero postings and debits equal
  credits exactly. Accounts exist and accept the relevant denomination. All
  postings, evidence allocations, state changes, and idempotency records commit
  atomically. Invalid/incomplete entries can be drafts, never posted entries.
- The current V2 runtime admits exact USD single-currency entries. Amount storage
  uses currency precision, not binary floats. Different currencies cannot cancel
  numerically; cross-currency posting stays blocked until explicit quantities,
  valuations, exchange rates, rounding, and FX clearing rules are implemented.
  Account/commodity identity must allow a later exact-quantity securities model;
  cash transfers alone do not model investment performance or cost basis.
- Evidence allocations exactly account for each finalized observation, preserving
  its sign, denomination, and financial account effect. No observed amount may
  be consumed twice in active interpretations. Supporting duplicate statement
  memberships are references, not extra money. Partial allocations stay visible.
- A source-independent manual entry requires explicit origin and review. Never
  fabricate an imported counterpart or source statement to make an entry balance.
  The owner's October 25 DEC-1 limits manual entry to reviewed openings and dated
  values, including missing new-loan opening information and missing final
  statements on recently closed loans. Arbitrary manual journals are outside the
  initial scope. A reviewed value does not establish an unsupported settlement.

## Dates, transfers, and incomplete evidence

For initial statement-derived books prefer the financial account's printed
posting date, resolving a printed month/day against its statement period when
needed. When no posting date is printed, retain the original activity or
transaction date and mark the parser's posting candidate `assumed`. A global
choice defaults off; enabling it permits reviewed entries to use these guesses
without per-row date entry. Corrections to an accounting date use an append-only
reversal and replacement rather than changing source evidence. Effective
accounting date, source posting date, creation time, and reconciliation cutoff
remain distinct facts.
Source-specific opening/closing balance timing must be established before using
a statement as an opening anchor.

A same-day confirmed card payment debits the card liability and credits checking.
The two source observations support that entry without duplicating the payment.
For different posting dates, use two dated balanced entries in a shared economic
event: checking to transfer clearing, then clearing to the card. Clearing retains
the amount in transit at intermediate cutoffs. No forced common posting date.
Transfers within owned assets and card repayments create no second expense.

Current Transfer/card-repayment review posts the observed side against transfer
clearing while its counterpart remains unresolved. A complete lender payment may
likewise post principal reduction and printed interest against gross clearing
without bank evidence. No missing bank amount/date/account is invented. Transfer
resolution is a separate explicit workflow: linking two posted sides creates no
journals; attaching unposted evidence adds only that side. Automatic proposals
require explicit transfer/loan designation; unreviewed alternatives require separate
manual choice and ownership confirmation. Each unresolved item stays visible even
when aggregate clearing cancels. All actual qualified dates survive matching and
constrain its date window. Withdrawing a relationship leaves both posted sides;
correction of a posted side first requires unlinking and retains exact inverses.
The headless pending-designation boundary remains no-money authored intent.

Ordinary mixed review sets atomically save category postings, unresolved transfer
postings and zero-amount classifications. Zero rows retain reviewed purpose/category,
reason and revision history without zero journals, allocations or budget movement.
No broad sign-rule or zero-posting exception is introduced.

The finite Capital origination workflow treats Amount Financed as financing,
separate from repayment, full acquisition cost and estimated value. Exact principal
may post against clearing with destination unknown. An eligible financial destination
is an expectation until an actual counterpart is confirmed separately in Transfers;
no cash receipt is invented. Either liability sign may participate in that resolution,
including debt-to-debt transfers, refinancing and liability-to-asset funding. Exact
opposing movements retain their own dates. Legacy settlement limits and separately
reviewed fees remain unchanged.

An explicitly confirmed tangible destination may receive only the exact financed
portion on its authored allocation date without a bank or purchase counterpart.
Full acquisition cost remains unknown. A value above financing never implies a
downpayment or balancing money. The separate finite full-acquisition API still
supports independently authored exact cost plus an actual bank downpayment when
that complete funding shape is available. Exact source proof and physical profile
identity bind confirmation; withdrawal preserves history/inverses and requires
unlinking any matched funding first. Unknown source formats remain unsupported.

The separate finite Wells pending setup treats the first zero-activity statement
as principal-position evidence only. It posts nothing until an explicitly selected,
equal, positively dated bank receipt establishes the borrowing accounting date;
legal origination remains unknown. It posts the borrowing against clearing, reuses
an already posted unmatched receipt or creates its missing transfer side once,
and links both atomically. Existing openings/borrowing, assumed receipt dates,
unequal amounts and reused/matched evidence block confirmation. Whole correction
withdraws owned effects atomically while preserving an independent prior receipt.

For admitted MOHELA activity with incomplete contextual evidence, an explicit
guided explanation may associate source rows without posting or connect exact
partial amounts between fully posted clearing endpoints. Each original lender
and bank row is still consumed in full once. An authored school allocation posts
only its explicitly supported expense against loan clearing, retaining typed
original provenance without consuming the raw lender row again. Whole matches,
partial relationships and school uses share one exact capacity limit. Unsupported
specialist corrections remain refused; supported category/full-school corrections
are explicit and atomic. Unknown remainder never implies a fee, expense or
proportional principal/interest split. Later evidence requires reconsideration,
not automatic replacement. The [single-store contract](client-unified-store.md#guided-loan-explanations-and-amount-allocations)
defines persistence, coverage, history and receipt guarantees.

Tangible assets use general managed classification and descriptive nicknames.
An explicit **Asset purchase** interpretation moves the complete eligible cash,
card or account-total register row into a selected tangible asset. It creates no
expense or inferred value. New destinations remain drafts until the confirmed
review set commits; cancelling or failing the set creates no orphan accounts.
A new destination may carry an optional explicitly entered value/date, annual
change and note. Its initial dated estimate is saved atomically with the account
and confirmed purchase; a shared draft creates one estimate, not one per funding
row. This never derives a value from purchase cost. A rate requires a dated base
value, and a blank rate stays unknown. Later observations and explicit corrections
retain the exact original valuation and purchase proof. Adding an observation is
distinct from correcting or withdrawing an existing one: correction replaces that
observation's eligible revision even when its effective date moves backward;
withdrawal excludes it without inventing another value. Other observations remain
independent. Historical revisions and their original source links remain inspectable.
Expense-to-asset corrections retain the source effect and atomically retire the
old interpretation before posting its replacement. Typed acquisition records link
the source, interpretation and journal; tangible money without those records is
refused. Existing confirmed financing allocations feed this same history once,
with partial known cost qualified and unknown remainder left unknown.

**Asset purchase return** links an eligible credited row to one active original
purchase for its exact full cost, currency and permitted date. It reduces recorded
cost and Asset purchases budget usage on the return date, without income. Partial
returns, split outlays and multi-source assembly remain unsupported. Whole-asset
sales and losses use the separate finite ownership/disposition workflow below.
An acquisition cannot be withdrawn while its active return depends on it.
Returned holdings require explicit value review; an immutable acknowledgment can
reconfirm an unchanged estimate, including zero. A new/backdated return invalidates
that acknowledgment. Neither a refund nor recorded purchase cost supplies a value.

Asset purchases use a separate planning-only budget group and effective-month
target, included in total budget usage and excluded from expense totals. Financing,
downpayments already included in a complete acquisition, and card repayments do
not count the cost again. Acquisition history and exports expose source provenance,
recorded cost, retirement and qualification separately from dated estimates.
Dated values and optional signed annual value changes are nonposting estimates;
they create no depreciation expense, cash movement, acquisition cost or previously
unknown book opening. Missing annual rate leaves a later estimate unknown; explicit
zero permits a flat projection. Positive rates appreciate and negative rates decline.
The latest eligible active observation on or before the requested date supplies
the projection base; corrected/withdrawn revisions never win by their old date.
Correcting a date or amount can update historical estimates but creates no money,
changes no acquisition cost and never restores ownership after disposition.
Valuation history includes future-dated and disposed holdings for inspection;
visibility does not make them eligible for net worth. A comparison of two dated
observations describes observed annualized change, not a forecast or automatically
adopted policy. Applying a comparison rate requires an explicit saved choice.
The protected Loan interest category is present from fresh initialization.
PDF-import-created account institution/product metadata is locked independently
of editable account names.

### Tangible ownership, sales, losses and insurance

Gift received is an explicit nonposting ownership assertion with a calendar start
date and reason. It can create the named tangible asset and an optional independent
dated value/rate atomically; no payment evidence is required. A valuation establishes
neither purchase cost nor a book opening. A gift creates no cash movement, earned
income or purchase-budget usage. Missing purchase records never imply Gift received.
Inheritance uses Gift received with an authored note; donation uses Gift given.
These reasons do not establish tax treatment or a separate financial workflow.

Whole-asset Sale, Theft and Total loss end holding at the selected asset's explicit
date. One event may cover several tangible assets with their own dates. Remove only
the exact supported active carrying balance through a finite noncash sale-cost or
asset-loss journal; retain original purchases, financing and value history. Unknown
complete cost remains unknown. With no recorded nonzero carrying amount, retain a
qualified nonposting disposition rather than manufacture a zero or estimated-cost
entry. Disposal does not repay a loan, reverse purchase-budget usage or count as
ordinary spending. A second active disposition requires explicit correction.

Gift given and Discarded / retired also end ownership at each selected asset's
explicit date. Their distinct internal noncash gift-disposition/retirement purposes
remove only the supported carrying amount; an independent estimate is never its
substitute. They accept no sale receipts, insurance claims, attributions or lender
payments and create no extra budget spending or loan repayment. Missing complete
cost remains qualified; zero carrying permits a nonposting ownership assertion.
Complete source rows do not establish complete asset acquisition-cost coverage:
`recorded` cash/card purchases and partial financing retain that qualification.
Only explicit complete acquisition evidence with a matching carrying sum can claim
complete cost. This qualifier never changes the exact supported amount removed.
Review notes may identify a recipient or explain donation/retirement. Correction
and withdrawal retain original purchases, valuations, debt and provenance and
expose exact inverse effects before confirmation. Incompatible saved or draft
receipt/claim details require explicit removal before a no-payment kind can save.

A loss needs no insurance claim or expected payout to be complete. A claim may be
added later without repeating disposal. Open/Settled/Disputed claim state, optional
expected compensation and references are authored metadata, independent of posting
and allocation completeness. They create no receivable. Ordinary sales have no
insurance claim state.

New or corrected theft/total-loss reviews require an explicit Yes/No claim-existence
answer before financial preview/confirmation. No is valid uninsured completion;
unanswered is distinct from No. Legacy reviews without that assertion stay saved,
but require an answer when reviewed again. Withdrawal remains available. No cannot
silently discard existing claim details or insurance receipts: the conflict must be
explicitly resolved before confirmation. Claim state and existence remain separate.

The asset editor inspects the value at each selected disposition date using the last
eligible dated point and existing exact annual-rate rule. The original point/date/rate
and unknown qualifications remain available. Inspecting a saved loss at its cutoff
does not restore holding or alter net-worth values. No day-minus-one approximation,
future value, cost substitution or implied zero fills a missing estimate.

Whole eligible incoming bank rows can supply Sale proceeds or Insurance recovery,
each on its evidence date. Link an existing classification only through explicit
atomic correction; never add a second bank movement. Receipt-first and later-receipt
review are supported separately from the ownership decision. Unlinked sale proceeds
stay unknown, not zero. A sale price or compensation expectation alone posts no money.
Sale proceeds/recovery are distinct nonordinary income purposes, separate from
baseline earned income. Actual bank receipts remain in cashflow.

Bank-receipt discovery uses an explicit date/account/description scope and comparison
amount. Its default reference is the event date and default window is ±90 days;
neither is an inferred claim-filing date. The amount is a sorting aid, defaulted from
agreed compensation/known remaining compensation, not evidence or an allocation.
Suggested order prioritizes exact amounts in scope before approximate amount/date
closeness; named date/amount sorts retain their meanings. Date and amount gaps are
visible. SQL scope filtering and complete ranking precede paging, not a newest-row
sample. Owned matches remain visible with reasons and linking disabled. A fresh
selection is required after any refresh, and existing source/capacity validation
remains the sole posting authority. Search/resource limits cannot imply no activity.

Direct insurer funding may resolve one supported, already reviewed lender payment's
complete unused gross clearing endpoint. Reuse the original principal/interest
entry; debit its clearing and credit insurance recovery without another debt
reduction. Partly owned or matched endpoints require an explicitly supported connected
correction before use. Missing source components do not authorize an inferred payoff
split or invented loan payment. Sale-funded lender settlement is outside this scope.

Optional recovery/proceeds attributions consume actual receipt capacity once but
post nothing. They need not equal recorded cost, estimated asset value or the total
compensation. Insurance can retain other-compensation purposes or an unassigned
remainder without inventing expenses. Deductibles and unexplained differences do
not automatically create financial entries.

Metadata-only edits reuse financial entries. Financial corrections retain exact
dated inverses and replacement history and recheck current source, journal and
capacity ownership atomically. Acquisition, opening, origination, binding and loan
changes cannot bypass dependent disposition/receipt decisions. Unsupported connected
changes are refused with the dependency explained. Shared source/journal links remain
auditable, and withdrawal does not retire an independently reused lender payment.

Estimated net worth is a separately labeled projection of selected account scope:
use each eligible owned tangible estimate once instead of adding its book balance.
Ordinary account positions retain their exact journal-book meaning and qualifications.
Gift ownership bounds the start; disposition bounds the end. Missing value/rate,
conflicting inputs and unknown ordinary-account positions produce explicit unknowns
and a known subtotal, not a complete/certified total. A lost gifted asset may stop
contributing estimated value without any monetary writeoff when no book balance
exists. Valuation change and cost removal must never be added as two net-worth losses.
The existing signed annual-rate/date rules still apply; no flat rate is invented.

Reviewed settlements can retain one complete asset outflow and multiple owned
receipts, including explicit fee allocations with an exact amount, expense
category, source leg, reference and reason. No difference is automatically a fee.
For outflow 100, sending fee 10 and receipt 60, clearing retains 30. For outflow
100 and receiving net 90 with fee 10, the receipt's entry debits its financial
account 90, expense 10 and credits clearing 100. Raw source effects remain exact;
gross settlement is a reviewed allocation. Every advanced leg uses its own date,
even when receipt precedes outflow; no forced common date or zero clearing.
Adding a later receipt is an atomic whole-event replacement preserving inverses.
An outflow with no receipt can be reviewed with explicit expected owned destination,
ownership acknowledgement and reference. The full observed source effect posts
against clearing (and any explicitly reviewed fees); the destination gets no
posting, observation, allocation or receipt date. The expectation is retained as
authored metadata. Missing evidence remains visible even in a destination-only
report with zero observed movement. Later receipt evidence replaces the whole
event; withdrawal/replacement retains original dated inverses and expectation
history. This does not infer ownership from source labels or clear the residual.
Multi-outflow/foreign-currency and unsupported source shapes remain pending.

Matching equal and opposite amounts in the same currency on different accounts
within a date window produces candidates only. Category labels are supporting
evidence, not confirmed links. Resolve multiple matches, duplicates, fees,
partial settlements, and multiple-leg transfers before posting. A match never
overwrites imported dates or amounts.

Automatic preparation considers the complete selected date window before ranking
conflicts. A uniquely ranked date-based assignment remains tentative; appearance
order cannot break ties or establish financial purpose. Estimated-date permission
is independent. The user reviews and explicitly confirms an exact compatible
selection before atomic posting; planning and checkbox selection make no ledger
entries. The planning rule and selection identity remain in reviewed history.

Candidate discovery indexes compatible amounts and date bounds before inspecting
peers. Component bundles retain the cross-endpoint date rule for every dated leg;
account exclusion and expected destinations do not weaken it. Preparation has a
shared 100,000-peer-visit work limit and cooperative cancellation. Exceeding the
limit retains unresolved sides and saved history, publishes no partial candidate
graph, and leaves ready/conflict/missing classifications unknown. Candidate-based
preview and new posting require a complete preparation. The desktop explains the
limit and supports reducing the date window and retrying; a previously confirmed
receipt remains a saved outcome independently of a later preparation limit.

Unknown purpose can remain a draft; where representing a known account movement
requires a posted entry, use an explicitly identified suspense account with an
unresolved review state. The 2.x accounting policy must specify its account class
and presentation. Suspense must not disappear from reports, stand in for income
or expense without qualification, or mark history reconciled/classified by fiat.
Do not infer whether a missing counterpart is an owned account, an external
payment, or a missing import merely from a Transfer label.

Opening positions use an evidenced, dated opening-equity entry. An opening card
debt is not current-period spending, and an initial checking balance is not
income. A later unexplained balance difference is a reconciliation exception,
not another opening balance or an automatic plug to equity. Gaps in coverage
remain gaps even when observed endpoints balance.

The owner confirmed that the audited legacy manual account-closure entries were
bookkeeping instructions to zero closed accounts, not actual money movements.
Those original rows remain in the independent 1.x history; their reviewed intent
informs 2.x account lifecycle/tracking metadata, not cash-posting allocation.
The recorded date is not proof of a bank settlement date. Closing/stopping
tracking must not zero a ledger balance or manufacture an
expense, payment, or equity adjustment. Any residual historical balance without
settlement evidence remains an explicit reconciliation exception; a closed status
must not make incomplete net-worth or liquidity figures look fully reconciled.
Other manual entries require their own interpretation and are not covered by
this confirmation.

## Splits and reversals

| Evidence/event | Debit | Credit |
| --- | --- | --- |
| Card grocery purchase 100 | Grocery expense 100 | Card liability 100 |
| Card repayment 100 | Card liability 100 | Checking 100 |
| Loan payment 500 with evidenced breakdown | Loan liability 400; interest expense 100 | Checking 500 |
| Savings contribution 300 | Savings 300 | Checking 300 |
| Grocery refund 20 to a card | Card liability 20 | Grocery expense 20 |

Split totals equal the source amount exactly. Interest, fees, and principal must
come from evidence or an explicit reviewed allocation, not an estimated schedule
silently substituted for actual history. Avoid recognizing interest twice if the
loan register already has a separate interest charge. Loan proceeds reduce no
expense and are not salary. Personal consumption, asset purchases, reimbursements,
and external payments require their actual interpretation; payment rails such as
ACH or peer-to-peer transfers do not determine it.

The admitted component workflow requires exact gross equality to the explicitly
selected observed bank outflow and complete printed principal/interest support.
One Capital/MOHELA payment or selected Wells rows belongs to one source and loan
account with principal-component liability tracking. Unsupported/nonzero fees,
mixed/incomplete components, disbursements/capitalization and missing bank evidence
stay pending. A raw gross loan payment is fully consumed once but is never allocated
as principal. Canonical derived financial observations support only the normalized
principal amount; typed component proofs support interest expense. An interest-only
row creates no principal observation or zero posting. Printed zero interest creates
no expense/category. Ordinary raw financial allocation rules remain intact.

For Capital gross -22000, principal -20000 and interest -2000 minor units, the
loan leg is liability +20000, interest expense +2000 and clearing -22000. The
observed bank leg is -22000/+22000 clearing at its own date. Wells interest +100
alone supports expense +100/clearing -100. Original activity dates remain observed
source facts; separately reviewed assumed accounting dates require global opt-in
for new interpretations. No parser posting guess, opening or statement start is
invented. Whole-event retirement/replacement preserves exact dated history and
releases both raw use and derived allocation; an ordinary single-leg repair cannot
leave the other legs active. Cash-purpose reports split the bank outflow without
recognizing another expense or changing the lender-date journal expense.

Drafts can change. Posted entries retain an audit trail through explicit reversal
and replacement entries linked to the original, including reason and provenance.
Opening corrections also support exact dated retirement inverses without a
replacement when the newly reviewed opening is zero. Initial decisions and
append-only revisions retain persisted content versions; stale forms cannot
authorize a different source basis. Basis-only changes can retain a journal.
This does not authorize a later unexplained balance plug.

Opening withdrawal retires the exact active opening at its original date and
records unknown, rather than zero. A fresh source/manual review is a new decision
and identity. Manual openings require exact date/amount, kind-compatible tracking
scope, reference and reason. Their cutoff is before known activity/journal dates
and observed/derived statement starts; it may equal but cannot follow a first
known endpoint/value/lifecycle point. Corrected/superseded wrong dates do not
establish current history, and assumed posting guesses are not observed activity.
Earlier history arriving later makes a manual opening stale. Missing statement
starts remain unknown. Dated values and closure/reopen records post no money and
never zero residual books; display them separately from opening-based positions.
See the [account-anchor record](work/2026-10-25-v2-account-anchors.md).

Evidence-assisted financial-account closure records an explicitly confirmed
closure date as known, approximate or inferred from linked other-account activity.
An existing admitted statement/reviewed zero supplies a short path without a
transaction search or a duplicate inferred-zero dated value. Its date, provenance
and tracked scope remain unchanged. For this path the actual closure date may be
unknown: closed status is known by the review date, which is not a historical
closure cutoff. Earlier status remains explicitly uncertain where applicable,
including after actual reopening. Withdrawal, rebind, scope or later evidence
changes cannot grant continued authority to a stale zero reference.
Linked rows remain source evidence: they may already have reviewed interpretations
and their inclusion creates or reclassifies no transaction. A separate explicit
choice records either an inferred zero remaining tracked balance as a nonposting
dated reference, or an unknown terminal balance. Principal-component closure says
nothing about untracked interest or fees. Source observations remain unchanged,
and residual reviewed books remain visible independently of this assertion.
Correction retains prior closure/evidence history and retires only its own
superseded terminal assertion; actual reopening preserves valid historical facts.
Tracking-only metadata cannot replace an active guided closure: its correction
must use the guided workflow so an unknown terminal assertion cannot disappear.
Later contradictory source activity requires review rather than silently revising
the closure. See the [closure work record](work/2026-12-07-account-closure.md).

Account comparison projects selected accounts independently under one consistent
read revision and common inspection/range. Overlay/stacked presentation shares
locked date axes while retaining per-account measure, coverage, unknowns and
source references. It neither sums incompatible scopes nor infers transfers,
account identity or new financial facts. See the
[comparison/zero record](work/2026-12-07-comparison-zero-closure.md).
Overlay gray bands require every selected account to have a coverage gap. Where
all lack established coverage but at least one has bounded uncertain statement
history, use diagonal hatching instead. Stacked plots retain per-account bands
and patterns. Neither treatment invents complete periods or the absence of source
evidence. Unavailable history cannot establish a shared gap. Closure chart events
retain date basis and provenance. An unknown
actual date may appear only as an explicitly labelled status-known-by marker,
without inventing an actual closure date or moving its zero observation.

Reviewed source closing values are nonposting points under finite family/kind/scope
and sign rules. Capital One printed positive principal owed becomes negative debit;
Wells Fargo loan values are already debit signed. HSA cash components and whole
account/retirement values remain distinct. Raw values, source dates/locations,
normalization and authored source-review context stay separate. Unknown/assumed
endpoints are unavailable; activity exports do not invent statement endpoints.
No full-capture or journal-reconciliation gate is imposed on a nonposting point.
Current values that disagree at one latest date remain a conflict, with no amount
chosen by record ID. Correction/withdrawal preserves history, and withdrawal means
unknown rather than zero. Source/manual zero never proves settlement or fills an
opening. Active source points protect their exact source/section assignment until
retired, including empty sections. See the [source-value record](work/2026-10-25-v2-source-values.md).

Built-in categories have stable semantic keys in a code-owned catalog, with fixed
names and income/expense types. User-defined categories occupy a separate identity
namespace and can extend the catalog without overriding a built-in. The first is
`builtin:loan-interest`, displayed as **Loan interest**. A loan-interest workflow
must post to that built-in; arbitrary expense recategorization is not available
for its interest component. Ordinary expense classification can select built-ins
or user categories and split across them. A matching custom display name neither
establishes built-in identity nor merges previously verified history. Any required
ledger-account creation performed during posting belongs to that atomic write;
explicit source-account binding remains a separate, non-posting decision.
Catalog reads remain read-only.

The catalog currently contains Loan interest only. Explicit category authoring
can materialize this known identity; ordinary posting can create a selected known
built-in inside its own transaction. Failed or stale posting leaves no category
behind. Unknown `builtin:` identities, attempts to rename/retype the built-in and
malformed persisted built-in metadata are refused. Custom same-name categories
retain separate IDs. This catalog is preparation for loan interpretation and
does not admit loan postings on its own.

Changing a category's name/type must not rewrite historical postings. Prevent
reusing evidence between an original and its active replacement. Reconciliation
must be invalidated or reopened explicitly when a correction changes its result.

## Review, reconciliation, and report contracts

Cash-movement reporting requires an explicit set of financial asset accounts;
asset kind alone does not choose cash scope. Common active reviewed non-opening
postings determine exact movement, with known cash categories, owned transfers
and card payments separately classified. Card purchases alone are spending,
without selected-asset cash movement. Different transfer dates retain clearing
and period-boundary effects. Unknown reviewed shapes remain unclassified;
pending evidence, source overlap, capture and coverage prevent certification.
For reviewed settlements, selected financial effects can contain a transfer and
a fee component whose sum is the exact raw movement. One entry remains one
report row; purpose counts can overlap and are explicitly non-additive. A fee on
an unselected/card leg creates no selected cash movement. Residual clearing is
qualified separately from the statement/account's own reconciliation result.
Historical event context outside a report period adds no money. Account choices
must distinguish permitted duplicate names; report refresh failures clear values.
Confirmed MOHELA amount relationships retain one complete bank movement. When
one bank side explains a full lender payment, its printed principal/interest split
can be displayed; a partial lender attribution remains a gross loan-payment
component with unavailable principal/interest attribution. Borrowing proceeds
are not income. Unexplained bank capacity remains separately qualified. Later
unsupported loan/split shapes must extend classification before completeness is
claimed. See the [cash-movement packet](work/2026-10-25-v2-cash-movement.md).

Track independently: balanced/posted state, interpretation review, evidence
allocation completeness, statement reconciliation, source capture, and
coverage/freshness. An equal balance equation does not establish full-page
capture or missing-history coverage.

Reconcile account-level ledger movements against statement membership and opening
and closing balances. Retain unresolved differences with evidence and exact
amounts. Enforce consistent account/currency ownership on statement links. Treat
overlapping exports as repeated observations, not additive activity. A
reconciliation result identifies its cutoff, deterministic rule and input
version; changing relevant entries or review assertions changes that version.
Explicit confirmation can retain a successful check's cutoff, rule, input version,
exact result and journal payload versions as append-only durable history. The
save revalidates its expected input version atomically and requires reviewed
posted interpretations. Failed or stale checks cannot be saved. Capture and
coverage qualifications remain part of the saved result, not implied acceptance.
Identical saves reuse the original record. Later profile-wide input changes
conservatively mark saved decisions stale; originals remain inspectable. Saving
history does not itself invalidate the live version. Latest saved, currently
valid saved and newly computed live cutoffs are separate report fields.
A supporting-repeat decision does not stand in for a source-row allocation.

Expense/income accounts support spending reports; selected financial-account
postings support cash movement. Net worth derives from assets and liabilities,
with unresolved/valuation limits visible. Account selection does not transform
an internal transfer into income or personal spending. Contributions can be
shown separately in liquidity views. Incomplete classifications, scope, currencies,
coverage, and stale inputs must remain visible. Statement coverage cannot
establish accounting correctness by itself. A reviewed journal sum must not be
labeled a current bank balance or complete net worth without the required
opening, source cutoff, pending-activity and coverage qualifications.

`account_positions(as_of=...)` reads current reviewed books through an inclusive
USD accounting-date cutoff in one committed SQLite read snapshot. It retains
debit signs; desktop presentation multiplies liabilities by -1 to show amounts
owed. Recorded sums and opening-based journal positions are distinct. Missing,
stale, future or conflicting opening decisions leave the position unknown;
a valid zero opening is known zero. Pending source counts cover all dates,
including supporting repeats, with unbound rows separately identified. Source
period ends/activity dates, coverage/capture warnings and live successful checks
remain separate qualifications. A live-check cutoff is computed now, independently
of saved reconciliation decisions; neither proves complete history.

Account history includes originals, reversals and replacements, restating the
books by accounting date as they stand now rather than reconstructing what was
known in the past. Same-day date/key running order does not establish intraday
source timing. Different-date transfers retain their clearing amount at interim
cutoffs. These reads do not certify a bank balance or complete net worth.

Accounts also offers a separately labelled reconstructed daily balance. It uses the
admitted parsed statement facts independently of transaction categorization.
Each supported statement reconstructs its own period from its closing balance and
dated source movements, including finite period-end charges. Loan principal uses
the applicable printed principal components rather than gross payments. Overlapping
statements supply alternative evidence, never additional movement to sum twice.
Summary-only investment values do not imply unobserved daily market returns.
Days without available new evidence carry the last established balance forward,
with source completeness, date basis and coverage qualifications retained.

Reviewed reference interpretations take precedence over raw observations at the same
date, with conflicts explicit and raw evidence retained. A new reference governs
its following interval; it does not rewrite earlier history. Differences from the
prior projection are derived balance reference updates, with broken plot segments
and exact supporting detail, never balancing entries. Conflicting evidence leaves
the affected interval unknown until a resolved reference permits recovery. Missing
references leave reconstruction unknown. Valid opening cutoffs remain known-history
boundaries. Source-backed history does not change when rows are categorized or their
journal accounting dates change, provided reference eligibility remains valid.
An explicit backdated journal correction can invalidate a manual opening reference
under the existing stale-opening rules; reconstruction must not keep using that
invalid reference. Statement-backed source movements remain independent of it.
Reviewed books retain their separate exact
original/inverse/replacement arithmetic. This qualified derived view leaves `account_positions` and current
net-worth totals unchanged; their opening requirements still apply. Reduced chart
points are presentation only and cannot serve as exact cross-account report inputs.

## Profile lifecycle

The authoritative profile carries forward through the sole-client source
cutover and schema-38 normalization without reset, reimport or row copying.
Complete immutable SQL journals and ordered postings/allocations are financial
authority; canonical proof JSON is reconstructed only when needed. New command
receipts retain selected intent and exact effects through typed references;
historical receipts and portable domain identities remain unchanged. The 1.x implementation lives in
Git history; private old data remains independent and is not a current writable
format. There is no alternate application mode or legacy ID alias.

The [lifecycle contract](client-cutover.md) defines admission, terminal startup,
backup/recovery and external catalog/preferences/public-trust selection. Schema
34 remains the forward Alembic baseline: small changes migrate existing work.
Pre-baseline schemas remain refused; difficult restructuring/reset requires
explicit owner authorization. Historical shadow conversions and rebuilds are
research evidence rather than current migration requirements.

References informing the design: [GnuCash entry concepts](https://www.gnucash.org/docs/v5/C/gnucash-guide/basics-entry1.html),
[accounts](https://www.gnucash.org/docs/v5/C/gnucash-guide/chapter_accts.html),
[opening balances](https://www.gnucash.org/docs/v5/C/gnucash-guide/cbook-accounts1.html),
and [Actual's transfer/date treatment](https://actualbudget.org/docs/transactions/transfers/).
The accounting and provenance rules above are ParseTrail design decisions.

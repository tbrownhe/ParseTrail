# MOHELA loan activity review

Date: 2026-12-02. Baseline: `77e3f4e`, schema 39 / Alembic baseline 34.
Owner authorization: implement the discussed MOHELA workflow; unsupported rows
remain unreviewed, with no Defer state. Disposable profile copies are authorized.
The source-running app was checked and is stopped. Owner data stays read-only.
Implementation/verification: planned. Owner acceptance, profile activation and
release authorization remain separate from agent checks.

## Evidence and accounting decisions

Read-only inspection of an authorized disposable copy finds 29 unreviewed MOHELA
history rows: 19 disbursements with positive total equal to principal and zero
interest/fee; eight payments with negative principal/interest summing to total
and zero fee; two capitalized-interest notices with all amounts zero. The export
has one explicitly assigned principal-component loan account, observed activity
dates, no reported posting dates/balances or evidence of bank/school destination.
No occurrence matches or loan uses are saved. Detailed export is covered by
synthetic parser tests, with no real detailed export parity established.

- Payments reuse the existing exact lender-only component posting: principal
  reduces debt, interest is an expense and gross uses clearing. An actual paying
  bank row can be matched separately at its own date. No second expense or bank
  entry is invented. Every selected source/component is explicitly confirmed.
- Disbursements admit only the finite observed MOHELA shape above. A destination
  is an authored reviewed claim, never inferred from the word Disbursement.
  Bank-received funding requires selecting an eligible bank account; the known
  lender movement may be posted first and its actual receipt matched later.
- For explicitly evidenced direct-school use, select an expense category and
  enter a supporting destination reference plus review reason. One atomic event
  debits that expense and credits loan principal by the exact source amount.
  It has no bank/clearing leg, tangible asset or transfer-matching endpoint.
  The user must confirm the destination/use; tuition versus other school costs
  is never inferred, and split/fee shapes remain outside this increment.
- Unknown destination stays unreviewed. The two zero capitalization notices
  remain unreviewed with a clear explanation that no quantified change is
  established; generic zero review must not complete them. No new Defer state.
- Activity dates remain observed source dates. Their use as assumed accounting
  dates retains the existing explicit, default-off permission and qualifications.
  No event establishes an opening balance, full capture or complete obligation.
- Existing payment correction/retry and whole-event withdrawal/history remain.
  Borrowing correction uses explicit withdrawal then a fresh reviewed event; do
  not present that two-step operation as an atomic replacement. Withdrawal must
  preserve source-use, relationship and financial consistency safeguards.

## Journey and observable criteria

One Loan activity owning workflow is reachable from statement review and the
selected profile Review row, with that row focused. Labels distinguish payment,
disbursement and capitalization instead of treating every row as a payment.
The landing displays source/account/period and current review state, with readable
amount/date and selected component details. Payments review exact printed splits;
disbursements explicitly select school-direct, bank-received or still-unknown
destination. Unknown closes without saving. School-direct must not expose asset
acquisition controls or appear as a missing bank transfer. Saved means posted;
bank relationship status and remaining unreviewed rows stay distinct.

At 900x672 and 1280x800, retain readable money, scope, blocker/next action and
reachable review/Close controls. Preserve focused row and explicit selected IDs
through sorting, cancellation, refresh and source inspection. Exact confirmation
names the loan, source/reference, destination/category, principal/interest,
accounting-date qualification and all financial effects. Stale/cancel/failed saves
do not silently change interpretations. Full technical proof stays discoverable.

## Implementation chunks and ownership

1. Ledger agent: `core/origination.py` and dedicated MOHELA accounting tests.
   Extend strict disbursement proofs, expense preview/post/retry/audit/history
   and selected bank funding while preserving existing Capital/Wells histories.
2. Root: format-40 preserving Alembic migration and normalized side-fact mode
   constraint; schema versions/fingerprints and migration preservation tests;
   shared store/actor APIs, loan read models, Review owning-workflow routing facts,
   report/export integration, contracts and final logical commits. Historical
   schema-38 creation must keep its registered definition despite current changes.
3. Desktop agent: shared Loan activity landing and MOHELA disbursement dialog,
   profile/statement entry and row-specific action wording, native interaction
   tests. Existing general payment review remains the financial owner for its
   supported shapes; no accounting policy is implemented in widgets.
4. UI/UX owns preimplementation journey review and integrated native critique.
   Independent integrity reviews exact money, source evidence/use, append-only
   history, migration preservation, receipts, stale/rollback and endpoint absence.
   Fresh acceptance checks discovery/comprehension after integration, within tool
   policy and without an implementation walkthrough. No recursive delegation.

## Verification plan and boundaries

Commit this scope before runtime edits. Gate logical commits with focused passing
checks and finish relevant combined integration/native checks with normal GC and
raw process exits. Use synthetic ordinary/direct-school/bank/payment/capitalization
cases plus authorized disposable populated copies. Verify exact category/debt/cash
effects, source consumption, no double spending, zero/unsupported refusal, default
date permission, cross-format overlap refusal, retry, changed binding/preferences,
withdrawal/unlink, failed-write rollback and audit/backup/reopen. Migration must
preserve every existing logical row, identity, financial revision and journal.
Measure routine reads and full UI journeys proportionately; no routine original
blob reparsing or full historical proof reads when normalized facts suffice.
Keep private files/values/identifiers out of Git and routine logs. No live-profile
migration/posting, reset, signing, service change, publication or deployment is
authorized by these development checks. Record actual limits and acceptance here.

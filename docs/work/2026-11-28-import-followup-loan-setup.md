# Import progress, reusable account configuration and loan setup

Date: 2026-11-28. Scope: V2 desktop import/review usability and performance.
Implementation: progress/loan performance fixes implemented, independently
reviewed, committed and verified in the pinned same-profile runtime. Account
portability and asset-purchase implementation approved on November 29; active
execution follows the reviewed proposal and execution section below.
Owner acceptance and release authorization: not claimed.

## Outcome and authorization

The owner reports a batch-progress panel that resizes between files, requests a
portable account-configuration design for future fresh-profile imports, and asks
whether initial borrowing review should be compulsory or optional asset tracking.
Loan setup matching/save/refresh is slow. The owner explicitly authorizes a
disposable copy of the current format-34 profile and leaves two Wells loans
unresolved for measurements. The live database, catalog, preferences and Originals
remain read-only; do not reset, import into or resolve the owner's accounts.

Use one coherent SQLite backup snapshot, then independent disposable copies per
comparison. Keep private data, profiling scripts and raw traces outside Git and
report aggregate timings/counters only. No service, parser signing, deployment or
release work. Runtime activation requires a clean stopped owner app and its
authorized scope; preserve the ongoing import and authored work.

## Cohesive work

1. Stabilize progress geometry across short/long filenames and paths, statuses
   and decision/progress handoffs. Retain readable progress, accessible/copyable
   full paths and results, existing cancel behavior and supported window sizes.
   Desktop owns the progress module and its focused regressions. No accounting
   behavior changes.
2. Measure loan tasks, candidate selection/preview, confirmed save and subsequent
   funding/task refresh separately on the authorized snapshot. Attribute SQL,
   parsing/object construction, repeated history and refresh costs before changing
   code. Ledger owns narrow headless loan changes/tests after the measured cause
   is established; the primary integrates shared APIs/UI only as needed.
3. Independently review material financial/persistence changes and exercise
   stale revisions, rollback, exact financial effects, no duplicate consumption,
   saved history, cancellation and worker/native lifetime. Native inspection
   uses disposable profiles, with fresh discovery for any substantial new journey.
4. Propose portable account configuration, including matching/defaults needed to
   avoid repeated account setup, preview/conflicts, exact data exclusions and any
   small forward migration. This request selects design, not implementation of
   the new import/export feature yet.
5. Inspect why Yamaha creates no origination task. Distinguish supported evidence
   of initial borrowing from an arbitrary purchase/asset decision. Present the
   recommended policy and any accounting/product choice to the owner before
   implementing broader recognition or asset-classification behavior.

The primary owns this record, contracts/status and integrated commits. Specialists
have disjoint write sets and do not commit or delegate recursively. Commit logical
fixes after focused tests; record complete-journey timing and native checks rather
than infer performance from synthetic unit tests alone.

## Verification

Supported `V2ProfileStore.snapshot_to` captures a coherent disposable copy from
the live profile through a read-only connection, with source/target admission,
integrity and foreign-key checks. Capture takes 24.881 seconds; the snapshot is
262,406,144 bytes. This is backup/admission time, not a routine workflow timing.
The owner profile and its ongoing work remain unchanged by development commands.
Raw private copies and traces remain under ignored `scratch/`.

Initial task-list baseline is 6.106 seconds with 300 SELECT and nine WITH queries.
Profiling identifies an eager full-profile rich observation projection merely to
find the finite Capital origination shape, plus repeated full-profile disposition
location reconstruction in Wells proof contexts. One profiled funding read builds
five setup contexts and decodes approximately 128,850 locations. SQL read count
alone understates that Python construction cost. Routine operations do not need
to decode originals or rebuild unrelated rich facts.

### Measured loan-setup result

Bounded source-set SQL predicates project complete rich facts only for supported
Capital/Wells sources. Headers, fragments, components and locations use the same
exact source scope; an empty source tuple means no rows. Wells earliest-source
selection still considers every Wells statement, including ineligible activity
statements. Complete saved/withdrawn origination history and transfer legs remain
validated, with immutable tuple reuse only within an owned, unchanged snapshot/
write epoch. Existing revision, total-change, rollback and audit-namespace guards
invalidate reuse. No schema, index, evidence policy, accounting or consent changes.

Representative same-baseline admitted-store calls, seconds (separate disposable
copies; final optimized direct run includes the transfer-leg reuse):

| Operation | Before | After |
| --- | ---: | ---: |
| Initial task list | 6.108 | 0.661 |
| Funding read | 3.428 | 0.570 |
| Preview | 2.908 | 0.588 |
| Confirmed atomic save | 5.392 | 1.777 |
| Funding reload | 3.496 | 0.601 |
| Parent task reload | 6.202 | 0.645 |

Save plus both reloads falls from **15.090 to 3.024 seconds** (about 80%). Initial
task SELECTs fall from 300 to 119; funding from 292 to 110. Complete saved-history
validation is retained; actual write epochs still require rebuilding changed
proof. Before/after normalized journals/postings/allocations and exact canonical
journal payloads match for all 33 resulting journals on the disposable comparison.

A separate actual `ProfileService`/registered-command run with matching preference
flags measures task **0.546**, funding **0.517**, preview **0.517**, confirmed
current save **1.412**, funding reload **0.528**, parent reload **0.551 seconds**:
**2.491 seconds** for save plus both reloads, including actor serialization/guards.
These are service-operation measurements, excluding GUI paint, not p95 budgets.
The main-window inventory refresh is checked separately through the actual default
service factory and exact `read_set(document_summaries, active_financial_accounts)`:
946 documents / 28 active accounts in **0.489 / 0.494 seconds**. These two reads
occur during concurrent integration testing and are noncomparative. They reveal
no additional multi-second inventory delay. All outcomes are current/read-only;
profile/preferences bytes remain unchanged and service close succeeds.
Default-on full startup admission is measured separately at **9.862 seconds**;
it is not repeated as part of the warm command chain. Service close succeeds.

The first intentionally unresolved Wells account is posted only on disposable
copies. The second remains waiting for funding, without an invented accounting
date; all 1,556 receipts in the current supported inventory differ in amount,
with zero equal-amount candidates on any date and no setup blocker. Date filters
or used-receipt blockers are not hiding an equal-amount candidate. Do not claim
a successful-save timing for that second account. Development never resolves
either account in the live profile.

Focused core gate: **185 passed together, raw exit 0**. An initial new regression
incorrectly called the existing transfer-leg reader outside a required snapshot;
the corrected test explicitly starts its next owned read. Production retains that
guard. Six new source-scope/cache controls pass, followed by the clean 185-case
combined run. The broader integrated run is tracked separately below.

The first 42-file integrated run collected that test before its correction and
finished **582 passed / one stale-fixture failure in 270.30 seconds, raw exit 1**.
Its traceback still executes the previously collected outside-snapshot call even
though line text now shows the correction. A fresh primary six-case run passes
in 3.34 seconds, raw exit 0; the clean 185-case gate above also uses the corrected
fixture. A fresh coherent 42-file run follows with all writers frozen, rather
than describing the earlier run as wholly passing.
That final run completes **583 passed in 249.11 seconds, raw exit 0**, with normal
GC and no native fault. It covers loan/origination, transfer planning/corrections,
resolution, extraction facts/canonical identity and storage consumers together.

Independent integrity review finds no actionable issue. Eleven public-synthetic
probe groups pass (six origination/source groups in 2.68 seconds; five populated
transfer-leg groups in 3.80 seconds, both raw exit 0): complete/withdrawn off-scope
history, failures not cached, owned/audit namespaces, unowned transaction guards,
real withdrawal/savepoint rollback, exact restored journals/source consumption,
external WAL revisions and persisted corruption. Private archive measurements
are implementer evidence, not independently repeated performance attestations.

Native Windows loan-task/funding packet: **15 passed in 10.16 seconds, raw exit
0**, normal GC, actual GUI-thread disposal and service termination. Primary
screenshot inspection confirms readable task prerequisites, qualified statement
and accounting dates, explicit receipt/assertion/preview/confirmation, posted
history and unchanged source-only waiting states. These are scripted functional
checks of existing journeys, separate from owner acceptance and end-to-end
populated GUI-paint latency.

### Progress geometry and unchanged modal return

- The compact panel reserves fixed text regions: a visually elided filename with
  full accessible name, a read-only selectable full path, two phase lines and a
  five-line scrollable/selectable result area. Removing content-driven
  `adjustSize()` on each handoff holds the actual native dialog at **600 by 302**
  for short/long Unicode filenames, phase/result changes and cancellation.
- Focused import packet: **28 passed in 12.85 seconds, raw exit 0**. Native
  Windows geometry packet: **two passed / one clipboard-only skip in 1.18 seconds,
  raw exit 0**; actual-workspace import/review handoff: **two passed in 4.78
  seconds, raw exit 0**. Screenshots at 1,050 by 700 and 1,280 by 800 parent sizes
  use Segoe UI 9, 96 DPI, DPR 1. Primary and desktop inspections confirm readable
  cancellation/recovery guidance, stable button/progress positions, full path
  selection and keyboard Tab behavior. The test completes native Hide delivery
  before re-show, matching the production queued handoff.
- Windows clipboard copying is separately limited by external COM
  `0x800401d0` (OpenClipboard failed), including an outside-sandbox native check.
  Exact copy passes offscreen; native selection equals the full original path.
  The geometry assertions remain enforced independently of clipboard availability.
  Other-platform/scaling/accessibility and owner acceptance are unperformed.
- Returning from loan-setup inspection now compares the existing DB/WAL freshness
  hint and suppresses parent/window refresh when nothing changed. This never
  grants posting authority: reopened child workflows still read through the
  service and confirmed writes retain their current proof/transaction guards.
  Twelve desktop checks pass with raw exit 0, including Cancel → zero refreshes,
  a real committed save → one refresh, and whole save/withdraw → one refresh with
  exact retained history and two/four journal entries respectively. Actual
  external-connection writes are detected too; child disposal stays GUI-owned.

### Same-profile runtime handoff

Implementation commits: `ed6f0e5` (progress geometry), `4272c01` (loan proof/history
reads) and `3c5bce7` (unchanged modal return). Each has passing focused gates and
hooks; the final integrated 583-case run precedes these commits. Proposal/scope
record `662b833` was committed before implementation. All writers and test runners
were stopped before commit hooks could temporarily stash unrelated changes.

The owner app is already stopped; scoped process/sidecar checks confirm it before
the update. The independently reviewed one-time update script, SHA256
`8b92fe53bf90f3e56187438942a4b3e148d5cff50cb8c42d59ca2a3d2633d85c`,
defaults to read-only. Its dry-run and authorized apply both pass with raw exit 0.
Apply performs full read-only admission/integrity/foreign-key checks, copies only
committed public runtime files, preserves installed public trust and authenticates
the current catalog. The previous manifest is backed up; an atomic manifest
replacement is the last activation step. No database reset, migration, row copy,
financial mutation or old-runtime fallback is introduced. Failure-path fault
injection is not performed; pre-activation failures leave the old pointer intact.

The usual launcher now pins source `3c5bce797059c139f0391ba435d428c3691819bd`.
All **397 runtime/control files** match manifest hashes. The populated format-34
owner database remains byte-for-byte unchanged, retaining **946 sources, 31
journals and 30 account/category/control rows**. All **946 Originals**, current
catalog/settings path/content hashes and **23 authenticated parser formats** are
preserved. A subsequent separate verification invocation checks every installed hash,
profile identity/counts, absent SQLite sidecars and unchanged filesystem inventory,
and imports all six changed production modules from the actual pinned runtime;
raw exit 0. Development scripts and private test copies remain ignored, outside
the shipped application. No live owner app launch or owner acceptance is claimed
for this update; native checks above use disposable profiles. The owner can start
the same launcher and continue their existing work.

## Account setup portability proposal

Owner refinement: keep the exchange format a simple fixed-schema JSON document,
with a format identifier, integer version, institutions and accounts arrays.
No plugin format, arbitrary schema mapping or general migration framework is
needed. Validate the complete file before an idempotent, confirmed import. The
matching-identity detail below is account metadata inside this fixed schema.

Provide **Accounts → Export account setup… / Import account setup…**, with Import
also discoverable on an empty Accounts page. A bounded, versioned UTF-8 JSON file
contains stable public account keys, nicknames, institution references, currency,
kind/product/tracking scope and explicit matching identities. Custom institutions
need their registry metadata; signed catalog institutions must remain compatible.
Do not export database-local integer IDs, source bindings/locks, documents,
balances, openings, asset valuations, journals, interpretations, histories,
catalog/signing keys or automatic-posting/date permissions. State plainly that
the local file can contain full account numbers; do not transmit it to a service.

Import previews **Add / Already present / Conflict** with masked identities and
deliberate reveal. Identical repeated import is a no-op. Never merge accounts by
nickname, overwrite financial classifications or choose an ambiguous identity
silently. Conflicts require explicit skip/mapping before one atomic, current-
revision-guarded apply. Existing posting/date permissions remain independent.
Fresh document imports establish their own real evidence and source locks.

Current account scalar records alone can round-trip without schema changes, but
do not satisfy the whole request: remembered matching also uses source bindings
and consolidated members. Preserve that useful configuration as explicit authored
matching identities rather than exporting evidence history. A small forward
Alembic migration can add an `AccountMatchingIdentities` relation owning the
account FK, institution/classification/scope and full/abbreviated/opaque identity
form/value. Export canonical validated aliases and require explicit confirmation
to save them as configuration; never guess a full number from a last-four value.
Existing full-number Wells requirements, abbreviated-number opt-in and ambiguity
guards continue to apply.

Suggested subsequent implementation chunks:

1. Define bounded portable codec, deterministic identity/conflict policy and
   forward migration for authored matching identities; verify no financial rows
   or standing permissions are created and migration preserves existing work.
2. Integrate these identities with existing account matching, preserving unique
   compatible matches and explicit unresolved cases. Test consolidated aliases,
   opaque IDs, duplicate names and last-four collisions.
3. Build local export/import preview and atomic apply, then independently test
   fresh-profile configuration → batch import, repeated import, conflict/cancel,
   stale revisions and native discoverability. Never import the owner's actual
   documents or reset their current database as a side effect of feature tests.

This proposal is recorded for discussion; account-setup import/export is not yet
implemented in this performance-fix packet.

## Borrowing recognition and optional asset purchase proposal

Keep evidenced initial borrowing as a visible, **deferable** setup task. Import
success must not depend on choosing an asset destination or completing borrowing
review. A first known liability balance alone does not establish a loan date,
disbursement or complete acquisition cost. Preserve **Review now / Later**,
pending counts and a discoverable return to outstanding setup.

The owner proposes a distinct outlay type for moving value into an illiquid asset.
Agent UI design and ledger review agree on **Asset purchase**, alongside **Expense**
and **Transfer / card payment** in the existing Type dropdown. It uses a named
tangible-asset destination instead of an expense category. The selected statement
row supplies the funding side; the explicit reviewed interpretation supplies the
asset destination. No second imported statement or unresolved-transfer matching
step is required. No transaction-size threshold controls eligibility.

The owner explicitly chooses to **count asset purchases in a separate budget
group**, while excluding them from expense totals. This is the controlling product
decision for the following plan; no runtime behavior is changed by this proposal.

### Review journey

1. Select an eligible outlay at statement or full-profile scope, then choose
   **Asset purchase**. This works for supported cash/card and account-total
   register outlays; specialized loan-principal/interest rows retain their owning
   workflows and proof requirements.
2. Replace Category with **Asset**: choose an existing named holding or
   **Create asset…**. Creation needs a nickname such as Gold watch, Motorcycle or
   Gold holdings. Valuation is optional and separate. Cancelling the review set
   must not leave an accidentally created asset; stage new asset drafts with the
   review and create only those referenced by the confirmed set.
3. Stage through the existing review-set workflow. Preserve exact row selection,
   descriptions, source/date qualifications and per-row edits. A batch can target
   one explicitly chosen existing asset; preview states the selected count and
   total added cost. Never silently combine purchases into a newly created asset
   or generate separate assets from description clustering. Separate assets can
   be staged individually and confirmed together.
4. Preview shows source account, amount, accounting date, asset destination and
   effects on expense, asset cost, debt/cash and the Asset purchases budget group.
   Confirm once; the saved row names its asset and offers **View asset**.
5. A posted expense can change to Asset purchase in the same review flow. Preview
   explicitly removes the old expense interpretation and replaces it atomically.
   Preserve original history, exact source/date ownership and one active use.
   Changing the destination or returning the row to review uses the same guarded
   correction/withdrawal protocol.

### Financial and reporting model

| Reviewed source | Balanced effect | Expense | Asset purchases budget |
| --- | --- | ---: | ---: |
| Checking outlay 5,000 | Debit watch asset 5,000; credit checking 5,000 | 0 | +5,000 |
| Card purchase 5,000 | Debit watch asset 5,000; credit card liability 5,000 | 0 | +5,000 |
| Later card payment 5,000 | Debit card liability 5,000; credit checking 5,000 | 0 | 0 |
| Reclassify posted expense 5,000 | Exact inverse of original plus replacement asset journal | −5,000 adjustment | +5,000 |

Examples use synthetic amounts in one currency. The correction moves the same
amount from the expense budget group to Asset purchases on the original reviewed
accounting date; it does not increase total budget usage or change the source
cash/debt effect. Only the corrected classification remains active.

Keep three concepts separate:

- **Recorded acquisition cost:** exact reviewed amounts allocated to this asset.
  An addition need not establish the complete original price of an existing
  asset. Never label a financed portion as its full purchase cost.
- **Estimated current value:** a separately authored dated estimate, optionally
  with the existing annual rate. The watch is not described as worth 5,000 merely
  because that amount was paid. Book cost and estimated-value totals remain
  distinct; unavailable value keeps its qualification rather than becoming zero.
- **Financing:** a distinct borrowing/card-liability event. A generic card
  purchase does not create another loan. A loan cash receipt may fund a later
  purchase, but only the acquisition counts in the Asset purchases budget group.

A nickname alone does not establish a complete zero opening or an inception
date. Distinguish creating a new holding from adding cost to an existing item;
either explicitly confirm inception/completeness or label the result as recorded
acquisition cost with prior cost unknown. Estimated-value net worth must not
silently substitute book cost for a missing current valuation.

Asset purchases are visible in total budget usage and a dedicated **Asset
purchases** planning group, with their own target; they are absent from ordinary
expense totals. Pure cash-flow views still show actual cash movement on its real
date: a card purchase affects the budget now and cash when the card is repaid.
The repayment is not another acquisition or budget outlay. Keep material date and
coverage qualifications beside those different measures.

Existing explicit loan-to-asset allocations must feed the same acquisition
projection exactly once. Complete acquisitions count their exact cost; a recorded
financed portion counts only that known amount, visibly qualified as partial with
the remainder unknown. Financing and downpayment legs must not separately count
the same acquisition again. Estimated values never fill missing cost or create
funding. Do not relabel generic asset purchases as loan origination.

### Implementation chunks and verification gates

1. **Acquisition foundation and small forward migration.** Add a typed acquisition
   interpretation/history and queryable projection linking the qualified source
   row, source account, asset destination, exact cost/date, journal and immutable
   review version. Extend ordinary selections/capabilities/effects with a distinct
   asset destination rather than putting a financial account in `category_id`.
   Existing balanced postings can represent the money; journal/source allocation
   validation needs the explicit new interpretation shape. Backfill typed links
   to existing confirmed and retired financed-asset journals without rewriting
   decisions, creating journals or consuming evidence again. Preserve the populated profile;
   no reset or pre-baseline compatibility path.
2. **Complete review slice.** Implement full-source-row cash/card and eligible
   account-total register allocations, exact selection/staging, new asset drafts,
   same-set confirmation, expense reclassification and withdrawal at both scopes.
   Stale profile/source/binding/destination changes refuse before writes. Repeated
   confirmation is idempotent; failed mixed sets roll back every effect and draft.
3. **Budgets, assets and reports.** Project acquisitions directly from normalized
   saved facts/journals. Add a planning-only Asset purchases group/target instead
   of manufacturing an expense category: current category budget rates only own
   income/expense categories. Show recorded cost/history separately from dated
   values. Verify that reclassification moves budget usage, repayment adds none,
   and existing financed allocations do not duplicate cost. No routine source
   object reconstruction or original parsing.
4. **Returns and integrated usability.** Before calling the purchase lifecycle
   complete, support a linked full purchase return: exact credited cash/card
   effect, reduction of recorded asset cost, and negative Asset purchases budget
   activity on the actual return date. This is not income. Use an
   **Asset purchase return** type on supported incoming/refund rows,
   selecting the original acquisition rather than an unrelated asset balance.
   Bound the return by the remaining refundable recorded purchase cost.
   Distinguish a return from correcting an originally mistaken classification.
   Review remaining ownership/value explicitly: a refunded purchase must not leave
   an old estimate silently counted as the current value of a returned holding,
   or automatically close a pooled holding that still contains other purchases.
   Independently verify
   source consumption, migration, rollback, reopen/backup/restore and repeated
   correction. A fresh UI-focused agent discovers the complete journey from
   screenshots, including cancel, batch staging and saved-asset access.

Split outlays, partial returns, multi-source acquisition assembly, sales/disposals,
gain/loss handling and automatic suggestions are subsequent bounded work. Unknown
costs, interest/fees or sale proceeds are not silently assigned by the MVP. Any
unsupported return/disposal remains explicitly unresolved rather than being
misrepresented as ordinary income or an unrelated refund.

Current finite setup discovery covers Capital Amount Financed and Wells deferred
funding shapes. Yamaha's account-total loan register is a separate interpretation;
the snapshot contains 37 Yamaha sources / 74 account-total activity rows and no
Capital-style Amount Financed row. Its absent prompt follows the current finite
capability, rather than a hidden failed match. Supporting an evidenced Yamaha
origination needs its own accounting/evidence shape. Do not broaden parser or
accounting policy merely to make all lenders display the same task.
An actual supported Yamaha account-total purchase row may instead be eligible
for explicit Asset purchase during ordinary review; implementation must verify
its exact source semantics. A first-known balance alone is never such a purchase.

This remains a reviewed implementation proposal. No production code, migration,
live profile or runtime has been changed in this planning follow-up.

## November 29 approved implementation

The owner approves implementation of the fixed-schema account setup exchange and
Asset purchase proposal, including the chosen separate budget group. The earlier
planning-only statements above describe that checkpoint, not a current stop gate.
Preserve the populated format-34 profile through a small forward Alembic migration;
no reset, pre-baseline conversion or compatibility fallback. Current owner data
remains read-only during development; test on synthetic/disposable profiles and
the task-authorized snapshot only. No service, signing, publication or release work.

Ownership and cohesive gates:

1. Ledger owns the acquisition domain, ordinary-change/core store integration,
   schema/revision/backfill and budget/financial projections. It is the sole
   writer of shared schema/store files, including authored account-matching
   identities requested by the configuration worker. Freeze baseline 34; append
   revision 35 with independently computed exact DDL fingerprint. Verify unchanged
   previous rows, exact journals/source consumption, corrections, returns,
   rollback, reopen and backup/restore.
2. Account-configuration worker owns the bounded fixed JSON codec, deterministic
   export/preview/atomic import, authored matching identities and the account-import
   matching integration, with no financial data or standing permissions carried.
   Verify malformed/conflicting/duplicate/stale/idempotent behavior and unique
   compatible matching after a genuinely fresh import of the configuration.
3. Desktop owns GUI integration at both review scopes, staged asset drafts and
   destination fields, full-return selection, budget/asset presentation and local
   account setup actions/preview. Preserve exact selection and cancellation,
   keyboard/visual usability, worker completion and GUI-thread disposal. Establish
   headless DTO/command contracts before dependent UI implementation.
4. Primary owns command registry, cross-component contracts, integrated checks,
   this record/status and logical commits after focused gates. Independent
   financial/persistence review follows the implemented changes. A fresh
   UI-focused agent then discovers the complete integrated journeys through
   screenshots; resolve significant findings and recheck native lifetime/exits.

Commit this scope/ownership update before source changes. Serialize shared
dependencies; no specialist commits or recursive delegation. No owner-profile
mutation or runtime activation occurs before the integrated result is concrete,
verified and the owner app is safely stopped. Record activation and owner
acceptance separately from automated/native verification.

# Import progress, reusable account configuration and loan setup

Date: 2026-11-28. Scope: V2 desktop import/review usability and performance.
Implementation: progress/loan performance fixes implemented, independently
reviewed, committed and verified in the pinned same-profile runtime. Account
portability and asset purchases/returns are implemented on November 29 with
forward migration 35. Fresh native discovery/recheck and independent reviews are
complete. Following direct owner authorization, the existing profile is migrated
to 35 and its pinned runtime updated with every original row and all Originals,
catalog and settings preserved. Verification details follow below.
The November 29 annual-change follow-up is implemented/tested below; fresh
discovery and the first-review note/default fix are verified. Their runtime-only
update is activated after owner-confirmed closure on November 29, bundled with
the original-navigation handoff and preserving exact schema-35 database bytes.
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

### Implementation verification in progress

- Fixed JSON codec is bounded at 2 MiB with strict keys/types, duplicate-key and
  nonfinite-value refusal. It retains portable public account keys, authored
  matching identities and their original institution/classification context;
  context changes make aliases inactive rather than retargeting them. CSV inputs
  do not acquire PDF institution authority. Configured aliases preserve full-ID,
  abbreviated-match consent and ambiguity guards. Account core: 35 focused and
  88 existing/import/matching/consolidation checks pass with raw exit zero.
- Root local-file publication/read adapter passes six checks: bounded reads,
  strict schema, cancellation/failure preserving old files, atomic JSON export
  and explicit command shapes. No profile connection or GUI-bound callback enters
  file workers. Normal save-dialog overwrite confirmation remains with the GUI.
- Acquisition foundation uses exact normalized journal links and separate asset
  destinations; tangible accounts alone have no statement-backed source identity,
  and all ordinary funding still requires its exact source allocation. Missing
  typed asset records refuse common monetary reads. Newly appended optional
  financial command fields omit only their exact new defaults, preserving old
  receipt grammar/bytes rather than rewriting historical financial decisions.
- Independent review catches and rechecks same-day valuation recovery, retired
  budget-history visibility, full-return/qualification validation and export scope
  wording. Explicit valuation review now appends immutable acknowledgments of the
  return sequence, including reconfirming an identical historical value point;
  no fake later date, rewriting or automatic zero estimate. A later/backdated
  newly recorded return requires review again. Retired/unconfigured purchases do
  not invalidate a known budget target; active purchase/return pairs still show.
- Revision 35 remains additive to the frozen `v2_0034` baseline. Its current DDL
  fingerprint is
  `0dae7abc4e5769f57dd2561b9ce756fe751db36fd755d95a67de9d5fd02975b4`.
  An earlier uncommitted candidate fingerprint is superseded by the valuation-
  acknowledgment table; no compatibility path for that disposable candidate is
  added. The owner profile remains at its unchanged installed revision during
  development.
- Two public synthetic SQL fixtures are generated with the actual prior pinned
  format-34 public runtime. They retain an ordinary review receipt, expense
  correction, renamed category/budget, pending transfer and financed acquisition
  history including retirement and independent valuation. SQL replay matches the
  frozen baseline fingerprint. All prior rows/journals/receipts are checked across
  migration and failure rollback; only derived acquisition links are backfilled.
  Migration/file packet after acknowledgment DDL: 55 passed in 39.66 seconds,
  raw exit zero.
- An authorized 946-source / 31-journal disposable format-34 snapshot migrates
  without changing any original table row; a fresh profile restores all 28
  exported financial accounts from 13,279 JSON bytes, repeats import without a
  write, and contains no sources or journals. Source snapshot bytes are unchanged.
  The final revision-35 repeat passes in 41.992 seconds including backup,
  migration, protected-row comparison, configuration restore and explicit audit.
  No live owner rows, Original files, settings or catalog are changed.
- Desktop checks exercise source and profile scopes, staged UUID asset drafts,
  cancelled creation, explicit same-name separate assets, atomic card expense
  correction, full returns, cost/value distinction, masked account import,
  conflict skips and real workspace JSON file actions. Native captures at both
  supported sizes pass initial checks; final native and fresh uncoached discovery
  remain required, along with final integrated regression and logical commits.

These are intermediate evidence, not a claim of final completion, owner
acceptance, live-profile migration or release authorization.

### Integrated verification and commits

Core foundation is committed as `6598d4f`; desktop integration as `7c5b41c`.
Both pass changed-file hooks. The frozen baseline SQL fixtures use deterministic
gzip to preserve exact schema bytes through text-formatting hooks. Migration
checks after that packaging change: 49 passed in 26.58 seconds, raw exit zero.
Core integration: 163 passed in 76.17 seconds; final provenance/export checks:
19 passed in 9.20 seconds. Native desktop packet: 15 passed in 13.00 seconds,
raw exit zero, Qt 6.11.2 / Windows at 96 DPI with Segoe UI 9, 1050×700 and
1280×800. Related desktop regressions: 67 passed in 38.43 seconds. Independent
financial/persistence review reports no remaining actionable finding after its
targeted correction and return/value rechecks.

The complete 3,421-test V2 selection is running against isolated profiles with
normal GC. Fresh screenshot discovery uses a separate public synthetic profile,
two signed-catalog Chase PDFs and metadata-only setup JSON. The first sandbox
launch is invisible to desktop inventory and closes with raw exit zero; the
visible host launch then proceeds. The isolated HOME has no Windows Desktop
folder, producing a native picker warning; the reviewer dismisses it and selects
the permitted JSON without feature coaching. This environment artifact is recorded
separately from product task discovery. No owner app or private profile is used.

Fresh discovery so far confirms metadata-only restore, a repeat import with zero
additions, automatic matching of both subsequently imported PDFs, and readable
asset confirmation with the separate budget effect and cost/value distinction.
The reviewer cancels a staged new asset, clears the unsaved set and recovers
without a saved review. Screenshots then turn black following detected desktop
input/display change; further native input pauses pending the owner's desktop-ready
reply. The saved purchase/return/value/budget portion remains unverified by fresh
discovery at this checkpoint. Scripted native coverage is separate evidence.

Dependent demo tooling now checks actual `user_version` against current schema
and expects format 35 in its generated manifest: four existing checks pass in
13.86 seconds, committed as `381c053`. The one-time same-profile handoff remains
unapplied while its read-only preflight, synthetic rollback/activation tests and
independent review run. A Windows rollback file-handle issue is found in the
disposable handoff tests; it is not a live-profile failure. Do not claim activation
or complete UI discovery until their remaining gates pass.

Handoff helper preparation is now frozen (SHA-256
`affdc912f1fa92ca38564d027c2eb2264d5b764b1e012f8e8c66ff42332d35d3`).
It defaults to read-only, requires the locked interpreter/stopped app for apply,
backs up original database/control bytes before the in-place forward migration,
verifies every original row and preserved input, and activates a strict-35 launcher
through the manifest last. Eight synthetic success/failure phases and three handle
lifetime cases pass, raw exit zero, with normal GC. The earlier replacement failure
is reproduced by an intentionally unclosed raw fixture connection and disappears
when that exact connection is closed; ordinary store/audit contexts permit immediate
replacement. No product store lifetime defect is established. The final retained
synthetic harness SHA is
`334d20885500ba7669134bcdf4a14639cbc8131a2e732ec26f4187cbe71fe777`.

Independent replay covers the same eight phases and handle distinction, plus
running-app, stale-database, changed-settings, WAL, hardlink and modified public
runtime/trust guards, all before staging writes. Old-34 controls refuse committed
35; new controls refuse an old manifest. Uncertain committed migration/activation
is retained for explicit recovery rather than automatically overwritten. Process
checks are point-in-time: the app must remain closed through activation. Owner
read-only preparation verifies format 34, 946 Originals, 23 authenticated parser
formats and 402 public runtime files; no owner mutation or launch occurs.

### Final regression checkpoint; desktop-dependent work remains

The complete 3,421-item V2 selection finishes in 1,187.97 seconds with 3,412
passed, five skipped and four failed assertions (raw exit one). Two tests still expect baseline
34 to be the current head; two retain the pre-acquisition SQL budget. These are
corrected in `cce074c`, without a production-code change after the full run:

- Head DDL is compared with the independently frozen 35 fingerprint, while the
  baseline-34 identity/fingerprint stays exact. An unstamped head-shaped file is
  explicitly refused, and only the registered 34→35 branch is present. Schema
  plus complete migration packet: 56 passed in 34.32 seconds, raw exit zero.
- Actual traces at one and 20 sources are full 18/18 and selected 14/14 queries.
  The test requires exactly one typed-acquisition inventory query and one physical
  count/completeness guard, then preserves the previous 16/12 budget for all other
  reads. No evidence/BLOB authorizer guard is removed. Acquisitions, compact reads
  and ordinary changes: 39 passed in 16.74 seconds, raw exit zero. This proves
  bounded query counts, not large acquisition-inventory decode/memory limits.

All four originally failing cases pass in those focused repeats. The entire
20-minute selection is not rerun for these test-only changes; do not describe the
original process as an all-green run. Its five skips are two optional NSIS release
checks, two unavailable native symlink probes and a Win32 message test excluded by
the offscreen platform. Eleven existing Qt activation deprecation warnings remain.
Changed-file hooks pass on every implementation/test commit.

Fresh discovery remains partial: the saved watch/camera purchase, expense
correction, linked return, original/history, zero-value acknowledgment, budget and
keyboard/resize goals still require desktop access. A readable ~1050×730 layout
was observed; staged-row descriptive width required horizontal scrolling, a minor
finding to recheck in the remaining native pass. Automated native tests separately
cover these financial behaviors and both supported sizes. The public practice app
remains open and idle; its final process exit is not yet established. Resume the
same fresh reviewer after explicit desktop-ready confirmation; do not infer it
from elapsed time. No significant blocker was observed in completed native goals.

The selected TODO stays active. No owner database, runtime, settings, catalog or
Originals are changed by this implementation checkpoint. After fresh discovery and
any necessary fixes, rerun read-only handoff preparation at final committed HEAD,
verify the same reviewed helper SHA and closed owner app, then use the explicit
locked `client/.venv/Scripts/python.exe -B scratch/prepare_asset35_owner_handoff.py
--apply --confirmed-stopped` for the authorized same-profile handoff. It must remain
unapplied until those gates pass. Power-loss durability, other native platforms,
owner acceptance and release authorization are not established here.

### Desktop-ready continuation

The owner explicitly confirms desktop availability. The same fresh reviewer
resumes without source inspection or control coaching. Watch purchase and its
linked full return save successfully; completion names the next statement and
offers the prior source. Original purchase/return cost and budget effects are
clear. The original PDF and page text are discoverable from acquisition history.
Creating Shopping immediately selects that category on returning to review.

Automatic approval review refuses an optional two-row synthetic expense save.
The reviewer cancels, removes the book from the unsaved set and uses the permitted
single-camera path instead. Expense-to-asset correction shows one reversal and
replacement, retained date and zero net card movement before saving. No rejected
action is retried through another tool. Fresh batch selection/preview is observed;
batch posting retains its separate scripted-native evidence.

Primary read-only admission/audit corroborates the actual practice database:
two sources, three active typed purchase/return records, watch cost zero, camera
cost $250, October expense total zero and no persisted cancelled draft account.
An initial probe omitted the required explicit report date interval; correcting
that probe yields raw exit zero. It is not a product failure.

After saving the independent zero watch value, the fresh reviewer observes the
table highlight on Camera while the editor remains Gold watch. The saved target
is correct, but inconsistent selection is an actionable usability/target-context
finding. Desktop owns a narrow table/combo identity synchronization fix and
regression: retain explicit ID through sorting, save and refresh; clear selection
for a new draft; suppress render signals and prevent write-time retargeting.
Independent review and fresh native recheck are required before handoff. The
current public practice process remains retained for a verified normal close.
Read-only owner preflight at committed `5819cbe` passes again with no mutation;
the normal owner process is absent. Recheck current state after the UI fix.

### Verification complete; live handoff requires explicit authorization

Selection alignment is fixed in `9f64afd`. A private view identity follows the
table/editor and explicit new-draft selection; the public last-saved/preseed result
remains separate for the loan-setup caller. Independent review catches and resolves
an intermediate caller-contract regression before commit. External preselection,
sort-induced row movement, value saves, manual choices, refresh, clearing selection
for Create and write-time disabling are covered. Seven focused offscreen and seven
Windows-native checks pass, as do 36 combined asset/support/origination desktop
checks in 23.80 seconds, all raw exits zero. GUI-thread destruction, native
invalidation and service cleanup are asserted with normal GC. Changed-file hooks
pass. No financial/core/schema changes accompany this fix.

The fresh screenshot reviewer completes the synthetic lifecycle: metadata-only
restore and repeat import, two-PDF matching/filing, cancelled asset draft, saved
watch purchase/full return, camera expense-to-asset correction, cost/history and
read-only original inspection, independent zero value, persisted unknown camera
value, a $1,000 October planning target with $250 usage/$750 remaining, and $0
expenses with the pending book row qualified. Keyboard selection, arrows/Enter,
Tab focus and Escape work. Client sizes 1050×700 and 1280×800 are inspected
(outer captures 1052×732 and 1282×832). Primary read-only admission/audit confirms
all saved costs, typed source provenance, zero/unknown values, budget amounts,
one pending row and no persisted cancelled draft.

The fixed-build fresh recheck confirms aligned opening/row/sort selections and
cleared selection/history action for Create. Automatic approval review refuses a
redundant same-zero value save as unnecessary persistent history mutation; it is
not retried. Thus fresh save-refresh after the fix is not observed, while the
separate native regression packet actually exercises saving and refresh. The
earlier optional two-row fresh save also remains unperformed; safer single-row
correction and separately scripted batch posting supply distinct evidence.

At minimum width, long staged choices require horizontal scrolling and abbreviate
merchant/status text. Actions remain reachable and exact confirmation exposes full
details; the reviewer reports scanning inconvenience without task or comprehension
failure. The wider window fits current saved rows. This remains a layout limit,
not a hidden completion claim. First close warns about unsaved review choices and
explicitly discards them; its cause is not reproduced. The fixed relaunch closes
without that warning. Both native processes exit zero, including the combined
history/PDF/value/budget journey. Screenshots are in the reviewer tool transcript;
large-list/exhaustive accessibility, human comprehension and other platforms are
not established.

The reviewed handoff helper remains unchanged. Final read-only preparation at
`9f64afd` passes: exact format 34/profile identity, 946 Originals, 23 authenticated
formats and 402 public runtime files. An owner-process inventory reports no owner
app running. The attempted host `--apply --confirmed-stopped` command is rejected
before process creation by automatic approval review: live owner database/runtime
mutation is consequential and distinct from implementation/testing approval, and
direct authorization for that application is required. No alternate or indirect
execution is attempted. No backup, staging, migration, controls or manifest writes
occur. A subsequent read-only preparation passes again, confirming the installed
format-34 state. Explicit owner approval is now the only live-handoff gate;
recheck stopped state, reviewed helper SHA, final committed source and current
profile before any approved apply. The selected TODO remains pending that action.
Agent verification is complete within these limits; owner acceptance, power-loss
durability and release authorization remain separate.

### Authorized same-profile update completed

The owner explicitly states: “You are authorized to run the db and runtime
update.” The original reviewed command is then run directly, with the same
helper SHA and locked interpreter; no workaround for the earlier rejection is
used. It completes with raw exit zero and status
`schema35-runtime-activated-existing-profile-preserved-not-launched`.

Installed source is `4103a28a57e27d8fc634d5221090943f04d634c7` with 402 public
runtime files plus three verified launcher controls. The existing profile is
upgraded in place from 34 to 35 with its identity and every protected old
table/column value preserved. Its current 946 sources, 1,668 journals and 34
accounts remain unchanged; one derived financed-acquisition link is backfilled,
without a new journal. The owner's categorization has advanced since the earlier
31-journal disposable baseline; that old snapshot is never used as a data source
for this handoff. Originals, installed signed catalog and independent settings
match their pre-upgrade digests.

The verified original database and launcher/manifest controls are retained under
`offline-backups/format34-before-assets35-20261129T104807Z-1a5c95d2` in the existing
owner workspace.
The completion report records original/new hashes and preservation results. The
manifest is activated last, and `Open-ParseTrail.cmd` remains the normal entry.
The app is not automatically launched. Independent post-update verification
passes with raw exit zero, using immutable/read-only/query-only connections to
both owner and backup databases. All 75 original tables' columns and row digests
match the backup and pre-upgrade report; UUID and all 1,668 journals are unchanged.
The one derived acquisition matches its pre-existing financing event/journal and
record hash. All 405 installed file hashes/sizes match the manifest and clean
`4103a28` source; strict-35 launcher, public trust and signed catalog are verified.
Originals/catalog/settings match preserved digests, database/report hashes remain
stable, sidecars are absent and host owner-process checks are clear before and
after verification. The aggregate evidence stays in ignored scratch storage;
private values are not published. No further live mutation is planned.

Implementation, native discovery/recheck, independent integrity/recovery and the
explicitly authorized same-profile handoff are complete. Clear only this task's
selected TODO entry. The owner can continue through the unchanged launcher path.
Owner UI acceptance, other-platform checks, power-loss durability and release
authorization remain separate; the recorded native/tooling/layout limits persist.

### Annual change available during asset-purchase creation

The owner reports that an asset created while classifying a purchase offers no
annual change in value. All tangible assets already support dated independent
values and optional signed annual rates; the purchase draft dialog exposes only a
nickname. This follow-up closes that creation/discovery gap, without modifying
the owner's actual asset or assuming a value/rate for it.

Design review selects the existing value model, with no schema change or separate
rate-only policy: a rate needs a dated starting value. New-asset drafts gain an
unchecked optional dated-value/annual-change group, blank amount/rate, today's
explicit value date and an editable valuation note. Purchase cost never becomes
an automatic estimate. Blank rate remains unknown, zero flat, negative decline
and positive growth under existing exact validation. An asset is still created
only at confirmed review-set save, together with its optional estimate atomically.
Confirmation must expose the exact independent date/value/rate/note once per new
asset. Reopening a draft preserves its ID and allows correction without creating
another holding; cancellation preserves the previous proposal and writes nothing.
Existing assets gain a recognizable value/annual-change action and saved rate
display; edits remain explicit dated estimates, not inferred cost or depreciation.

Cohesive ownership/gates, with one writer per shared file:

1. Ledger owns the typed optional valuation proposal on ordinary selections,
   validation/preview/apply, receipt accounting/proof and focused core tests.
   Preserve all previously saved receipt hashes by omitting only new exact
   defaults. Validate same-draft consistency and count all atomic writes. Reuse
   existing TangibleAssetValues; no reset/migration or owner asset mutation.
2. Desktop owns draft dialog/model and both review adapters, confirmation wording,
   draft re-edit, existing asset rate display/editor, and focused native tests.
   Preserve selected IDs, shared draft references, cancellation, prior modal-result
   contract and GUI-thread/native lifetime behavior. Coordinate DTO before edits.
3. Primary owns integration, this record/contracts, tests and logical commits.
   Independent integrity reviews valuation/receipt/atomicity changes. Fresh UI
   screenshot discovery exercises creation, correction, saved rate and cancellation
   using synthetic profiles only. Current owner data stays read-only throughout
   development; any runtime handoff preserves the current profile and requires it
   stopped. Earlier handoff helper is 34→35 only and must not be reused to reset or
   re-migrate the installed 35 profile.

Commit this concrete plan before implementation. Verify blank/zero/negative/
positive rates, exact cents/basis points/dates, malformed/conflicting proposals,
rollback of account/value/journals/receipts, repeated save/reopen, unchanged
expense/budget effects and historical receipts. Run relevant desktop/lifetime
integration, inspect actual native screens and record fresh discovery separately
from scripted checks. No service, production signing, publication or release work.

Core is committed as `b5eb87b`; desktop as `3463944`. The optional
`NewAssetValuation` proposal is frozen and only valid for new purchase destinations.
Explicit same-ID proposals must agree, including omitted versus supplied values;
reference-only rows preserve the previous in-set reference semantics. Initial
points are batched after new-account admission; no global history/return scan is
needed for accounts which did not previously exist. Exact 2-write-per-value
accounting and unexpected-trigger rollback remain enforced. Receipts bind the
initial revision rather than merely matching a later identical point.

Verification to date:

- Core focused/ordinary/origination/command packet: 117 passed in 106.45 seconds,
  raw exit zero. Final payload/performance pair: two passed in 6.25 seconds.
  Compact ordinary/transaction reads plus all migration tests: 71 passed in
  68.99 seconds, raw exit zero. No schema or owner-data change.
- Independent synthetic probes verify historical defaults byte-for-byte against
  committed prior classes, reference-before-definition, first-point proof,
  same-point manual deduplication, zero-write retry and later-history validity.
  A narrow 2,000-account value-writer probe uses 12 read queries and exactly 4,000
  row/revision writes; proof uses one SQL query without a correlated subquery.
  This is not a benchmark of the complete 2,000-purchase journey. Six independent
  rollback checks pass in 20.02 seconds, raw exit zero.
- A disposable copy of the prior public practice profile passes new admission/
  audit with all 79 tables unchanged. It contains pre-follow-up name-only asset
  reviews, returns, expense correction and later manual valuation. The source
  bytes remain unchanged; no migration or new-format alias is involved.
- Desktop's combined 68-test presentation/global/async/rate/asset packet passes
  in 41.41 seconds, raw exit zero. Native 28-case packet passes in 52.82 seconds;
  final-source rate/descriptor packet passes 13 cases in 12.01 seconds, raw zero.
  Screens are inspected at client 1050×700 and 1280×800, Windows/Qt 6.11.2,
  Segoe UI 9 / DPR 1. Modal GUI-thread destruction and native invalidation remain
  asserted with normal GC.
- One initial combined UI run hits an intermittent access violation at native
  instance-method monkeypatch undo. The unmodified verbose repeat also passes;
  causality is not proved. The test is structurally corrected to instrument and
  restore the class descriptor while native objects remain valid, avoiding a
  bound instance shadow/self-cycle. The same combined order then passes. No GC,
  lifetime assertion or cleanup is disabled to obtain a pass.

Fresh screenshot discovery is launched in a new public synthetic profile with
two pending statements and no journals/values. Before any successful input,
Windows activation fails and screenshots are black. The reviewer pauses with
zero writes, pending the owner's explicit desktop-ready reply. Scripted native
evidence is not substituted for this required fresh journey.

A separate runtime-only format-35 helper is being prepared/reviewed. It must
preserve database bytes and all existing launcher controls, public trust, catalog,
Originals and preferences; only a verified public runtime and final manifest
pointer may change. No schema update, migration or owner asset valuation is part
of that handoff. It remains unapplied until UI and review gates are complete and
the current owner app is safely stopped.

The runtime-only helper's final SHA is
`aa0739960cf5fd418a2da42d92b8e1f6ed9afef0b3be630808a92509a5cc5a4f`,
with harness SHA
`55d1703ad4af47206671ee00f657629aaab03657fb5965d8852897df40135936`.
It retains all three strict-35 controls and database bytes/file instance. The
public inventory is 403 source files plus three controls (406 manifest entries).
Read-only preflight at `3463944` verifies schema 35 and 23 authenticated formats;
no owner apply occurs. Independent review finds and resolves two synthetic-only
issues before final freeze: ordinary SQLite `mode=ro` could create WAL sidecars
on an otherwise clean WAL database, and late staging-file tampering could yield
a success result followed by launcher refusal. Local immutable/query-only reads
now preserve sidecar/hash/file-instance guards, and the complete inventory is
verified immediately before and after pointer activation. No prior frozen helper
is modified.

All 14 final synthetic cases pass in both author and independent replay, raw
exit zero. Three extra independent guards verify settings-change refusal,
byte-identical database replacement refusal and preservation of externally changed
database bytes/new manifest after an interrupted activation. An uncertain activated
outcome is retained for reconciliation, never automatically reverted. There are
no remaining actionable helper findings within the reviewed scope. Power-loss
durability and owner activation remain untested. Scratch artifacts hold aggregate
reports only; no private finance values enter Git or routine logs.

Checkpoint: implementation and code/native/recovery verification are complete;
source is committed, with lasting contracts updated. Fresh screenshot discovery
has performed zero successful inputs or writes because activation fails and the
capture is black. Its public profile remains open on the initial Documents view
at `scratch/asset-purchase-practice-3lh3jhx0`, title **ParseTrail Annual Change
Practice**. Resume `/root/fresh_annual_change_discovery` only after explicit
desktop-ready confirmation; it has not seen implementation/source. Native process
handle is retained for final exit verification. Do not substitute the scripted
28/13-case evidence for unperformed fresh discovery, or apply the runtime helper
before that gate and stopped-owner checks. The existing owner asset/database/
runtime are unchanged by this follow-up; the currently installed Tangible assets
editor already permits manual dated value/rate entry. No guessed rate or value is
assigned to the owner's reported asset. Keep this selected TODO active until the
remaining native journey and authorized runtime handoff complete.

### First-review note defaults and blocked staging cues

The owner confirms desktop availability, and reports Stage selected can remain
disabled because Review note is blank. Add the requested first-review default
**Initial Review**, pale red for missing required notes and pale green for valid
nonblank notes, with an explicit visible staging-block reason. Preserve intentional
clearing/custom drafts on the current selection and require a new explicit reason
for corrections; do not seed Initial Review as correction authorization. Cover
statement and whole-profile review, selection/tab/source transitions, staging and
post-save reset. Desktop owns the three existing review presentation modules and
focused tests; primary owns this record/contracts and integration. No accounting,
schema or owner-data mutation. Commit this scope before the narrow implementation.

The paused annual-change practice process has exited normally (raw zero) before
any successful automated input. Relaunch its same synthetic profile from a pinned
committed public runtime so the fresh annual walkthrough can proceed independently
of the note-fix edits. Recheck note defaults/cues separately in the final integrated
build, preserving both original tasks.

The note fix is committed as `e477efe`: profile pending/saved/pending transitions
seed the first-review default without erasing authored blanks/custom drafts;
statement groups distinguish an authored blank from an auto-cleared correction
note. Note colors and visible Stage explanations cover missing choices, blank
notes, loading, stale state and unchanged staged choices. Final focused 34 checks
pass in 28.14 seconds, final native eight in 12.02 seconds, and the broader
76-case UI packet in 71.12 seconds, all raw exits zero. Native screens at both
sizes are readable; primary inspects the blank pale-red field and visible reason.

Fresh annual discovery completes on the pinned `3463944` public runtime after
the old idle process exits zero and the owner unlocks the desktop. Creation with
independent $4,000/date/−10% is discovered without control coaching. Cancelling a
−20% draft edit retains the original proposal; accepting −12.5% updates the staged
asset. Frozen confirmation clearly separates $5,000 purchase/budget cost from the
$4,000 estimate, and one confirmed set saves it. Existing-rate editing loads the
original date/value/note; changing only rate to zero saves a flat estimate with
cost and entered value unchanged. The main process exits zero. No owner app is
operated. Tool activation/coordinate issues are recovered on the correct practice
window; source inspection is not used.

A remaining navigation finding is actionable: finding the saved rate requires
Accounts → More → Tangible assets after wrong turns into Edit account and generic
Balances/history → Review source values. The generic Dated values tab says no
current dated value even though the separate tangible estimate exists. The facts
are separate correctly, but the unqualified wording can imply a lost estimate.
Before handoff, desktop owns a bounded UI-only integration fix: visible contextual
value/annual-change action for a selected tangible account, preserved exact ID;
explicit statement/manual observation wording and tangible-editor action in the
generic values tab. Existing observations remain untouched and unmerged. The
manager gains an explicit profile-path entry for standalone anchors without parent
widget traversal; existing workspace callers and last-saved/preseed identity
semantics remain. Ownership: workspace window, account anchors, tangible manager
and focused navigation/lifetime tests. No core or schema change. Recheck this
finding and note behavior in the final integrated native build before runtime-only
handoff. Commit this scope before those edits.

Navigation is committed as `80cc061`. The contextual action is driven by inventory
product metadata and the exact selected ID, including same-named holdings. Anchors
keep their statement/manual observations unchanged and offer a separate tangible
estimate editor. Explicit profile/preferences/as-of inputs avoid traversing parent
widgets for workspace state. Historical headers identify their date and retain
unknown-before-point qualifications; original saved date/value/rate remains intact.
Combined asset/anchor/navigation: 48 passed in 48.42 seconds; workspace: 11 passed
in 10.24 seconds; final native routed cases: six passed in 7.95 seconds, all raw
zero. Native sizes/readability, unchanged read-only database bytes and nested modal
GUI-thread destruction/service cleanup are checked.

Primary's read-only synthetic-store audit verifies the actual annual journey:
one asset identity, two valuation revisions ($4,000 at −1,250 basis points, then
the same $4,000/date at zero), one $5,000 purchase journal and $0 expenses. The
receipt retains the initial value revision; the later rate edit leaves it valid.
The first diagnostic query used an incorrect receipt-table name; correcting the
probe yields raw zero. No product or owner data failure results.

The final integrated public runtime is pinned independently of repository edits.
Fresh recheck verifies the new contextual action, same selected holding, saved
flat rate, cost/value distinction, qualified generic observations and direct
estimate route. Note behavior is being checked without any further financial
posting. Initial public runtime pin preparation needed Windows safe-directory/
fixture-permission correction; an empty practice relaunch was closed normally,
then the correct committed pin launched. Those environment issues do not establish
feature behavior. All completed practice processes have raw exit zero.

The integrated `80cc061` informed native recheck passes. The contextual Accounts
action opens the selected holding, while the generic values tab explicitly
separates statement/manual observations and opens that holding's estimate with
the correct scoped date. Pending rows show green Initial Review; clearing it
shows red, disables Stage and displays the missing-reason explanation. Nonblank
notes restore green/enabled staging with valid choices. Saved correction rows
stay blank/red and require a new reason; returning to pending restores the
first-review default, and moving back to saved clears that automatic default.
No staging, financial save, value save or new rate point is performed during this
recheck. The final main process exits zero. A subsequent primary read-only audit
again proves one asset identity, the original two rate points, one purchase
journal and unchanged cost/value/expense amounts.

There are no remaining material findings in the assigned journeys. This final
pass is an informed recheck after genuinely fresh discovery, not owner acceptance
or human-comprehension evidence. Other platforms and exhaustive accessibility/
large-list behavior remain outside these native checks. The owner subsequently
confirmed the normal app closed. Fresh process/sidecar/hash guards passed, and
the unchanged reviewed runtime-only helper activated public revision `b5a3f3a`
with exact database bytes/file identity, schema 35, originals/catalog/settings and
launcher controls preserved. The original-navigation work record contains the
[combined handoff evidence](2026-11-29-transaction-original-navigation.md#activated-runtime-handoff).
No owner financial/value edits or app launch were performed. All code is committed
in logical gated hunks.

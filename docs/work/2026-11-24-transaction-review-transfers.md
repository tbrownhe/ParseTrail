# Transaction review and transfer resolution

Date: 2026-11-24, America/Los_Angeles.
Handover baseline: `f5a9902`, branch `feature/client-financial-insights`.
Owner selected the next phase's focus and requested planning on November 24.
Planning baseline: `ba5421e`, same branch, initially clean working tree.
Roadmap scope: V2-4/5/UX; desktop and local financial services only.
Planning: revised for owner context and confirmation decision on November 24.
Initial implementation: complete within the scope/limits below; documentation committed
before code as `093ed6b`. Code commits: `d7f76ef`, `ae058bb`, `84c3ac9`, `034dd5c`.
Native discovery: fresh screenshot-led synthetic task attempts/recheck complete.
Automated behavior verification: focused core and combined native sequences pass;
real-copy scale and pinned-startup diagnostics pass with raw exit 0.
Design review: integrated native screens inspected at 1050×700 and 1280×800;
significant discovery and input-boundary findings resolved and rechecked.
Specialist input: read-only ui_ux and ledger planning reviews complete.
Independent review: material financial/performance changes passed integrity
review; fresh UI-focused task discovery completed with limits recorded below.
Owner feedback November 25: used the delivered journey, positive overall feedback
and seven concrete refinement findings. Followup implementation: active; full
owner acceptance remains incomplete. Release authorization: not granted.
Continue this single record through the next phase rather than creating a second
plan, acceptance log or handover. No release authorization is implied.

## Start here

Read repository `AGENTS.md`, the ParseTrail workflow skill and relevant current
contracts, especially `docs/client-v2-unified-store.md`. The import pass is closed:
[import closeout and reference](2026-11-23-import-closeout.md). Consult its linked
earlier records only for a specific question; do not restart completed import work.

Owner reports fast historical imports, a strong Accounts browser and improved
red/green account setup feedback. This is feedback on those journeys, not an
accounting audit or full release acceptance. The next pass should focus on what
a user does after importing: transaction review, accounts/nickname revisions as
needed for comprehension, and independent transfer resolution.

## Reference and current runtime

The closeout record identifies the owner-designated, verified read-only historical
snapshot and its local manifest. It contains 946 sources, 30 accounts including
the protected Loan interest category, 25 journal entries, 176 dated values,
zero borrowing events and zero transfer-resolution links at capture. This is
not an empty or evidence-only database: automatic/manual decisions present at
capture are part of the reference.

The ignored `scratch/current-post-import-reference.txt` points to the frozen
reference directory. Preserve its digest/read-only attribute. For any rename,
posting, transfer resolution, correction or other mutation, create a NEW disposable
SQLite backup copy, with isolated preferences/catalog/application home. Never
remove the reference's read-only attribute, mutate the working owner workspace,
copy private content into Git or put financial rows in routine logs/screenshots.
Read-only relevant investigation and disposable-copy tests are authorized by the
owner's reference designation; service contributions/publication remain separate.

The ignored `scratch/current-import-closeout-runtime.txt` points to the latest
pinned runtime bundle. Its `Open-current-workspace.cmd` opens the owner's existing
browsing workspace; do not use it for automated mutation tests. Runtime code is
`a3d6972`, schema 30, 339 verified public runtime files. Later documentation
commits do not change its code. Old launchers remain pinned to older code; do not
silently replace them or request a new historical import. Use the existing runtime
pinning helper for a separate new test launcher when appropriate.

## Existing behavior to preserve

- Sidebar: Documents, Accounts, Review, Transfers, Budget, Reports. Documents and
  Accounts have independent sortable/filterable statement/original browsers.
- Review purpose, category and posting are authored interpretations of immutable
  evidence. Initial reason defaults to `Initial Review`; corrections need fresh
  reasons. Already staged, unchanged selections must not offer another stage.
- Supported transfers can have either amount sign. Transfer purpose is currently
  required for automatic matching eligibility. Marking a transfer must not force
  navigation to matching; a second statement may not exist yet.
- Loan payments can post principal/interest with an unresolved counterpart;
  matching belongs to Transfers. Internal transfers/card repayments are not
  another expense. Summary contributions/market changes remain period evidence,
  while recorded closing values are separate from transactions/budget spending.
- Exact money, supported dates, source locations, source/account identity and
  correction history remain authoritative. Unknown dates/coverage stay unknown.
- Financial account nickname edits retain account identity/history. Imported
  institution/product metadata is protected. Consolidation is an explicit
  irreversible combination of bookkeeping records for the same actual obligation,
  not a nickname change or permission to combine unrelated obligations.
- Preserve draft and return context across Accounts/Reports/Transfers/Review.
  Blue indicates a useful next action; completed history actions stay neutral.

## Recommended first work

Create an isolated disposable copy of the reference and inspect the actual native
Review/Transfers journeys before prescribing screen changes. Use a small UI/UX
review plus disjoint desktop/ledger work when justified by the findings, and
independent integrity review for material financial/persistence changes. Establish
observable discovery/completion/correction criteria and record screenshots with
private content kept local; use synthetic reproductions for committed regressions.

Entry points: `gui/v2_workspace_window.py`, `v2_cash_activity_review.py`,
`v2_card_purchase_review.py`, `v2_ordinary_review.py`, `v2_review_navigation.py`,
`v2_transfer_workspace.py`, and their headless review/resolution services.
Do not infer matching rules or change accounting policy in widgets.

Known profiling lead: general `account_anchor_snapshot` reads measured around
21 seconds on the reference. That older path was outside import closeout scope.
Measure relevant review/transfer reads before optimizing; retain full corruption,
binding, stale-preview, rollback, consent and history validation. Existing reuse
is bounded to the owning read transaction's initial unchanged write epoch and
clears on mutation/failure/exit; avoid process-wide evidence/history caches.

## Verification carried forward

Import closeout: 65 combined native UI checks and 86 final core checks passed;
independent evidence/financial/UI reviews passed. Root inspected full-row tail
navigation with the original visible at 1050×700 and 1280×800. New pinned startup
passed on a synthetic fixture with unchanged profile and raw app/process exit 0.
The reference hash/read-only attribute were rechecked after read-only profiling.

Use locked `client/.venv/Scripts/python.exe`, disposable APPDATA/LOCALAPPDATA,
null keyring and `PYTHONPATH=.;client/src;client`. Native screenshot checks use
`--journey-native --journey-artifacts scratch/<new>` and normal GC. Completed
test sequences must exit cleanly. Windows Qt software checks are not uncoached
human, other-platform, screen-reader or release acceptance. Details and known
fixture/platform limits are in the closeout record.

## Phase outcome and scope

Prioritize efficient historical review and transfer resolution. Review should lead
with all unreviewed transactions across the profile, with sorting, filtering and
description grouping for bulk categorization across documents. Documents become
supporting evidence and optional scope, rather than a prerequisite for starting
review. Keep each row's account, source, date qualifications and exact effects
discoverable. Leave evidenced transfer sides posted when counterparts are absent.
Transfers should prepare compatible unambiguous matches across unresolved activity
for one explicit confirmation; focus individual attention on conflicts. Saved work
must remain inspectable, correctable and recoverable after navigation and restart.

The initial request selected planning; the subsequent owner instruction authorized
development and logical tested commits, with documentation committed first.
The sequence below records that execution plan; completed evidence follows later
in this record. No accounting mutation of the owner's workspace is authorized.
Use representative cases on copies;
clearing the entire historical backlog is not an assumed completion requirement.
Account nickname presentation is included where it improves the journey. Decisions
that two records represent the same actual obligation need an explicit factual
basis; a name change does not establish that relationship.

Profile-wide review batches, description grouping, full-scope transfer preparation
and measured populated-profile optimization are selected capabilities. Preserve
current financial meaning and eligibility safeguards. This phase does not select
unattended posting, new matching heuristics/date windows, saved categorization rules, arbitrary
journals, parser changes, continuity/remediation, historical loan reconstruction,
service/dashboard/website changes or release work. A concrete defect found in an
existing supported path can be addressed within the selected journey. Broader
capabilities and unresolved accounting choices return to the primary for scope
resolution; ordinary design and engineering choices remain agent-owned.

## Discovery findings and questions

Repository inspection establishes these investigation leads, not native UX defects:

- Ordinary Review's current Transfer action can stage/post an unresolved financial
  side. The retained pending-designation API separately saves no-money intent.
  Pending designation, unsaved staging, posted unmatched, matched, reviewed
  elsewhere and supporting-repeat states must not be presented as equivalent.
- The primary Transfers workspace uses `core/v2_resolution.py` and displays posted
  sides. Its main list excludes raw `row:*` items. The older transfer dialog still
  provides planner/manual/history workflows, reached through Other transfer
  workflows and pending-designation review. Inspect task discovery across both;
  do not assume planner capabilities already exist in the primary workspace.
- Relationship withdrawal leaves posted sides intact. Retained whole-transfer
  event withdrawal reverses its owned entries. The correction journey must explain
  the exact effect and route to the owning workflow.
- Two posted sides link without new journals; attaching an explicitly selected raw
  counterpart posts only its missing side. Two raw sides do not form a primary
  resolution candidate. Amount/date similarity never establishes ownership.
- Document review, Accounts, Transfers and report drill-down carry different scope.
  In particular, View spending can cover all profile accounts for document dates;
  inspect whether the result's scope is understood.

Owner context and decisions received November 24:

1. Prioritize efficient historical review and transfer resolution.
2. Per-document review is the main friction. Provide all unreviewed transactions
   together, sorting/filtering and description clustering for bulk categorization.
   Investigate the current navigation boundaries rather than merely adding a
   second document picker.
3. Wells Fargo personal-loan review reportedly takes about ten seconds while
   looking for a bank match. More broadly, populated screens slow down. Repeated
   reads and reconstruction despite retained lightweight snapshots are hypotheses
   to measure, not established causes or permission to bypass verification.
4. The retained database and its contents are expressly authorized for relevant
   investigation/optimization. Use its real-world scale and shapes to design
   useful synthetic regressions; private values and rows remain local. This
   permission does not change the frozen-source/disposable-mutation boundary.
5. Consider unresolved transfers together and prepare most without individual
   handling. Owner chose **Prepare all; confirm once** over automatic saving.
   Compatible unambiguous decisions require one reviewable final confirmation;
   conflicts remain for individual attention. No unattended-posting preference
   is selected. Existing purpose/ownership/date safeguards remain controlling.
6. Existing review/resolution layouts, navigation and submenu locations are
   prototypes, not compatibility requirements. Design coherent intuitive journeys;
   retain financial capabilities and history rather than obsolete UI placement.
7. Original documents in the owner-designated local SUCCESS directory are
   authorized read-only development inputs. Use relevant originals when needed;
   never modify them or commit private contents. The reference's embedded originals
   remain sufficient for many investigations.
8. After implementation, a fresh UI-focused agent must discover each journey
   through screenshots without an implementation walkthrough. Record its wrong
   turns, comprehension and recovery independently of scripted functional tests.
9. Commit the documentation diff before implementation. Commit subsequent logical
   hunks only after their focused checks pass; specialists do not commit separately.

No context question remains outstanding. Native discovery will refine the detailed
interaction model within these outcomes. Any new financial-policy gap must be
identified concretely before asking a dependent question.

## Architecture and performance planning implications

- `OrdinaryBatchPreview` currently binds one `source_sha256` and one cash/card/
  register kind. Existing validation rejects rows outside that source. Add or
  generalize a headless profile-wide review manifest with exact per-row source,
  kind, account, purpose/category, dates, effects and captured basis. One selected
  review set needs an atomic commit with fresh validation and whole-set rollback;
  looping over document commits in a widget would leave partial saved results.
  Separate initial bulk review from correction of existing decisions.
- Description clusters are local organizational suggestions. Preserve literal
  descriptions and row membership; similar text does not establish common purpose,
  category, account ownership or a transfer. Allow inspecting/excluding individual
  rows and applying choices only to explicit compatible selections. No persistent
  merchant/category rule or ML system is implied.
- Preserve the current 2,000-row review-set limit initially unless measured
  workloads justify a reviewed change. The profile-wide queue may exceed one
  commit's bound: distinguish total/filter/selected/staged counts and explain
  limits without silently dropping rows or splitting a confirmation into partial
  commits.
- The primary posted-side resolution workflow lacks the retained planner's full
  batch interface. Design a resolution-specific immutable whole-scope plan that captures
  complete competitors, exact effects and compatible selections, then confirms
  atomically. Reuse suitable validated primitives rather than assuming the older
  raw-pair planner already resolves all posted/loan sides. A prepared pair may link
  two posted sides or add a missing permitted side; preview must distinguish them.
  Permit individually reviewed conflicts to join the compatible prepared set when
  current service prerequisites are met; retain unchosen alternatives.
- Scope includes all unresolved activity for discovery. Raw or undesignated source
  alternatives remain separately identified and require the existing explicit
  purpose/ownership review before becoming eligible. Missing evidence, equal
  alternatives, disallowed dates, overlap and unsupported shapes remain unresolved;
  a unique amount/date pairing alone is insufficient authority.
  Report eligible/ready/conflicting/missing-prerequisite coverage from discovery;
  the owner's expectation that most can be prepared is a desired outcome, not a
  measured clearance rate. Do not weaken rules to meet an invented percentage.
- Profile cold and repeated populated reads: global queue construction, grouping/
  filtering/sorting, single-source drill-down/return, Wells funding/payment review,
  transfer preparation and history refresh. Trace query counts, repeated source
  validation/decoding, history scans, row projection and GUI rendering separately.
  Compare the initial reference with copies carrying more posted/matched/corrected
  history; the captured reference has limited journals and no resolution links.
- Inventory retained evidence snapshots and projections before adding another
  cache. Prefer bounded/paged lightweight presentation models and consistent reads;
  source content should be loaded for details when needed. Any derived index or
  snapshot reuse must be explicitly scoped/versioned and non-authoritative, with
  profile, source, binding, history, preference and mutation invalidation as
  applicable. Confirmation always rebuilds current financial authority. Changing
  verification boundaries requires a documented contract and integrity review;
  private-data permission does not make cached facts authoritative.

## Disposable reference protocol

1. Resolve only the designated ignored reference pointer. Before preparing a copy,
   compare the reference's SHA-256, size and read-only attribute with its local
   manifest. Stop reference-dependent work on a mismatch. Do not read root `.env`
   or use the owner's Open-current-workspace launcher.
2. Create a uniquely named, ignored local test directory. Open the reference with
   SQLite `mode=ro` and create a NEW backup destination; never chmod the reference
   or reuse an owner's browsing database. Verify the destination's SQLite integrity,
   format/schema and baseline counts without logging rows. Schema 30 currently
   agrees with source. If implementation changes the unreleased format, use fresh
   supported synthetic profiles and resolve reference compatibility explicitly;
   do not silently migrate the reference.
3. Isolate preferences, catalog/public development trust, application home,
   APPDATA/LOCALAPPDATA and null keyring before importing application modules.
   Retain the reference's captured preferences as the first-run baseline; record
   any deliberate test opt-in separately. A copy does not inherit another copy's
   cached confirmation authority. Verify resolved writable paths target only that
   test directory or the test's disposable temporary storage.
4. Keep separate baseline/discovery and mutation-scenario copies. Never let a
   previous test's decisions become an undocumented next test baseline. Reuse the
   existing public runtime-pinning helper for a distinct test launcher when useful;
   record the actual code/runtime pin and leave existing launchers intact.
5. Keep private snapshots, preferences, screenshots and detailed diagnostics local
   and ignored. No financial rows, names, identifiers or private screenshots in
   commits, routine logs or review briefs. Use synthetic reproductions and public
   screenshots for shareable regressions; record only scenario outcomes, aggregate
   timing and invariant results in this record.
6. After each reference-based session, recheck the frozen reference's manifest hash
   and read-only attribute. Record all disposable destinations locally and retain
   failed cases for investigation without replacing the baseline. No automated
   suite may discover private data or open the reference implicitly.

## Execution sequence and ownership

The primary owns this record, shared contracts, scope, integration and disposition
of findings. Specialists receive narrow briefs and do not recursively delegate.
The file sets below are provisional until discovery selects changes; assign one
writer per shared module/test before implementation.

| Step | Owner and deliverable | Dependency / exit |
| --- | --- | --- |
| 1. Establish safe baseline | Primary prepares/validates copies and records runtime/preferences; inventory only the task-relevant states and supported cases. | Reference checks pass; no private output escapes. |
| 2. Native discovery and measurements | ui_ux owns journey assessment; primary operates the isolated runtime. Trace the current per-document friction, Wells loan delay, transfer queues, history and return. Measure populated reads. | Record baseline evidence and missing states before choosing detailed layout/read strategy. |
| 3. Set interaction plan | ui_ux owns profile-wide Review/grouping and conflict-focused Transfers entry/decision/result/correction model. Primary resolves service contracts with ledger/desktop. | Profile-wide manifests, states and observable criteria are agreed before dependent widget work; unresolved product questions block only dependent work. |
| 4. Implement selected changes | Desktop owns assigned GUI modules and UI tests; ledger owns assigned headless modules and core tests. Serialize shared-store/read-model changes before dependent adapters. | Supported exact behavior and focused checks pass; shared contract changes integrated by primary. |
| 5. Independent review and native recheck | Integrity independently reviews material money/history/persistence/privacy changes. ui_ux rechecks integrated screens; acceptance runs fresh goal-based discovery separately from scripted functional checks. | Fix significant findings and rerun affected checks; unresolved usability outcomes remain incomplete. |
| 6. Close the phase | Primary updates this record, affected current contracts and planning status. Prepare a separate pinned disposable review runtime if useful. | Report implemented/verified/reviewed/owner-accepted states separately; no implied daily-profile activation or release. |

Likely write boundaries, only if selected by discovery:

- Desktop: `gui/v2_cash_activity_review.py`, `v2_card_purchase_review.py`,
  `v2_ordinary_review.py`, `v2_review_navigation.py`, `v2_transfer_workspace.py`,
  retained `v2_transfer_review.py` and their GUI tests. Primary retains
  `v2_workspace_window.py` integration unless explicitly assigned to desktop.
- Ledger: profile-wide review/read manifests, `core/v2_resolution.py`,
  `v2_ordinary_batch.py`, relevant review/transfer services and matching core tests.
  `v2_profile_store.py` has exactly one assigned writer; GUI changes
  request its services rather than implementing accounting policy in widgets.
- Account-name widgets/services enter the write set only for observed journey
  needs. Evidence/parser, backend and web specialists are unnecessary for the
  current scope. Integrity and acceptance remain read-only reviewers.

## Journey and observable criteria

Use existing reference cases when present; reproduce absent/unsafe failure states
synthetically. The reference has no resolution links at capture, so discovery must
create matched/correction history on a copy rather than assume it exists.

| Task | Observable success |
| --- | --- |
| Find the next review | Review opens a profile-wide unreviewed transaction queue without requiring document selection. Reviewer can identify queue scope, included/excluded or blocked work, account and period; document/account filters are optional. Summary values and loan setup remain distinct tasks. |
| Group and review cash/card/register rows | Reviewer sorts/filters across documents, inspects description groups and selects compatible rows from multiple sources for a common choice. Exact membership, exceptions, dates and effects are clear. Hidden staged rows remain disclosed; unchanged rows cannot stage twice. One confirmation atomically saves only the captured set; cancellation preserves drafts. |
| Leave a transfer unresolved | Either supported sign can be reviewed independently; absent evidence remains unknown; user can continue Review without forced navigation or an invented counterpart. Review completion and transfer-resolution completion are distinguishable. |
| Resolve together | Transfers prepares the full eligible unresolved scope and separates ready matches, conflicts and cases without a counterpart. Reviewer can confirm the compatible ready set once without opening each pair, inspect/exclude any pair and explain whether it links saved entries or adds a missing side. Conflicts expose competing evidence; partial scope and missing/unsupported dates remain visible. |
| Inspect a loan repayment | Already posted principal/interest survive gross-counterpart resolution; interest is counted once and the payment itself creates no second expense. |
| Correct a decision | Fresh reasons and owning workflow are discoverable. Unlinking keeps postings; reversing a side/event preserves exact inverse/history and requires prerequisites. Cancellation and stale refusal leave saved state intact. |
| Return and resume | Document/account/report entry points filter or focus the same queue. Selection, filters, draft, focused row and source-return context survive relevant navigation. Restart restores saved decisions; unsaved edits are never represented as saved. |
| Understand results | Scope and material qualifications remain beside values. Internal transfers/card repayments create no extra spending; summary values are nonposting evidence, and zero aggregate clearing does not hide unresolved sides. |

Inspect native Windows screens at 1050×700 and 1280×800 with readable fonts,
long labels, large lists, keyboard-only focus/activation and available native
scaling. Cover empty, loading, pending, completed, ambiguous, failed/retry,
cancelled and correction states. Verify progress remains visible and the GUI
responsive during measured long reads; set a justified performance target from
the discovery baseline rather than inventing a budget now.

Fresh task-based review receives goals and allowed synthetic/disposable data,
without a control walkthrough. Record wrong turns, assistance, outcome explanation
and recovery independently from scripted checks. Prior code knowledge or coaching
qualifies discovery evidence; agent success does not establish human comprehension.

## Verification plan and completion gates

- Financial scenarios: cross-document/cross-account/cash-card-register compatible
  review sets; description-group exceptions; zero classifications; old
  no-money designations; posted-to-posted links with no new journals; raw-side
  attachment once; same/different-date card repayments; either liability sign;
  lender-only principal/interest; ambiguous equal candidates; incomplete evidence;
  unresolved sides whose aggregate clearing is zero; report period boundaries;
  full-scope resolution sets mixing posted links and permitted missing-side effects.
- Safety/correction scenarios: exact retry, cancellation/rollback, failed writes,
  changed account binding/consumption/preferences, stale previews, physically
  different cloned profiles, link withdrawal, unlink-before-side withdrawal,
  owning loan-event correction, preserved inverse/history, backup/restore-as-new
  and restart persistence. Inject failures/cancellation after preparation and during
  heterogeneous cross-source writes; no document/pair subset may commit alone.
  Changed competitors invalidate prepared resolution sets, including competitors
  hidden by filters. Group/filter edits cannot silently change captured selections.
- Performance changes require measurements of actual review/transfer/loan reads on a
  reference copy before/after, plus synthetic full-validation parity, corruption
  refusal, stale-basis and write-epoch/savepoint invalidation checks. The prior
  approximately 21-second anchor read is a lead, not this phase's measured result.
  Preserve complete integrity checks and explicitly test any new read-model
  invalidation boundaries. No process-wide evidence-trust cache is authorized.
  Include operation-count/query-count bounds and exact graph/result parity in
  synthetic scale regressions; keep hardware-dependent timing comparisons in the
  local evidence. Filtering/sorting/group expansion should reuse the current
  presentation snapshot rather than trigger another archive-wide read per action.
- Select focused suites from `test_v2_cash_activity_review.py`,
  `test_v2_card_purchase_review.py`, `test_v2_multirow_review.py`,
  `test_v2_pending_transfer_review.py`, `test_v2_pending_transfers.py`,
  `test_v2_transfer_workspace.py`, `test_v2_resolution.py`,
  `test_v2_resolution_desktop.py`, `test_v2_ordinary_batch.py`, relevant transfer/loan
  core tests and correction/planning tests according to the actual diff. Broaden to relevant
  integrated journeys and report/drill-down regressions at the boundary.
- Use locked `client/.venv/Scripts/python.exe`, explicit disposable environment
  and `PYTHONPATH=.;client/src;client`. Inspect test isolation first, including
  tests outside `client/tests`. Run changed-file Ruff check/format and local-link
  validation for changed documentation. Record exact executed commands/results.
- Native verification includes repeated and combined review→original→Transfers→
  correction→return→close orders, normal GC, GUI-thread disposal/worker termination
  and raw process exits through shutdown. Offscreen passes alone cannot close a
  native failure. Keep a separate fresh, goal-based integrated acceptance attempt.

Development closes only when selected functional and usability outcomes pass,
material integrity findings are resolved, reference preservation is reverified
and current contracts/status reflect the result. Missing counterparts or genuinely
unsupported historical cases may remain explicitly unresolved; inventing decisions
to empty a queue is not a completion criterion. Human acceptance, Intel/native
accessibility, installed/offline and release gates retain their own status.

## Planning verification and remaining work

November 24 planning checked the initially clean branch and `ba5421e` baseline,
AGENTS/workflow, README/development, selected TODO/roadmap scope, current unified
store/ledger contracts, relevant GUI/service and test entry points. The designated
reference's digest and size match its manifest; its read-only attribute is intact,
and manifest/source schema agree at 30. The reference and pointers are Git-ignored;
the locked client interpreter exists. No private rows were loaded, copies created,
GUI launched, behavioral suites run, accounting decisions authored or runtime
launchers changed during planning.

Read-only ui_ux and ledger agents contributed the journey risks and financial
boundaries above and reviewed the revised cross-document/bulk-resolution direction
after the owner's answers. Independent integrity review of the initial and revised
plan, relevant contracts/code and status summaries found no material actionable
findings. Runtime behavior remains unverified.
Planning documentation checks passed: `git diff --check` and a stdlib
local-link target check across the four changed documents (224 targets, none
missing). These checks do not establish application behavior or owner acceptance.
At planning closeout, native discovery, final interaction design, implementation
and automated/native/independent verification remained future work. Subsequent
implementation and closeout evidence below records their actual disposition.
Owner context and the single-confirmation policy are incorporated above.
Keep this as the single phase record.

The original-document authorization points to
`C:\Users\tbrow\Documents\ParseTrail\Tobias\SUCCESS`; this path is permission
context, not an instruction for automated fixture discovery or publication.

## Implementation progress: bounded loan-funding reads

Root owns `core/v2_loan_setup.py` and
`client/tests/test_v2_loan_funding_snapshot.py` for this hunk. Funding discovery,
receipt enumeration and overlap checking now share the existing verified-source
operation inside their owning transaction. Fully validated loan history is reused
only before a write; no archive originals/models are retained by this new scope.
Existing epoch, rollback, mutation/proof-context and exit invalidation remain.

Prepared a new ignored disposable reference backup through SQLite read-only
source/backup. Integrity/schema passed; preferences/catalog/public trust/home are
isolated and the frozen source hash/read-only attribute remain unchanged. No
private rows or source identifiers were emitted. Local probe and artifacts remain
ignored. The reported loan UI delay is not equated with service timing.

Three same-process unprofiled service reads per version on Windows/Python 3.13.15:
baseline 3.667/3.639/3.577 seconds (median 3.639), scoped version
2.329/2.337/2.422 seconds (median 2.337), approximately 36% lower median. Profiling
also showed repeated history validation and substantial source/overlap work.
The baseline resolution read ran beyond one minute and was interrupted; no
completed baseline timing is claimed. Its raw outgoing/incoming Cartesian scan
is being replaced in the ledger-owned hunk with candidate-parity verification.

Focused checks passed (30 tests in 12.33 seconds):
`python -m pytest -p no:cacheprovider client/tests/test_v2_loan_funding_snapshot.py client/tests/test_v2_loan_setup.py client/tests/test_v2_loan_setup_tasks.py -q`,
using locked `client/.venv/Scripts/python.exe`, isolated client fixtures and
`PYTHONPATH=.;client/src;client`. Changed-file Ruff check/format passed. Independent
integrity review found no actionable finding in this narrow hunk; broader core/UI
review remains pending. The new regression bounds loan-history validation to one
pass per read and verifies cleanup/revalidation on the next read; existing tests
retain corruption, failure, correction and rollback coverage.

## Implementation progress: profile-wide financial services

Ledger owns new `core/v2_profile_review.py`, `core/v2_resolution_batch.py`, shared
`v2_profile_store.py`, candidate enumeration in `v2_resolution.py` and focused
`test_v2_profile_review.py`, `test_v2_resolution_batch.py`,
`test_v2_resolution_index.py`. Schema remains 30; no profile migration.

Global queue construction verifies sources once and computes overlap/bindings
once rather than repeating complete grouping for each document. It returns
lightweight immutable row projections. Global preview/writer use one verified
archive operation without retaining originals, rebuild every selected child
before the first write, and commit all selected category/zero/transfer effects
atomically. Full request identity is retained in immutable child history.

Resolution preparation uses exact-amount buckets, canonical accounts and date
extrema equivalent to comparing every retained bundle date. Raw/raw pairs are
excluded before date work. Automatic ready selection counts all competitors and
requires current eligible designations; manual choices remain explicit. A single
resolution-specific preview/writer saves link-only and permitted missing-side
effects atomically, retaining the full prepared request identity.

Independent integrity review found and verified fixes for two concrete issues:
altered parent review selections falsely recognized as exact retries (no extra
money), and old withdrawn/stale designations authorizing raw-side automatic
preparation. Dedicated subset/reorder/recombined and withdrawn/stale regressions
now refuse those paths. Independent core checks: 19 passed, raw exit 0; no
remaining material finding in reviewed core scope. A subsequent two-context
memory improvement uses the same already reviewed owning-transaction protocol;
primary separately checked its immutable/mutable validation boundaries.

Ledger focused verification: 214 tests in 64.78 seconds across 12 affected core
files passed, raw exit 0. After the bounded-memory refinement, 119 affected tests
passed in 39.13 seconds, and the final 12 global-review checks passed in 6.81
seconds including the new archive-once/no-original-retention regression. Ruff
check/format and diff whitespace checks passed on all seven owned Python files.
Exact commands are retained with the final verification inventory below.

Real-copy profiling (aggregate results only): first global implementation took
14.485 seconds under cProfile, with 668 repeated overlap-block computations.
Shared computation reduced this to 5.077 seconds with the same 18,638 projected
rows and one overlap-block pass. Optimized resolution snapshot completed in
4.858 seconds under cProfile, checking all 946 sources; the old interrupted scan
has no claimed exact timing or speedup ratio.

A native Windows diagnostic on the disposable copy, with display suppressed and
no private screenshots, loaded the 18,638-row queue in 5.423 seconds, performed a
filter/group/clear sequence in 0.135 seconds without a worker/database read, and
loaded Transfers in 3.390 seconds. Raw app/process exit 0, profile hash unchanged.
Separate public synthetic native screenshots at 1050×700 and 1280×800 were
inspected for the actual new Review/Transfers surfaces; no clipping observed.
These are agent/software/native-render checks, not human or other-platform
acceptance. Fresh source-blind screenshot discovery is in progress separately.

## Implementation progress: integrated Review and Transfers

Desktop owns the new global Review surface, prepared Transfers, workspace wiring,
saved-note presentation, ordinary selection-boundary repair and focused GUI tests.
Review defaults to profile-wide pending transactions; Statement review retains
specialized decisions, repair/history and evidence with draft-safe return. Local
search/account/date/kind/status filters, exact sorting and description grouping
do not reread the database. Explicit staged selections survive hidden filters;
one preview/confirmation saves their complete atomic set. Card date permission
and explicit supported overrides have visible recovery; no guessed date is
silently accepted. Complete sets retain the 2,000-row/pair limit with explanatory
controls rather than silent truncation.

Transfers automatically prepares full-scope ready pairs and exposes separate
conflicts, missing/blocked sides and history. Ready pairs start included, explicit
compatible conflict decisions can join them, and one confirmation explains
existing-link versus missing-side effects. Saved notes show the user's text;
internal request markers remain discoverable in supporting history/details.

Fresh UI-focused discovery used public synthetic data and screenshots, without
code, tests, work-record access or control-by-control coaching. CUA could not see
the sandbox desktop, so a screenshot-coordinate Qt input harness operated the
native-rendered app. The reviewer saved the two negative cafe purchases across
accounts/documents as Food, excluded the positive item, cancelled a preview once
without loss, opened original evidence/returned, and confirmed two ready transfer
pairs together. It inspected competing alternatives and a missing counterpart,
left both unresolved, found saved history and correction routes, and cancelled
match withdrawal after correctly explaining that posted sides remain. Category
correction cues required a fresh reason; no correction was committed.

The reviewer found own ordinary results misleadingly labelled Reviewed elsewhere
without the saved category in the global queue. Core owner projection and GUI
saved-choice presentation were fixed; independent screenshot recheck now sees
Reviewed / Expense · Food and finds correction at both window sizes. Recheck had
prior first-pass UI knowledge. Initial wrong turn: source details was tried for
history before locating Transfers history. Description grouping was exercised by
scripted native checks, not by this reviewer, which used Ctrl multi-selection.
Sampled keyboard focus was visible; screen-reader/native keyboard completeness,
long-list human discovery and scaling remain unverified. Both reviewer app
instances closed with raw exit 0; all authored changes stayed synthetic/local.

Public screenshots are local under `scratch/transaction-ui-discovery` and
`scratch/transaction-ui-native-final`; final recheck examples are
`discovery-1795536854282989100.png` (saved queue, 1050×700) and
`discovery-1795536879207355200.png` (correction, 1280×800).

Combined native verification exposed an actual retained statement-view input
bug: synchronous form-layout changes during mouse press shrank the viewport
before selection finished, sometimes leaving the previous/adjacent row selected.
Instrumentation recorded the changed viewport/hit target. Ordinary form updates
now coalesce through an owner-bound timer after the native input boundary;
readiness/close guards include it and old-row drafts remain bound to their owner.
A held-press regression verifies stable geometry through event processing and
the exact released tail-row identity. No blanket signal queuing or GC suppression.

Earlier combined native runs failed behavior assertions (raw 1, not a native
crash); isolated passes were not used to close them. The repaired combined native
sequence passed 66 checks in 41.23 seconds with raw exit 0 and normal GC, covering
global review, Transfers, input boundary, multi-row source review, cues, core
journey, advance/return, async transfers and document browsing. Artifacts:
`scratch/transaction-repaired-combined-native2`. Current main GUI files passed
Ruff check/format. A final focused seven-test run also verifies own-save refresh
requests coalesce to one actual global snapshot read and external category changes
cause one fresh read; no extra cache was introduced.

Two pre-existing scripted expectations were repaired: register multi-selection
can offer explicit transfer review (the same assertion failed in an isolated
public HEAD archive), and the protected Loan interest category is present even
when no optional Food category exists. Source-specific tests explicitly enter
Statement review; shared scripted click helpers await queued scope readiness and
verify the real clicked row rather than weakening functional assertions.

## Implementation progress: large review sets and coherent loan reads

Reference-scale previewing exposed matching-graph enumeration for every source
even in category-only sets. Fifty rows across 40 documents took 45.920 seconds
under profiling, with 40 transfer scans consuming 40.230 seconds. Empty transfer
sets now skip that work. Explicit, transaction/epoch-bound preflight indexes reuse
selected-source binding/scope lookups, account/history facts, basis and each
movement date-policy projection before writes; all references are released before
apply and after failure. Independent review passed 63 focused checks plus direct
rolled-back-DML/mutation-flag/lifetime checks, with no findings.

An actual 2,000-row category test on a NEW disposable reference copy prepared in
5.709 seconds and saved exactly 2,000 entries in 5.907 seconds under profiling.
Earlier preparation took 13.054 seconds after the empty-scan fix but before the
selected-source optimization. These were arbitrary disposable test decisions,
not owner financial interpretations. The original frozen reference remained
unchanged; test copies carry explicit disposable labels. Reading a copy with
2,000 additional saved entries also passed (7.914 seconds under profiling).

Transfer posting had a second quadratic path: each inserted side revalidated
growing history. A 400-side synthetic write took 32.961 seconds under profiling;
the prepared append path reduced the same probe to 0.425 seconds. All exact
entries/sole allocations validate before the first write, appends reconstruct
identities with expected-write guards, and complete current history/bindings
validate once before commit. Unexpected DML, failure and cancellation roll back
the complete set. Existing single-side insertion is unchanged. Independent
integrity review passed 58 checks with no findings. A separate real-copy test
prepared 200 sides across 61 documents in 6.922 seconds and saved all 200 in
8.236 seconds under profiling, with all source checks intact.

The actual Wells statement landing was then traced, distinct from the earlier
funding-only read. It performed four serial snapshot transactions, constructing
unused bank, counterpart and receipt candidates. Its retained-copy four-call
baseline took 26.968 seconds under profiling with 7,134 source-verification calls.
`core/v2_loan_document.py` now supplies one coherent landing read; optional
candidate lists explicitly report unprepared rather than missing. Funding helper
lookups refuse unprepared snapshots; opening financial review/writers rebuilds
full authority. The full payment-review read also shares one verified scope while
preserving default bank enumeration and correction guards.

The coherent landing took 4.365 seconds under profiling with 946 source checks;
full manual payment review took 5.463 seconds versus its old 11.714 seconds.
Independent loan integrity review passed 27 checks plus Wells/Capital parity,
unchanged-profile and cancellation probes, with no findings. Native synthetic
loan/setup/Transfers integration passed 29 checks in 12.49 seconds, raw exit 0;
readable 1050×700 screens were inspected under
`scratch/transaction-loan-coherent-native`. GUI wording says funding review is
pending, including when a bank receipt is already imported.

Final real-copy native diagnostic (display suppressed, no private screenshots):
18,606 ordinary activity rows loaded in 5.160 seconds; local filter/group sequence
0.321 seconds with no worker; Transfers 3.088 seconds; Wells source landing 2.980
seconds. Profile hash unchanged and raw app/process exit 0. The earlier 18,638-row
count included 32 non-activity/header rows subsequently excluded from the ordinary
transaction queue; this is a projection scope correction, not lost evidence.
The final focused test/commit inventory follows below.

Final performance hunk: 262 focused core checks across 17 files passed in 59.51
seconds, raw exit 0. All 12 changed core/test files passed Ruff check/format and
diff whitespace checks. Independent preflight, prepared-append and coherent-loan
reviews each found no remaining actionable finding, with separate passing runs
of 63, 58 and 27 checks respectively. The coupled loan GUI passed its 29-check
native integration sequence. These counts overlap; they are not a unique total.

## Final verification inventory and closeout

Commands ran from the repository root using the locked interpreter and synthetic
client fixtures. Native uses the Windows Qt platform, readable fonts and normal
GC; software input does not establish human or other-platform acceptance.

```powershell
$env:PYTHONPATH='.;client/src;client'
$env:QT_QPA_PLATFORM='offscreen'
.\client\.venv\Scripts\python.exe -m pytest -p no:cacheprovider client/tests/test_v2_profile_review.py client/tests/test_v2_profile_review_preflight.py client/tests/test_v2_resolution_batch.py client/tests/test_v2_resolution_index.py client/tests/test_v2_resolution.py client/tests/test_v2_ordinary_batch.py client/tests/test_v2_pending_transfers.py client/tests/test_v2_review_read_performance.py client/tests/test_v2_transfer_batch.py client/tests/test_v2_transfer_planning.py client/tests/test_v2_transfer_corrections.py client/tests/test_v2_liability_register.py client/tests/test_v2_loan_payments.py client/tests/test_v2_loan_setup.py client/tests/test_v2_origination.py client/tests/test_v2_loan_import_performance.py client/tests/test_v2_loan_document_snapshot.py -q
# 262 passed, 59.51 seconds, raw exit 0

.\client\.venv\Scripts\python.exe -m pytest -p no:cacheprovider client/tests/test_v2_review_input_boundary.py client/tests/test_v2_global_review.py client/tests/test_v2_transfer_workspace.py client/tests/test_v2_multirow_review.py client/tests/test_v2_review_cues.py client/tests/test_v2_core_journey.py client/tests/test_v2_review_advance.py client/tests/test_v2_transfer_review_async.py client/tests/test_v2_document_browser.py --journey-native --journey-artifacts scratch/transaction-repaired-combined-native2 -x -q
# 66 passed, 41.23 seconds, raw exit 0

.\client\.venv\Scripts\python.exe -m pytest -p no:cacheprovider client/tests/test_v2_loan_document_review.py client/tests/test_v2_loan_funding_desktop.py client/tests/test_v2_loan_setup_tasks_desktop.py client/tests/test_v2_transfer_workspace.py --journey-native --journey-artifacts scratch/transaction-loan-coherent-native -x -q
# 29 passed, 12.49 seconds, raw exit 0

.\client\.venv\Scripts\python.exe -m pytest -p no:cacheprovider client/tests/test_v2_global_review.py -x -q
# final read-count assertions: 7 passed, 4.07 seconds, raw exit 0
```

`--journey-native` removes an inherited offscreen setting in the test fixture.
Changed-file Ruff check/format and commit hooks passed for each implementation
hunk. Final documentation checks passed: 284 local link targets, none missing,
and `git diff --check`; reference digest/size/read-only checks also passed.
The initial docs commit was made before implementation, and every subsequent
code commit followed passing focused checks for its hunk. Commit hooks' temporary
stashing was coordinated with paused writers; no branch switch or private input
was committed.

Prepared a NEW pinned historical-review copy at ignored
`scratch/transaction-review-20261124-c132f736`, pointed to by
`scratch/current-transaction-review-runtime.txt`. Its **Open-transaction-review.cmd**
launches Pending transactions from source code `034dd5c`, schema 30, with 344
hash-verified public runtime files and isolated settings/catalog/home. This fresh
SQLite backup includes the reference's captured decisions; it contains none of
the arbitrary performance-test postings. Existing owner workspace, launchers and
the frozen reference remain unchanged. Initial pinning refused an unrecognized
helper bootstrap; the helper was corrected and a new destination prepared rather
than overwriting the refused partial bundle.

The pinned helper's `--smoke` path verified both global Review and Transfers from
the exact pinned runtime: native Windows, display suppressed, profile hash
unchanged and raw app/process exit 0. It verifies all manifest files before
startup and produces only aggregate diagnostics. The original reference's final
hash, size and read-only attribute match its manifest after development.

No selected implementation finding remains open. Material limits: deterministic
description grouping is not inferred categorization; supported specialist/repair
decisions remain in Statement review; sets are bounded to 2,000 rows/pairs;
unsupported/missing historical facts remain explicitly unresolved. Ordinary
historical data and originals stay local. Full archive accounting acceptance,
uncoached human/assistive-technology review, other native platforms and installed/
offline/release gates remain separate. No daily-profile activation, signing,
publication or release was performed or authorized.

## November 25 owner followup: usable bulk review and repeat decisions

Baseline `9a3f9cb`, initially clean working tree, same branch. The owner reports
unreadable dark-blue selection, overly faint staged green and absent Type/Category
validation colors; daily cafe purchases falsely blocked by the three-day repeat
window; single-pair-only occurrence review with slow saves; mixed positive and
negative selection collapsing Type to Transfer; and saved reviews remaining in
the table through an apparent early refresh before a later authoritative reload.
The owner-designated cafe and overdraft description filters are relevant local
reproduction cases, not automatic classification rules. Existing retained-data
and original-document read permissions continue; all writes use new disposable
copies. This followup continues the same work record.
The owner clarified that reproductions and the delivered test copy must continue
from the FROZEN reference to repeat the workflow that exposed the issues. An
initial primary assumption about copying newer saved workspace progress was
rejected; it is not the validation/delivery baseline. A read-only compatibility
probe had been started on a separate copy before this clarification; no owner
workspace was mutated, and that probe is not followup acceptance evidence.

Selected changes and criteria:

- Pale-blue active/inactive selection with dark readable text; stronger pale-green
  staged rows with explicit unsaved wording. Required applicable fields are pale
  red, valid choices green and enabled next actions blue. Repeat pending/current
  reviewed rows get red/green cues, with selection remaining readable.
- Compatible pending transaction tables based on actual allowed purposes:
  outlays/reductions, receipts/credits and explicit zero/other capabilities where
  needed. Repeat/prerequisite blockers get a visible Needs attention queue and
  contextual recovery. No sign or description silently classifies an activity.
  Filters/grouping/selection/scroll and the common staged set survive tab/review
  navigation; users can bulk-categorize the compatible cafe cohort and explicitly
  mark the owner-known overdraft cohort as transfers.
- New repeat discovery and posting blockers default to the same immutable source
  calendar day. Preserve existing date-role/provenance eligibility and display
  qualifications. The initial compatibility approach described below was
  superseded by the owner's greenfield instruction: use format 31, refuse older
  development databases and reimport originals without migration. Unknown dates
  remain unknown.
- Repeat review supports extended selection and Select all shown, one common
  decision/reason, an exact preview and one atomic save. Validate the complete
  selected relationship graph with no partial/skipped writes, fresh physical
  profile/basis, cancellation/failure rollback and durable exact retry identity.
  Posted-repeat monetary repair stays separate if unsupported as a batch.
- Measure and reduce the reported approximately seven-second source-row review
  save and large-set post/reload costs. Confirmed outcomes must not be presented
  as unreviewed while an obsolete read/result is visible; refresh progress,
  generation/revision and exact committed selections must be coherent. Verify
  actual worker reads and rendered saved state, not just submit counts.

Ownership: primary owns scope/contracts/records, disposable real-data probes and
integrated result. ui_ux established the compatible-queue and batch-repeat journey;
desktop owns GUI/shared presentation/refresh and GUI tests; ledger owns occurrence
current-policy history, atomic batch services, shared store and core tests.
One writer per shared module; no recursive delegation or specialist commits.
Independent integrity review is required for the policy/history and batch writes;
a fresh UI-focused screenshot reviewer will test the implemented journey without
an implementation walkthrough. Significant findings must be fixed/rechecked.

Verification planned: same-day versus neighboring-day recurring purchases,
earlier-format refusal, current-format corrections/restore, same-day genuine repeats,
cross-role dates, full graph/posted-history guards, selected/all distinct/repeat/
pending decisions, conflicting members, stale/clone/preference contexts, exact
retries, rollback/cancellation and corrupted-source refusal. Native combined
journeys at 1050×700/1280×800 cover focused/inactive selection, grouped cafe and
overdraft cohorts, one staging set across compatible tables, contextual repeat
return, slow-read/confirmed-write feedback and repeated close with normal GC/raw
process exits. Commit this scope documentation before implementation; logical
code hunks remain gated by focused checks and coordinated commit hooks.

### November 25 initial core result (superseded compatibility policy)

Rule 3 now discovers and blocks only same-day candidates, while saved rule-2
three-day groups, direct-edge corrections, posted-repeat proofs and restore retain
their finite legacy validator. Date-role/provenance eligibility is unchanged.
No schema migration or financial posting is introduced by an occurrence decision.

`v2_source_overlap_batch.py` adds exact multi-pair previews and one atomic writer.
The complete final graph validates before any append, with selected direct edges
removed together before replacement. Distinct/pending and compatible per-pair
retained-root decisions can batch; contradictory stars/cliques, multiple rows
from one source and implicit group edits refuse as a whole. Existing legacy roots
cannot be silently normalized; explicit group correction remains the prerequisite.
Durable full-set identity protects exact retries. A single-pair save uses the same
one-operation immutable verification and append protocol, with mutable validation
refreshed after writes. Posted-repeat monetary repair stays individual.

Independent integrity review passed 44 synthetic checks and separate legacy
history/stale-form/posted-repair/backup reproductions, with no actionable finding.
Final focused command passed 54 tests in 13.58 seconds, raw exit 0:

```powershell
$env:PYTHONPATH='.;client/src;client'
.\client\.venv\Scripts\python.exe -m pytest -p no:cacheprovider client/tests/test_v2_source_overlap.py client/tests/test_v2_source_overlap_batch.py client/tests/test_v2_source_overlap_matching.py client/tests/test_v2_source_overlap_index_performance.py client/tests/test_v2_ordinary_snapshot_performance.py -q
```

A broader 12-file run passed 198 checks and exposed one pre-existing digest-test
oracle omission. `git show 9a3f9cb` confirmed the omitted pending/consolidation/
resolution tables were already included by production. The independent explicit
table list was corrected while retaining exact JSON/Unicode encoding assertions;
all nine checks in that file passed and are included in the final focused run.
All seven owned Python files passed Ruff check/format and diff whitespace checks;
the store diff has no non-ASCII content changes.

Frozen-reference probes retained all 18,606 ordinary activity rows. The cafe
filter contains 1,563 rows (1,562 negative and one positive); same-day discovery
removes its 34 prior eligibility blockers. Overdraft has 168 rows, evenly split
by sign, with its three prior blockers removed. All 90 old discovery pairs were
outside the new default day window. This does not certify unique/full financial
coverage. Genuine same-day batch review is therefore exercised synthetically.

On NEW disposable frozen-reference copies, an owner-cohort reproduction saved
1,562 cafe outlays across 140 documents in one set (4.383-second preview,
4.464-second write), leaving the one credit pending. Another set saved all 168
overdraft sides across 63 documents (7.558-second preview, 8.942-second write),
leaving none of that cohort pending. These are test decisions, not owner posting
acceptance. The frozen digest/read-only attribute remain unchanged.

### Greenfield format decision

The owner then explicitly requested fresh databases and reimport for schema
changes, with no compatibility layers for earlier desktop development stages.
Format 31 makes the same-day history invariant explicit. Opening or restoring
format 30 refuses before history decoding or profile mutation. Earlier overlap
validators, saved-pair fallback and old reconciliation payload/scope admission
are removed. Current-format history, corrections, exact retries and backup/restore
remain supported. The independent 1.x fallback is outside this format boundary.

The preceding rule-2 compatibility description and its review results document
the superseded intermediate implementation, not the final runtime contract.
Final verification must use current-only code. A new fixture reparses all frozen
original bytes through current import APIs and replays captured account setup
through current authoring APIs. No old evidence projection, journal or review
history table is copied. Current import automation may regenerate financial
state; actual differences from the frozen capture must be reported. The frozen
reference, prior owner workspace and their launchers remain untouched.

Current-only core verification: 249 passed in 68.67 seconds, raw exit 0,
covering occurrence/batch/matching/index, ordinary review/preflight/snapshots,
pending transfers, binding corrections, interpretation repair, reconciliation
and resolution. The 16-file command used the locked client virtual environment,
`PYTHONPATH=.;client/src;client`, offscreen Qt and pytest without cacheprovider.
Independent integrity review of the revised store/policy/batch diff found no
actionable issue and passed 94 synthetic checks, raw exit 0. It verified early
format refusal, current rule/scopes and same-day history/repair invariants;
private data and GUI were outside that review. Ruff check/format and whitespace
checks passed for the six changed core/test files.

### Current-format reimport and integrated review

Fresh format-31 fixture preparation used all 946 frozen originals in captured
source order, the verified public catalog, captured preferences and explicit
account setup replayed through current APIs. The normal `workspace.import_files`
path reparsed and imported every file in 267.177 seconds with zero failures.
Current enabled automation regenerated 25 loan postings and 176 statement values;
47 loan imports remained needs-review. Counts match the capture: 946 sources,
30 accounts, 25 journals, 176 dated values, 1,058 source bindings, one file
assertion and zero row assignments. Source/declaration/evidence digests, complete
observation rows, bindings and assertions independently compare equal to the
frozen fixture. SQLite integrity and foreign keys pass. No earlier journal or
review history was copied; equal counts do not attest accounting acceptance.

On a NEW copy of that fresh import, the cafe reproduction posted 1,562 outlays
across 140 documents (preview 4.564 seconds, write 4.205 seconds) and left its one
credit pending. The owner-known overdraft reproduction explicitly designated all
168 sides across 63 documents as transfers (preview 7.462 seconds, write 8.602
seconds), leaving none of that cohort pending. These disposable test decisions
are absent from the delivered baseline. Large verified writes still take seconds;
the GUI shows save progress and then hides exactly acknowledged rows while one
current read refreshes the rest.

Current-format combined Windows native verification passed 78 tests in 46.88
seconds, raw process exit 0 with normal GC. It includes both window sizes,
compatible queues/common staging, multi-pair reason/preview/cancel/save, saved
group/posted repair/source recovery, transfer workspace and the prior native
input boundary regression. Three held-read tests assert rendered saved rows,
precommit-result refusal and late parent-inventory fencing. The command used
`--journey-native --journey-artifacts scratch/review-followup-native-combined`
with these files in order: `test_v2_bulk_review_followup.py`,
`test_v2_global_review.py`, `test_v2_review_input_boundary.py`,
`test_v2_multirow_review.py`, `test_v2_review_cues.py`,
`test_v2_source_overlap_dialog.py`, `test_v2_wider_source_matching_dialog.py`,
`test_v2_source_interpretation_repair_dialog.py`,
`test_v2_repeat_blocker_recovery.py`, `test_v2_transfer_workspace.py`.
Changed GUI/test Ruff check/format and whitespace checks pass.

A single public same-day pair seeded into another NEW full reimport copy saved
as distinct in 6.096 seconds under cProfile, versus the prior pinned runtime's
10.044-second sequential baseline on the same frozen workload. Immutable source
verification fell from 2,908 calls to 948; mutable graph validation still runs
afresh. These instrumented measurements are not native UI latency guarantees.
The remaining source-integrity pass is substantial; it runs in a cancellable
read or confirmed-write worker with visible progress rather than blocking Qt.

The fresh screenshot reviewer found an ambiguous repeat-count summary after a
save: the filtered Pending table was empty while the upper line still called
the complete inventory "shown." The upper line now explicitly labels the
profile inventory total; the adjacent live selected/shown count describes the
filter. Seven focused native followup checks passed in 3.99 seconds, raw exit 0,
including empty Pending, zero shown and preserved no-journal-change notice.
The only product change after the 78-test run is that summary wording.

Prepared the NEW ignored baseline at
`scratch/review-refinements-reimport-20261125-a31`, with
`Open-review-refinements.cmd` and pointer
`scratch/current-review-refinements-runtime.txt`. It contains the fresh reimport,
no cafe/overdraft benchmark postings, isolated settings/home/catalog and 345
hash-verified public runtime files pinned to `66c0e92`. Its actual pinned helper
opened global Review and Transfers on native Windows with display suppressed;
profile hash unchanged, raw app/process exit 0. Final frozen-reference digest,
size and read-only attribute match the original manifest. Prior launchers and
owner workspace remain untouched. No migration, daily-profile activation,
production signing, publication or release was performed.

Fresh ui_ux discovery used screenshot coordinates on a public synthetic profile,
without implementation/tests/work-record access or a control walkthrough. The
reviewer found global cafe grouping, staged purchases across statements, inspected
originals and returned without losing the set, canceled then confirmed repeat
decisions with one common reason, and saved six cafe expenses while leaving the
positive credit pending. Reviewed repeat rows were green and feedback explicitly
said no journals changed. The reviewer also completed signed transfers through
Statement review. A separate goal on a NEW unposted synthetic profile then tested
global queues specifically: outlay transfer, receipt transfer, shared set with one
hidden proposal, exact two-sided preview and Cancel preserving both proposals.
No control assistance or wrong turn was needed for that global task.

The initial cafe attempt used a stale Ctrl-click row position after expansion;
the reviewer recovered through group headings and verified the selected count.
Some group State/Review choice text truncates at the tested sizes; full text is
available in tooltips. No financial misunderstanding or significant color issue
was found. Screenshots show pale-blue active/inactive selection, stronger green
stages, red required/green valid fields, red pending/green reviewed repeats and
blue next actions at 1050×700 and 1280×800.

The reviewer visually rechecked the count clarification with zero Pending and
one filtered Reviewed row. They then found that reopening saved repeats after
Needs attention reached zero required buried Statement review actions. The global
repeat action now remains available for history inspection/correction; ordinary
selection does not invent a required comparison or posting block. Focused native
checks cover empty inventory, pending and reviewed history. This discovery finding
is resolved in addition to the original owner feedback.
The history-access change passed 18 focused native checks in 8.91 seconds;
the final action-hierarchy adjustment keeps history access neutral and highlights
actual repeat recovery blue. Its ten focused native followup checks passed in
5.05 seconds, raw exit 0. Ruff check/format and whitespace checks passed.

UI evidence is native Windows rendering with Qt software input through an ignored
engineering harness; desktop inventory could not see that isolated test surface.
It does not establish physical mouse input, uncoached human acceptance, screen
reader/high-contrast/scaling behavior or another platform. The synthetic app's
completed close/restart sequences exited normally with raw app/process exit 0.

Final fresh-reviewer recheck passed: the permanent global action is visible with
Needs attention zero, ordinary selection opens without a false blocker, and
Reviewed reveals all three saved decisions/evidence/correction fields. No
significant usability or color finding remains unresolved. The global-only
transfer task was clarified as a goal after the reviewer first used the valid
statement route; no control guidance was supplied. Final synthetic shutdowns
also returned raw process exit 0.

The FINAL owner-test bundle is NEW
`scratch/review-refinements-20261125-b31/Open-review-refinements.cmd`, and the
existing new-refinements pointer now targets that directory. It contains a
verified current-format snapshot of the fresh reimport and 345 public runtime
files pinned to `f23a35a`, including the final history-access fix. No earlier
runtime was overwritten. Populated-profile `snapshot_to` validated all imports,
financial/history boundaries and current occurrence/reconciliation state before
publishing this new copy; its source stayed unchanged. The exact final pinned
helper again passed Review/Transfers startup on native Windows, display
suppressed, database hash unchanged and raw app/process exit 0. Final reference
digest/size/read-only checks pass. Owner review, real archive accounting
acceptance, other platforms/accessibility/scaling and release gates remain
separate; this phase authorizes no daily-profile activation or release.

## November 25 second followup: category return and measured latency plan

The owner confirms the new same-day policy eliminated false duplicate detections
and accepts the compatible-tab behavior. New scope: first fix category choices
not appearing immediately after category-dialog closure, and place compatible
tabs below all shared filters. Preserve selection, form choices, common staging
and current write validation. Verify a newly created compatible category is
available/selected before a deliberately held full refresh completes, and inspect
the implemented filter/tab order at both existing window sizes.

Then investigate (do not implement the performance redesign in this request):
roughly eight seconds each for review preview, confirmed write and refresh;
ten seconds preparing Transfers, five opening its prepared-match confirmation,
and twenty preparing the workspace afterward. Profile end-to-end calls and
repeated reads/validation on NEW disposable copies of the current-format import
of frozen inputs. Identify the dominant causes and propose the optimal design,
including a fresh database/schema if justified, with exact stale/corruption/
atomicity/provenance safeguards and measurable acceptance criteria. No earlier
development compatibility layer or migration is wanted. The frozen source fixture
and owner-edited test workspace remain read-only; ordinary logs contain aggregate
timings/counts only. Original-document read authorization remains unchanged.

Primary owns the small fixes, record and integrated recommendation; narrow ledger
profiling/design and independent integrity critique will follow the verified UI
fixes. No performance implementation or owner-workspace mutation is in this turn.
The prior logical-commit/focused-check discipline continues.

The two small fixes are implemented. Global category return now consumes the
dialog's current category snapshot/selection before GUI-thread disposal, updates
the dropdown immediately and selects a newly created compatible category. The
financial basis still refreshes normally, with staging/posting blocked while it
loads; no stale financial version is relabeled current. Shared filters, including
expanded date/kind controls, precede the compatible tabs. Twenty native checks
passed in 9.60 seconds, raw exit 0, using `test_v2_bulk_review_followup.py`,
`test_v2_global_review.py` and `test_v2_review_input_boundary.py` with
`--journey-native --journey-artifacts scratch/review-category-order-native`.
The added two-size test uses the real category dialog and holds the actual
snapshot worker: the new category is already selected, prior stages/row
selection survive, and the same category remains selected after refresh and a
later dialog cancellation. Native screenshots at both sizes were inspected;
Ruff check/format passed for both changed Python files.

UI fixes are committed as `cbb2dd6`. A NEW public-only runtime at
`scratch/review-category-fixes-runtime-20261125-c31/Open-review-category-fixes.cmd`
opens the existing disposable b31 workspace, preserving the owner's accounts,
categories and recent reviews in place. Runtime preparation reads its format
only and does not modify that database. The helper was smoke-tested with a
separate frozen-input disposable profile: Review/Transfers startup passed,
profile unchanged, native Windows/display suppressed, raw app/process exit 0.
The bundle pins 345 public files; no previous runtime/launcher was overwritten.
It includes the two UI fixes only, not the proposed performance changes.

### Latency investigation: measured causes

No performance redesign has been implemented. Ledger profiling uses NEW copies
of the format-31 fresh import of the frozen inputs, never the owner-edited b31
workspace. Controlled cafe/overdraft postings are test interpretations only.
All original/baseline hashes remain unchanged. Separate wall and cProfile runs
avoid attributing instrumentation overhead to user-visible time.

| Disposable state | Journals | Global Review snapshot, wall seconds | Transfer plan, wall seconds |
| --- | ---: | ---: | ---: |
| Fresh frozen-input import | 25 | 2.890 | 2.885 |
| Cafe cohort posted | 1,587 | 7.039 | — |
| Cafe and overdraft cohorts posted | 1,755 | 8.699 | 5.542 |

The cafe set contains 1,562 rows across 140 sources: preview 4.478 seconds,
write 4.187 seconds. Overdraft contains 168 sides across 63 sources: preview
7.192 seconds, write 8.742 seconds. These are sequential headless wall results,
not claims about the owner's exact machine state or Qt end-to-end timing.

There are two distinct costs:

1. Every operation streams retained source/declaration/evidence bytes and
   reconstructs all saved `SourceEvidence` JSON models. It does not rerun PDF
   extraction/parsing. In the populated Review cProfile, 946 source verifications
   consume 3.003 seconds; 2,838 digest calls consume only 0.108 seconds. Strict
   JSON model reconstruction consumes 2.877 seconds, including 1.826 seconds in
   the envelope-v2 graphic-provenance tree walk. That walk is still exercised by
   current producers, not merely by old retained databases. The eight-column
   `SourceObservations` projection lacks descriptions, secondary dates,
   provenance, section scope and components needed by the current journeys.
2. Posted-history growth exposes repeated unindexed relational lookups. There
   are no explicit secondary query indexes. On the same profiled Review path,
   `_active_reviewed_entries` grows from 0.003 to 3.584 seconds over 668 calls;
   its SQLite execution component grows to 2.948 seconds. Binding lookup SQL
   grows from 0.098 to 2.143 seconds. Two common journal validation passes grow
   from 0.196 to 2.631 seconds. These are overlapping inclusive profiler totals,
   not additive costs. `_source_overlap_basis` grows only 0.112 to 0.195 seconds
   and is not the principal bottleneck. Query plans expose scans for source
   observations, allocation-by-row, pending-by-row and transfer-leg-by-row reads.

A separate actual native Qt trace on a public three-source profile confirms the
post-save orchestration: one transfer write, then one Documents inventory read,
one transfer preparation and one hidden global Review snapshot. Those three
reads run on distinct threads and overlap. Constructor/parent duplicate submits
coalesce to ONE actual transfer preparation; this is not evidence of two full
preparations of the same transfer view. CPU-heavy Python verification across
three independently opened stores explains additional contention. The trace
returned raw app/process exit 0 and used no private screenshots/content.

Current contracts require full source/evidence/inventory verification each
operation. A session-based replacement would change that contract. Independent
integrity review confirms that `data_version`/file identity alone cannot provide
equivalent detection timing for direct file corruption. Its disposable WAL
experiment also confirms that a reader's data version remains pinned during its
old transaction, changes after leaving that snapshot, and does not advance for
its own commit. Cross-connection version integers are not interchangeable.

### Controlled index experiment

On NEW experimental populated copies (1,755 journals, 1,730 allocations,
168 unresolved legs and 76 resolution links), the ordinary format checker and
every production validator remained enabled. Two additional indexes changed
allocation/source joins from full scans to indexed searches:

```sql
CREATE INDEX observations_by_source ON SourceObservations(source_sha256, row_id);
CREATE INDEX allocations_by_row ON JournalAllocations(row_id, entry_key);
```

| Same workload, wall seconds | Existing schema, repeats | Two experimental indexes, repeats |
| --- | --- | --- |
| Global Review snapshot | 8.638 / 9.412 | 3.691 / 3.471 |
| Preview another 1,562-row set across 69 sources | 5.400 / 5.480 | 3.472 / 3.607 |
| Prepare transfers | 5.338 / 5.473 | 3.168 / 3.472 |

Extra pending-review/transfer-leg indexes provided no demonstrated additional
benefit on this workload and are not justified merely by speculation. Aggregate
results matched across experiments. No index was added to production code,
the frozen reference, the fresh baseline or the owner's workspace.

A final bounded research prototype on another NEW indexed populated copy tests
whether a persisted fact-schema rewrite is necessary merely to avoid JSON
reconstruction. It admits 946 frozen evidence models once, retains no original
bytes, then rechecks all raw/declaration/evidence digests, exact observations and
complete source membership every operation before reusing admitted models.
Ordinary store admission and financial validators remain unchanged:

| Same-copy operation, wall seconds | Two-index control | Warm admitted reuse, two repeats |
| --- | ---: | --- |
| Review snapshot | 3.400 | 2.067 / 2.084 |
| Ordinary preview | 3.448 | 2.206 / 1.997 |
| Transfer plan | 3.130 | 1.841 / 1.837 |

Review/preview/plan dataclasses compared exactly equal, not merely their counts.
Ten pure-data refusal counterexamples passed, including changed blob digests,
sizes/suffix, missing/extra observations and missing/extra source membership.
No production monkeypatch, trigger bypass, profile mutation or raw-byte cache was
introduced. This proves a useful reuse opportunity; it does not prove a complete
session/invalidation implementation, acceptable cache memory, or subsecond reads.
The remaining per-source and mutable-context work still costs roughly two seconds.

A separate strict-model microbenchmark validates all 946 documents (893 v2 and
53 v3, 19,169 rows): the current mixture takes 0.851/0.897/0.851 seconds; identical
in-memory payloads using envelope 3 take 0.462/0.439/0.450 seconds. There are zero
database writes. This supports a current-only producer/reimport option; it is
neither an end-to-end app speedup nor proof of import/output parity. Saved
evidence must never be silently relabeled in place.

### Recommended performance implementation (proposal only)

Implement the proven index/refresh corrections first, then measure the actual
integrated pipeline against the targets below. For any selected format change,
use a fresh format-32 profile and reimport originals/account setup through current
APIs, with no format-31 migration or compatibility layer. That format number is
proposed, not implemented. Keep existing append-only financial meaning and exact
provenance. The evidence supports indexed, bulk read models and verified reuse;
it does not justify replacing the accounting engine or require persisted source
fact tables merely to correct journal-growth latency.

1. **Index the demonstrated joins and remove competing refreshes.** Add the two
   measured indexes to creation/admission tests. A saved operation has one owner
   for its current visible-page refresh. Hidden Review/Documents/Transfers views
   become dirty at a revision and reload on activation, preserving drafts and
   exact saved acknowledgments. Coalesce the same revision, fence obsolete
   completions and never enable posting from stale displayed inputs. Preview
   cancellation changes no revision and causes no full reload. This directly
   removes the verified three-reader competition after a transfer save.
2. **Build one compact source read model and one bulk financial context.** Load
   canonical accounts/bindings, active allocations, decoded journals, correction/
   retirement state, pending decisions and transfer links once per unchanged
   transaction, instead of performing 668 source-scoped journal joins. Reuse
   admitted immutable evidence or compact row facts, not raw PDF bytes, across
   actions under the checkpoint protocol below. Cache memory and cold admission
   must be measured; the bounded prototype demonstrates latency benefit but not
   a suitable production cache. If cold-start/archive size/query measurements
   justify persistence, extend `SourceObservations` into complete indexed facts
   rather than copying full evidence into a second store. Derive envelope/parser/
   rule versions, sections, typed rows and components atomically at import. Include literal
   description/provenance, exact signed minor amounts, row roles/occurrences,
   source account and section scope, all needed dates with separate provenance,
   explicit absent/unknown values and component roles/amounts. Keep original
   locations/raw detail in full evidence, loaded for the selected source only.
   These facts are reproducible derived data, not a second evidence authority.
   Keep effective account assignment, current permission and review status
   dynamic. Existing source/account/date/overlap/consumption rules still decide
   eligibility. Prefer current evidence-envelope version 3 consistently for the
   new import, removing the v2-only traversal rather than retaining another
   earlier-development format branch. Do not make a persisted fact rewrite a
   prerequisite for shipping the demonstrated index/refresh improvements.
3. **Use a profile-owned verified checkpoint, retaining complete byte checks.**
   Fully audit evidence models and complete observation/fact equivalence at profile
   admission. Hold compact source/definition/evidence/fact digests and inventory
   membership in memory, bound to that profile's file identity, schema/projection
   recipe, actual SQLite snapshot and admitted commits. Each operation still
   streams and hashes all retained bytes AND complete SQL projected inventories
   against this admitted manifest. It does not rebuild unchanged Pydantic trees.
   A stored `verified=1` or database digest alone never grants trust. Missing,
   changed or extra rows/sources, including unbound sources, refuse or require
   fresh full admission. New imports earn trust only after strict validation and
   successful atomic commit. Keep full independent audit/backup/restore paths.
   This is preferable to moving all archive integrity checks to startup: measured
   digest CPU is cheap, and removing per-operation byte checks would change
   corruption-detection timing. Blob I/O and fact hashing must still be measured.
4. **Give the session one headless owner; retain fresh financial preflight.**
   A dedicated per-profile service thread owns its connection and checkpoint;
   views submit immutable commands and receive immutable results. No SQLite
   connection or widget crosses thread ownership. Recheck outside commits on
   that same connection, and bind authority to the operation's actual read
   snapshot or `BEGIN IMMEDIATE` write lock. Unknown commits, replacement,
   restore and uncertain completion invalidate the checkpoint. Own commits use
   explicit revisions, not `data_version`. Reuse validated mutable reads only
   inside the exact transaction/unchanged local write epoch. Index/batch history
   lookups and validate the selected set plus its entire competing graph. Begin
   with a conservative global financial/matching revision; selected-row versions
   alone miss a newly introduced competing transfer. Preserve exact durable
   full-set retry receipts, current retirement/correction checks and atomic
   history/allocations/revisions. Publish new authority and saved acknowledgments
   only after commit; failed refresh cannot erase a confirmed write.

Independent integrity critique supports this stricter checkpoint design after
the hash/index measurements. It preserves unchanged-byte/strict-evidence
equivalence through complete same-snapshot digest comparison with an audited
in-memory manifest; it does not rely on audit-only session continuity or claim
authentication against arbitrary coherent database rewriting. This requires an
explicit future update to current runtime contracts, not a silent cache addition.

Implementation acceptance targets (not demonstrated speed claims): on this
946-source/1,755-journal workload, warm Review/transfer loads and previews should
be under one second at p95; confirmed 1,562-row writes plus visible refresh under
two seconds at p95; no hidden heavy read after a save. Measure cold admission,
byte/fact sweeps, SQL, financial validation, plan/preview creation, writes and GUI
rendering separately, with raw native process exits. Use several repeats and a
larger history to expose scaling. Full-audit results must match optimized reads
and exact postings. If targets fail, use the new profile to identify the remaining
query rather than adding speculative indexes or weakening validation.

Required regressions include missing/extra/changed facts and unbound sources,
changed bytes with unchanged stored metadata, external commits at every session/
snapshot/write boundary, file replacement/restore, rolled-back savepoints,
canceled admission and uncertain commit, hidden transfer competitors, binding/
consolidation and preference changes, component date spans, full/partial/retired
retries, category/refund signs, exact inverse corrections, and failure between
each durable append. Normal GC, repeated native workflows and fresh screenshot
discovery remain part of implementation verification. No performance code/schema
change or owner/release acceptance is claimed by this proposal.

Investigation closeout: the optimum supported implementation order is the two
demonstrated indexes plus visible-page refresh ownership, then a bulk mutable
read context and admitted immutable reuse with retained integrity sweeps. The
bounded cache experiment shows why reuse helps and why it alone is insufficient
for a subsecond goal. Persisted complete facts are an explicitly conditional
schema design, not a foregone rewrite. The unchanged accounting engine remains
the reference for exact comparison. Core profiling, source-projection analysis
and independent integrity critique were separate responsibilities; all research
writes stayed in ignored disposable artifacts. Reproduction scripts/findings
are under `scratch/review-latency-ledger-*`; the public actual-Qt orchestration
trace is `scratch/review-latency-ui-trace.py`. No private content entered Git or
routine logs. Final affected documentation link and whitespace checks pass.
Only the two requested easy UI fixes are implemented in this followup; further
performance implementation remains the proposed next task.

## Owner-agreed transaction architecture roadmap

Following the measurements, the owner agreed a structural change: complete durable
transaction facts/candidates queried in sets; separate unposted drafts and balanced
posted journals; more trust in profile-owned revision-bound memory. The owner also
agreed to stop per-click archive-wide hashing/decoding, moving full verification
to import/open/audit/recovery and relevant selected evidence access. This changes
corruption-detection timing explicitly. It supersedes the earlier cache-first,
conditional-persisted-facts and per-operation-byte-sweep proposal above; those
measurements remain evidence, not the selected implementation architecture.

The requested concrete implementation roadmap is
[Transaction architecture and implementation roadmap](../client-v2-transaction-architecture.md).
It is the single target design/sequence, with nine cohesive chunks, dependencies,
model/state/cardinality rules, service ownership, independent review and measurable
exit gates. This existing work record remains the home for dated decisions and
implementation evidence; no parallel execution/acceptance log was created.
Root ROADMAP/TODO, current contract pointers and the work-record index distinguish the
agreed target from implemented format-31 behavior. No code, schema, fixture,
profile, pinned runtime or release state changes as part of this docs-only task.

Read-only ledger and independent integrity reviews of the concrete roadmap
identified dependency/coverage, occurrence-consumption, preference freshness,
reconciliation qualification, transfer-graph and known-commit memory-publication
clarifications. All findings were addressed in the target document and both
reviewers' disposition rechecks report no remaining actionable findings.
This is plan review, not implementation verification or owner acceptance of an
unbuilt client. Documentation links/fragments and whitespace were checked; no
application tests were run for this documentation-only change.

The owner subsequently clarified the progressive-distillation requirement:
retain auditability to originals while each ingestion/review/posting phase
produces more efficient downstream records. The target roadmap now explicitly
separates pending, posted-accounting and source-metadata/coverage consumers in
its diagram; all normal dependencies point to relational records. A phase/output
matrix, common evidence-field materialization rules and stable audit lineage
make clear that downstream views never reopen evidence objects for metadata.
C1 requires a consumer-field matrix; C3/C4 and integrated gates require SQL
archive-column and evidence-decoder guards, with audit/detail positive controls.
Missing query fields cannot trigger a hidden JSON/parser fallback. This updates
the agreed plan only; current format-31 runtime behavior remains unchanged.
Guards also cover full-evidence loader/cache access, so zero decoding alone
cannot conceal reuse of a cached full evidence object. Documentation links and
fragments (131 local targets) and whitespace checks pass. No application tests
were run for this documentation-only clarification.

## Structural implementation authorization and complete reset

The owner authorized proceeding with the roadmap using parsetrail-workflow and
explicitly requires a complete database reset. This supersedes earlier reference
copy/reimport-account-setup handoffs: no old/reference database data, accounts,
preferences or reviews may populate a new workspace, and no adapter or launcher
may keep the new runtime attached to an old workspace. Old profiles remain
untouched. Implementation uses newly created synthetic profiles; selected original
files may only enter through normal fresh import, without mining old databases.

Primary owns integration, contracts, session/read-model coordination and commits;
specialist write sets will be disjoint and shared store/schema changes serialized.
Focused checks gate logical commits, independent financial/evidence review gates
material changes, and native/fresh screenshot review gates integrated journeys.
The nine roadmap chunks remain the scope; recording an intermediate passing
chunk does not claim final cutover or owner acceptance.

### First structural foundation

Fresh schema 32 now atomically materializes complete relational source facts,
deterministic unposted candidates, authored draft histories and normalized
journal/current-consumption projections. All normal producers emit envelope 3;
older development profiles/envelopes are refused. No old/reference database,
account setup, preferences or history was read/copied for this implementation.

Source-fact readers have bounded bulk SQL query counts independent of source
count. Ordinary profile Review now queries current SQL facts/journals instead of
looping statement evidence. Specialist loan/setup/origination/value/export proof
paths use typed facts and explicit transaction ownership. A headless named-command
profile service owns one connection/thread, admission, revisions and data-only
handoff; normal commands reject archive-column access and manual transaction SQL.
Its GUI integration and remaining consumers are still in progress.

Focused integrated foundation command passed 95 tests in 47.80 seconds, raw exit
0: `test_source_evidence.py`, `test_v2_source_facts.py`,
`test_v2_transaction_store.py`, `test_v2_specialist_sql_facts.py`,
`test_v2_profile_service.py`, `test_v2_transaction_reads.py`,
`test_v2_profile_review.py`, using locked client pytest/PYTHONPATH and no cache.
Separate producer/pilot verification passed 648 tests. Independent integrity
review passed 52 fact/store and seven specialist boundary checks. It found a
fabricated draft-head/action audit gap; exact derived version/claim/blocker/head
inventory now rejects that case and extra claims, independently rechecked.

Current-format tests assert admission corruption refusal and zero evidence access
after admission, rather than requiring the superseded per-click archive replay.
Exact normalized correction retains original/reversal/replacement and one active
source consumption. Required trigger side effects have explicit expected-write
budgets instead of weakening unexpected-DML guards. Remaining binding/opening/
value/report ports, full command receipts, GUI adapters, performance and native/
fresh-discovery gates are not complete. Intermediate passing foundation is not
an accepted replacement for the old client or a release.

### Shared command service and relational consumer integration

The next structural hunk routes desktop reads, previews and confirmed writes
through named data commands on one profile-owned service. A window-local modal
progress adapter supports short existing dialog journeys; main views remain
asynchronous. No GUI opens a profile store directly. Reports/inventory/export,
account/source binding, openings/values, loan/setup, global Review and Transfers
now use this boundary. Only visible views launch heavy refreshes; hidden views
become dirty and preserve choices. Delivery checks prevent an older read from
replacing a newer committed state. Category return uses the authoritative saved
list. Anchor forms scroll while preserving readable history at smaller sizes.

Ordered import uses the same service and keeps bounded parallel source-only
parser workers. The service owns completed private preparations and their ordered
account review/apply; source/catalog changes require refreshed confirmation.
An explicit account choice can retain its meaning when matching preferences are
changed during the import dialog. Automatic confirmation and financial date
consent still require fresh authorization. The superseded thread-local store/
connection-lease runtime and duplicate workspace import orchestration are removed.
No old/reference database was accessed or copied. An older synthetic fixture's
attempt to write default application preferences was blocked by filesystem
isolation; the fixture now explicitly uses temporary preferences.

Bulk source contexts and normalized journal indexes replace selected-source
query loops and journal-payload replay. Account suggestions use typed section/
row/disposition facts under the same signed family policy as import. Normal
financial commands deny archive content and direct canonical journal-payload
reads; the exact admitted new-journal materialization trigger is allowed to
distill an inserted entry. Standalone full audit retains independent canonical
verification. Current-financial postconditions remain after binding/consolidation
and specialist writes.

Canonical receipts bind global/ordinary review and resolution sets to exact
requests, effects and authorization generations. Independent review found that
generic receipt hashes alone admitted a truncated global set or a deleted receipt,
including an ordinary zero-only set. Audit now recomputes domain set identities
and derives mandatory receipt inventory from durable effects. All three original
adversarial reproductions were independently rechecked and refused. The same
review found missing bank-side loan/transfer/settlement ownership labels; active
SQL event ownership now preserves those routes and clears them after withdrawal.

The service rechecks physical identity before COMMIT. A synthetic replacement
barrier independently proved rollback before stale-file writes persist. If COMMIT
loses its acknowledgment, receipt-backed commands reopen and independently audit,
then check the exact receipt and original authorization generation before returning
the original saved result. They never repeat a write to discover its outcome.
Real-profile fault tests distinguish two saved entries/one receipt from a rolled
back zero-entry/zero-receipt outcome; an unproved result stays explicitly uncertain.
Known saves survive failed refresh/publication and close. Derived handoff data is
deeply frozen; completed detail requests retain only outcome metadata in the GUI
controller. Normal GC and GUI-thread disposal remain enabled.

Focused store/ordinary/global/resolution checks passed 69 tests. Independent C6
review passed 94 tests with one obsolete error-code assertion deselected (the
shared ownership refusal itself was observed and its regression updated).
Separate current import/preparation/concurrency checks passed 59 tests. Native
Windows report/anchor/category/inventory checks passed 85 of 87 before the final
receipt fixes; the two receipt failures then passed targeted rechecks. Additional
native global Review/loan journeys passed 13 checks at 1050/1280 widths, with
actual screenshots inspected. These runs overlap and are not a summed test count.
The integrated final hunk checks are recorded with the commit after completion.

Further binding readiness/focus and combined lifetime checks, remaining older
standalone test adapters, populated performance, fresh screenshot discovery,
contract convergence and final empty disposable handoff are still open. This
integration hunk is not owner acceptance, daily-profile activation or release.

The integrated hunk gate passed 177 core tests (123.95 seconds) and 40 native
Windows command/journey tests (62.29 seconds), raw exits 0. Subsequent focused
checks passed 32 service/preflight/bridge/Review tests, 13 cash-movement tests and
29 store tests. Snapshot-owned identity/journal indexes avoid per-row revision
queries; an explicit savepoint rollback refreshes the snapshot token and clears
every affected derived cache, including contexts built after the rolled-back
writes. The new regression proves restored facts/identity/journals within the
same outer transaction despite unchanged `total_changes`.

Independent follow-up also exercised lost-COMMIT races: a different same-key
category receipt cannot acknowledge the original choice, and a confirmed save
superseded by a concurrent withdrawal remains a historical saved acknowledgment
with `current=False`, without stale publication. Permanent synthetic regressions
cover both. Exact pre-COMMIT request/result/record proof and profile identity are
compared after fresh audit. Changed Python files pass Ruff check/format.

### Admission lifetime and integrated journey follow-up

Startup, explicit CLI opening and profile switching now hand one admitted actor
to the window. Candidate admission is cancellable on its worker, with no partial
publication; create/restore use purpose-specific file jobs without a dummy profile.
Releasing the last view requests nonblocking close. An application-owned reaper
retains the closing actor until termination and prevents a second owner of that
path. Shutdown preserves confirmed writes before releasing resources. Hidden
statement views defer reads until activation while retaining staged choices.

Fresh uncoached screenshot journeys completed cross-document staging, inspection,
cancel/confirm, transfer preparation and reports. The reviewer identified four
usability findings: grouped amounts lacked an aggregate qualifier, narrow merchant
columns clipped, source return selected the wrong transfer view, and matched
entry wording remained unresolved. Implemented fixes use exact qualified source
totals, readable minimum description widths, preserved prepared context and current
matched labels while retaining immutable history. Targeted fresh recheck remains
in progress; primary journey discovery and scripted checks are separate evidence.

The combined Windows-native gate passed 160 tests in 109.48 seconds, raw exit 0,
with normal GC and a 30-second faulthandler watchdog. It covers startup admission,
cancellation/reopen, command jobs, binding/correction, Review/Transfers, hidden
refresh, cash/drilldown, lifetime and raw subprocess completion. An earlier native
test-module QApplication ownership error was corrected; a combined 68-test order
and this final combined run do not reproduce its access violation. Actual Qt
screens were inspected at 900 and 1280 widths. No direct GUI store opens remain.

The screenshot transport stalled during optional report-detail exploration in
its first run. Independent native repeated checkbox/keyboard/close sequences,
including statement/binding combined order, passed; no product hang was reproduced.
That helper required forced cleanup and is not normal-shutdown evidence. A fresh
synthetic harness adds a render/input reentrancy guard and data-only watchdog for
the independent recheck. No reference database was read or copied. Intel macOS,
OS accessibility/scaling, owner acceptance and release remain unperformed.

Independent lifetime review then found a startup handoff defect: reparenting the
admitted controller left its original chooser's destruction callback connected.
Deleting the chooser detached the window's live controller. Handoff now transfers
the destruction connection together with Qt ownership. The actual chooser-parent
→ handoff → deferred chooser destruction regression preserves one admitted actor
and usable window commands. The focused native startup/jobs/lifetime gate passed
41 tests in 12.22 seconds; service cancellation checks passed ten tests. This
review finding was fixed before committing the lifetime hunk.

The same independent pass reproduced a confirmed-write loss behind an active
read at shutdown and a reentrant profile-switch boundary. Confirmation now
enqueues the immutable write on the actor immediately, rather than waiting for
a GUI timer. Superseded reads remain registry-owned until termination and cannot
deliver stale results. Switch/close honor a newly busy controller after nested
dialogs. Immediate construction failures do not reopen an already failed modal
progress dialog; failure callbacks may destroy their receiver safely. Native
startup/jobs/lifetime/window verification passed 60 tests in 19.38 seconds,
including admission/read → confirmed write → owner destruction/shutdown and
reentrant switch/close. Independent exact-once save/acknowledgment rechecks pass.

Fresh targeted screenshot rechecks now pass all four original usability findings
at 900/1280 widths. Review and Transfers source return preserved their choices;
the current journal showed Matched with readable neutral wording. Detail inspection
confirmed Checking -10 on January 3 and Savings +10 on January 5, plus the newly
posted Savings +20 side, retaining separate dates and clearing rather than expense
postings. The report checkbox itself was never blocked: the harness's synchronous
timer action entered dialog.exec(), preventing that timer from receiving the next
input. Queuing actions outside its timer slot corrected the transport. The reviewer
completed detail toggles/close afterward; both corrected helper sessions logged
normal process exit 0. A low-priority observation remains that Pending and Statement
review have separate unsaved sets; returning preserved the global set. This does
not lose state. The labels now explicitly name Profile review set and Statement
review set; the 900-pixel screenshot recheck passed. No significant fresh-review
usability finding remains open.

### Distilled query and confirmation plans

Populated profiling exposed Python work after the SQL cutover: building complete
location/fragment fact trees for unselected sources, repeatedly rebuilding current
bindings, copying immutable confirmation graphs with dataclasses.asdict, and
transporting thousands of raw rows with no transfer edge. Normal row preflight
now lazily reads finite scalar transaction claims, bulk current bindings/journal
identities once per owned snapshot, and directly serializes immutable dataclasses.
Byte-parity regressions preserve canonical request/plan hashes and receipt shapes.
No evidence facade or fallback was introduced.

Occurrence checks omit impossible singleton-source account/signed-amount cohorts,
retaining all saved decision endpoints and every full cross-source cohort. Transfer
matching still evaluates all eligible raw rows before distillation. Returned plans
keep every posted/history item and every raw endpoint of any candidate, including
manual and date-disabled competitors. Only raw degree-zero nodes leave the payload;
their facts remain in Review and the global stale basis. Independent exhaustive
515-item graph comparison, isolated outside import, competing import, stale domain
confirmation, exact retry, unlink, later posting of an omitted side and full audit
all pass. Permanent regressions cover the output boundary and stale isolated scope.

The benchmark generates fresh 946-source/19,169-observation cash CSV data through
current import/writer APIs, with 1,755 baseline journals, 1,562 new category rows and
400 transfer sides/200 complete matches. It measures graph/read/preview, 200-link
confirmation plus refresh, 1,562-row confirmation plus refresh, retries and independent
recovery. Normal commands deny archive contents, complete evidence and canonical
journal-payload replay; positive guard probes must refuse. The financial oracle
checks 400 distinct clearing postings with gross 40,039,800 minor units and net zero,
200 links and exact category totals, rather than a vacuous unknown-account zero sum.

Early instrumented timings are diagnostic only: the original per-row SQL meter
renormalized statement strings and updated dictionaries on every row, inflating
elapsed time. Its corrected cursor meter normalizes once and accumulates numeric
fetch costs. CPU-profiled and concurrently tested samples are also excluded from
acceptance. Final low-overhead, unprofiled repeat results are recorded separately
after the quiet gate. Memory counters are sampled outside timed intervals; native
paint/render latency remains separately qualified from headless result delivery.

Fresh-format saved loan manifests now require every nested scope/provenance/kind
field explicitly, including fields that dataclass construction can default for
new in-memory proposals. Missing saved fields cannot acquire historical defaults.
Only current envelope/manifest/reconciliation codecs are admitted; earlier
development formats have no runtime adapter. Focused loan/specialist SQL checks
passed 54 tests in 28.25 seconds, raw exit 0.

Catalogue installation's final second-connection route was removed. Its signed
inspection, institution conflict check and registration now run on the admitted
actor; standalone callers explicitly own a temporary actor. Filesystem activation
and profile retention remain separately reported. Registration rollback restores
all derived caches and leaves no partial identities; a retry uses the same service.
The descriptor must match the actor's main database before activation. Independent
review passed four catalogue cases and four strict loan-field cases. Native
catalogue/anchor/Review checks passed 35 tests, and the four catalogue actor cases
passed again after the identity guard. No GUI external catalogue writer remains.

Broader current-format regression adaptation preserves exact financial assertions,
while moving corruption refusal to admission and making caller transaction
ownership explicit. Anchor checks passed 40 tests; account-binding snapshot and
positions checks passed 22. Standalone dialog reopen tests now keep an explicit
synthetic workspace service owner, matching real workspace lifetime rather than
racing a deliberately closing sole owner. These test updates add no runtime
compatibility aliases. Structural performance hunk committed as `7a713da`.

Admission/lifetime/catalogue and journey integration committed as `2ab955e`;
hooks pass. A five-repeat quiet diagnostic then measured Review save plus refresh
at 1.968, 1.875, 2.230, 1.953 and 2.390 seconds: its p95 misses the two-second
target. All samples remain in `scratch/c9-final-quiet.json`. That run exposed a
second instrumentation defect: MagicMock side-effect spies retained every full
evidence JSON admission/audit argument in call history, growing private memory
from roughly 290 to 958 MB across repetitions. Production uses no such mock.
Direct classmethod wrappers replace those recording spies while preserving
decoder counts and denial guards; normal GC remains enabled. The complete gate
must be rerun, rather than dropping the slower samples or claiming that miss passed.

Final command inventory also found application preference setters still writing
outside the actor and the first-import introduction querying through a separate
full admission. The selected C2 closure adds explicit queued preference operations
and an admitted introduction snapshot. Exact file fingerprints, existing defaults,
manual-import reauthorization and independent date consent remain required;
preference changes create no journals or database financial revision.

The corrected nonrecording-spy quiet gate passes all headless targets across five
complete repetitions: p95 Review read 0.739 seconds, transfer graph 0.859,
transfer preview 0.809, Review preview 0.694, 1,562-row save plus refresh
1.9953355, and 200-link save plus refresh 1.605. The Review margin is narrow;
this is a measured synthetic-machine result, not a universal latency promise.
All five independent recovery audits and exact retries pass, with zero normal
archive/evidence/journal-blob accesses. The retained report is
`scratch/c9-final-quiet-no-retention.json`. Peak working set levels near 625 MiB
after the second repetition; OS private reservation still rises, so these counters
alone do not establish bounded live Python heap. This benchmark matches transfer
sides before the ordinary Review save; the actual GUI case below reviews first.

Separate actual Windows Qt/Segoe UI 9 measurements exposed presentation cost:
19,169-row model update/events/native widget grab took about 0.28 seconds at
900/1280 widths, and one real 1,562-row GUI save/refresh/paint took 2.664 seconds.
Selection restoration was constructing indexes for every row, tab counts rescanned
the same queue, and sorting eagerly computed every unused display column. It now
classifies once, sorts only the chosen value, indexes selected rows only and
restores selection in one batch. Group selection also updates the form once.
Native 1,000-row grouped selection/refilter and existing journeys pass 14 tests;
render p95 falls to 0.140/0.160 seconds and the same native roundtrip to 2.272.
That still misses the visible two-second target and is not declared complete.
Normal receipt verification now targets selected source rows/journal keys while
retaining every selected posting/allocation; independent complete audit remains.
The writer also avoids deep-copy serialization of immutable journals, with exact
canonical-byte parity. Focused/broader financial checks pass 155 tests. Confirmed
GUI writes are frozen once at their immediate service handoff; deferred reads
retain submit-time freezing. A caller-mutation/queued-write regression plus
native jobs/lifetime/Review checks pass 38 tests.

Broader regression checks identified two substantive gaps rather than merely
stale test adapters. Optional import automation had lost its late cancellation
authorization checks and could expand standing consent changed during current
document review. C5 restoration keeps import-start consent and adds data-only
caller authorization checkpoints; source commits remain independent and confirmed
source writes finish before stopping the batch. C6 admission also needs exact
current reconciliation comparison when its saved version is current: passing no
live checks incorrectly marked every saved record stale and admitted a changed
name with a recomputed checksum. Both findings remain gated by their original
financial/cancellation/recovery tests and independent follow-up.

The preference queue now preserves exact file compare-and-swap, saved/current
qualification and existing first-run defaults without changing financial revisions.
Its native combined checks pass 134 tests. Import automation restoration passes
103 focused/native checks, plus seven checkpoint controls on the final service.
Initial standing consent cannot expand during current-document review; optional
effects roll back on late refusal while the source remains saved. A genuinely
separate committed manual value wins over later automation. Reconciliation's
admission fix passes 33 history cases and independent follow-up; selected receipt
reads, reconciliation and preference races pass 53 independent focused checks.

The native harness now actually selects and stages all 1,562 rows before
confirmation. That stronger scenario measured 2.691 seconds. Fusing command-data
freezing with preference fingerprint collection cuts GUI submission from 0.221
to 0.136 seconds; cached field descriptors contain class metadata only. The next
quiet native sample is still 2.825 seconds, including 1.707 seconds in posting
and 0.468 in the SQL refresh handler. It remains a failed visible-latency gate;
all samples are retained, and actual-handler CPU profiling will select the next
change. New data/consent/queue/control checks pass 52 tests; canonical serialization
and preflight checks pass 38. These counts overlap earlier runs.

Independent follow-up finds no actionable issue in C5 controls, nested consent
collection or immediate queued-write freezing: 78 focused checks pass, plus a
mixed old/current nested-preference and post-submit caller-mutation counterexample.
The integrated 83-module consumer run passes 1,127 tests with three optional
platform/tool skips; its sole failure is an obsolete assertion that the seeded
loan-interest category is absent. Exact liability, clearing, expense and no-loan-
event assertions all pass. The replacement checks its exact built-in identity
and zero posted interest effects; the focused register gate is recorded below.

The corrected register/common-journal/category gate passes 39 tests. Preference
ownership and C5 consent restoration committed as `0652c58`, with all hooks
passing after line-ending normalization. Writers and tests were paused across
hooks. Receipt-targeted reads, reconciliation admission and native selection
optimizations are independently gated above; their latency target remains open.

Receipt/native-selection hunk committed as `83d18c3`; current-format consumer
regressions committed as `06da486`. All hooks pass. The actual selected/staged
native case then exposed repeated Qt selection enumeration. A bounded current-
selection cache invalidated by selection change and model reset passes 31 native
checks and reduces the next roundtrip to 2.478 seconds: submission 0.017 and
post-completion GUI work 0.024, previously 0.136 and 0.189.

The first native CPU profiler using `time.thread_time` is invalid because Qt
callbacks from multiple threads contaminate its clock; its artifacts are kept
but excluded from attribution. A monotonic native profile still includes GUI
callbacks, so a separate headless, exact Review-first case isolates financial
work: actual inserts dominate, and unrelated pending-transfer history also adds
work. The proposed binding-map shortcut saves only about 22 ms unprofiled and
was rejected as unnecessary churn. SQLite's default cache is only 2,000 KiB for
the generated 225,976,320-byte profile. Controlled native samples measure 2.129
seconds at 32 MiB and 2.278 at 64 MiB. The actor now owns a 32 MiB on-demand page
cache; foreign keys, synchronous mode, journal mode and enabled spilling remain
intact. Reopened connections receive the same budget; independent connections
keep their own defaults. Data/queue/preferences/control checks pass 53 tests.
Current ordinary pending-review preflight is being scoped to every selected row
across the entire confirmed set, with full revision chains/proofs for those rows.
The default full audit and all transfer-graph/overlap/consumption guards remain.
Final native repeat and growth gates below determine acceptance; these individual
pilot samples alone do not pass p95.

Selected pending-history preflight passes 67 focused cases, including all selected
revision chains, source-proof tampering, missing designation withdrawal, mixed
transfer/zero/category sets, exact retry and an unselected overlap competitor.
Independent follow-up passes 36 checks and an additional supporting-alias oracle:
scoped and full-history results agree, and importing another competing occurrence
makes both refuse without effects. The default full reader still detects changed
unrelated history at admission/audit. No schema/writer/graph policy changes accompany
this scope reduction. Native global Review checks pass 15 tests on this final path.

The final selected/staged native pilot measures 1.9861 seconds through SQL save,
refresh, GUI completion and native paint, with normal process exit 0. This is
one sample, with a narrow margin; the repeat gate remains separate. Combined
global Review/resolution/transfer-planning native checks pass 39 tests, normal
GC enabled and raw exit 0. The older resolution test now verifies sole-component
auto-selection, deselection and reselection; all exact financial/provenance
assertions remain, with stronger dated clearing assertions after withdrawal.

The generated double-size growth run finishes independent recovery successfully:
1,892 sources, 38,338 observations, 3,510 baseline journals plus 1,562 newly
confirmed journals, 400 links and 800 distinct clearing postings. Clearing is
zero net with absolute gross 80,159,600 minor units; expense totals are exactly
7,196,405 + 7,484,323 minor units. Setup uses two actual public confirmation sets
within the unchanged 2,000-row limit. Query counts grow from 44/66 to 45/67 for
Review/Transfers, not one query per source; preview counts are 122/67. All normal
archive/evidence/journal-blob counters are zero and positive probes refuse.
The artifact is `scratch/c9-growth-2x.json`. This run froze `06da486` modules,
before cache/scoped-history optimizations: read p95 0.773/1.274 seconds,
Review preview 0.894, transfer preview 1.288; save/refresh 2.810, transfer-link
save/refresh 2.638. It establishes growth/financial/query behavior, not latest
latency acceptance. Setup wall 403.684 seconds includes 73.706 seconds of
cooperative pauses; admission takes 135.112. Peak working set is 842.5 MiB;
one repetition does not establish a leak trend. All assertions and independent
recovery finish and the complete report is written. PowerShell reports exit 1
because normal stderr progress becomes `NativeCommandError`; no Python traceback
occurs, but raw child exit was not captured separately and is not claimed as 0.

### November 25 — structural roadmap closeout and clean handoff

Final implementation hunk `297faf3` commits the bounded actor cache, complete-
selection pending-history scope, native selection cache and doubled-fixture
benchmark. Focused gates and independent review above pass; all commit hooks
pass. The integrated consumer result remains 1,127 passing / three optional
platform/tool skips, with its one seeded-category assertion corrected and its
focused 39-case gate passing. Counts from overlapping focused runs are not added.
The combined native Review/resolution/transfer-planning gate passes 39 tests,
normal GC and raw exit 0. Fresh screenshot discovery and the targeted rechecks
recorded earlier remain valid; these performance changes do not change navigation.

Five quiet actual native confirmations select and stage all 1,562 rows before
saving, with 400 unmatched posted transfer legs still present. Elapsed SQL save
through refreshed native paint is **1.9861, 1.9253, 1.9826, 2.0279 and 1.9093
seconds**. Nearest-rank p95 is **2.0278535 seconds**, 27.8535 ms above the two-
second target. The quantitative target is narrowly missed, not passed or rounded
down; this remains an explicit development qualification. All five native
processes exit 0 with normal GC. Four final repeats also independently query exact
post-timing SQL totals: 946 sources, 3,317 journals/unique allocated rows, expense
6,881,203 minor units and 400 clearing postings with net zero / absolute gross
40,039,800. No transfer relationships are created by ordinary expense posting.
Native render-only p95 across 25 paints per size is 0.282 seconds at 900×672
and 0.162 at 1280×800. OS compositor/scaling is outside this measurement.
Aggregate evidence is `scratch/c9-final-native-five.json`, with per-process
reports for 47956, 75396, 76912, 72144 and 76440.

Two earlier repeat-harness attempts finish their financial checks but leave the
harness's read-only SQLite oracle connection open, preventing temporary-folder
cleanup on Windows. Their raw exits are 1 and no valid elapsed report is emitted;
their logs/exit records remain under `c9-native-repeat-*-harness-open-handle`.
The harness now explicitly closes that connection. These are excluded harness
failures, not discarded slow samples; the 2.0279-second valid sample is retained.

The clean development handoff is
`scratch/transaction-reset-20261125-297faf37/Open-ParseTrail.cmd`, pinned to
source revision `297faf3726f2d4713048ac2ee5f14689a5cfc8a1`. It archives only 338
public tracked runtime/assets/tooling files and uses the existing locked client
interpreter. It is a pinned source development runtime, not an installed/frozen
release or daily-profile activation. Its launcher verifies public file hashes
and opens only its explicit new profile/catalog/preferences paths.

The actual pinned Windows window opens, completes inventory and closes normally
(raw exit 0); `empty-workspace.png` was inspected. A post-launch independent full
read-only admission and all 338 file hashes pass. Sources, definitions, evidence,
financial accounts, candidates, journals, bindings, receipts, overlap decisions
and transfer links are all zero. Fresh preferences remain exactly unchanged.
The public catalog starts empty; install a signed statement-format package before
normal fresh import. No reference/old database, account setup, preferences or
review history is read or copied into this workspace. Original documents are not
used during this structural implementation. Existing profiles/launchers and the
independent 1.x fallback remain untouched.

C1–C8 implementation and C9 functional, financial, growth, recovery, independent
and screenshot verification are complete for this development task, with the
native timing qualification above. Owner acceptance and real fresh-import timing
remain unperformed. Intel macOS, installed/frozen binaries, OS accessibility and
display scaling are unverified; no release, signing, publication or daily-profile
authorization is asserted. Current contracts/roadmap/selected TODO status are
updated without clearing unrelated work.

### November 25 — catalog handoff repair

The owner could not begin fresh import because the handoff omitted its catalog.
The empty-window smoke established startup, but was insufficient evidence of
import readiness. This followup supersedes the earlier instruction to install
formats manually. The same workspace/launcher now has all 23 current family
definitions installed; no replacement financial profile is created.

Only the existing signed public development `catalog.json`/`catalog.sig` and its
public key were read from the earlier preparation. No old/reference database,
financial files, preferences or private signing key were opened or copied.
Pinned-runtime signature/admission verification passes, and both primary and
independent checks find all 23 definitions byte-for-byte equal to the current
repository definitions. Catalog SHA-256 is
`f6486f5ef070a3b875e6e7aa0f07740a7ca7cfcea5f670347b86557b2bec002b`;
original signed source revision `0c8030f5c24b4f314be072aac7bc29f6a8e3a3a0`
is retained. No signature is created or relabeled.

The bundle's public trust asset adds the existing development public key while
preserving its production public key. This is an explicit local override of the
shared plugin/catalog verifier asset; it trusts that development signer in both
domains within this disposable bundle. Repository/global trust is unchanged.
The runtime manifest records original/new asset hashes, key identities and
scope, plus the two public signed files: all 340 current hashes verify. Pinned
runtime Python code remains unchanged. Independent public-only review confirms
these hashes, signature provenance and trust configuration.

Installation uses the pinned `V2Workspace.install_catalog_release` profile actor.
Before/after hashes match for all 66 protected financial/current tables; retained
source blobs are counted rather than read for this comparison. Preferences and
profile identity are unchanged. Only authenticated managed institution metadata
and the normal profile revision may be added. The public cache release inherits
access from its containing folder so the owner can read it on Windows.

Actual pinned Windows startup now verifies 23 formats and both **Import
statement** and **Import folder** enabled. The inspected image is
`catalog-ready-workspace.png`; `native-catalog-smoke.json` records normal raw
exit 0. `catalog-installation-verification.json` records the preservation checks.
The owner should close/reopen the existing window through the same
`Open-ParseTrail.cmd` so its in-memory trust/catalog state is reconstructed.
No documents are imported by this repair, and the owner's open window is not
closed automatically. The cutover contract now requires checking import-enabled
state before handing off an import-ready workspace.

### November 25 — sustained import, cancellation and original-viewer followup

Owner testing reports import throughput dropping near 300 documents, cancellation
stalled at 693 attempted files, and Documents/Accounts originals never completing
loading. The active new format-32 workspace is read-only for investigation;
bounded aggregate SQL finds 691 committed sources, 12,282 observations and 27
journals. No reference/old database is opened/copied, no active process is stopped,
and no profile is reset. Development uses fresh synthetic mixed transaction and
summary histories. Public/private-data boundaries from the structural phase remain.

Primary owns service cancellation and distilled source-value metadata; ledger
owns import orchestration and its focused tests; desktop owns the shared original
opener/browser and native checks. Independent integrity reviews material changes
after focused gates. Keep captured standing consent, confirmed source completion,
optional rollback, exact money/provenance and post-COMMIT acknowledgments intact.
Commit focused-tested logical hunks, then provide a current-format runtime for
the same new workspace without migrating, copying or resetting its contents.

Exact-source duplicate detection is confirmed: SHA-256 of file bytes indexes
`Sources`, independent of filename. Identical renamed bytes return already
imported; changed bytes represent another source. The current retry also loads
and verifies its selected saved evidence. Separate transaction-occurrence review
does not define file-level duplication.

Nonblocking, read-only Python stack sampling of the running client later shows
only an idle profile actor and the GUI event loop. Computer-use inspection then
finds 698 saved documents, a finished last batch (seven imported, one failed),
and a displayed original PDF. No permanent completion deadlock is established;
the earlier operations eventually finish. No batch/window completion code is
changed speculatively. The live window and database remain untouched during
investigation; only aggregate counts and public code frames are recorded here.

The original opener did bypass the new architecture: internal Documents/Accounts
and default-app opening used `read_saved_original`, whose independent store open
audited the entire profile on each click. They now reuse a retained `ProfileJobs`
owner and selected-source `evidence.detail`. Native guards forbid another store
open or audit after admission, cover 24 public PDFs plus a concurrent confirmed
import, cancellation/retry and both browser paths. Actual PDFs render at 900×672
and 1280×800. Integrated original/PDF/import/lifetime checks pass 85 tests, plus
four strict actor/shutdown cases and the guarded external handoff. Raw child
shutdowns and native processes exit 0 with normal GC; external-app launch is
substituted in tests rather than opening a real system viewer.

Optional import automation had two cancellation gaps: the caller polled only
between non-control requests, and the actor suppressed SQLite cancellation for
every write, including optional standing-policy work. Both now forward the
optional cancellation event; confirmed source/manual writes keep their existing
completion behavior. Independent review then reproduces a regression edge:
interrupted SQLite UPDATE rolls back its transaction/savepoint automatically,
and unconditional savepoint cleanup masks error 9 with `no such savepoint`.
The caller's typed result alone hid an extra full admission during cleanup.
Guarded cleanup preserves the original interruption. The real import-path test
now inspects the actual optional future and admission count: source kept,
optional effects rolled back, typed cancellation and zero extra admissions.
Ten control cases pass, including long recursive SELECT/UPDATE, between-checkpoint
cancellation, revocation and post-COMMIT acknowledgments.

Summary/value automation also built complete typed observation inventories for
unrelated transactions. A fresh synthetic comparison with eight existing source
values and 3,200 unrelated transaction rows records three full inventory reads
before, two with an outer unchanged-source scope, and zero after dedicated bulk
header/section reads. Before/scoped CPU is 0.9688/0.7344 seconds; the metadata-only
case is about 0.1094 CPU seconds. Wall times under concurrent tests are diagnostic
only. This is measured three/two graph constructions, not an inferred one per
history proof. Exact 14,000-minor source values, no journals and independent full
audits pass. Metadata rollback, local tampering and outside-WAL snapshot cases
pass; the source/value/service focused gate passes 107 tests and the later
reconciliation/summary/control gate passes 71 (overlapping runs, not summed).

The first real 300-PDF synthetic batch over 12,000 pre-existing unrelated rows
finishes in 146.247 seconds, first/last 50 rates 2.507/1.754 files per second.
Optional automation still accounts for 83% of actor CPU. Its exact reconciliation
input digest serializes every row twice, and unchanged-epoch calls repeat it.
The implementation now serializes once, sorts the same ASCII JSON bytes and
memoizes only the exact snapshot/write count, bypassing full audit. All 33 input
tables/columns and digest preimage remain unchanged. Dated history can reuse a
freshly revalidated post-write epoch while preserving its existing active-scope,
current write count, mutation flags and deferred-object identity requirements.
Eight new metadata/basis cases verify old-digest parity (including Unicode),
DML/rollback/outside-commit invalidation and changed-proof refusal. Independent
review passes 65 focused cases and finds no remaining stale-authority issue.
The final matched 300-document rerun and runtime handoff are recorded below.

The matched final rerun uses the same actual signed public PDFs, 12,000 unrelated
existing transaction rows, four bounded parser workers, current actor, normal
account/value writers and 300 source-specific closing points. It finishes in
**92.146 seconds versus 146.247**, a 37% reduction relative to the already
metadata-corrected first macro. First/last 50 rates improve from 2.507/1.754 to
4.087/2.661 documents per second. Automation CPU falls from 95.906 to 44.891
seconds; commit CPU stays about 14 seconds. Growing-history cost remains, and
these public synthetic timings do not attest the owner's full real archive rate.
Normal work constructs zero full-profile observation graphs in both macro runs.

The known-source retry refuses parser construction and still succeeds. A real
ten-file cancellation stops after three committed sources; restarting returns
three already-imported results and imports the remaining seven. No preparation
threads remain. Final independent admission/recovery passes in 8.205 seconds:
322 sources, 12,620 observations, 310 exact 14,000-minor source values and zero
journals. The established account point remains 14,000, not the sum of historical
values. Both macro subprocesses exit 0. Aggregate artifacts are
`scratch/public-import-scale.json`, `scratch/public-import-scale-after.json` and
their raw child-exit records. No owner or reference data is used in these tests.

All implementation/test writers are paused for logical commits. The repaired
runtime remains format 32; updating public code for the same newly populated
workspace requires no migration, profile copy, financial reset or reimport of
already committed sources. Its public development catalog/trust configuration
and existing preferences must be preserved. The actual runtime update and
same-workspace verification follow below.

Core fixes commit as `bfa269f`; original-viewer fixes commit separately as
`fb7eda8`. Focused checks and independent review above gate both; all hooks pass.
Windows automation could still enumerate the owner's existing window but twice
failed to activate it (`failed to activate captured window`). No force-close or
process termination is attempted. Rather than replace modules used by that
process, the public fixed runtime is staged at
`scratch/transaction-reset-20261125-297faf37/runtime-fb7eda8d` and the same
`Open-ParseTrail.cmd`/launcher selects it on the next start. The previous runtime
files remain intact solely for the already-running process, without an old-
format database selector, migration or fallback path.

The launcher still targets exactly the same current workspace database, catalog
and preferences. Runtime staging never opens/copies the owner database and
changes no data paths; preference and catalog pointer hashes remain equal.
The existing explicit development public trust override is preserved. All 340
active public hashes and the 23-format signed catalog verify under the pinned
new code. Two native Documents/Accounts original-opening cases run using that
actual pinned module path, including the no-new-connection/audit guard and a
concurrent confirmed import: both pass in 9.95 seconds, raw exit 0. Synthetic
fixtures are used; no second client is opened on the owner's populated database.
`runtime-update-verification.json` records the runtime-only update. The owner
must close/reopen the same launcher to load the fixes, then can repeat the folder
selection: exact saved bytes are skipped and remaining files are retried. Actual
owner-archive throughput after restart remains for owner verification.

The owner subsequently closed the previous client and authorized continuing.
The updated launcher is reopened on the interactive desktop, and computer-use
inspection confirms the main window shows all 698 saved documents and renders
the selected original PDF. Read-only before/after startup counts match: 698
sources, 27 journals and 176 dated values. The initial sandboxed launch did not
expose a desktop window and only that agent-created attempt was removed before
the interactive launch. The updated visible client is left running for the
owner; `restart-verification.json` records activation and preserved counts.

### Fully imported usability baseline and account/startup follow-up

The owner completed all imports and explicitly requested preserving this current
format-32 database before manual transaction review. This authorizes a new
baseline and disposable copies of that baseline for usability/performance work;
it does not authorize reviving the earlier reference profiles or editing the
owner's active financial data. The frozen snapshot is
`scratch/usability-baseline-20261126T051250Z/profile.db`, with its preferences and
an aggregate manifest alongside it. `scratch/current-usability-baseline.json`
identifies this fixture. These ignored local artifacts contain private data and
must remain outside Git.

An online SQLite backup pins a coherent read transaction without modifying the
source database. The snapshot contains 946 sources, 19,169 observations, 34
accounts, 27 existing automation journals and 176 dated values; occurrence
reviews and transfer-resolution links are both zero. The owner's statement that
manual review has not started does not mean that import automation effects are
absent. Preserve them exactly. Backup/count equality, SQLite integrity and
foreign-key checks pass. Independent full read-only admission passes in 40.631
seconds, and the database SHA-256 remains identical afterward. The baseline
database is marked read-only; test mutations require separate disposable copies.

The follow-up scope is the launch-time profile check, rapidly flashing account
edit loading dialogs, and unnecessary work after saving an account. The primary
owns integration, contracts and the record; ledger owns store/query changes;
desktop owns account-dialog/request presentation and refresh orchestration;
integrity independently reviews admission and financial-read boundaries.
Measure actual baseline-copy costs before choosing optimizations. Keep complete
independent admission, format refusal, cancellation, snapshot/invalidation and
exact financial checks; eliminate redundant validation and unnecessarily broad
reads rather than persisting unverified trust. Account editing must open one
prepared editor, show honest cancellable progress when slow, save through the
existing confirmed actor command and request one visible Accounts refresh while
marking hidden consumers dirty. Focused tests gate logical commits; native UI,
normal-GC/shutdown and aggregate before/after timings will establish completion.

The first isolated actor measurement on a disposable copy takes 18.928 seconds
to admit the full baseline. Three format checks consume 3.139 seconds together,
including 3.090 seconds in SQLite physical/foreign-key scans. The independent
audit itself takes 16.575 seconds: source-fact parity about 4.250 seconds,
initial-candidate parity 4.398, common-journal validation 3.971 and occurrence
inventory 2.040. These nested timings must not be added to the total. Removing
duplicate physical scans can save about 2.31 seconds; it does not remove the
necessary complete evidence/financial audit. The standalone baseline audit used
the default smaller SQLite cache and is not a comparable launcher timing.

The actual 946-document inventory takes 5.573 seconds before a disposable
account rename and 6.742 seconds afterward. Expanding all source observation and
location graphs consumes 1.871/2.489 seconds. Account metadata and selected scope
and identity locks take approximately 1.38/1.06/4.49 milliseconds, and the rename
write takes 0.450 seconds. Thus the expensive refresh is not the account update
itself. Optimization targets are a narrow, complete relational summary read,
avoiding redundant per-section work, and one visible refresh after saving.

Detailed inventory profiling identifies 178 complete observation-graph reads.
The summary path reads all observations once and again for individual summary
sections. Loan-setup discovery also validates an existing origination event by
building a full-profile proof context. The initial hypothesis that this last
context was created for empty history was incorrect: the baseline contains one
saved `funding` event. Its proof is necessary; the other documents' observations
are not. History now builds a read-local context for each event's claimed source,
retaining active and withdrawn event, binding, journal and allocation validation.
No audit or historical event is omitted.

Independent verification on a disposable copy finds all fields of all 946
document-summary DTOs exactly equal to the committed previous algorithm and
proof method. The actual origination event is also exactly equal under the
previous full-profile proof context and the new source-specific context. An
independent actor check confirms cheap/cheap/full admission order, then tampers
with immutable facts through an external connection: readmission refuses before
publishing any summary. Service/import-control/store checks pass 37 focused cases.
The root origination/setup/funding gate passes 32 cases, including a new active
and withdrawn event check that forbids unrelated-source proof expansion.

A fresh UI-focused reviewer discovers Accounts/Edit without control coaching,
then renames, reopens, corrects and cancels through keyboard and pointer actions
at 900×672 and 1280×800 using only public synthetic fixtures. Account, statement
selection and selected original remain intact; the original also opens separately.
The initial clipped pending-change message and generic creation wording are
fixed and visually rechecked: the message fits and the action says “Save changes”.
Resize assistance is provided by the fixture owner, not inferred as discovery.
Both native practice processes exit 0 with normal GC. This is agent verification;
owner acceptance, screen-reader/scaling and other-platform checks remain separate.

The broader native gate exposes a retained-original-browser lease that can
survive closing the enclosing workspace and delay service shutdown. Embedded
browsers now borrow the matching window-owned controller. Standalone browsers
own and explicitly release theirs, keep their owner when hidden, and reacquire
only after confirmed closure; an actor still draining produces a truthful
retryable state rather than a second connection. A finally closed workspace
cannot reacquire an actor. The admission/handoff/original-opening paths still
forbid another full audit or connection per selection. Native gates pass 67
account-edit/jobs/startup/lifetime cases, 17 original/admission/switch cases and
three final hide/reopen/draining-close/final-close cases, all raw exit 0. These
overlapping runs are not a single summed suite count.

Final independent core review passes 71 focused cases, including the seven new
physical-check/pre-writable refusal/corruption/scalar-inventory cases. The empty
occurrence-history scope-lock guard now avoids a per-source binding loop whose
membership predicate could never succeed, while retaining all nonempty history
and remaining loan/transfer guards. No actionable financial/admission finding
remains. Meaningful functional regressions, real-baseline parity, actual native
behavior and fresh screenshot discovery are recorded separately above.

Final isolated Windows timings on fresh disposable copies of this same baseline:

| Operation | Before | After |
| --- | ---: | ---: |
| Actor profile admission | 18.928 s | 12.902 s |
| Inventory before editing | 5.573 s | 0.669 s |
| Inventory after account rename | 6.742 s | 0.705 s |
| Account rename write | 0.450 s | 0.420 s |
| Native save, one inventory refresh and paint | 7.202 s | 1.240 s |

Editor preparation is 25.6 ms in the final native run. All 31 active accounts'
scope/identity checks together take 0.156 seconds; the slowest scope check is
0.041 seconds. There is one metadata set, one refresh and one progress surface
for the slow confirmed save. Hidden positions/reports remain dirty rather than
loading. The final store gates pass 74 and 53 focused cases in separate overlapping
runs. A fresh post-rename independent admission passes in 12.813 seconds with
exact unchanged source/observation/account/journal/dated-value counts. These
timings use fresh processes but uncontrolled OS file cache; the paired GUI timing
runs both disable original preview to isolate save/inventory/paint. Actual native
synthetic UI checks separately cover selected originals and their preservation.

Physical/foreign-key scans now run once, taking about 0.763 seconds together.
Common-journal validation drops from 3.971 to 0.358 seconds through the finite
origination source context. Remaining large admission components include complete
source-fact parity (4.241 seconds), initial-candidate parity (4.292) and full
occurrence-history inventory (2.092). The full startup audit remains intentional;
this work does not claim instantaneous startup or a sub-ten-second result.
`scratch/authorized-startup-after.json`, its raw-exit record and
`scratch/authorized-account-gui-after.json` hold aggregate evidence. An initial
post-change harness passed its financial/recovery assertions but failed while
serializing a mapping proxy, exiting 1; that failed harness is preserved
separately. The corrected complete rerun exits 0 and supplies the table above.

Logical commits are `f990833` (baseline/work record), `f38f36f` (core) and
`39f3084` (desktop). All writers/tests pause around hooks. Hooks pass; two desktop
format-only rewrites preserve the exact Python AST when compared with UTF-8
decoding. Public code is staged at
`scratch/transaction-reset-20261125-297faf37/runtime-39f3084e`, selected by the
same launcher on next start. All 340 public hashes verify; existing catalog,
public development trust and preferences are preserved. Runtime staging never
opens, relocates or changes the owner database and performs no schema migration.
Earlier loaded runtime files remain intact solely for process safety.

Seventeen final native tests import the actual pinned module path, covering
account editing, admission/refusal/scalar summaries, handoff without a second
audit, profile switching and standalone browser closure/reopen. They pass in
12.35 seconds, raw child exit 0. Final SHA-256 verification confirms the baseline
database remains unchanged and read-only. The owner can reopen the same launcher
to test these fixes; no active-profile edit or new owner acceptance is inferred.

### Remaining startup/frame wrinkle and Review tab visibility

Owner feedback confirms transaction staging/posting, transfer preparation and
automatic-pair posting are now responsive, and account saving is faster. Startup
still takes about ten seconds and Edit account briefly shows a tiny native title
bar before the editor. The current follow-up targets those remaining costs and
native presentation, plus clearer inactive/selected Review tabs. This is owner
feedback on the named journeys, not general financial or release acceptance.

Ledger investigates bulk/source-scoped admission work while preserving complete
independent audit and corruption/cancellation refusal. Desktop traces actual
native window creation/visibility, fixes the short edit transition and improves
tab boundaries, selected state and keyboard focus at both agreed sizes. Root
owns integration, records and runtime staging; material audit changes require
independent integrity review. Use only synthetic profiles and disposable copies
of the newly frozen current baseline. The baseline and active owner profile stay
unchanged. No schema/reset, compatibility layer, persisted trust shortcut or
unrelated workflow change is selected. Focused tests, actual native/transient
inspection and fresh UI review gate logical commits and the same-launcher update.

Actual Win32 tracing reproduces a separate generic 216×65 top-level window
showing at 2.238 ms and hiding at 3.179 ms, even though the progress dialog's Qt
show-event count is zero. The Cancel button box is created without a parent,
explicitly made visible, then added to the dialog layout. Parenting it at
construction removes that unintended top-level window. The identical trace now
shows only the intended account editor, at about 20 ms. A permanent Windows
regression observes all top-level HWND show messages during the real Edit action;
it does not repeat the insufficient dialog-only visibility assertion.

Review-only tab bars now have bounded inactive tabs, pale-blue selected fill,
stronger blue baseline, semibold selection and a separate keyboard-focus border.
Selection remains clear when focus moves into the page. The style is scoped to
the workflow and pending-queue bars; filters, groups and financial actions stay
the same. Seventy-six focused native checks pass in 35.53 seconds, raw exit 0,
covering the frame regression, both sizes, keyboard/focus, review flows, delayed
read cancellation, confirmed writes, owner destruction and native lifetimes.

The fresh code-blind UI reviewer cannot drive the interactive synthetic fixture:
captures remain black after a normal fixture restart and pausing competing tests.
No inputs are sent and no owner windows are touched; both synthetic processes
close normally with raw exit 0. As a qualified fallback, the reviewer inspects
all six actual native screenshots at 900×672 and 1280×800. Selected workflow,
transaction group, alternatives, focus and count scope are recognizable, with no
blocking tab-style finding. This is static visual critique, not an uncoached
interactive discovery result. Existing narrow-table clipping/scrolling is noted
as a separate column-fit limitation; this scoped tab change does not alter table
column sizing or claim to resolve that broader layout issue.

Startup query plans confirm repeated full scans of draft candidates and their
initial-version joins for each original, plus unindexed component/fragment fact
scans. The complete audit now collects raw SQL inventories once, grouped by their
declared source, then independently derives expected facts and initial candidates
from each strictly decoded original. Every column, canonical evidence hash,
extra/missing row, empty/unbound source and invalid-head check remains. Leftover
groups are refused. The original public/import parity functions remain unchanged;
only the private verified-original stream avoids a duplicate JSON dump/reparse.
There are no new indexes, schema changes, persisted trust or compatibility paths.

Inputs are bound to one connection, owned snapshot generation and local write
count. Reads check cancellation between 2,048-row fetches and between comparisons;
the actor's SQLite progress handler remains active. Both raw snapshots close and
clear before financial-history checks and on cancellation, failure or completion.
The new 36-case gate covers corruption, inventory completeness, current heads,
scope/epoch changes, cancellation and cleanup; it passes in 3.92 seconds after the
existing 78-case gate passes in 17.12 seconds. Independent review reruns all 36
cases and compares complete new and previous per-source audits on a unique
current-baseline copy: both pass, hashes stay unchanged and store snapshot fields
are empty afterward. No actionable integrity finding remains.

The final isolated actor measurement reduces admission from 12.902 to **6.863
seconds**, retaining all 946 independent fact and candidate comparisons. Raw fact
collection takes 0.639 seconds and original-derived comparisons 1.503; candidate
collection takes 0.268 and comparisons 0.167. Full physical/schema checks take
0.816 seconds, common financial validation 0.356 and the unchanged complete
occurrence inventory 2.097. Fresh post-rename recovery passes in 6.784 seconds;
source/observation/account/journal/dated-value counts remain exactly
946/19,169/34/27/176. Inventory remains about 0.7 seconds. Both measurement and
recovery finish with raw child exit 0. Aggregate evidence is
`scratch/authorized-startup-batched.json` and its raw-exit record; OS file cache
is uncontrolled, so this is not an owner-launch wall-clock guarantee.

The SQL inventories retain raw tuples proportional to total relational facts;
fetch chunk size is a cancellation boundary, not a profile-memory cap. This
headless process peaks at about 385 MiB working set/372 MiB private commit. Raw
snapshot references are released before later financial work, while Python/OS
allocators can retain arenas. No immediate resident-memory drop is claimed.

The UI hunk commits as `b147c0c` and the full-audit hunk as `f29560a`, each gated
by the focused checks above; all hooks pass with writers/tests paused. The same
launcher now selects `runtime-f29560af`. All 340 public hashes verify, preserving
the existing catalog, scoped public trust and preferences. Staging never opens
or relocates the owner database; prior runtime files remain intact for any
already-running process. No reset or import is required.

Fifty-six final native checks import the actual pinned runtime modules: complete
batch-audit refusal/cancellation/scope cases, startup/handoff, the all-top-level-
window frame regression, Review tab focus/selection at both sizes, confirmed
writes, profile switching and browser closure/reopen. They pass in 19.98 seconds,
raw child exit 0. Final SHA-256 verification confirms the usability baseline is
still identical and read-only. The owner can reopen the same launcher to repeat
the original workflow; the already accepted Review/Transfers responsiveness is
preserved, while acceptance of this latest startup/frame/tab refinement remains
for the owner.

### Optional startup audit and measured account consolidation

The owner explicitly requests making the complete startup audit a Settings
option, enabled by default, and profiling/optimizing account consolidation using
the reference database. Here “reference” means the newly frozen, fully imported
format-32 usability baseline, not an earlier retained profile. Use disposable
copies for all test mutations; preserve the baseline and active owner data.

Root owns preference serialization, service admission policy, contracts and this
record; desktop owns Settings presentation and measured GUI orchestration; ledger
owns structure-check support, consolidation services/store and focused tests;
integrity independently reviews the changed verification boundary and financial
optimizations. Commit this scope before implementation, then logical code hunks
gated by passing focused checks and independent review.

`full_startup_audit` defaults true. Disabling it skips the full original/evidence
parity audit only on initial service admission; format/schema, SQLite integrity,
foreign-key/metadata checks and normal financial command guards remain. Import,
explicit audit, restore/backup verification, outside-change readmission and
uncertain-write recovery retain full verification. The setting applies on the
next open and is saved through the existing actor-owned preference path. Pin and
recheck its file fingerprint so a concurrent policy change cannot publish a
weaker admission under a newly enabled full-audit setting.

Consolidation investigation must measure list loading, selected-pair preview,
confirmed-write revalidation and visible refresh separately before choosing
optimizations. Keep current eligibility/conflict/history/opening/source-overlap
guards, exact totals, atomicity, retry/supersession and explicit confirmation.
Benchmark pair choices on copies are technical test scenarios, not assertions
that the owner's real accounts represent the same obligation. No schema reset,
compatibility adapter, live-data mutation or release activation is selected.

The new setting is implemented through strict preference parsing/serialization
and the existing actor-owned patch path, without changing the owner's settings.
Only the first service admission may select structure-only checking; subsequent
outside-change and uncertain-COMMIT readmission still calls the default full
audit. A concurrent setting-file change refuses admission before publishing its
token. The structure primitive pins schema, SQLite quick/FK, identity/revision,
institution, account-product and consolidation-metadata checks, reads no archive
or evidence content through SQL, and preserves caller-owned transactions.

Thirteen new default/omission/strict-boolean/persistence/race/readmission/detail/
backup cases pass, together with ten transaction-read cases (23 total in 8.57
seconds after formatting). Lost-COMMIT acknowledgment tests now cover both startup
choices and prove full receipt recovery without reposting. The initial broader
48-pass gate exposes one test-fixture error: SQLite correctly refuses an invalid
enum before the intended semantic-metadata check. Using a SQL-valid but
semantically invalid product fixes the fixture; the ledger's 30-case gate passes.
Independent review passes 53 combined policy/structure/consolidation/read cases
and finds no actionable issue.

To check existing posted history independently of the new default, the reviewer
uses the prior pinned public runtime to produce three fresh synthetic profiles
with eight-field preference receipts (global, ordinary and transfer-resolution
reviews). Current full audit accepts all three unchanged; historical raw receipt
payloads are not reinterpreted using today's expanded preference dataclass.
No old profile, migration or runtime compatibility layer is used.

Fresh native UI review finds the checked Settings option, changes it with the
keyboard and pointer, verifies repeated checked/unchecked states and next-open
feedback at 900×672 and 1280×800. The brief partly cues the Settings entry point;
tooltip inspection uses actual native test artifacts because the automation API
cannot hover. The reviewer asks for an explicit default statement; the tooltip
now starts “Enabled by default”, visually rechecked at both sizes. Six native
tests pass, including persistence, no immediate audit/SQL revision, save failure,
supersession and confirmed-write closure. A final activation/capture failure
prevents reviewer-driven closure; the fixture owner closes only the identified
synthetic window normally, with raw exit 0. No owner data/window is acted on.

Consolidation profiling uses the frozen database only as unchanged background in
disposable copies. Two empty synthetic accounts isolate global overhead; a second
pair has two public CSV imports of 1,000 rows each, 20 synthetic category journals
and equal same-date 12,345-minor dated values. Admission and fixture preparation
are outside the action timings. No real account pair is consolidated or presumed
to represent one obligation.

The hotspot is full observation/fragment/location object construction in the
global occurrence index: preview builds it once and confirmed save builds it
again before and after the write. Consolidation now requests the same unpruned
scalar index from SQL. Descriptions, all row IDs, current bindings, canonical
groups, reviewed aliases, components, consumed capacities and history guards
remain identical. Posting-only cohort pruning is not used. Existing located
detail/full-audit behavior remains the default, and no UI requests are removed
because the orchestration already submits one read per changed pair.

| Retained-actor operation | Before | After |
| --- | ---: | ---: |
| Empty-pair preview | 2.486 s | 0.438 s |
| Empty-pair confirmation | 4.687 s | 0.788 s |
| Populated-pair preview | 2.640 s | 0.595 s |
| Populated-pair confirmation | 5.379 s | 0.923 s |
| Populated-pair visible inventory refresh | 0.738 s | 0.788 s |

The synthetic money oracle preserves 20 journal entries, −3,020-minor recorded
movement, the 12,345-minor point (not 24,690), and unknown opening. Its full anchor
report is deliberately outside consolidation timings. Fresh full recovery also
passes. The structure/scalar/consolidation gate passes 30 cases, covering complete
index/DTO parity, isolated cohorts acquiring cross-account edges, posted-repeat
conflicts, ordinary/card clearing, dated-value and expected-destination conflicts,
stale/retry/profile-change refusals, cancellation and post-write rollback.

The main after-benchmark process completes its measured actions, exact-money and
full-recovery checks, then exits 1 after an extra diagnostic incorrectly submits
an explicit audit through the normal financial-operation authorizer. That
authorizer correctly refuses the diagnostic. Preserve this failed process and
its valid preceding samples; do not relabel it raw 0. A corrected, separate
standalone control opens a fresh authorized baseline copy with the setting off
in **0.890 seconds**, observes zero full-audit calls, then public read-only open
runs exactly one full audit and preserves all 946/19,169/34/27/176 source/row/
account/journal/value counts, raw exit 0. `scratch/authorized-consolidation-after.json`
records both process outcomes; OS file cache and ambient UI are uncontrolled.

Logical commits are `7b07763` (default-on startup policy, UI and contracts) and
`9b012f7` (consolidation scalar guards). Hooks pass; all writers/tests are paused
around staging, including the split store hunks. Formatting/line-ending hook
changes are normalized, with the GUI test's unchanged Python AST verified.
The same launcher now selects `runtime-9b012f79`, preserving all 340 public hashes,
catalog/public trust and existing owner preferences. Runtime staging never opens
or relocates the owner database and does not turn the new setting off for them.

The final combined native run imports the actual pinned modules and passes
**115 cases in 43.59 seconds**, raw child exit 0: startup choices and races,
structure/complete-audit refusal, confirmed/uncertain writes, saved preferences,
consolidation correctness/rollback/scalar parity, prior native frame/tab cases,
profile handoff/switch and browser shutdown. Final hashes confirm the frozen
baseline remains identical and read-only. The owner can reopen the same launcher;
the Settings choice applies to subsequent initial profile openings. Actual owner
acceptance of the new option and consolidation speed remains separate.

### Proposed similar-description groups (no implementation yet)

The owner requests a robust, friendly proposal for clustering descriptions that
differ by transaction references or similar noise. This is a proposal, not an
instruction to implement or change the pinned runtime. Code-only investigation
uses the workflow's explorer, UI design and independent integrity roles; no
private database is read and no runtime tests or benchmarks are claimed.

The retained v1 source uses TF-IDF and cosine DBSCAN, with custom regex cleanup
and 178 bundled stopwords, not a current NLTK dependency. Core defaults are
`eps=0.5`, `min_samples=2`, amount off; its verification UI uses `eps=0.3`, two
members and amount off. Recurring-dialog date/size/variance filters are unsuitable
for historical review. Current cleanup retains IDs, deletes accented characters
and can join words across punctuation, so direct reuse does not solve this request.
Sources are `core/cluster.py`, `core/english_stopwords.py`, `gui/verification.py`
and `gui/transactions.py` under `client/src/parsetrail`.

Propose replacing Group descriptions with one presentation choice:
**Descriptions: Ungrouped / Exact matches / Similar descriptions**. Preserve the
current ungrouped first-use default and remember the chosen view locally. Exact
matches keeps current case/whitespace behavior. Similar groups reuse the existing
expand/select/type/category/Stage selected/Review set/confirm journey. Headers show
a representative matching label, transaction and description-variant counts, and
the existing date/account/source-amount qualifications. Original child rows and
descriptions remain intact. Show a short inline “suggested groups” explanation;
keyboard-accessible group details can explain shared words and ignored references.

Use corpus-free NLTK tokenization/normalization with the offline stopword set and
the v1 verification defaults as the initial calibration point: cosine DBSCAN
0.3/two transactions/amount off, without recurrence restrictions. Normalize Unicode,
case, punctuation and recognized reference noise. Protect numeric merchant names,
counterparty identity and meaningful words such as refund, reversal, fee, interest,
transfer and negation. Never strip all digits or merge descriptions solely because
they share a processor/payment term. Ambiguous numbers remain informative; any
additional ID-tolerant patterns must pass reference-data and negative-case checks.
Weak/empty descriptions fall back to exact original text or individual rows.
Noise/singletons remain visible. This groups wording, not certified payees or
categories; NLTK alone does not establish semantic or financial identity.

Plain DBSCAN permits chains whose endpoints differ. Add deterministic coherence
refinement (consistent merchant/context anchors and a maximum within-group
distance, with fixed ordering/tie breaks), splitting weak chains rather than
forcing large ambiguous groups. A simple matching-strength preset may expose
stricter/broader behavior under options; numerical parameters stay out of the
normal review flow. Thresholds are provisional until calibrated, not promised
quality scores. Do not display uncalibrated percentage confidence.

Fit within an explicitly frozen loaded dataset and queue/state/compatible-action
scope. Keep outlays/receipts, blocked/ready and incompatible action families apart;
the complete group must retain a common permitted batch action. Search/sort only
change visibility, not TF-IDF fitting or membership. Account/date/kind/state/queue
scope or matching-setting changes may refit; preserve only explicitly selected
row IDs still visible, and preserve the staged set. Selecting a header and staging
must re-intersect current displayed member IDs; no hidden or newly arrived member
is implicitly selected. Partial groups are visibly partial. Deselecting an outlier
affects selection, not source facts or a permanent merchant rule.

Run only when Similar is requested, using current SQL description snapshots in a
separate cancellable data-only worker. Lazy-load NLP dependencies so startup does
not regress. Cache normalization/feature work for unique texts while preserving
scoped transaction multiplicity through sample weights. Use sparse/chunked
neighborhood work and explicit resource limits, never a dense profile-wide
distance matrix. Limits produce an honest exact/ungrouped fallback, not silent
neighbor truncation. Results carry profile/snapshot/config generations and never
replace current selections with new cluster members. No PDF/evidence reparse,
network/corpus download, financial schema change, automatic category/posting,
duplicate decision or transfer match is involved.

Implementation gates would include IDs and Unicode/punctuation variants; 7-Eleven,
76 and 99 Ranch; different payees sharing a processor; financial qualifiers;
empty/numeric-only text; chain and dense-neighborhood cases; duplicate weights;
filtered/partially selected groups and hidden staged rows; cancellation/stale
results; exact-money/unknowns and unchanged posting guards. Calibrate precision,
coverage, latency and memory on disposable copies of the frozen reference, then
use a fresh screenshot-driven reviewer to find a group, inspect its variants,
exclude an outlier and stage exactly the intended transactions. No implementation
acceptance or measured clustering performance is asserted by this proposal.

Primary technical references: [NLTK regular-expression tokenizer](https://www.nltk.org/api/nltk.tokenize.RegexpTokenizer.html)
and [the project's pinned scikit-learn 1.7 DBSCAN documentation](https://scikit-learn.org/1.7/modules/generated/sklearn.cluster.DBSCAN.html).

### Similar-description implementation

The owner accepts the proposal and requests implementation plus UI/UX testing
through the ParseTrail workflow. The source-based design review above establishes
the journey before code changes. The current format-32 database, existing staging
and posting protocols stay intact; no database reset or old-profile adapter is
needed. Development uses public synthetic fixtures and disposable copies of the
new frozen 946-document baseline. Owner data/settings and the baseline stay
unchanged. Commit this execution plan before implementation.

Ownership: a ledger specialist owns the new pure description-clustering engine
and focused algorithm tests; desktop owns Review controls/model, a separate
data-only worker and native interaction/lifetime tests; UI/UX reviews implemented
screens; root owns dependencies/lock/packaging, contracts, reference quality and
performance integration, runtime staging and this record. Independent integrity
review covers membership, eligibility, exact totals, filter/selection/staging and
stale-result boundaries. A fresh code-blind reviewer exercises the integrated
journey after implementation, with capture/coaching limits recorded honestly.

The frozen interface uses `DescriptionClusterInput(row_id, description, cohort,
allowed_actions)`, `ClusterConfig(preset)`, immutable variant/group/result DTOs
and `cluster_descriptions(..., cancelled=Event.is_set)`. IDs remain original
strings. Presets start at 0.2/0.3/0.5 for Stricter/Standard/Broader; two transactions,
description-only features and no recurrence filters remain fixed. Similar-mode
cohorts separate queues, pending/saved, blocked/ready and required card-date
decisions, while ready cash/card rows may group when all members share a permitted
action. Exact mode retains its current behavior. Deduplication preserves scoped
transaction multiplicity. Core limits produce visible exact fallback, not dropped
rows or truncated similarity results.

The grouping row contains Descriptions, Matching options and Group details.
Details expose original variants/counts and factual matching reasons. Partial
selection is explicit; a keyboard/context deselection action excludes an outlier
from selection. Search/sort project stable memberships without refitting; changing
financial scope or applying a strength may recompute while retaining only explicit
visible selected IDs and the staged set. Mode/strength persist as local view
presentation, independently of financial authorization preferences.

Implement in cohesive hunks: locked offline NLP support and headless engine;
native worker/model/journey integration; then independent financial, reference
quality/scale and native/fresh UI verification. Lazy imports must preserve startup
and ordinary exact/ungrouped speed. Resolve material false merges, unusable controls
or selection/staging drift before closeout. Focused tests gate logical commits;
pause all writers/test imports before hooks. Update the same pinned launcher only
after committed code and integrated verification, preserving active financial data.

#### Engine, reference calibration and offline packaging

The pure engine and locked NLTK 3.10.4 dependency are implemented. Importing the
engine loads no NLTK/numpy/scipy/sklearn/Qt/database modules. Tokenization uses
Unicode-aware corpus-free NLTK plus the bundled stopwords; amount/date are not
clustering features. Weighted unique descriptions preserve transaction frequency.
Deterministic anchor/qualifier/cohort checks, complete-link refinement and a
whole-group permitted-action intersection prevent weak chains or incompatible
batch suggestions. All original row IDs survive exactly once. Chunked distances,
retained-neighbor/refinement/feature/text budgets and cooperative cancellation
bound work and memory; worst-case pairwise CPU remains quadratic. A limit yields
an explicit complete exact fallback, never dropped rows or truncated neighbors.

The initial conservative identifier rule is rejected after real-data calibration:
it produces zero cross-description café groups. A disposable read-only copy of
the frozen format-32 baseline reveals two useful patterns. Complete payment
wrappers can identify a printed month/day and a long reference immediately before
`Card ####`; their merchant/card/branch numbers remain. A cohort-local exact tail
with at least eight distinct leading four-digit codes and two meaningful words
can suggest a varying reference; year-only prefixes, thin/generic tails and
address/account/branch contexts refuse this inference. Unrecognized numbers stay
informative. Details expose ignored text and label the prefix rule as a
scope-based suggestion, not a verified identifier or merchant identity.

Exploratory calibration over 18,716 activity rows / 11,721 original descriptions
improves cross-description coverage from 104 groups / 1,197 rows to 617 groups /
5,943 rows. The café subset has 1,563 rows / 763 original descriptions: ten groups
now combine 678 rows, including one family of 359 original variants / 367 rows.
Overdraft retains its three existing groups. These are utility counts, not
labelled precision or certified semantic equivalence; ambiguous descriptions can
remain separate. Every input ID, whole-group action intersection, cohort and
unmasked numeric signature is checked. Timing samples around two seconds for
the complete description-only probe are exploratory with concurrent development;
final integrated timings must be measured separately. No private descriptions,
amounts or document names enter Git or routine logs.

Independent integrity review finds an impossible-date edge in the payment wrapper
(`02/31` passed a month/day range regex). Calendar validation now preserves the
entire malformed wrapper; possible `02/29` remains allowed when no year is given.
Six invalid-calendar regressions and the leap-day control join the engine gate.
The combined focused engine/offline-packaging gate passes **83 cases in 6.45 s**,
raw exit 0, with Ruff formatting. Financial store/schema code remains untouched.

Both authoritative desktop builders now select application NLTK analysis and
runtime hooks. Analysis packages only NLTK's own VERSION file, never ambient user
corpora. A nonempty custom runtime-hook registration replaces the contributed
hook that otherwise imports NLTK at every frozen startup. Tests resolve the actual
PyInstaller graph and refuse network/corpus access while performing a real match;
an exact dependency fallback cannot masquerade as success. New dependency license
texts/notices are included. The ordinary frozen runtime smoke also requires an
actual cross-reference match.

A separate Windows PyInstaller probe is built and executed locally: controlled
build exit 0, frozen child exit 0, NLTK absent at startup/engine import, no bundled
corpora, network/corpus access refused, successful two-variant match, NLTK 3.10.4.
Source `check_native_operations` also completes its synthetic parser/store/PDF/
spreadsheet/crypto/scientific/clustering/Qt operations with raw exit 0. Builder
regressions initially give 122 passes / one skip / one failure because a child
PowerShell inherits restricted script execution. Its single failing harness then
passes with a process-only execution-policy override; no machine policy changes.
The first redirected PowerShell build reports exit 1 despite a functioning probe;
the controlled Python subprocess rebuild supplies the authoritative raw build/
execution exits above. These checks do not attest a released installer or macOS.

The first implementation hunk is committed as `480f033` after the focused gate
and independent core review. Hooks normalize only whitespace/line endings in two
upstream license copies; the second hook run passes. All writers and test imports
are paused while hooks temporarily stash the separate desktop hunk.

A subsequent native Windows scale probe opens a fresh disposable baseline copy
and the actual Review widget at 900×672. Its outlay scope contains 16,636 rows;
Similar produces 6,720 displayed nodes in **2.721 seconds**, including first-use
lazy NLP imports and model/UI delivery. The GUI's five-millisecond heartbeat
continues (395 observations, largest gap 0.145 seconds). Searching café then shows
1,562 rows in **0.063 seconds**, with zero clustering refits. Every visible ID
remains unique and unchanged, and exact signed totals and unknown counts agree
before/after. No fallback occurs. Normal shutdown/GC completes with raw child
exit 0. Other agents hold CPU tests during measurement; OS cache and ambient UI
remain uncontrolled. These are widget-level scale measurements, not a released
installer, full-window usability claim or statistical p95. Only counts/timings/
boolean invariants are retained; no private screenshots or transactions are logged.

#### Native interaction and independent UI review

Review now exposes Ungrouped / Exact matches / Similar descriptions, a separate
strength dialog and original-variant details. Remembered view choices live in a
bounded atomic presentation JSON file, separate from authorization preferences.
Search/sort project the result; financial scope/configuration changes submit a
new frozen request. Selecting a group intersects its shown members; regrouping
restores explicit selected IDs only. The captured staged set stays independent.
Partial groups display shown/fit-scope and selected/shown counts. A context action
and keyboard shortcut remove one selected transaction. The GUI rejects any result
with duplicate, missing or extra row IDs before materializing it.

The separate Thread/Event/Future calculation receives frozen data only. A GUI-owned
registry retains its handoff until the producer terminates, then delivers and
disposes on the GUI thread. Requests coalesce to the latest scope, generations
reject cancelled/stale results, and window/application shutdown drains producers.
Independent review identifies reentrant receiver destruction during terminal
signals; post-signal native-validity checks and a reentrant-finishing guard fix
it. Native regressions cover successful/failed delivery, thread-start failure,
receiver destruction and nested draining. Real first-use NLTK import is also
cancelled through application quit in a fresh child, preserving normal GC and
raw exit 0. Child tests derive module origins from their parent module, enabling
verification of the actual pinned runtime rather than silently importing the repo.

Focused native cases exercise both window sizes, preexisting staged/selected IDs,
outlier exclusion, filtered headers, search/sort without refits, original details,
exact totals, explicit fallback, remembered Apply/Cancel choices and scoped
cash/card compatibility. Ready cash/card rows can share expense; missing/assumed
card dates, blocked rows and already posted rows stay separate. Independent
integrity review passes ten native worker/selection cases and reports no remaining
financial-authority or hidden-selection finding after its fixes.

A fresh code-blind UI/UX reviewer targets only the public synthetic practice
window. Activation reports `failed to activate captured window`; refreshing the
target and one fixture-only restore/resize/repaint still produces black captures
at 900×672 and 1280×800. No input is issued. Desktop availability is requested
while independent verification continues. This is a platform capture limit, not
evidence of successful or failed task discovery. The reviewer separately inspects
eight actual native Qt screenshots without reading implementation or test code.

That qualified artifact review finds a compact-layout defect: Review choice is
offscreen at 900 pixels, leaving the ready-state text visible even after staging.
The UI/UX owner recommends showing the captured review decision immediately after
source amount, keeping original descriptions intact, and rendering group date
ranges on two lines. These findings must be resolved and re-rendered before
closing the visual outcome. Variant explanations and global staged/unsaved counts
are clear in the inspected artifacts; their operability/discovery cannot be
inferred from images. A suggested optional dated-amount expansion in Group details
is not adopted: those per-transaction facts remain in expanded source rows and
the exact Review set, while this dialog explains wording variants and grouping.

The compact fix keeps logical model/sort columns unchanged but places Review
choice visually after source amount. At 900×672, both included rows show
`Expense staged · Food` and the excluded row shows `Unreviewed · not posted`,
including when pale-blue selection covers the staged background. Similar group
date ranges and selected/staged counts use two lines with variable row heights;
the complete range remains readable whether a singleton or group sorts first.
The fresh UI/UX reviewer rechecks both sizes and closes these two findings. Its
fourteen additional inspected native images also clearly show filtered shown/
scope counts, hidden staging, options Apply/Cancel states and the exact two-row
confirmation with original descriptions/dates, note and qualified financial effects.
This remains artifact critique, not demonstrated live discovery or recovery.

The reviewer also notices hidden active date/kind filters. The button now carries
their active count and the existing count label prints the exact From/Through/
kind scope; a full tooltip and accessible name support the same information.
Opening/closing that pane alone does not refit. Two focused native cases pass in
4.91 seconds, preserving the hidden staged row, unchanged fit key and at least
100 pixels of table height at both actual window sizes. This adds no extra row.

The desktop hunk has **30 distinct focused native cases**: 15 existing global
Review cases, six Similar UI cases and nine worker/lifetime cases. The final
layout gate passes 21 cases in 17.68 seconds; the worker/date-cohort delta gate
passes ten in 3.75 seconds, followed by the two-case active-scope gate above.
These overlapping gate counts are not added together. Ruff and diff checks pass;
all writers/tests pause for the logical desktop commit. The separate interactive
practice fixture remains passive and has received no input; its already-loaded
classes predate the compact fixes and cannot establish their live usability.

The fresh reviewer subsequently closes the active-filter finding after inspecting
both updated native images. All accepted visual findings are resolved. Its
24 inspected images across iterations remain separate from the unavailable live
journey: no uncoached interaction, keyboard/a11y behavior or owner acceptance is
claimed. The desktop hunk and current contracts are committed as `e5ca67e`.

The same development launcher selects `runtime-e5ca67e1` with **352 verified
public hashes**, including the new modules, offline hooks and license resources.
The previous runtime stays intact; staging never opens or relocates the active
financial database. Catalog/public development trust and owner preferences remain
identical. This is code delivery to the existing development launcher, without
an older-database adapter or profile reset.

#### Combined integration and test-harness corrections

The first combined native run imports the actual manifest-selected engine,
worker, Review and store modules and completes **147 passes / two failures in
46.44 seconds**, raw child exit 1. The failed result is preserved separately in
`scratch/description-cluster-pinned/failed-integration-e5ca67e1.json`; it is not
relabelled as successful shutdown evidence. The new engine/worker/Similar/global
Review cases pass. Investigation identifies two test-harness defects:

- The preflight cancellation test wraps `OrdinarySourceContext.__init__` with an
  obsolete signature, rejecting the existing `pending_row_ids` keyword before
  the tested operation starts. The wrapper now forwards that exact current
  argument and asserts the selected-row frozenset; original cancellation and
  disposal-before-first-write checks remain. All twelve preflight cases pass in
  6.18 seconds. No production store or verification code changes.
- The multirow category test clicks Add while the modal's initial asynchronous
  read still disables it, so no creation is submitted. This reproduces alone.
  Waiting for the enabled Add action makes the intended creation/return pass.
  The correction strengthens assertions for the saved Meals ID/type, selected
  rows, shared note, staged set and cancellation. A focused native combination
  passes sixteen cases in 18.50 seconds, raw exit 0: all thirteen multirow cases
  and category creation/rename, retained actor reuse and failed-budget return.
  The shared runtime category implementation remains unchanged.

Two exploratory wider combinations encounter unrelated old fixture defects and
are retained as limitations rather than reported green: ordinary async
`test_exact_reveal_during_refresh_overrides_empty_selection_restore` lacks an
explicit synthetic preferences path (`profile_service_preferences_path_required`,
13 passes / one failure, 14.18 seconds, raw 1); anchor/category
`test_saved_manual_value_ack_survives_failed_refresh_and_reopen` immediately
reopens before the nonblocking reaper finishes (`profile_service_closing`, two
passes / one failure, 5.68 seconds, raw 1). Their production code and fixtures are
outside this task's correction. No complete client-suite/release pass is claimed.

After the capture attempt, only the known disposable practice process is cleaned
up by verifying its Python command line against its exact scratch launch script.
The initial sandboxed identity query is denied; an approved escalated query and
guarded process cleanup then succeed. The forced fixture exit is 4294967295
(wrapper raw 1), explicitly **not** normal shutdown evidence. No blind GUI input,
owner window closure or financial-data mutation occurs. Independent normal-GC,
cold-NLP/aboutToQuit child tests and the final combined run supply their own
process-completion evidence.

The test-only corrections are committed as `2bf5e76`; application source remains
the committed `e5ca67e` runtime. The corrected combined native run passes
**149 cases in 46.58 seconds**, raw child exit **0**, stderr empty and normal GC
enabled. It covers engine conservation/normalization/bounds, real worker cold
imports/shutdown and origins, Similar/Exact/ungrouped selection and staging,
scope/options/recovery, preexisting global Review, atomic profile review/preflight
and multirow category/draft/confirmation behavior. Parent and relevant shutdown
children verify their actual pinned module origins; passing repo-only source is
not substituted for runtime evidence.

Final verification checks all 352 manifest hashes and byte parity with current
public source, retaining the explicitly scoped development public trust asset.
The frozen baseline SHA remains identical and its read-only attribute remains set.
No owner financial database is opened, copied into a replacement workspace or
mutated by runtime staging. There is no schema change, migration or old-profile
compatibility layer. The owner can reopen the same launcher and choose Review →
Descriptions → Similar descriptions; first-use grouping remains optional and
existing Exact/Ungrouped modes remain available.

Implementation, independent financial review, native functional/lifetime checks,
reference utility/scale and qualified fresh visual critique are complete. Live
uncoached discovery remains unverified because exact-window captures stayed black;
the owner availability question has not been answered, and elapsed time is not
treated as availability or acceptance. The exploratory broader fixture failures
above remain outside the passing focused gate. Owner acceptance, macOS/other
platform native behavior, a final released installer and release authorization
are not asserted. All accepted in-scope visual findings are resolved, and no
additional implementation work is selected by those separate limits.

#### Live follow-up after desktop availability

The owner subsequently confirms the desktop is ready. A new code-blind UI/UX
reviewer receives only the goal, public synthetic fixture and geometry assistance,
without implementation/test/artifact coaching. The fixture imports the actual
`runtime-e5ca67e1` modules and starts at Documents with a new temporary profile.
Live Sky captures work. The reviewer discovers Documents → Review activity →
Statement review → Pending transactions → Similar descriptions, briefly exploring
the Statement review menus first. One coordinate choice selects Exact instead;
keyboard selection recovers. Right-click/Return attempts are inconclusive, then
the discovered Ctrl+Shift+D shortcut excludes November 2 successfully.

The reviewer explains preserved original descriptions, ignored labelled references,
shared words and Standard strength, including the explicit limits on payee/category,
repeat and posting identity. November 1/3 are staged as Expense/Food with an authored
synthetic note. A Ridge filter clearly shows two staged/two hidden/not saved.
The complete preview still contains those two Orchard rows, checking −4/−8 and
Food +4/+8, with the note. Cancel twice retains the set and saves nothing. Changing
Standard to Broader retains both staged rows and the note. The reviewer unstages
one independently, clears the remainder and normally closes the exact fixture;
window inventory confirms its absence, the application reports exit 0 and the
supervisor observes raw process exit **0**. No posting or owner-data access occurs.

This is a completed screenshot-driven agent journey, distinct from the earlier
artifact-only critique and from owner acceptance. Geometry changes through the
declared JSON control are assistance, not control coaching. Keyboard combo/Tab,
deselection, Escape cancellation and normal close work. Screen-reader behavior,
other native scaling/platforms, live posting and long real descriptions are not
tested by this synthetic attempt. At 900×672, a short table requires scrolling and
long cells truncate; 1280×800 is clearer, with full originals also discoverable in
group details. No task-blocking discovery/comprehension finding is observed.

Two minor recovery findings are selected for a bounded follow-up: Clear set leaves
an obsolete “staged set retained” cancellation footer beside zero staged rows;
selecting a captured staged row can show red empty replacement fields, obscuring
the distinction between its existing choice and a new proposal. UI/UX approves
the compact label “New choice · Type” with full accessible context, neutral empty
fields for a wholly staged selection without a new proposal, and concise explicit
replacement guidance. Editing or selecting unstaged/mixed rows keeps ordinary
validation. There is no automatic prefill, restaging or mutation of captured choices.
Clear/Unstage/Cancel feedback must describe current counts. Independent review
also guards the new feedback against overwriting an uncertain-save outcome with
an unqualified “Nothing saved”; source/financial services remain unchanged.

The follow-up keeps captured choices in the table and labels the editor
“New choice · Type,” with full accessible replacement context. Wholly staged,
blank editor selections are neutral and show “Already staged. To replace: choose
type and category, then Stage selected.” Authored incomplete replacements and
unstaged/mixed selections retain validation. Captured mixed purposes/categories,
supported card dates, selected IDs, notes and staged record identity remain
unchanged until an explicit action. No category/date prefill or automatic restage
is introduced. Clear/Unstage show truthful current counts; Cancel reports the
actual retained count. Six native images pass UI-owner recheck at both sizes,
including readable replacement guidance and zero staged without a retained-set
claim. The compact caption adds no permanent vertical row.

A latched outcome notice preserves unconfirmed-save/refusal context through
editor help and explicit proposal removal; only an accepted fresh snapshot clears
it. Independent review catches two bypassing writers: invalid-date filter returns
and cancellation of a queued reload. Both now retain the unconfirmed outcome and
reload instruction. A real synthetic-card reproduction independently checks date
editing/filtering → queued reload cancellation → removal/clear, preserving the
captured supported-date object, custom note, exact IDs and profile bytes until
explicit draft removal. Stage/Preview remain unavailable; uncertain outcomes never
become “Nothing saved.” There is no financial/service/schema change.

Final focused native global/Similar verification passes **27 cases in 21.98 s**,
raw process exit 0 after teardown, including six added regressions across sizes,
mixed captured choices and warning priority. Independent bounded checks pass six
cases plus the explicit counterexample recheck, with no remaining finding. Ruff,
format and diff checks pass; all writers/test imports pause for the logical fix
commit. The first completed live journey remains evidence for `e5ca67e`; a brief
targeted live recheck of the newly pinned presentation is the next step.

The bounded fix is committed as `8789bac`. The existing development launcher now
selects `runtime-8789bacd`, preserving its database, catalog, public trust and owner
preferences. All 352 manifest hashes and current public-source byte parity verify;
the frozen baseline remains byte-identical and read-only. A final actual-pinned
global/Similar native gate passes **27 cases in 22.21 seconds**, normal GC enabled,
stderr empty and raw child exit **0**. The earlier 149-case integrated gate remains
recorded for `e5ca67e`; this presentation-only delta does not repeat unchanged engine
and financial service tests or imply an entire client-suite/release pass.

The same UI/UX owner then performs the targeted live correction check on
`runtime-8789bacd`, using a newly created public synthetic profile. At both 900×672
and 1280×800, the Food classification remains visible beside neutral empty New
choice fields and the complete replacement instruction. An incomplete Expense
replacement highlights its missing category while preserving both captured Food
transactions; the complete preview still contains exactly November 1/3. Mixed
staged/unstaged selection never claims all rows are already staged. At 900, Cancel
reports two retained, Unstage reports one removed/one remaining, and Clear reports
set cleared/nothing saved beside zero staged. There are no new findings.

This is an informed targeted follow-up, **not a second uncoached discovery attempt**;
the earlier code-blind journey supplies discovery evidence. Geometry JSON remains
explicit test assistance. Screenshots are under
`scratch/live-description-polish-recheck/`. Synthetic work is explicitly discarded;
the exact practice window closes normally and disappears from inventory. The
application and supervisor both observe exit **0**, without posting or owner-data
access. No practice process is left running.

The live-discovery limitation from the prior closeout is now resolved. All selected
implementation and agent verification work is complete, with all accepted UI
findings closed. Available evidence includes independent integrity, frozen-reference
utility/scale, offline/frozen dependency checks, native functional/lifetime tests,
fresh screenshot-driven discovery and targeted live correction checks. Owner
acceptance, screen-reader/other-scaling/platform coverage, live posting and a final
released installer remain separate; the unrelated broader fixture defects above
are not silently labelled passing. No additional work is selected by those limits.

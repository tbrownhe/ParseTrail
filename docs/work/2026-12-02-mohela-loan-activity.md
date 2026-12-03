# MOHELA loan activity review

Date: 2026-12-02. Baseline: `77e3f4e`, schema 39 / Alembic baseline 34.
Owner authorization: implement the discussed MOHELA workflow; unsupported rows
remain unreviewed, with no Defer state. Disposable profile copies are authorized.
The source-running app was checked and is stopped. Owner data stayed read-only
during development; subsequent owner-authorized activation is recorded below.
Implementation: complete. Core, populated-copy and final combined native checks
pass. Independent financial and UI findings are resolved.
Owner acceptance and release authorization remain separate from agent checks.
The subsequent owner-authorized preserving profile activation is complete.
The guided-flow follow-up is also implemented and independently checked, including
a fresh populated native attempt. Remaining preparation latency and the bounded
review's limits are recorded in its closeout below.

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

## Implemented result and financial verification

The finite branch uses `OriginationPreview`/event mode `expense`, required authored
destination reference and an exact single `:financing` entry. Existing Capital
proof payloads/defaults remain unchanged. School expense events do not enter typed
resolution endpoint membership. Source use consumes the full positive printed
amount once. Report/category/cash checks verify one expense and zero cash; profile
Review can filter the saved school category while correction stays in Loan activity.
Export/history retain category, reference, qualified date, original review reason
and separate withdrawal reason. An unavailable/unknown destination cannot post.

Schema 40 changes only the immutable origination-fact mode constraint. The new
fingerprint is `5697dc243f7a8da1eb55d11748cf386015be8c794d5026eefc76e549ee972ac1`;
the frozen 34–39 fingerprints are retained. Frozen schema-38 DDL is now independent
of the changing current side-fact definition. Synthetic 39 fixtures include saved
origination/withdrawal and existing ordinary corrections; every logical row,
identity and financial/reconciliation revision survives. Injected final refusal
rolls the original database back byte-for-byte. Recovery backups remain unchanged
until their own verified upgrade; successful reopen/full audit passes.

Focused writer checks: 89 accounting/origination/funding/resolution/payment cases;
75 head/migration/accounting checks; two populated migration cases; actor/source
ownership and workbook-history integration. The combined selected financial run
passes **262 cases in 105.65 seconds, raw exit 0**, including schema migrations,
ordinary/profile review, source reads, reports/exports and resolution. New evidence
checks cover both MOHELA formats, exact cents, no clearing/asset/endpoint for school
expense, independent bank-date matching, unknown/ref/category/date/fee refusal,
zero capitalization refusal, cross-format overlap, changed file binding, stale
basis, failed journal/event writes, exact retry, unlink/withdrawal, audit and backup.

Independent integrity used synthetic data only: 68 accounting/migration checks,
nine migration/desktop checks and two lost-acknowledgment GUI cases pass. Additional
actual actor probes COMMIT or ROLLBACK then lose the acknowledgment: both return
uncertainty, and saved-history reconciliation distinguishes the outcomes without
reposting. Source overlap/ordinary zero refusal and populated 39 preservation with
injected rollback were independently exercised. No actionable financial/persistence
finding remains. Parser/evidence investigation passes 57 focused declaration/
pipeline/account-context checks; real detailed-export parity remains unverified.

## Authorized populated copy and performance

A fresh disposable copy of the previously authorized reference was upgraded and
compared against every pre-migration logical row. All old rows and canonical
journals remain unchanged. Its real MOHELA inventory is 19 disbursements, eight
payments and two zero capitalization notices; test destination claims are clearly
synthetic, not assertions about the owner's actual spending. A school-direct
posting, lender-only payment, exact retry, saved-category projection and no-school
transfer endpoint were verified, then the copy fully audited and reopened.

| Operation | Measured elapsed |
| --- | ---: |
| Preserving migration with verification | 21.990 s |
| Separate full admitted-store audit | 16.143 s |
| First / repeated Loan activity snapshot | 0.796 / 0.953 s |
| School expense preview / save | 0.292 / 1.491 s |
| Loan activity after save | 0.830 s |
| Lender-only payment preview / save | 0.311 / 0.504 s |

Routine measured operations were denied original/declaration content BLOB reads
and passed with **zero routine original-BLOB reads**. These are direct headless
journey phases on one populated copy, not native paint/actor end-to-end percentile
guarantees. Cold migration/admission include explicit deeper checks and are not
per-click costs. Private diagnostics remain ignored under
`scratch/mohela-validation/b8d67224/`. An earlier diagnostic script used an invalid
snapshot argument and was corrected; its partial run is not counted as complete.
During these development checks, no original statement files or live profile
were modified. Subsequent authorized activation is recorded below.

## Integrated UI, discovery and findings

The desktop landing has four compact columns with selected component details,
strict service activity kinds and row-specific actions. Profile Review routes the
selected loan row to that same source landing. Exact source IDs survive numeric
sorting and inspection return. Payment review keeps principal/interest and optional
bank semantics. The disbursement dialog has no tangible-acquisition controls;
unknown destination closes without saving, and explicit school/bank previews name
the precise ledger effect, assumed date and supporting claim before confirmation.
School expense is discoverable by the saved category filter without granting
ordinary editing permission for the specialist event.

The informed UI review identified and rechecked these actual rendered defects:
900x672 main-window expansion to 683px height, incomplete withdrawn history and
unscrollable long history. Hidden-page vertical size policies no longer impose
their minimum on the current page; each page's original policy returns on
navigation. Native loan→Accounts→Review→Documents→loan tests retain full current
page content. History now has named destination/category, reference, qualified date,
review and withdrawal reasons in a bounded keyboard-scrollable read-only pane;
the orphan withdrawal label is gone. Six long post/withdraw cycles were rendered
and scrolled with Ctrl+End to inspect the complete final event at 900x672. All
three findings are closed in actual native rechecks; no significant usability
finding remains within inspected states.

Independent review also caught unsupported component rows displaying invented
zero interest/fees, uncertain write errors claiming definitely unsaved, and
nonzero capitalization being described as unquantified. Blocker-aware facts and
headless refusals now retain truthful unreviewed status; capitalization wording
distinguishes all-zero notice from other unsupported shapes. Uncertain post/
withdraw delivery locks retry, explicitly reconciles history and refreshes the
parent even if the child closes before reconciliation. Regression cases cover
all three findings. Mutation controls retain confirmed-write completion/cleanup.

The dedicated desktop suite passes **15 native cases in 11.54 seconds, raw exit 0**;
an earlier 32-case combined legacy/new loan run also passes. The final integrated
native run passes **151 cases in 86.40 seconds, raw exit 0**, spanning MOHELA,
legacy loan/origination/setup, main navigation, ordinary/global review and filters,
account edit, actor jobs and native lifetime/GUI optimization. Ruff checks and
formatting pass on the changed Python files; commit hooks pass. Normal GC, fault
reporting, explicit GUI-thread
destruction and service shutdown remain enabled. One early first-chance Windows
COM diagnostic `0x8001010d` was not reproduced in subsequent dedicated/combined
runs; it was not suppressed.

Fresh acceptance saw goals and public synthetic screenshots before implementation
details: scope, debt/expense/cash effects, saved versus unconfirmed, bank receipt
still unresolved and unreviewed capitalization were comprehensible in that static
evidence. Subsequent history/payment/bank correction rechecks were source-informed.
Three independent stale/uncertain saved-work checks pass, raw exit 0. This is not
observed uncoached interactive discovery, wrong-turn/recovery timing or actual
human comprehension. The prior tool app-control restriction was respected without
an alternative-control bypass. Scripted keyboard/source-inspection return and
source-viewer captures are separate functional/visual evidence. Native Windows
AMD64, Python 3.13.15, Qt 6.11.2, Segoe UI 9, 96 DPI/DPR1 were tested at 900x672
and 1280x800. Other platforms/scaling, screen readers, owner acceptance and
installed/release verification remain unperformed.

Public synthetic artifacts remain ignored under `scratch/mohela-native-final-pass/`,
`scratch/mohela-ux-integrated/` and the final combined native root. Daily-profile
migration/activation and real accounting decisions require their separate owner
scope; the subsequent activation authorization and result are recorded below.

The concrete backup/activation helper was also exercised against a public
synthetic populated schema-39 profile: verified recovery copy, migration, exact
all-row parity and full audit pass without any new financial review. It has not
been run against the daily profile at that development boundary. The subsequent
owner-authorized activation is recorded below.

Logical commits: `4767123` (scope before edits), `dd83894` (accounting/schema/API
and preservation checks), and `047a9df` (integrated desktop and native recovery
checks). Hooks pass; one frozen-DDL file received line-ending-only normalization
before the successful core commit, verified with an ignore-end-of-line diff.

## Owner-authorized preserving activation

The owner explicitly authorized migration after implementation and verification
were committed. The source-running app was checked and no normal ParseTrail
process was running. The tested helper first created an offline schema-39 recovery
backup, independently verified every saved logical row plus quick/FK checks, and
confirmed the selected profile did not change during backup. It then applied
schema 40 in place in 21.974 seconds and reopened read-only for the full audit,
exact every-existing-row parity and foreign-key verification. All checks pass;
raw process exit is 0. Identity, financial revisions, journals, saved reviews and
source evidence are preserved. No financial reviews, matches or postings were
created, and settings/Originals were not changed. The app was not launched.

Recovery and verification records are under the named profile's `offline-backups`
folder; the private exact path/result is also retained in ignored
`scratch/mohela-validation/owner-activation.json`. This establishes authorized
schema activation and preservation, not owner acceptance of the new review journey
or general release/platform readiness.

## Follow-up: populated first-use journey

The owner reports that the pieces work but the workflow remains confusing, and
requests a fresh reviewer attempt resolving MOHELA using a disposable copy of
the current profile. ParseTrail is closed. Capture the current database and
preferences without changing them, isolate all writable configuration/state,
catalog and managed-original paths, then give a new reviewer only the goal and
permitted data. Do not supply an implementation walkthrough. Record actual
completion, wrong turns, misunderstandings, assistance, remaining evidence and
tool limitations; static comprehension is not interactive task completion.

The integrator owns findings and subsequent UX remediation/rechecks within the
existing accounting contract. No new financial interpretation, Defer state,
daily-profile mutation or schema migration is selected by this usability task.
Private snapshots/screens and logs stay ignored. Development/runtime edits follow
the documented plan and focused/native gates; commit in logical hunks. Initial
fresh-review attempt was made, with the limitation below; resulting UX changes
remain pending actual usability evidence.

Prepared a new, exact schema-40 copy of the current owner profile, including
current preferences and public catalog/trust, with isolated app/machine settings,
state, home/config roots and managed Originals path. All copied logical rows,
quick/FK integrity and the source's unchanged byte signature were verified. The
normal native full workspace opened against that copy; no MOHELA-specific page
was preselected and no interaction walkthrough was supplied.

A new acceptance reviewer had no implementation, test, prior review or work-record
context. After selecting the unique disposable window from actual enumeration,
Computer Use refused the first target access with the exact error
`product policy blocks this app: python.exe`. The reviewer stopped immediately.
No UI content was observed, transaction inspected, workflow action attempted,
review saved or usability inference established. This is an unsuccessful
interactive attempt, not fresh discovery/comprehension evidence. No renamed
executable, alternative UI-control channel or policy bypass was attempted.

Only the two owned test processes, identified by their exact helper-script command
line, were stopped as cleanup; this is not normal native shutdown evidence.
Subsequent checks prove the owner database byte-identical and every baseline row
in the disposable copy unchanged. Private preparation/outcome logs remain ignored
under `scratch/mohela-usability/569198158b/`; the copy is retained for a permitted
future attempt. No runtime changes, financial interpretation or daily-profile
changes were made. At that stage the requested interactive evaluation remained
incomplete; the subsequent permitted windowed-launch attempt is recorded below.
Existing screenshot-only reviews did not satisfy this new request.

### Windowed-launch diagnostic and resumed attempt

The owner asked to try the normal `pythonw.exe` GUI launcher. The same unmodified
workspace helper, disposable profile and isolated settings were launched with
the existing windowed interpreter. Computer Use's normal app evaluation accepted
the returned `pythonw.exe` window, and actual activation/capture succeeded. No
executable was renamed and no app/security/approval policy was edited. The source
remained in the repository; copying runtime code elsewhere was unnecessary.
The original fresh reviewer still had no UI, implementation or prior-review
knowledge and resumed the requested uncoached interactive attempt. The bounded
attempt is complete, with these observed results:

- Default Description search for the servicer returned no matches, including
  after changing review status. Without hints the reviewer recovered by choosing
  All fields and found the 29 MOHELA source rows.
- They followed a payment through transaction review, the source loan landing
  and payment dialog, inspected saved source evidence and exact journal effects,
  and explicitly posted one supported lender-side payment. They understood the
  principal/interest split, qualified assumed accounting date, unresolved bank
  side and unknown opening. The unposted count changed from 29 to 28.
- Resolve in Transfers eventually selected that payment and reported no
  admissible counterpart. Preparation initially showed profile-wide scope and
  remained visually busy across several observations. The reviewer clicked Cancel
  preparation before results appeared; that may have raced normal completion and
  is not evidence of a confirmed hang. No bank match was saved. Review source
  returned to the correct loan row and its saved/unresolved state.
- They inspected a disbursement, chose the unknown-destination branch and closed
  with an explicit nothing-saved outcome. They also inspected capitalization,
  understood the quantified-evidence limitation and did not attempt generic zero
  completion. Missing destination/quantified evidence is a financial limitation,
  not an observed functional failure.

The three highest-priority guidance findings are named-account discovery,
multi-surface owning-workflow routing, and retaining the selected payment's
context/progress/next action during Transfers preparation. The reviewer expected
account-aware search recovery, a more direct selected-activity task, and a clearer
handoff instead of apparently profile-wide work. These support a guided Loan
activity task hub with explicit account/source scope, remaining work and next-step
actions, preserving deliberate Description search and existing posting authority.
No runtime remediation has yet been implemented as part of this evaluation.

The reviewer used only normal native Computer Use, read no implementation/tests/
work records and received no control walkthrough. They normally closed the owned
window; subsequent enumeration and independent process inspection found it gone.
The launcher did not retain a raw process exit, so UI close/process absence is
not raw-exit-0 evidence. Their reported size was approximately 1282x832 including
window framing; smaller-size/accessibility testing is outside this attempt.
No screenshot files were saved by the reviewer; transient tool observations were
the interactive evidence, with private data kept out of routine summaries.

Independent read-only persistence checks verify exactly one new LoanEvent and
one new journal entry, zero new bank relationships/disbursement events, unchanged
existing journals and a passing full copy audit/FK check. The owner database
remains byte-identical to its preparation signature. Aggregate verification is
ignored under `scratch/mohela-usability/569198158b/pythonw-review-outcome.json`.
Seven other payment rows, 19 disbursements and two capitalization notices remain
unposted; this was a bounded usability attempt, not complete reconciliation or
owner acceptance. The disposable copy remains available for follow-up.


### Guided-flow implementation follow-up

Owner approved the guided-flow update after the fresh interactive attempt. The
windowed Python launch is already documented in `development.md`. This follow-up
changes presentation/navigation only: schema 40, posting eligibility, exact
journals, date permission, explicit confirmation, saved history and unknown
outcomes retain their existing service authority. The daily profile is read-only;
mutating native discovery uses a new disposable copy and isolated settings.

Implementation chunks and ownership:

1. Primary: explicit zero-result Description-search recovery to Account or All
   fields, without changing search semantics, dropping other filters or selecting
   new results. Primary also owns Transfers handoff context/progress and routing.
2. Desktop specialist: turn the source Loan activity landing into a scoped task
   hub with remaining counts, activity-kind navigation, next-unreviewed selection
   and a clear selected-activity action/result. Keep supported payment and
   disbursement dialogs as the explicit decision/confirmation surfaces. A focused
   payment journey must foreground the already selected payment without selecting
   unrelated rows, altering date permission or changing correction siblings.
3. Primary integrates focused tests, native repeated/navigation checks and
   contracts. UI/UX rechecks the integrated screens; a new goal-only reviewer
   attempts the populated workflow using `pythonw.exe`. Capture normal shutdown
   and raw process exit, and independently verify copy effects and unchanged owner
   data. Commit cohesive hunks only after their focused checks pass.

Observable criteria: account-name search failure has discoverable explicit
recovery; the hub states account/source/span, remaining supported work and
activities needing more evidence; the selected activity has one obvious next
step and its posted/matched/unreviewed result remains distinct; next-unreviewed
navigation is local and cannot stage/post anything; a Transfers handoff names the
selected activity before preparation finishes, visibly works without implying a
saved match, and explains what to do when no counterpart exists. Inspect readable
900x672 and 1280x800 layouts, keyboard actions, unknown destination and
capitalization, saved history/correction, refresh/cancel and repeated close.

Independent follow-up review found two relevant issues before populated retest:
focused review reselected a deliberately unchecked row after Reload, and the
existing payment dialog treated an uncertain commit acknowledgment as a definite
failure. The selected-payment path now retains authored selection intent through
reload/date changes. The payment dialog also qualifies uncertain post, replacement
and withdrawal outcomes, blocks further writes until explicit read-only saved
history reconciliation, and signals parent refresh even when closed before
reconciliation. These are presentation/recovery fixes; service write authority
and journal semantics remain unchanged. Focused native tests cover committed
lost acknowledgments, an uncommitted outcome, failed reconciliation and parent
refresh. Independent recheck and the final integrated/fresh checks follow below.

UI/UX inspected 12 native synthetic renders at widths 900 and 1280: empty
Description recovery, selected-activity preparation/result, integrated Transfers,
the hub and focused payment. Primary actions and qualifications fit. Its one
wording finding was corrected: the shared handoff defaults to **Back to source
review**, while loan-specific entry explicitly says **Back to loan activity**.
The source navigation itself is unchanged. This rendered inspection is separate
from the upcoming fresh interactive attempt.

The integrated Windows native run passed 121 tests in 67.34 seconds with raw
process exit 0. It combined the loan guidance, source landing, MOHELA,
payment-dialog, search-filter, transfer hub/source-return, workspace and command
lifetime checks. Changed-file Ruff lint/format and commit hooks pass. The earlier
focused runs remain supporting checks rather than additional distinct coverage.

Independent integrity recheck passed 39 focused tests, reproduced preserved
deselection across reload/date changes, and separately exercised the real profile
actor for post/replacement/withdrawal with either committed or rolled-back writes
followed by lost acknowledgments. All six actor cases returned the qualified
uncertain outcome; subsequent reads/reopen/audit showed the actual state,
committed exact retries produced no duplicates, and rollback retained original
source uses. No actionable integrity findings remain in the reviewed changes.
These checks use synthetic data; populated discovery remains separate.

### Guided-flow fresh populated discovery and closeout

A new acceptance reviewer received only the goal and permitted disposable app,
without implementation, tests, previous findings or a control walkthrough. The
committed source ran through the normal `pythonw.exe` interpreter against a new
exact schema-40 copy with isolated settings/catalog. They used normal Windows
Computer Use input and screenshots and found Documents search, the MOHELA loan
page and its activity filters without help. They inspected saved evidence and
the original export, left an unsupported disbursement unreviewed, and reviewed
one selected payment. Declining confirmation retained its ready draft; their
subsequent explicit confirmation posted exactly that payment.

They understood the visible principal reduction, interest expense, qualified
assumed accounting date, gross clearing and unresolved bank side. The hub showed
29 source rows / 28 unreviewed / 1 posted. Transfers retained the selected loan
context through preparation, selected its Waiting side and explained that no
eligible counterpart existed within the prepared seven-day scope. No match was
confirmed. Back to loan activity restored the selected posted row and unresolved
state. Other (0) showed an explicit empty result with row/Next actions disabled.
Keyboard focus was visible; primary text/actions were readable at the observed
1282x832 framed window. A border-drag attempt did not resize it, so this attempt
does not establish small-window coverage; the separate native scripted renders do.

No task-blocking discovery/comprehension finding remained in the bounded attempt.
Two non-blocking observations remain: preparation took roughly tens of seconds
(subjective observation, not an instrumented regression measurement), and the
global Waiting list remains dense even though the target stays visible. This
guidance change does not claim a transfer-computation speedup. Measuring and
optimizing populated preparation is a follow-up; absent bank/destination evidence
still requires future information. One filter click required keyboard recovery,
and accessibility focus reporting disagreed with visible focus twice; screenshot
control remained usable. No inference of owner or screen-reader acceptance follows.

The reviewer normally closed the owned window and verified its disappearance.
The helper recorded Qt exit 0 after resource cleanup. PowerShell did not retain
the child's raw exit value, so that interactive observation is not claimed as raw
process-exit-0 evidence. A separate native reopen/normal-close smoke retains its
raw child exit 0, alongside the combined native suite's actual raw exit above.
Its ignored auto-close helper referenced a nonexistent main-window attribute;
the reviewer instead normally closed that exact reopened window and verified its
disappearance. The helper was corrected afterward; this is an isolated harness
defect, not a product finding or clean automated auto-close claim. The separately
captured raw exit remains valid for that informed manual close.
Private copies, signatures, logs and outcomes stay ignored under
`scratch/mohela-usability/58bc2ca91b/`.

Independent read-only checks after discovery confirm one new LoanEvent and one
new journal entry, zero new origination events/transfer links/unresolved bank
legs, unchanged pre-existing journals, valid foreign keys and a full passing
copy audit. The owner profile remains byte-identical to its preparation signature.
The unreviewed disbursements/capitalization and seven other payments remain for
future review. The attempt did not exercise an eligible match, correction,
withdrawal, forced failure or preparation cancellation; targeted synthetic/native
checks cover those relevant recovery paths separately. Other platforms, complete
reconciliation, owner acceptance and release authorization remain outside this
bounded development check. No schema change or daily-profile activation occurred.

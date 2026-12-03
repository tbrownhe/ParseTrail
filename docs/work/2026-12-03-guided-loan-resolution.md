# Resolve loan activity with incomplete evidence

Date: 2026-12-03. Component: desktop client. Baseline: `c31f718`, format 40,
Alembic baseline 34. Owner selected the feature shape and requested an implementation
plan. This record owns that plan and its eventual implementation evidence.

Implementation: complete. Owner approved the plan and authorized both a mostly
processed current profile and an earlier unresolved copy for disposable real-data
testing. Preserve current work through migration; the older copy is a permitted
fallback if preservation proves infeasible, not a reason to discard saved reviews.
Automated verification: focused financial/service/migration/consumer checks,
populated preservation/audits and integrated native checks pass; details below.
Design verification: integrated native screenshot review and fresh discovery
complete with the recorded limits.
Independent review: financial/persistence implementation review and UI/UX native
rechecks complete; no remaining material findings.
Owner acceptance: direction approved; migrated profile and implementation ready
for actual owner use. No owner acceptance of the new workflow is inferred.
Release/profile activation: the owner's approval permits preserving migration of
the newer daily database, with the older copy as an authorized fallback if needed.
Disposable preservation checks have made fallback unnecessary. Back up and migrate
the newer file only after integrated gates pass; this preserving migration is now
complete with a verified recovery backup. The daily profile was not launched.
Development tests and migration are not a release.

## Outcome and boundaries

Provide **Resolve loan activity** for admitted MOHELA activity exports, with a
deliberate extension point for future parser families. Users can find related bank
activity despite amount differences, correct prior classifications, explain part
of an activity and retain an unexplained remainder. Historical reconstruction is
useful evidence, not a prerequisite to making progress.

Current context: [implemented loan activity review](2026-12-02-mohela-loan-activity.md),
[transfer resolution](2026-12-01-transfer-resolution.md),
[ledger contract](../client-ledger-contract.md), and
[single-store contract](../client-unified-store.md). The current exact workflows
remain appropriate for sufficiently evidenced transactions. This feature does not
loosen their equal-amount rules or reinterpret historical manifests.

Controlling decisions:

- The service admits finite parser/fact shapes and supported operations. A parser
  declaration or GUI branch cannot grant posting authority. Initial admission is
  MOHELA payment/disbursement activity; future families require explicit code,
  contracts and tests. Malformed facts, invalid arithmetic and unsupported
  capitalization stay blocked. No generic escape from failed validation.
- Observed source facts, authored judgments, related evidence and financial
  allocations remain separate. A user can author an education-cost interpretation
  with category, exact amount, reference and note; its provenance remains authored.
  Missing bank results never automatically establish direct-school spending.
- Keep exact money, actual source/bank dates, existing assumed-date permission,
  occurrence safeguards, confirmation, atomicity and append-only correction history.
- **Unexplained difference** is the default term for an unallocated amount. Reserve
  **disagreement** for evidence asserting incompatible values for the same fact.
  Never infer a fee, tax, additional interest/principal, income or equity plug.
- No Defer state. Closing an unreviewed activity leaves it unreviewed; a saved
  association or partial explanation has an explicit incomplete status.
- No new per-account authorization setup or enablement wizard. The supported
  workflow entry and explicit confirmation provide the user decision; saved search
  scope belongs to the review, not a separate permission registry.
- Reported-balance checkpoints, retrospective debt reconstruction, new parsers,
  OCR, tax advice and general arbitrary split editing are separate scope. Missing
  openings continue to qualify positions; this feature cannot establish a complete
  obligation or reconciled history.
- Preserve current profiles through a forward migration. No reset, reimport,
  copied runtime, pre-baseline compatibility paths or automatic daily activation.

## Journey and observable behavior

Reuse the Loan activity source hub and selected-row navigation from profile
Review/Documents. For MOHELA, **Resolve loan activity…** opens a reusable focused
workspace with three steps: **Check coverage → Evidence & allocations → Review
changes**. Keep source/account, activity date, gross/components and saved status
visible. Existing source/history inspection and ordinary exact payment review stay
discoverable. Back returns to the same activity; saving offers the next unresolved
activity without selecting or confirming new evidence implicitly.

### Check coverage

Lead with this advisory, immediately before search:

> Import statements for related bank or other accounts first. Missing statements
> can hide related transactions. No search result does not mean no bank movement.

Show the accounts included in the search, actual imported statement intervals,
detected calendar gaps and unknown period bounds for the selected window. Provide
**Import statements…**, **View coverage details…** and **Search available data**.
The advisory does not block proceeding or require a repetitive acknowledgment.

- Default to all eligible bound bank/cash accounts, including historical accounts
  after canonical consolidation. Users can change the account scope and inspect
  relevant other-account evidence. Unsupported activity remains visible as context
  with its financial-action limit, rather than disappearing from search.
- Display **No imported statement for this window** for absent periods and
  **Statement-period coverage unknown** for activity-only exports/unknown bounds.
  First/last transaction dates do not prove intervening coverage. Derived period
  boundaries retain their qualifier. Overlapping statements do not certify capture.
- Calendar periods, row capture, balance checks and reconciliation are separate
  dimensions. No assertion that all relevant external accounts are known.
- Confirmation and saved history retain exact account/date scope and the
  coverage-as-of qualification. Returning from import updates current coverage and
  evidence while retaining authored draft choices and requiring fresh preflight.

Implement this as a reusable source workspace, so existing import/navigation can
be reached without trapping users behind a modal dialog or losing the draft.

### Evidence and allocations

Start with an editable +/-30-day window around the source activity date. Search
all review states/categories and both directions, including saved income/expense;
equal amounts and matching descriptions are ranking hints, never discovery gates.
Keep source date, saved accounting date and provenance distinct. Widening the search
does not change accounting-date permission or exact-match rules elsewhere.

Use stable pages of 50 results with explicit scope and counts/more-available state.
Each candidate shows account, date, description, full source amount, saved choice,
current ownership and any action blocker. Preserve explicit selected IDs and
authored amounts across pages, sorting, search, original inspection and return.
New results cannot select themselves. Limits/cancellation retain rows and explain
whether the search is complete.

Give three distinct authoring tools:

1. **Related evidence**: save an asserted association and reason; no posting,
   clearing capacity reservation or implied financial reconciliation.
2. **Allocate funds**: select eligible bank/lender endpoints and explicitly enter
   an exact amount. Show full amount, already allocated amount and remaining amount
   on both sides. Multiple related rows are supported within one reviewed set.
   Offer **Add related loan activity…** for other admitted lender entries so one
   bank payment can explain several loans. Preserve each existing whole event's
   required members; create separate valid lender events rather than broadening
   old combined-manifest rules. Unsupported lender evidence stays context only.
3. **Add direct-school allocation…**: disbursements only; enter category, amount,
   supporting reference, note and qualified accounting date. No preselected
   Education category and no automatic allocation of the difference. A payment
   remainder cannot become invented lender principal/interest through this tool.
   Initially use the lender's explicitly permitted accounting date; a different
   date requires separately admitted supporting evidence, never a silent rewrite.

Show separate summaries for source amount, attributed/explained amount, unexplained
remainder and bank relationship status. A zero remainder explains that amount;
it does not prove source capture, current debt or historical reconciliation.

### Review, correction and later evidence

Preview **Current → Proposed** for every affected interpretation and relationship:
retired income/expense, reused/new lender entries, complete bank movement, dated
inverses/replacements, amount allocations, direct-school use, residuals and reports.
Evidence-only associations appear separately from journal-changing effects.

Explicit confirmation saves the complete compatible set atomically. Protect existing
confirmed relationships: show the whole affected group and required correction;
never silently unlink, unpin or reuse consumed source rows. If a supported owner
cannot be corrected atomically, show the blocker and its owning workflow, retaining
the draft. Do not market two committed operations as one atomic correction.

After saving distinguish **Saved decision**, **Partially allocated / Fully allocated**,
**Unexplained remainder**, and **Evidence limits**. A fully allocated loan payment
can belong to a bank outflow that still has an unresolved remainder. Uncertain
acknowledgments lock further writes until saved-history reconciliation; exact retry
returns the verified receipt without duplicating or reviving superseded work.

Later relevant imports, binding/ownership corrections or newly available loan
evidence can display **New evidence may affect this explanation**. Existing decisions
stay saved. Compare the old and new evidence; **Keep explanation** records an explicit
acknowledgment, while **Change explanation…** previews a new version. Opening,
dismissing or cancelling the notice does not acknowledge it or change money.

## Accounting and persistence design

### Three independent boundaries

1. **Source consumption:** a source row has one complete active financial effect.
   Reuse existing lender principal/interest journals. A bank outlay/receipt posts
   its full observed movement exactly once against transfer clearing, after any
   explicitly confirmed correction of its old classification.
2. **Association:** an authored claim that source observations are related. It
   neither consumes raw evidence again nor reserves money.
3. **Clearing allocation:** a nonposting amount relationship between already posted
   typed endpoints. Aggregate active amounts cannot exceed either side's capacity.
   Unallocated clearing remains explicitly unresolved, never a new expense.

The shared capacity read must include current whole `TransferResolutionLinks`,
new partial allocations and internally settled embedded-bank `LoanEvents`/other
owned settlements. Existing full expense-mode loan originations have no available
loan capacity until an atomic correction; inspect their typed owner facts even
though they do not appear in current funding endpoints. Embedded bank rows have
no second available capacity. New direct-school amounts count against loan capacity
alongside bank allocations. Do not
write both an old full link and a new amount allocation for the same settlement.
Keep current whole-link history and receipts intact; one current domain service
combines these supported event kinds for capacity, correction and presentation.

New normalized tables (final names/DDL fixed in chunk 1):

- Loan review revisions: owning source/account, operation/status, predecessor,
  reason, rule version, scoped evidence fingerprint and exact request/effect receipt.
- Typed source associations and member/version references.
- Review scope accounts and coverage basis rows referencing immutable extraction/
  section facts; explicit unavailable/unknown coverage states. Avoid entire profile
  snapshots or serialized lists of candidates.
- Allocation sets, positive integer amount rows between typed `ResolutionEndpoints`,
  and append-only retirement/replacement actions linked to the owning review.
- Authored direct-school use facts: loan endpoint/source and owning lender/review
  revision, exact amount/currency, expense-category FK, accounting date and date
  provenance, reference/note, and exact journal IDs. These consume loan allocation
  capacity, create their separately validated expense/clearing effect, and never
  consume the raw lender source a second time. They cannot be represented solely
  by bank-to-loan endpoint edges or buried in an opaque receipt/manifest.
- Reconsideration acknowledgments with predecessor and acknowledged scoped basis.

Use integer PK/FKs, immutable/revision guards, constraints and indexed endpoint,
source-row, account/date and current-revision lookups. Compact operation digests/
receipts retain idempotency without reproducing authoritative tables as JSON.
Expected next revision is **41**; confirm the actual head before implementation.
Freeze historical revisions 34–40 and preserve every existing value/identity.
Migration creates no authored associations, inferred allocations or new journals.

### Synthetic accounting acceptance examples

These values are fictional verification fixtures, not retained private records.

- Payment: lender gross 500, principal 420, interest 80; bank outlay 650. Reuse/post
  lender debit liability 420 + debit interest expense 80 + credit clearing 500;
  bank credit cash 650 + debit clearing 650 on its own date. Allocate 500 without
  new postings. Bank remainder 150 stays unexplained; interest expense remains 80.
- Disbursement: loan principal 12,000 and bank receipt 11,650. Loan credits liability
  and debits clearing 12,000; bank debits cash and credits clearing 11,650 on its own
  date. Allocate 11,650; 350 stays unexplained. If the user explicitly classifies
  250 as education cost, debit that expense/credit clearing 250 through a versioned
  lender interpretation; 100 remains unexplained. No extra loan/bank source use.
- If that receipt was income, retire its income interpretation and replace the
  complete bank movement in the same confirmed operation. If the loan was already
  full Education expense, retire/replace that whole interpretation with the chosen
  funding/direct-use breakdown atomically. Preserve original journals and inverses;
  never merely subtract the bank receipt from spending without a reviewed change.
- Several lender entries can allocate into one bank row; one lender amount can
  relate to several bank rows. Preserve each entry's dates. A partial gross payment
  allocation does not identify which bank row funded principal versus interest.
  Show gross allocated loan payment with component attribution unavailable at that
  bank granularity; never prorate it automatically. Whole lender component totals
  remain known. Explicit per-bank principal/interest assignment is deferred.

## Implementation chunks and commit gates

### 1. Domain contract, normalized storage and shared capacity

Owner: ledger, with independent integrity review; primary owns shared contracts.
Define immutable selections/previews/results and explicit association/allocation/
incomplete states. Add finite capability policy, tables and preserving migration.
The initial family uses existing admitted MOHELA facts; no signed catalog
republication or parser-schema change is required to expose the client workflow.
Suggested new modules: `core/loan_resolution.py`, `core/clearing_allocations.py`,
and an isolated schema module/migration. Integrate current endpoint ownership.

Gate: pure exact-money/state tests; concurrent over-allocation, duplicate capacity,
wrong currency/direction, whole-link and embedded-bank exclusion; populated format-40
preservation/rollback and baseline-34 forward-chain tests, corruption/audit guards.
No UI or existing algorithm may observe partially supported allocation records.

### 2. Scoped discovery and coverage reads

Owner: ledger/evidence as disjoint assigned modules. Add a revision-owned compound
read for selected loan, current owners/capacity, nearby candidates and coverage.
Use admitted SQL facts and canonical account bindings. Reuse statement-coverage
semantics, avoiding the full report/evidence reconstruction path used by the current
`ProfileStore.statement_coverage`. Add pagination, parameterized scope, stable
ordering and selected-original requests. Inspect query plans before adding indexes.

Gate: already categorized rows remain discoverable; amount mismatch cannot hide
them; statement holes/unknown bounds/exports qualify correctly; no BLOB/declaration
decode; no per-candidate queries; search/sort/page never selects new IDs. Stale,
cancelled and limited reads cannot publish a complete no-counterpart claim.

### 3. Atomic financial changes and all current consumers

Owner: ledger; independent integrity reviews actual integrated code/failpoints.
Add explicit preview/post/change commands to `ProfileStore`/`profile_commands` and
the actor. Prepare the whole plan before writing, then revalidate under one write
transaction. Extract prepared internal correction helpers from `ordinary_changes`
and `origination` as needed; do not chain independently committed public commands.

Recheck profile identity, revision, selected facts/bindings/owners, endpoint capacity,
occurrence/date permission, scope and preview equality. Related source selection
does not expand supported accounting shapes. Correcting linked/embedded/specialist
owners requires complete dependency handling or a visible blocker.
Keep source identity, tags and independent account/transaction metadata intact
when correcting the financial interpretation.

Update `resolution.require_unmatched`, payment/origination correction/withdrawal
guards, `resolution.unmatched_items`, `transaction_reads`, Loan activity completion,
Transfers pending/confirmed states and reconciliation inputs to understand remaining
capacity. Generic automatic proposals exclude partially allocated endpoints unless
the algorithm explicitly supports their remaining amounts; never propose their
original whole amount again.

Update cash/spending/position read models, drill-down, backup/audit and exports in
this chunk, before enabling financial UI. Bank cash appears once; loan proceeds are
not income; lender interest appears once; direct-school spending requires a saved
authored allocation. Partial per-bank P/I remains unavailable where not established.
Residual clearing is qualified and cannot stand in for a known account asset,
income or expense. Date/account filters retain their own money boundaries while
showing related evidence outside the period as supporting context only.

Gate: synthetic examples above, original-date inverses, mixed existing/new owners,
source use once, relationship-only withdrawal, dependent-side correction, failpoints
after every operation, cancellation before commit, rollback, exact retry and both
committed/rolled-back lost acknowledgments. Compare exact report/export totals.

### 4. Guided desktop journey

Owner: desktop; UI/UX owns interaction recheck; primary integrates navigation.
Add the reusable source workspace, scoped candidate model, allocation editor and
exact whole-change confirmation; reuse `LoanDocumentReview`, original navigation,
form states, `ProfileJobs` and lifetime protocols. Expose coverage before search,
on confirmation and in history. Preserve draft/selection/scope through import,
source inspection, cancellation, refresh and return. Scope/profile changes reject
stale completions; closing an uncertain save refreshes its parent.

Gate: meaningful native interaction tests at 900x672 and 1280x800, long labels,
keyboard order/focus, empty and limited results, multi-page explicit selection,
already categorized income/expense, unsupported/context-only candidates, unknown
destination, exact cancellation and repeated open/close with raw process exits.
Resolve integrated design findings rather than accepting tests alone.

### 5. Later evidence and saved review lifecycle

Owner: ledger for scoped basis/decisions; desktop for notices/history, serialized
where shared files overlap. Persist search/coverage context and exact authored
decision history. Reuse a conservative financial write basis separately from the
scoped evidence fingerprint for reconsideration. Relevant imports/owner/binding/
coverage changes flag saved explanations; unrelated profile changes and their own
acknowledgments do not continually retrigger them. Coalesce notices by affected
review/import; do not present a new candidate as proof the old decision was wrong.

Gate: new bank statement/loan component, source supersession, consolidation, changed
classification and improved coverage; keep/change/cancel; no automatic overwrites,
repeated self-invalidation or unnoticed changes to protected existing matches.
An acknowledged review can still have a genuine unexplained remainder.

### 6. Populated performance, fresh discovery and preserving handoff

Owner: primary/acceptance/integrity with explicit file/data assignments. Use
synthetic fixtures and authorized disposable profile copies, isolated config,
catalog and Originals; keep the owner profile read-only. Verify signatures and
pre-existing journals, exact effects and full audit/reopen after test reviews.

Measure cold/warm source-to-workspace, scoped search/coverage, original inspection,
preview/save/refresh, paging and return. Record SQL/query/decode counts and relevant
memory/limits. Initial populated p95 targets: warm scope/page response <=300 ms,
selected workspace/preview <=1 s and save-to-current-result <=2 s. Search/preview
must not invoke the profile-wide transfer graph. Any unmet target gets measured
cause/remediation before performance completion; visibly qualify remaining limits.

Fresh acceptance uses the normal `pythonw.exe` source launch and only a goal plus
allowed data, without code/tests/walkthrough. Include incomplete coverage, an
already categorized receipt, unequal amounts, an intentionally partial explanation,
no candidate, direct-school judgment and later-evidence reconsideration. Verify
actual screenshots, independent comprehension and normal raw process completion.
Scripted tests cover rare failure paths separately; no agent attests owner acceptance.

Gate: focused checks per logical commit, relevant integrated/native regressions,
independent financial/migration and UI rechecks, fresh discovery with significant
findings resolved, current contracts updated. Only then prepare a concrete backup/
migration handoff for the owner-authorized daily-profile step. No implicit activation.

Dependencies: 1 precedes 2 and 3; 2 and 3 precede 4; persisted scope/basis from 2/3
precedes 5; 4/5 precede 6. Implementation routing uses one writer per shared file;
read-only design/integrity work may run in parallel. Commit the reviewed plan before
runtime changes, then each cohesive chunk only after its focused gate passes.

## Planning review and verification

Primary inspected the current loan/transfer contracts, whole-link and embedded-bank
ownership, source coverage read model, migration head and existing desktop routing.
UI/UX supplied source-informed journey, coverage and native-discovery criteria.
Ledger supplied financial/persistence/correction boundaries. No live profile,
private originals, runtime code or migrations were changed during planning.

Independent integrity review found no blocking accounting/policy gap. Its storage
clarification was incorporated: direct-school allocations have normalized authored
facts and count against loan capacity, including the full-consumption effect of
existing expense-mode originations that are absent from funding endpoint lists.
UI/UX supplied the coverage-first journey, stable paging, preserved selection and
fresh-review criteria. No implementation or owner acceptance is inferred from
these planning reviews. All 269 local links in the four edited documents resolve,
and the whitespace/diff check passes; no runtime regression run is claimed.
All runtime tests, migration execution, native implementation inspection and fresh
acceptance above remain future implementation gates, not completed verification.

## Implementation evidence

The source-running application was checked and stopped before editing runtime
files. Both authorized inputs were opened read-only and copied through SQLite
backup into isolated ignored test directories with private catalog/settings and
managed-original destinations. Each format-40 copy matches its protected rows,
quick/FK checks pass and the owner-file signatures remain unchanged. Public records
use processed/unresolved fixture labels; private paths, hashes and raw artifacts
remain outside Git. No daily-profile write or fallback activation has occurred.

Ownership: ledger owns new financial DTO/service/capacity/schema/migration and
focused core tests, plus required prepared ordinary/origination helpers. Desktop
owns the guided widget, source-host/import routing and focused GUI tests. Primary
owns scoped discovery/coverage, store/command adapters, shared consumer/guard/report
integration and this record. Integrity independently reviews/probes the integrated
financial/migration changes. Shared files have one assigned writer.

Core implementation gate: 106 focused financial, migration, scoped-read, consumer
and real-actor tests pass (42.36 s). These include partial school use, exact
whole-source ownership, correction rollback, competing allocations, original/report
provenance, and save/keep/withdraw with independently observed committed versus
rolled-back lost acknowledgments. Existing lender payment regressions pass.
Independent core probes found no confirmed financial finding; final integrated
receipt/report and native UI review remain in progress.

Both authorized format-40 disposable copies migrated to format 41 (21.98/22.30 s),
preserving every protected pre-existing row and journal. FK/quick checks and full
admission pass; source-file signatures remain unchanged. Initial scoped workspace
reads were 0.35–0.37 s with 296 candidates, 50-row pages and 35 coverage records.
No fallback to the earlier owner copy is needed. These are preliminary headless
measurements; final native journey and write/refresh profiling remain pending.

Integration/performance gate: 130 broader financial/service/report regressions,
28 ordinary-edit checks, 48 focused guided/migration/consumer checks, and four
presentation-cache authority/invalidation regressions pass. An added native
review-filter check finds partial school expense by its saved category. Scoped
read tests now prove actual statement gaps despite spanning activity-export dates,
later-evidence acknowledgment, unrelated-evidence stability and saved off-page
selection retention. The independent reviewer confirmed cross-month cash,
income/full-school correction, original navigation/export literal-text safety and
withdrawal; no remaining financial/persistence findings. Its legacy whole-match
hub-completion finding was fixed and covered by a targeted regression.

Measured populated read cost was dominated by repeated validation of the same
transfer-side capacity. Bounded presentation-only reuse now invalidates for profile
revision, external SQLite data version and local writes, and is bypassed by audits
and financial write transactions. Independent local/external/rollback/actor probes
pass. Existing review consumers skip optional amount projections when no records
exist; their established query-count scale gate passes unchanged. Receipt reference
projection reads only participating rows instead of all profile observations.

Warm populated paging after the scoped receipt-reference change is 0.085–0.092 s
(cold saved workspace 0.37–0.39 s; 152/153 warm traced statements). Exact
trial financial preview takes 0.55–0.56 s, commit 1.66–1.82 s, and separate current
workspace reconciliation 0.37–0.39 s. Trace counts for those financial operations
are 102 statements for preview and 1,279/1,336 for the atomic write (including
revision/consistency triggers). No original/parser BLOB reads were attempted;
no transfer candidate graph was built. Both populated trial writes passed full
audit and reopen. These trials are test judgments only, not owner-approved
financial interpretations. Immediate verified-result rendering is being integrated
so reconciliation does not delay the first meaningful saved result.

Native functional verification reached 85 passing combined checks with raw exit 0.
UI review then identified hidden authoring actions at 900px, money buried below
coverage in preview, and inadequate saved bank-remainder/draft-state messaging.
Those are open implementation findings; this functional pass does not close
visual quality, later-evidence comparison or fresh discovery.

Bounded history measurement used synthetic profiles only: 30 distinct saved
associations/62 source rows yielded 11–12 ms workspace reads and 33 ms next save;
100 versions sharing two participants yielded 26–27 ms reads and 42 ms next save.
Associations created no journals/source consumption. Normal history currently
issues about nine queries per review and deep validation about 26, with repeated
metadata indexing; this remains a known larger-history optimization opportunity,
not a measured current latency failure. Future batching can preserve identical
canonical hashes without a schema change. These measurements do not establish
unbounded history, cold startup or native performance.

Desktop gate: the final combined Windows native run passes 85 checks in 54.29 s
with raw process exit 0 and all test windows closed. Source hub discovery, embedded
900x672/1280x800 containment, source inspection, evidence-only/import return,
exact edited multi-loan allocations, income correction/school use/withdrawal,
later evidence Keep/Change, cancellation, default-off date permission and lifetime
cleanup are covered. Actual correction/school dialogs with long labels/references
and saved/current coverage comparison were rendered, not inferred from patched
dialog tests alone. Six desktop changed-file Ruff/format checks pass.

UI/UX independently rechecked the native artifacts in
`scratch/guided-loan-ui-p1-native/`: authoring tools and draft controls are visible
at both sizes; lender/bank monetary effects lead the confirmation; saved results
show both remainders and retained coverage instead of a false unsaved message.
Verified receipt amounts render before current-state reconciliation. The comparison
states that full historical candidate/ownership snapshots were not retained;
saved/current scope and coverage remain available without claiming an exact
candidate diff. A final nonblocking red-disabled-reason styling issue was fixed
and covered by the approved native run in
`scratch/guided-loan-ui-approved-native/`. These are implementation-informed agent
checks, not fresh discovery, independent keyboard/scaling testing or owner acceptance.

Fresh discovery is pending a desktop/tool visibility issue. A new acceptance agent
received only the goal/data boundary, read the Computer Use instructions and did
not inspect implementation, tests, screenshots or a control walkthrough. The normal
existing `pythonw.exe -B -m parsetrail` entry launched a pristine migrated unresolved
copy with isolated settings/catalog/Originals. Startup completed and isolated recent
state was written, but repeated normal Computer Use inventories exposed only
VS Code, with no ParseTrail window. No app inputs or financial judgments occurred.
The first owned test process was forcibly stopped (raw exit 4294967295, not normal
shutdown evidence). A second explicitly visible normal launch has the same window
discovery issue; no application or app policy was changed. The owner was asked
whether the window is visible/desktop unlocked. This is a pending fresh-discovery
gate, not a successful walkthrough or a confirmed locked-desktop diagnosis.

The owner confirmed that no test window was visible and requested another try.
Startup-only diagnostics confirmed the normal Qt Windows platform, completed
workspace construction and `show()` reporting visible. The same normal source
entry on the same isolated copy became targetable through Computer Use when
launched with authorized interactive (`require_escalated`) execution instead of
the workspace shell sandbox. No runtime, interpreter or app-policy change was
needed. The fresh agent then started the task. Its first pre-activation capture
briefly showed occluding VS Code with implementation prose; it immediately
activated ParseTrail and did not deliberately inspect that prose. Record this
incidental exposure when qualifying discovery evidence.

Fresh native task completed on the disposable unresolved copy. The agent found
the source through Accounts, entered resolution, understood missing/unverified
coverage, canceled confirmation while retaining its draft, then saved a partial
payment explanation. It distinguished a fully attributed lender amount from an
unexplained bank remainder, revisited saved history and continued to another
unresolved activity. It also inspected a disbursement and previewed a deliberately
unsupported test proposal correcting an entire saved income interpretation; it
understood the full inverse/replacement and distinct residuals and removed that
proposal without saving. No control instructions or significant discovery failure
were reported. Direct-school, later-import recovery, broader keyboard/accessibility
and other sizes were not fresh-tested; the earlier scripted/native evidence is
separate. The incidental pre-activation exposure above limits strict blindness;
these observations are agent inference, not human comprehension or owner acceptance.

The app closed normally through its UI, raw exit 0. Reopening the copy with full
audit confirms the one saved guided review, exact nonnegative residuals, untouched
imported facts/originals and unchanged prior immutable journals; the unsupported
income proposal was not saved. A minor observed wrong turn was addressed by
renaming **Reload saved state** to **Refresh evidence**, with an explicit tooltip
that unsaved drafts are retained. The final 10 focused native tests pass in 12.31 s,
raw exit 0. That interactive run emitted a handled Windows diagnostic
`0x8001010d` while Qt pumped events; the process continued and all assertions passed.
[Microsoft identifies that code as a COM input-synchronous call restriction](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-erref/705fb797-2175-4a90-b5a3-3918024b10b8).
Its exact trigger was not isolated; no suppression or lifetime workaround was added.

Daily preserving migration completed after the gates above. Immediately before
mutation, both owner-file signatures still matched the initial baselines and all
owned GUI processes were stopped. A new recovery directory under the current
profile's `offline-backups` contains an exact format-40 SQLite backup, available
profile/application/machine/public-trust configuration and private verification
manifest. Backup integrity/FK checks and every protected prior row were verified
before migration. The authorized 40-to-41 upgrade then completed with its full
transactional audit; read-only reopen verified all protected existing values,
unchanged immutable journals, quick/FK checks and zero authored guided reviews.
No disposable test decisions were transferred into the daily profile. The older
manual copy and filesystem Originals were left untouched; fallback was unnecessary.
Private evidence is in `scratch/guided-loan-resolution/1e467f1701/daily-migration.json`.
Actual owner workflow acceptance, additional platform/scaling/accessibility checks
and release remain separate. No daily GUI activation or production publication
was performed.

Logical commits: plan `ebd390b`; financial/migration core `1d56726`; presentation
reuse/legacy performance `a3ab84f`; guided desktop/consumer contracts `fa4cd2e`;
intermediate verification `bfc47be`; clarified refresh/native discovery `71fc041`.
Focused gates and all commit hooks passed. Current local documentation links and
whitespace checks pass; this final record/board update adds no runtime changes.

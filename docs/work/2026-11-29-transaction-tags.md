# Transaction tags and reporting context

Date: 2026-11-29. Branch: feature/client-financial-insights. Components: V2
desktop, local persistence and reviewed reporting. Implementation: complete.
Automated/native/independent verification: passed with the unrelated native
settlement-layout limit recorded below. Controlled owner handoff: verified.
Owner acceptance: pending.
Release authorization: not granted.

## Scope and controlling decisions

Implement the owner's approved contextual tagging proposal. Categories retain
their accounting meaning; tags annotate whole transactions independently of
financial review and posting. Each tag belongs to exactly one validated kind.
Transactions may have arbitrarily many tags, including multiple of one kind.
Kinds start with editable Travel, Business, Project and Hobby suggestions; no
built-in kind has special accounting behavior. Stable identities preserve
assignments through rename, category correction, withdrawal and repost.

Names are Unicode-normalized, trimmed and case-insensitively unique: kinds
within the profile and tags within their kind. Show kind-qualified labels where
ambiguous. Support creation, rename, archive/restore and explicit move-to-kind
with a preview explaining historical kind-filter effects. Archived definitions
remain on saved assignments and available to historical filters, but are absent
from normal new-assignment choices. No hierarchy, inferred assignments, watcher,
percentage allocation, tax interpretation or automatic refund/transfer propagation.

Tag edits use explicit Add/Remove operations against exact selected transaction
IDs; unrelated memberships, staged financial choices, notes and dates survive.
Already-present adds/absent removes are successful no-ops. Batch changes commit
atomically with current-state guards and accurate recovery, without journals or
reconciliation-input changes. Pending tags never contribute posted money.

Filters support included tags Any/All, excluded tags/kinds, Untagged and No tag
of kind. The visible scope and drilldowns/exports preserve predicates. Current
posted category effects count once through relational existence predicates;
never join tag multiplicity into money or omit inverse effects from a historical
aggregate. Individual tag subtotals overlap. Travel exclusion does not establish
complete baseline coverage unless tagging and source coverage are complete.

Use only synthetic/disposable fixtures for mutation and scale/native checks.
Tests leave the current owner profile, originals and catalog untouched. A small forward
Alembic 35→36 migration preserves the immutable format-34 baseline and existing
financial work; no reset or compatibility layer. Activation of a changed owner
schema/runtime is a distinct controlled action after verification and stopped-app
confirmation, not part of ordinary test execution.

## Cohesive implementation chunks and ownership

1. **Plan/design:** primary commits this record before source implementation.
   ui_ux reviews the existing review/report entry points and defines the shared
   picker/editor/manager, states and observable criteria. No source writes.
2. **Persistence/headless services:** ledger owns all changed core modules,
   migration/schema/fingerprint/admission/revision plumbing, commands/services,
   typed tagging/filter/report read models and focused core tests. Define the
   public GUI-facing API before desktop depends on it. Use normalized indexed
   kinds/tags/memberships on stable transaction identities; keep routine reads
   SQL-only and batch writes set-oriented. Verify populated 35→36 migration,
   rollback/refusal/backup/audit, no financial changes, correction retention and
   filtered exact report parity, overlap/refund/transfer/zero/pending cases.
3. **Desktop journeys:** desktop owns all changed GUI modules and focused GUI
   tests. Shared Edit tags action from statement/profile selections and posted
   drilldown; searchable Add/Remove editor with selection/coverage counts and
   inline management; visible tag context and filters in both review scopes and
   reviewed expense/income reporting. Keep metadata save independent from Stage/
   Review and preserve drafts/selection. Worker-owned data/connection lifetimes,
   stale completions and exact committed refresh follow existing contracts.
4. **Integration/review:** primary owns docs/planning, integration and synthetic
   practice/measurement helpers. Independently review core money/identity/audit/
   migration boundaries, run relevant integrated regressions, measure populated
   cold/warm tag reads/batch writes/filter/report behavior, inspect native UI and
   obtain fresh goal-only screenshot discovery. Resolve material findings before
   completion. Logical source hunks are committed only after focused checks.
5. **Closeout:** update current contracts and this record with actual results,
   tested limits, owner acceptance and any separate handoff. No private fixture,
   signing authority, runtime/service publication or owner financial write.

One writer per shared file; specialists do not commit or delegate. They are not
alone and must preserve other changes. Serialize shared dependencies and hooks.

## Journey and observable criteria

From a filtered statement or full-profile selection, discover Edit tags without
changing categories. Create Travel / Japan 2026 and Business / Aiku Apothecary,
add both to selected pending/posted rows, then remove only the requested tag.
Coverage and result counts distinguish changed/already-matching rows. Cancel
changes nothing; a failed save preserves intended input and explains recovery.
Return to unchanged financial staging and notes, then verify tags survive posting
and correction. Rename/archive retain historical memberships; kind moves disclose
their effect before Save.

In reviewed spending, filter Japan 2026 and break down Restaurants/Transportation;
exclude Travel for baseline analysis. Any/All, Untagged and No tag of kind have
predictable summaries and exact drilldown/export parity. Overlapping tags never
double-count a transaction. Pending and internal transfers retain existing report
qualifications and accounting treatment. Native inspection covers empty/mixed/
archived/invalid/stale states, keyboard/focus, long names and a useful small window.
Fresh reviewers receive only a goal and permitted synthetic profile, without
source/test walkthrough or control coaching. Agent checks do not attest owner
acceptance or another platform.

## Result, verification and remaining work

The plan was committed as `82e6825` before source implementation. The ui_ux
review approved the shared editor/manager/filter journeys, explicit Add/Remove,
kind-qualified labels, preserved financial drafts, exact frozen report scope,
and separate metadata Save. Core/desktop implementation is committed. Current
store/transaction contracts describe the boundary. Final combined regression
and the separately authorized schema/runtime handoff are complete and recorded below.

### Populated SQL measurement

`scratch/measure_transaction_tags.py` constructs only public synthetic data:
900 distinct monthly documents, 18 outlays each, **16,200 posted transactions**.
Documents use distinct non-overlapping historical periods, avoiding fabricated
repeat/overlap permissions. Import setup took 48.806s; setup including ordinary
review/posting took 81.281s. The first failed tiny harness attempts exposed missing
synthetic institution registration and deliberately overlapping generated periods;
the harness was corrected, without relaxing product safeguards.

Initial metadata/report candidate measurements on Windows, with tracing enabled:

| Operation | Elapsed | SELECT/WITH traces |
| --- | ---: | ---: |
| First tag snapshot on a newly opened connection | 41 ms | 8 |
| Three repeated snapshots | 82 / 42 / 45 ms | 8 each |
| Preview two tags on every transaction | 17 ms | 6 |
| Atomically add both tags to every transaction | 254 ms | 14 |
| Any-tag category report, all postings | 494 ms | 34 |
| All-tags category report, all postings | 460 ms | 34 |
| Exclude the Travel kind, empty result | 410 ms | 34 |

An SQLite authorizer denied any original/declaration content or journal payload
read during all measured operations: **zero attempts**. Exact totals count each
posting once despite two matching tags. Financial revision and journal count
remain unchanged by metadata operations. Trace statement counts include repeated
trigger execution, not one Python query per affected row. First-connection timing
does not establish a cold physical disk cache. Peak memory/native paint latency
were not measured in this initial SQL check. Later actor/retry/qualification fixes
receive final targeted rechecks rather than another entire import.

Artifact: `scratch/transaction-tags-scale-yan9f9wv/measurements.json`. Independent
review has additionally exercised protected-row migration parity, metadata audit,
idempotent retry, last-row rollback, financial/reconciliation revision retention,
report overlap and backup/reopen with public fixtures. Final reviewed hashes and
test results follow after writer freeze.

The final operation-only recheck reuses that explicitly marked synthetic profile:
first snapshot 46ms/8 reads, preview 31ms/6 reads, two-tag all-profile save
250ms/14 reads, exact retry **79ms/8 reads**, and filtered report 488ms/35 reads.
Retry checks now query memberships together instead of per-assignment reads.
Separate tracemalloc probes measure approximately 9.5 MB peak Python allocation
for the snapshot and 44.2 MB for the all-posting report; these are not native RSS
or the timed wall-clock samples. Blob authorizer and financial invariance checks
remain green. Artifact: `final-operation-recheck.json` in the same directory.

### Findings under integration

Independent review identified and implementation resolves: pending-count labels
claiming the wrong date scope; an inferred single-result category narrowing a
previously all-category report; stale labels after rename/move; reread drilldowns
departing from the displayed immutable scope; tag-only lost-commit freshness
requiring metadata-basis validation; GUI writes needing to distinguish committed
historical results from currently reconciled metadata. The handoff helper also
rechecks original file identity, manifest and preserved inputs at final activation
and refuses speculative rollback over an externally replaced file.

Subsequent integrated checks resolved the additional selection, layout, source
navigation and lifetime findings below. This task does not authorize unrelated
changes or clear other TODO entries.

### Committed implementation and focused gates

- `1052b49`: core schema/services/report/export plus frozen public format-35
  fixture and tests. Primary rerun: **27 tag/export tests passed**, exit 0;
  Ruff check/format passed on all 14 changed Python core/test files. Author's
  broader 137-case core/service/report/migration batch passed 136 with one stale
  schema-head assertion; that assertion and compact-schema expectations were
  corrected without changing frozen fingerprints, and the final 35-case targeted
  batch passed. Migration suite: 48 passing checks.
- `9af16ae`: shared GUI editing/management/filter/report integration, following
  **69 affected regressions** and **12 native focused tests** passing. Both scopes
  preserve stages/notes/explicit grouped members; CSV consumes the frozen report.
  Informed native design review inspected ten final screenshots and resolved
  move-preview identity/effects and contradictory-filter recovery findings.
- `336f604`: independent review reproduced date/tag proxy sort keys that Qt could
  not compare. ISO dates and casefolded labels now sort in both directions and
  retain original-target mapping. A frozenset avoids measured quadratic selected
  membership scans, and hidden exact-member text is built only on first expansion.
  **12 offscreen and 12 native tests passed**, native process exit 0. This native
  capture run emitted a Windows `0x8001010d` diagnostic at widget screenshot capture;
  it continued through all tests and exited 0. No fault handler, assertions or GC
  were suppressed. Fresh OS-level task discovery remains separate evidence.

Independent integrity review reran 27 core/export checks, three saved-but-noncurrent
GUI recovery checks and four final sort/preservation checks, all passing. It
reviewed migration/audit/receipt identity, rollback, current effects, frozen scope
and degraded-state handling. At `336f604` it reported no remaining actionable
finding. Final cross-feature regressions and fresh discovery can still add findings.

### Handoff-helper verification

`scratch/prepare_tags36_owner_handoff.py` adapts the previously reviewed same-profile
forward migration handoff, defaults to read-only, and never resets/imports/launches.
It verifies old installed files, strict 35 identity/schema, clean source, original
file identity, absent sidecars, public catalog/trust and preserved inputs. Apply
creates a verified offline backup before the in-place 35→36 migration, validates
every protected prior row, stages a strict new launcher/runtime and activates the
manifest last. It refuses uncertain outcomes; rollback cannot overwrite an
externally replaced database or changed manifest/settings. Postactivation failures
require explicit current-state verification rather than speculative rollback.

Public-only helper replay passes **15 cases**: success; interruptions at backup,
migration return/commit, controls, before activation and after manifest/activation;
running-app/sidecar refusal; same-byte new instance before apply and before rollback;
final manifest/preferences mutation; staged-runtime tamper. Existing original
rows/files and unexpected external mutations are preserved as each boundary
requires. No owner files were read/copied by this replay: catalogs/trust are from
the earlier public synthetic practice fixture. Artifact:
`scratch/tags36-handoff-public-yzzh9rwq/synthetic-report.json`.

Independent review of the final read-only postactivation verifier also accepts
a current-source public baseline and rejects nine injected drift cases: missing
inventory, extra runtime files, linked reports, late file changes, wrong seeds,
noninitial tag revision, command-launcher drift, interpreter selection and public
trust substitution. It checks exact source/control bytes and file identities,
backup/report stability, every prior database row, profile identity and preserved
Originals/catalog/preferences. Final verifier SHA256:
`f02b508a3e77d82f0bc78e9933610ca7349a16a28903873739243706df6d65f5`;
unchanged apply helper SHA256:
`022cd64bc5b94b2fdf3b39c5afd1acff5723e7501015663c805bd97a236609da`.
These checks use only a new public fixture; they do not attest owner activation.

### Fresh native discovery and resolved findings

A fresh UI-focused reviewer received only the goal and an isolated public
seven-transaction practice profile, without implementation or control coaching.
On pinned `336f604`, it discovered statement All transactions, created Travel /
Japan 2026 and Business / Aiku Apothecary, applied overlapping tags to posted and
pending rows, and found report filtering and drilling down independently.
Observed results: trip spending $1,100, trip Restaurants $100 net of a $5 refund,
one pending transaction excluded, Transportation excluding Travel $0, and
untagged spending $30. A later read-only verifier confirmed all memberships,
Any total $1,180, All total $60, exact categories and all six original journals
and review notes. The fixture/database hash remained unchanged by inspection.

Discovery found a stale empty-list footer and a misleading post-save selection
summary; the first walkthrough needed manual reselection before another edit,
so it is not evidence of friction-free first-use completion. `a9911ab` fixes the
footer, exact selection restoration and synchronous
selection capture before Edit tags. A second, explicitly informed walkthrough on
a new public profile confirmed four Kyoto selections save/reopen as four and two
Aiku selections save/reopen as two, including profile-wide selection. It found
one remaining stale coverage summary after changing search. `93c17ec` connects
the summary to scope projection; the targeted native regression passes. This
last fix has scripted native verification, not another uncoached discovery run.
Both practice apps closed normally with raw exit **0**. Screenshots and read-only
postcheck live under `scratch/transaction-tags-practice-5ut4etaf` and the informed
recheck under `scratch/transaction-tags-practice-xj23omzt`.

Additional integration findings and resolutions:

- Compact statement controls preserve the existing table-space assertions;
  `ef09ef9` adjusts source-review spacing. `0b35c86` places full-profile tag
  filters above queue tabs with explicit keyboard order and compact outer
  spacing. The ui_ux reviewer inspected screenshots and found no density
  objection. Native checks retain the original **900×672** and **1050×700**
  sizes and **100px/120px** table minima, rather than relaxing assertions.
- A source-navigation race after transfer matching temporarily cleared the
  verified source index. `93c17ec` preserves same-profile read navigation during
  inventory refresh and queues only exact profile/generation-bound requests
  when an index has not arrived. Mutation guards remain. The reproduced
  combined fixture/funding sequence passes; 28 combined and 56 affected checks
  pass. An independent discard-decline probe preserves staged IDs and notes.
- Ordinary/profile shutdown now checks every owned confirmed write before
  closing any controller (`57fb39a`, `0b35c86`). Independent review and four
  statement/profile × financial/tag cases pass, including completed writes and
  subsequent tag reload. No lost save is presented as a cancellation.
- `a56aa73` clarifies correction-note wording and aligns cue assertions with
  the approved semantics: an authored valid note remains green during reads;
  a classification no-op is neutral; loading still blocks staging. A combined
  eight-file regression passes **63 tests** without weakening write guards.

### Combined regression diagnosis and limits

The initial full V2 run on earlier source completed with **3,614 passed,
67 failed, 5 skipped** (1,167 deselected). All 67 failures were in GUI tests;
there were no core/headless failures in that run. This was not a passing gate.
An earlier combined GUI process subsequently suffered a real Windows
**C0000005 access violation** during pytest-qt teardown and was terminated after
recording the trace; isolated passes do not supersede that failed sequence.

Two reproducible test-harness defects were fixed in `11314bc`:

1. The right-press navigation test sent a synthetic RightButton press without
   releasing it. It passed locally while leaving QApplication.mouseButtons()
   held, causing later legitimate selection deferral to loop. A try/finally
   release fixes that test and verifies NoButton. The original press/selection
   assertions remain; product input guards were not weakened.
2. An expired ModalSteps helper retained an ownerless repeating timer that could
   reject an unrelated later modal. The scoped, single-shot application-owned
   timer now stops on success/error/finish and rejects only a modal it claimed.
   Five new normal/reuse/error/abandonment cases preserve original failures.

The exact formerly poisoned right-press → partial-selection sequence passes.
The broader repaired-harness run passed **1,098 tests, 1 skipped** before finding
the compact Similar descriptions layout shortfall. The unchanged native size/
table assertions then caught an additional platform-font difference, resolved
by `0b35c86`. No GC, fault handling or financial assertion was suppressed.
An independent 250 tag-bar lifetime-cycle probe and another 80 dialog/controller
plus 40 active-read destruction probe ended with no retained actor/services;
these are bounded checks, not a claim of universal native lifetime safety.

Focused final native checks: **26 passed** across tag GUI, right-press,
partial-header and funding integration, raw exit **0**. After the final global
layout/guard change, **29 passed** across tag GUI and the complete Similar
descriptions module, raw exit **0**. Screenshots are in
`scratch/transaction-tags-native-complete` and
`scratch/transaction-tags-native-layout-complete`. Some screenshot calls emitted
a Windows `0x8001010d` first-chance diagnostic but continued through exit 0;
this is recorded separately from the earlier actual access violation.

The complete 153-file combined GUI selection on `0b35c86` passed 1,233 checks
with one skipped before another actual Windows access violation during cyclic
GC on a ProfileService worker. The main test was waiting for inventory in
`test_value_report_uses_statement_account_and_date_without_changing_budget`;
its subsequent timeout is not a separate passing result. The positively
identified synthetic process was stopped (raw exit -1); the owner app was not
touched. Artifact: `scratch/transaction-tags-gui-complete.log`. The earlier
mouse/timer fixes do not explain away this remaining native failure. A separate
lifetime investigation and a passing combined sequence were required before
owner activation; their completed evidence follows.

The lifetime investigation reproduced the actual cross-test violation without
changing GC: a coverage dialog created by the journal-comparison UI test was
natively destroyed on a later ProfileService worker during statement-summary
testing. A 52-test diagnostic suffix completed but recorded **22 wrong-thread
native destructions**; exit 0 alone therefore did not clear it. Forced worker GC
after that exact original test reproduced the same 22 native/wrapper violations.
The three older coverage/source-review test modules owned four dialogs only
through close(), without native deletion. Their explicit test-owner cleanup now
closes, schedules GUI deletion, flushes DeferredDelete and asserts native
invalidation and the destruction thread for dialogs/tabs/tables. The same forced
GC probe changes from 22 wrong-thread destructions to **zero**, raw exit 0.
Production coverage, ordinary, entry/tagged drilldown and tag-manager/editor
callers were independently checked: they already use owned embedded disposal
or finally/exec_disposable. No product callback or GC safeguard was removed.
The cleanup is committed as `f4df29d`. Its fixed 52-test natural ordered suffix
passes in 30.51s with **2,249 created/2,249 native-destroyed objects**, zero
wrong-thread native/wrapper events and GC enabled. Independent review and four
focused GUI tests pass. The targeted production-lifetime/coverage/source/summary
sequence additionally passes **29 native tests**, raw exit 0, in
`scratch/transaction-tags-native-coverage-final`. The complete 153-file run now
passes without diagnostic instrumentation on `f4df29d`: **1,459 passed,
1 skipped, 11 deprecation warnings, 690.83s**, raw exit **0**. The skipped test
requires native Win32 window-message observation. GC and original
assertions remain enabled; the previous crash/timeout sequence completes normally.
Artifacts: `scratch/transaction-tags-gui-verified.log` and `.xml`. This closes
the observed combined-run failure; it does not guarantee every possible native
sequence or establish another platform's behavior.

Final visual review additionally caught a stale enabled Edit tags button after
profile filtering cleared selection. A synthetic red probe reproduced stale IDs;
`dc4fc9e` synchronizes the bar after final selection projection and metadata
arrival. The existing Similar descriptions test now asserts no selected tag IDs,
disabled Edit and the selection prompt in the same cleared-selection state.
All **29 focused native checks pass**, raw exit **0**; artifact:
`scratch/transaction-tags-native-context-final`. The ui_ux reviewer confirms the
disabled action and correct selection prompt in the final 900×672 screenshot.

An optional broader native selection also exposed an unrelated compact
settlement-layout failure: at 1100×650, receipts viewport height is 81px against
the existing 100px assertion in
`test_working_font_layouts_and_discoverable_coverage_details`. That run reports
15 passed/1 failed. Settlement source is unchanged from pre-task `1db4824` and
the dialog has no tag controls; no earlier native baseline reproduction was
performed, so it is not claimed conclusively pre-existing. The design reviewer
dispositioned it outside the approved tag journey. The assertion remains intact;
this is a recorded native compact-settlement limitation, not a passing check or
a release waiver. Log: `scratch/transaction-tags-native-lifetime-final.log`.

Other-platform rendering, physical
cold-disk behavior, owner acceptance and release authorization remain untested
or separate. Tag-filtered category reporting explicitly qualifies specialist
postings without unique transaction attribution; it does not fabricate a tag
allocation. Existing budget/balance accounting is unchanged.

### Controlled owner handoff

The owner previously authorized the database/runtime update and confirmed the
app closed. Read-only preparation on committed `1554e4a` verified the old format,
profile identity, 946 originals, 23 parser formats and 410 public source files.
Repeated stopped-process/file guards then permitted the same-file **35→36**
migration and manifest activation. The verified offline pre-upgrade database and
old launcher controls are retained at
`offline-backups/format35-before-tags36-20261130T010112Z-89316a00` beneath the
existing V2-Review directory. No reset, reimport, fresh workspace or compatibility
fallback was created.

Both apply and the independently reviewed read-only postactivation verifier
pass, exit 0. All protected pre-existing rows and the profile UUID are unchanged
(the Alembic revision marker advances): **946 sources, 3,807 journal entries,
48 accounts and 3 asset acquisitions**. Originals, parser catalog and preferences
match their pre-update aggregate hashes. All **413 installed runtime/control
files** match the committed source and reviewed launcher templates; backup
contents, file identities, preserved public trust and interpreter also verify.
The four suggested tag kinds are seeded; tags/memberships/receipts are empty.
No owner financial or tag decisions were made. The app was **not launched**.

Installed runtime source is `1554e4afcb96db219570b79b944ae52a3b5f5b82`;
subsequent closeout changes are documentation only. The normal launcher is ready
for the owner to reopen. Technical implementation and the selected TODO are
complete. Owner use/acceptance, the recorded unrelated native layout limitation,
other-platform evidence and any release authorization remain separate.

# Transaction navigation to original documents

Date: 2026-11-29. Scope: V2 source inspection and desktop interaction.
Status: initial action, direct-page/highlight follow-up and the Find correction
discovered in fresh testing are implemented, verified and handed off. The exact
current schema-35 database is preserved. Owner acceptance and release
authorization are not claimed.

## Outcome and authorization

The owner approves **See in original document** wherever a transaction line is
available, opening its recorded location in a separate window. PayPal/Venmo
statement retrieval is separate owner work; this task adds no parsers and reads
none of those private files. Prior annual-change/review-note fixes were committed
and verified with runtime handoff awaiting owner app closure. The combined update
is now activated after the owner's explicit "Closed" reply; preserve the live
app's work and never discard review choices silently.

Use public synthetic profiles/originals only. No finance edits, schema migration,
reset, routine source reparse, external upload, production signing or release.
Embedded verified originals remain authoritative; filesystem Originals are not a
new dependency. Commit this plan before implementation, then source hunks after
focused gates. Keep one writer per shared file; no specialist commits/recursion.

## Journey and observable criteria

- Row right-click → **See in original document**. Target the row under the pointer
  without changing a selected/staged batch. Menu/Shift+F10 targets the focused row.
  Show concise target context so this distinction is visible.
- One exact transaction/source opens its recorded primary page directly; header
  support does not add a choice. Multiple sources, different transactions or real
  groups require an explicit labeled member/source choice. Do not collapse
  distinct transaction identities just because their document matches.
- Open a separate read-only modeless original with document/transaction context
  at the recorded PDF page or CSV record/cell. Preserve filters, scroll, choices
  and unsaved work. Reuse the same source within the profile session, retaining
  size/zoom/unlocked state; different documents can remain side by side.
- Missing/invalid location is explicit: show the full document with a qualification,
  not a claim that page 1 contains the transaction. Manual/no-source lines explain
  why no original exists. Corrections/reversals identify supporting originals
  without asserting adjusted dates/amounts were printed.
- PDF page targeting is required. A unique full-description match on the recorded
  page may use Qt's search geometry for highlighting, with ambiguity/absence
  qualified and no description/amount/page guessing. CSV means records, including
  quoted multiline fields: header record 1, first data record 2. Respect visible
  truncation limits. Other unsupported formats have truthful fallback; no new
  spreadsheet parser or external-app launch is included.
- Closing an origin dialog leaves its originals usable. Profile switch/close and
  app shutdown cancel pending reads and release windows. Latest target wins over
  old load/search callbacks. Verify actual native interaction while an originating
  modal dialog is open, not merely a NonModal flag.

## Ownership and cohesive implementation

1. Evidence owns a headless selected-target resolver and profile-store read
   adapter. Typed row/node/journal/document references resolve exact retained
   source identities/ordered locations from SQL. Historical references use
   `current=False`; do not inflate routine transaction DTOs with proof graphs.
   Follow actual allocations/loan source links, not text/date/amount matches.
   Bound requests/queries and retain truthful ambiguity/unavailable reasons.
2. Viewer desktop writer owns shared action/chooser/navigation manager, independent
   original-open mode, PDF/CSV targeting/lifetime and workspace session integration.
   Existing embedded/modal behavior remains independent. Workers receive data,
   not GUI objects. Native resources dispose on the GUI thread in dependency order.
3. Adapter desktop writer owns statement cash/card/register and profile Review;
   transfers/prepared/history/plans/settlements; loan components/funding; reports/
   account and cash-movement drilldowns; acquisition history, overlap, real summary
   transaction rows; evidence/account binding and selected-file import previews.
   Summary/manual rows are not invented transactions. Map proxies and capture
   stable IDs before async work. Preserve existing context actions accurately.
4. Primary owns command registry, contracts, record, integration and gated commits.
   Establish shared DTO/action contracts before dependent edits. Independent
   integrity review follows evidence/lifetime changes. A fresh UI-focused reviewer
   discovers the integrated journey from screenshots; resolve significant findings.

## Verification gates

Headless: extraction revisions sharing a logical row, mismatched sources, multiple
allocations/loan-derived links, malformed references, missing/invalid locators,
CSV header/record/cell/multiline rules, historical references, bounded selected
SQL queries. Menu/target resolution must not read original BLOBs or rebuild full
evidence graphs. No schema/stored-data changes.

UI: click B while A/C remain selected/staged; keyboard menu; proxy sorting;
group/member and multi-source choice; manual/synthetic explanations; page 2 then
5 reuses one window with latest context, second source opens independently;
CSV record/cell with truncation fallback; origin close/destruction during pending
and ready states; modal-origin usability; profile switch/cancel; repeated combined
workflows through raw process shutdown with native invalidation, GUI-thread
destruction and normal GC. Inspect actual Windows narrow/wide screens with fonts.
Scripted/offscreen, fresh agent discovery and owner acceptance stay distinct.

## Current evidence and limits

The resolver reads selected SQL facts/locations and actual journal/loan links in
one snapshot. A selected-row read uses six SQL statements including transaction
and profile identity guards, at both one and 128 requests; it reads no original,
definition, journal payload or loan manifest. Source opening journals without a
retained source reference remain explicitly unavailable. No reconstruction from
account, date or description is attempted. No stored data/schema changes.

The shared context action is installed on statement/profile review, transfer
workspace/prepared/history/plans/settlements, loan components/bank/funding/setup,
report/account/cash-movement drilldowns, acquisition history, evidence/account
binding/summary transactions and selected-file import previews. Synthetic summary
lines do not acquire invented locations. The import-account preview inherits its
shared action rather than installing a duplicate.

Original windows are session-owned and modeless, with native transient ancestry
to an active modal origin but no QObject ownership by that disposable dialog.
Four different originals may remain open. Same-source reuse preserves zoom and
unlocked PDF state. Navigation generations reject old resolver/read/search work;
profile UUID/file/session changes retire old readers and source choices. Normal
financial revisions do not invalidate an immutable original. Bounds direct a
single transaction/smaller selection with no partial locations opened.
Late chooser acceptance also checks the captured intent generation and active
membership, so a dismissed/superseded choice cannot replace the newest target.

Independent review found and resolved derived loan allocation mapping, selected
settlement entry provenance, financed acquisition journal fallbacks, multi-source
transfer expected-source mismatches, stale direct intents, profile-token checks,
unsupported-format notices and request-limit recovery. Corrections/derived
postings identify support without claiming their authored values were printed.

Verification so far (Windows, locked Python 3.13.15 / Qt 6.11.2):

- Resolver and related persistence/loan/parser checks: 220 passed, raw exit 0.
  Root command-registry read-only/cancellation checks: 2 passed, exit 0.
- Adapter final suite: 39 passed; related functional groups 174, then 85 after
  provenance fixes, plus 38 global/import/ordinary regressions passed, raw exits 0.
- Viewer combined checks: 100 passed; final core/UI navigation 35 passed after
  bounded-error presentation fix, raw exits 0.
- Root integrated 13-module run: **179 passed in 60.27 seconds**, raw exit 0,
  including originals/access/lifetime/actor, adapters, workspace and review.
  Log: `scratch/original-navigation-integrated-gate.log`.
- Native adapter repeat at 900×672 and 1280×800: 2 passed, exit 0; inspected
  `scratch/original-adapters-native-final/`. Viewer PDF/CSV/chooser screenshots
  inspected at 1050×700 and 1280×800 in `.tmp/original-navigation-ui/`.
  Native modal-origin input, encrypted reuse, cancellation, repeated cleanup,
  GUI-thread deletion and normal GC have passing process checks.
- Independent public SQL probes preserve same-logical-row source identity,
  historical/invalid locators, missing/mismatched references, query-only access
  and cancellation. Actual same-path replacement while ProfileService holds its
  SQLite connection is denied by Windows; original hash stayed exact and the
  actor closed normally. Same-path re-admission UI tokens are simulated logic
  evidence, not a claim that live replacement occurred.
- Actual workspace/profile-service switching between separate public profiles
  closes the cached original and manager and observes the new profile UUID.
  Final shared navigation suite including late chooser callbacks: 26 passed,
  raw exit 0; native switch/superseded/retired chooser follow-up: 3 passed,
  raw exit 0. Independent no-input probes recheck superseded, retired and duplicate
  acceptance successfully; no remaining actionable integrity finding.

Public fixture `scratch/original-navigation-practice-i7oq9adm` has a five-page PDF
with real row locations on pages 2 and 5, a CSV whose record 2 contains a quoted
newline, one explicitly seeded grocery journal and two pending card-payment
intentions. It contains no owner inputs and has isolated HOME/preferences/catalog.
Fresh discovery, informed rechecks and final commits are recorded below.

Implementation commits after focused gates: `55ef675` (selected SQL resolver/read
command), `7f09b14` (independent viewer/session and target lifecycle), `4bd89bc`
(17 transaction caller modules and adapters). Hooks pass; adapter test line endings
were normalized by the hook before the successful commit. Fresh practice runtime
is pinned to `4bd89bcd7a03d8102f0ddd14dbe87fbc9d346c78` rather than mutable source.

Limits: PDF page navigation does not infer highlight regions; XLSX has an explicit
unsupported-viewer notice; CSV bounds remain visible. macOS, other scaling and
owner acceptance remain untested. At this verification stage, no owner/runtime
changes had occurred; the later authorized activation is recorded below.

## Fresh Windows discovery and fixes

A fresh acceptance agent used native screenshots/input against the pinned public
practice app, without implementation/test/record access. The initial whole-document
button led to page 1 and manual search; this remains a whole-document action.
The root's later note describing that as a wrong turn provided a slight cue that
a distinct route existed, without supplying controls. Therefore subsequent
context-action discovery is qualified as lightly assisted, not fully uncoached.

The context action opened CAFE BREAKFAST at recorded page 2 and CAFE DINNER at
page 5. CSV Cafe snack opened recorded logical record 3 with the correct selected
cells and original text. Across these journeys, the CAFE selection and one staged,
unsaved Expense/Food choice remained intact. Screenshots are readable at native
1050×700. The fixture's PDF text is unusually small; the page-text pane made it
inspectable. The reviewer did not establish window identity/reuse in this pass.

Two material findings were reproduced and addressed:

1. Native Shift+F10 could deliver a keyboard context event with the pointer row's
   coordinates after the shortcut key event. The old custom-context signal lost
   that event reason and showed the wrong row. `c506ddb` preserves the keyboard
   event reason, targets the focused persistent index, clears mouse capture and
   suppresses duplicate menus. Three exact event-variant regressions reproduce
   the failure; the final shared UI suite has 29 passing checks. Independent
   inspection finds no remaining actionable issue.
2. Accounts → Balances and history → selected accounting history contains real
   journal rows, but its separate `history_table` was missed by the initial
   adapter inventory. `427ae88` adds an exact `entry_key` journal request there.
   Correction history tests resolve original/reversal/replacement rows to their
   retained sources while preserving a separate selected row. The existing
   disabled aggregate **Inspect entries** button belongs to report tabs; this
   change does not redesign aggregate report navigation.

Evidence: `scratch/original-navigation-fresh-ui/02-keyboard-menu-wrong-row.png`,
`03-csv-record-location.png`, `04-history-source-unavailable.png`,
`05-preserved-staged-selection.png`. Only the synthetic unsaved set was discarded
at normal practice shutdown; actual native child exit **0**. No owner inputs or
data were accessed. Modal-origin and multi-source discovery were not completed
in this first pass and remain for the bounded informed recheck.

The unchanged runtime-only handoff helper also passes all 14 public synthetic
cases at the new source inventory (`scratch/asset-rate-runtime-public-0k51hy03`),
including clean-WAL read-only preparation, stopped-owner/input guards, staged
tampering and uncertain-activation handling. Its reviewed SHA-256 remains
`aa0739960cf5fd418a2da42d92b8e1f6ed9afef0b3be630808a92509a5cc5a4f`.
At that stage, owner process inventory still reported the normal app running;
no activation or owner database mutation had been attempted.

Final code/API cleanup `88fab3b` names the new resolution's actual profile UUID
`profile_id`; there is no old-field alias or persisted representation change.
Root final resolver/command/UI/adapter run: **84 passed in 19.69 seconds**, raw
exit **0** (`scratch/original-navigation-final-focused.log`). The history-specific
adapter/report regressions also pass **44**, raw exit 0; independent review finds
no remaining actionable history-provenance issue. There are now 18 transaction
caller modules plus the shared viewer/session integration.

Native keyboard qualification: the first three-case Windows run passed and exited
0 but printed a recovered `0x8001010D` exception diagnostic during a nested Qt wait.
It is not recorded as a clean run. Local Win32 FormatMessage identifies an outgoing
call refused during an input-synchronous call; no originating DLL/UIA attribution
or debugger-level first-chance claim is made. Two unchanged-source native replays
then each passed all three cases with raw exit 0 and empty stderr. A plain-Qt
three-popup baseline also exits 0 with empty stderr, normal GC and invalidated
native menus/owners. No source-specific lifetime failure reproduced; no assertion,
GC or exception reporting was disabled. Evidence:
`scratch/original-keyboard-native-diagnostic-qrcfw_l4/`.

The informed integrated recheck uses pinned
`88fab3bb4d3f82120159fea062809ab1142188c8`, independently of mutable source.
Keyboard invocation now labels the focused Lunch row while the pointer remains
over CAFE. Accounts history opens Groceries at CSV record 5, October 7, −$5.00.
From a modal reviewed-entry drilldown, the original accepts cell interaction
while its origin remains open; after closing only the origin, the same native
original handle remains usable and displays the selected amount's full value.
Screenshots `06`–`09` in `scratch/original-navigation-fresh-ui/` establish these
outcomes. Root also inspected the corrected history and modal-origin images.

OS-input keyboard action activation remains unverified: the Computer Use API
reactivates its input target, and subsequent Down targeted at the main window
opened its system menu. This is an automation limitation, not an established
product defect. A separate Qt-popup regression (`3aaddc9`) invokes Menu/Shift+F10,
uses Down/Return on the active popup, and verifies exactly one focused request
with the different selected batch preserved. Both cases pass offscreen and native.
The native activation and combined four-case run also printed the same recovered
`0x8001010D` diagnostic despite all assertions passing and raw exits 0; those runs
are qualified too. No cause attribution or silent exception/GC suppression.

Fresh dual-source chooser discovery is incomplete: this fixture presented no
ready transfer pairs, and the reviewer saved no new finance decisions to create
one. Automated resolver/chooser tests and inspected chooser screenshots cover
explicit alternatives separately; do not claim uncoached multi-source success.
Both real practice runs exited **0**, with empty application stderr. Read-only
corroboration retains two sources, one journal and two financial accounts, with
an empty foreign-key check (`final-fixture-check.json`).

A final scoped QTableWidget/QTreeWidget inventory found three more actual-line
surfaces: repeat-pair review and both account-binding-correction transaction
tables. `f53d2d4` adds exact, sort-stable actions to them, including all retained
repeat-group members and both relationship sides. Assignment revision/account/
section/value summary tables are excluded; no QTreeWidget exists. Independent
inspection finds no remaining actionable mapping issue. **73** adapter and
binding/repeat regressions pass (45 adapter checks plus 28 existing checks), raw
exit **0**. The final combined native four-case run covers sorted repeat/binding
targets plus Qt keyboard activation, all passing with raw exit **0**, subject to
the recovered native diagnostic above. There are **20** caller modules overall.
These final small adapters received native scripted checks, not another fresh
discovery pass; they change target wiring and preserve existing layout/workflows.

All implementation and focused gates are committed in logical hunks; hooks pass.
The previously reviewed schema-35 runtime-only helper is the handoff path; it
requires a stopped owner process and preserves exact database bytes/file identity
and launcher controls. No schema migration/reset is required.

## Activated runtime handoff

The owner confirmed **Closed** on November 29. Fresh host process inventory found
no owner process. The reviewed helper and its dependencies retained their exact
reviewed hashes. Read-only preparation then verified schema 35, all existing
runtime/control hashes, all 23 installed parser formats and unchanged inputs.

The explicitly authorized `--apply --confirmed-stopped` operation completed with
raw exit **0**, activating committed public runtime
`b5a3f3a230418b89e146264e60acaf57adb3d559`. All **408** installed runtime/control
files verify. Database bytes and file identity are exact; schema remains **35**.
The 946 retained sources, 2,725 journal entries, 46 accounts, two acquisitions and
four tangible value revisions remain unchanged. Originals, catalog, preferences,
settings and all three strict launcher controls remain unchanged. This runtime
also includes the previously pending annual-change/note/navigation follow-ups.

The previous manifest is retained under
`runtime-update-backups/asset-rates-20261129T205355Z-dbe64fd9/`. A separate read-only
postcheck verified every installed file digest, both original-navigation modules,
all three launcher-control digests against the previous manifest, and the database
digest against both pre/post handoff values. It passed with raw exit **0**. Logs:
`scratch/original-navigation-owner-runtime-{preparation,update}.log` and
`scratch/original-navigation-owner-runtime-postcheck.json`.

The updater did not open the normal app. The existing launcher is ready for the
owner to reopen; installed interactive behavior and owner acceptance are not
claimed from synthetic walkthroughs or file verification. No financial edits,
database migration/reset, parser changes, signing or publication occurred.

## Transaction-page preference and description highlighting follow-up

The owner reports an unnecessary choice between page 1 and the transaction page,
and requests direct transaction-page navigation plus description highlighting.
Investigation confirms that a row's date derivation can legitimately reference
statement header/balance lines as well as the transaction itself. The selected
location query flattened those supporting fields with actual row fragments, so
the chooser treated header support as another transaction location.

Concrete implementation plan, committed before follow-up source edits:

1. Evidence owns `core/v2_original_navigation.py` and its focused tests. Retain
   all source targets, but add an explicit primary locator per exact transaction
   row, preferring the first usable recorded row fragment in persisted order.
   Description field locations may refine only when they agree with the actual
   fragment; scalar/header provenance never outranks a valid transaction fragment.
   Component nodes retain their own identity/location. Preserve one snapshot,
   six selected-row SQL statements, bounds, historical references and zero BLOB
   reads/writes. Expose the same pure anchor selection to pre-import callers.
2. Desktop owns the shared manager/viewer and their UI tests. Within one exact
   row/source, open its primary directly, including a row that continues across
   pages; the complete original remains navigable. Do not choose the lowest page
   number. Different row identities, real group members and different sources
   remain explicit choices. The root owns small evidence/import preview adapters
   and their focused regressions, contracts and integration.
3. After reaching the recorded transaction page, try a full-description text
   match on that page. A unique match may be highlighted/revealed using Qt's
   PDF search geometry and labelled as a description match, without asserting
   that reviewed values were printed. Repeated/absent/unsearchable descriptions
   keep the recorded page and show a concise reason for no exact highlight.
   Whitespace/line-break equivalence is allowed; fuzzy/token matching, OCR and
   document-wide automatic page guessing are not. Manual Find remains available.
   Explicit user search/navigation or a newer target supersedes automatic work;
   stale search completions cannot move the page or restore an old highlight.
4. Independent review checks anchor provenance, ambiguous search/fallbacks and
   native lifetime. Focused synthetic regressions cover header page 1 versus
   transaction page, continuation/historical/component identities, repeated text,
   absent/scanned text, manual override, rapid target reuse and normal shutdown.
   Inspect the actual native result and obtain a fresh screenshot-based journey
   check. Commit logical hunks after their focused gates. No database/schema,
   parser, source evidence or financial changes are needed.

The agent design review agrees with direct transaction-fragment navigation and
page-constrained, qualified highlighting. The integrator adopts the owner's
simplification for continuation pages as well: use the first recorded transaction
fragment rather than prompting for different pages of the same exact row. Actual
row/source ambiguity still receives a choice. Runtime handoff remains subject to
the normal app being stopped, using the existing reviewed runtime-only updater.

Follow-up implementation is committed in `812219a` (primary SQL locator),
`85bfa6f` (direct row/source grouping and automatic PDF highlights), and `342af32`
(source-preview anchors/descriptions). All original location targets remain in
the projection. Selected-field/header support cannot replace a valid row fragment,
and an observation with only header support and no primary opens a qualified
full-document view. Different exact transactions/sources remain separate choices.
Source previews provide actual fragment anchors; truncated preview descriptions
are excluded from automatic highlighting.

Automatic PDF matching uses normalized whitespace and case-insensitive whole-word
edges for the full description. Both text uniqueness and one usable recorded-page
Qt search result are required. A separate GUI-owned page-search model supplies
Qt geometry without its document-wide background scan; its public timer-event
override stops only the delivered owned scan timer. Manual Find retains its own
normal model. No Qt private fields or manually inferred overlay coordinates.
Limits are 100 PDF pages, 200,000 selected-page characters and 1,024 description
characters, with visible fallback and manual Find retained. New targets, manual
Find and explicit page/scroll interaction cancel pending/active automatic work.
Generation checks surround text and geometry callbacks and prevent stale jumps.

Verification before fresh discovery:

- Core/navigation/persistence/Synchrony pilot: **104 passed**, raw exit **0**.
  A real converter regression retains header page 1 and transaction page 2, with
  page 2 primary throughout. Six SQL statements and zero BLOB reads/writes remain.
- Source-preview/adapters: **58 passed**, raw exit **0**; anchors and untruncated
  source descriptions are supplied without modifying evidence/import decisions.
- Desktop combined viewer/original/workspace suites: **128 passed**, raw exit
  **0**. Native description/target/timer checks: **16 passed**, raw exit **0**.
  Five repeated query/wait/clear/wait/requery cycles assert no timer warnings.
- Root integrated 11-module run: **189 passed in 57.52 seconds**, raw exit **0**;
  `scratch/original-description-integrated-gate.log`. Changed-file Ruff and hooks
  pass. No source edits remain under test during commits.
- Native actual-font visual inspection at 1050×700 and 1280×800 covers unique,
  wrapped and repeated-description states; script raw exit **0**, normal GC and
  invalidated native viewers. Artifacts:
  `.tmp/original-description-native-hckwtv3a/`. Root also inspected the unique state.
- Independent review finds no remaining actionable source/GUI integrity issue.
  Its resolver run passes 16 checks, exit **0**. A separate 12-cycle behavioral
  probe completes target/timer/manual/stale/fallback/invalidation assertions, but
  exits **1** at a deliberately strict no-Qt-message assertion: null-document
  detach produces existing QPdfSearchModel/QPdfLinkModel diagnostic types plus
  the new model's corresponding diagnostic. There are no timer/QBasicTimer
  warnings or established behavioral failures. This probe is qualified, not
  recorded as a clean pass; production logging/assertions/GC were not suppressed.

Fresh discovery is against pinned `342af3222f855a686cb93a7d956e973e5f038e26`
in the isolated public practice workspace, titled **ParseTrail Description
Highlight Practice**. This is a new reviewer without implementation/test/record
knowledge; results and runtime handoff will be recorded below. The owner profile
and installed runtime remain untouched by this follow-up at this stage.

Fresh discovery on that pin passes direct CAFE BREAKFAST page 2 / CAFE DINNER
page 5 opening without a location chooser, unique description highlights,
repeated reopening after manual navigation/Find, and preservation of the selected
transaction and one unsaved staged Food choice. No coaching was supplied; one
wrong turn used document-level Related actions before discovering the row menu.
Ambiguous/no-match cases were not naturally available in this fixture and remain
covered by separate scripted/visual checks. Minor existing table compression at
the small practice size is noted without a broader Review-layout change.
Screenshots/notes: `scratch/original-highlight-fresh-ui/observations.txt`.
The practice app closed normally, actual process exit **0**, empty stderr; only
the explicitly authorized unsaved synthetic staged set was discarded.

The reviewer also reproduced an existing manual Find failure twice: Enter on a
CAFE DINNER search reported 1 of 1 but showed page 4; Next match recovered page 5.
Screenshot `04-manual-find-first-result-wrong-page4.jpg` shows the wrong document
page, and the root inspected it. Bounded investigation established two actual
native-boundary defects with failing pre-fix regressions:

- Find Return propagated to the enclosing QDialog's default **Previous page**
  button. A spy records an unintended Previous click, explaining 5→4 and the
  earlier viewer's 2→1 observation. A small Find-specific QLineEdit subclass
  preserves normal returnPressed behavior and accepts Return/keypad Enter before
  propagation to the dialog.
- QPdfView painting can lazily request search results, whose countChanged signal
  directly triggered result navigation inside the paint callback. A real Qt
  painting-flag regression fails before the fix. A GUI-owned zero-delay timer now
  delivers the first manual result after native painting unwinds, guarded by the
  current query, search generation and navigation intent. Explicit Return also
  stops the old debounce timer; newer text/targets/navigation/close reject stale
  result delivery.

`4dbdd4d` commits that bounded shared-reader correction. The legacy manual-search
test now waits for the user-visible result status before asserting its page,
retaining the actual page assertion. Gates: **72** UI/legacy viewer checks,
**4** native manual regressions, and **45** root lifetime/original/actor/access
checks all pass, raw exits **0**. An exact public five-page PDF native probe
reaches page 5 and Page Text CAFE DINNER on the first Find, with zero Previous
clicks, normal GC, invalidated native objects and empty stderr. Root-readable
image: `.tmp/original-manual-find-page5.png`. Independent final review/probe also
passes (including keypad Enter, newer-target refusal and pending-close cleanup),
raw exit **0**, with no actionable finding. Hooks pass after normalizing test-file
line endings. No source code remains uncommitted.

The bounded informed Find recheck uses pinned
`4dbdd4d10576019095a66ecb0b4d809566c287e3`; it is distinct from fresh discovery.
The owner has explicitly confirmed **Closed—update when verification finishes**.
Fresh process checks and the reviewed runtime-only handoff follow that final
informed recheck; no further approval is required.

The informed recheck now passes the exact reported OS-input sequence on that pin:
Dinner opens directly at page 5 with its unique description highlighted, then
UIA spinner 3 → Find CAFE DINNER → Enter returns the **first** result to page 5,
1 of 1, with the correct highlighted PDF row. No Next match click is needed.
Page Text corroboration and normal practice shutdown are recorded below.

Page Text also corroborates page 5 / CAFE DINNER; screenshots `06` and `07` and
`fix-recheck.txt` in the fresh-evidence directory record the same exact reported
input sequence succeeding without Next match. This is an informed recheck, not
another uncoached discovery or owner acceptance. The practice process exits **0**
with empty stderr and no staged/financial edits in this run. Read-only public
fixture corroboration retains two sources, one seeded journal and two financial
accounts, with an empty foreign-key check.

### Activated follow-up runtime

After the owner's explicit closure confirmation, host process checks find no
owner process. The unchanged reviewed helper performs read-only preparation,
then the authorized runtime-only apply succeeds with raw exit **0**, activating
`1672b107c1a1593d60e195ae5162d6f43d63a56a`. All **408** runtime/control files verify,
including both original-navigation modules. Database bytes and file identity
are exact before/after, with schema still **35**. The owner's current 946 sources,
3,420 journal entries, 47 accounts, two acquisitions and four tangible value
revisions remain unchanged; this preserves the additional review work since the
earlier handoff. Originals, all 23 installed parser formats/catalog, preferences,
settings and the three existing launcher controls remain unchanged.

The previous manifest is retained under
`runtime-update-backups/asset-rates-20261129T213334Z-4f5d3843/`. Separate read-only
postchecking verifies every file digest, launcher controls against that previous
manifest, and database digest against both recorded pre/post values, raw exit
**0**. Logs: `scratch/original-highlight-owner-runtime-{preparation,update}.log`
and `scratch/original-highlight-owner-runtime-postcheck.json`. The updater does
not launch the normal app. The existing launcher is ready; no database migration,
reset, source reimport, financial edit, parser change, signing or publication.
Actual owner use/acceptance and other-platform behavior remain unclaimed.

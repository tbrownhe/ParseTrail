# Transaction navigation to original documents

Date: 2026-11-29. Scope: V2 source inspection and desktop interaction.
Status: implemented; focused and integrated source checks pass. Fresh native
discovery and runtime handoff are pending. Owner acceptance and release
authorization are not claimed.

## Outcome and authorization

The owner approves **See in original document** wherever a transaction line is
available, opening its recorded location in a separate window. PayPal/Venmo
statement retrieval is separate owner work; this task adds no parsers and reads
none of those private files. Prior annual-change/review-note fixes are committed
and verified, but their runtime-only handoff awaits owner app closure. Preserve
that work and combine a verified runtime handoff when appropriate; never close
the live app or discard its review choices silently.

Use public synthetic profiles/originals only. No finance edits, schema migration,
reset, routine source reparse, external upload, production signing or release.
Embedded verified originals remain authoritative; filesystem Originals are not a
new dependency. Commit this plan before implementation, then source hunks after
focused gates. Keep one writer per shared file; no specialist commits/recursion.

## Journey and observable criteria

- Row right-click → **See in original document**. Target the row under the pointer
  without changing a selected/staged batch. Menu/Shift+F10 targets the focused row.
  Show concise target context so this distinction is visible.
- One defensible target opens directly. Multiple sources/locations or real groups
  require an explicit labeled member/source choice. Do not pick a representative
  or collapse distinct transaction locations just because the document matches.
- Open a separate read-only modeless original with document/transaction context
  at the recorded PDF page or CSV record/cell. Preserve filters, scroll, choices
  and unsaved work. Reuse the same source within the profile session, retaining
  size/zoom/unlocked state; different documents can remain side by side.
- Missing/invalid location is explicit: show the full document with a qualification,
  not a claim that page 1 contains the transaction. Manual/no-source lines explain
  why no original exists. Corrections/reversals identify supporting originals
  without asserting adjusted dates/amounts were printed.
- PDF page targeting is required. Highlight regions only with proven usable
  coordinates; no description/amount/page guessing. CSV means records, including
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
Fresh uncoached interaction and final commits/handoff will be recorded here.

Implementation commits after focused gates: `55ef675` (selected SQL resolver/read
command), `7f09b14` (independent viewer/session and target lifecycle), `4bd89bc`
(17 transaction caller modules and adapters). Hooks pass; adapter test line endings
were normalized by the hook before the successful commit. Fresh practice runtime
is pinned to `4bd89bcd7a03d8102f0ddd14dbe87fbc9d346c78` rather than mutable source.

Limits: PDF page navigation does not infer highlight regions; XLSX has an explicit
unsupported-viewer notice; CSV bounds remain visible. macOS, other scaling and
owner acceptance remain untested. No owner/runtime changes for this task yet.

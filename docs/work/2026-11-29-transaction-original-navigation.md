# Transaction navigation to original documents

Date: 2026-11-29. Scope: V2 source inspection and desktop interaction.
Status: approved implementation; design/source inventory complete. Owner
acceptance and release authorization are not claimed.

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

Design/source review finds existing PDF initial-page support but no CSV initial
record API. Existing opener/viewer close with their origin and viewer is modal.
Report source deduplication loses multiple row locations per document. These are
implementation targets, not completed behavior. No owner/runtime changes yet.

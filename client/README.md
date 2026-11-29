# ParseTrail Client

The active client-development branch starts the fresh V2 workspace by default.
See [Application service boundaries](#application-service-boundaries) for its
current local workflow and [Getting started](../docs/client-v2-getting-started.md)
for the import, account assignment, review and spending journey. Published 1.x plugin/model/archive behavior below remains
reference for the independently retained application; V2 scope/deferrals and
release gates belong to [ROADMAP](../ROADMAP.md).

ParseTrail is a Windows and macOS desktop application that parses financial
statements, stores financial data in a local SQLite database, and talks to the
FastAPI backend for authenticated plugin distribution, application updates, and
optional encrypted statement submission.

Current development and native release acceptance target Windows x64 and Intel
macOS (x86_64). The owner has an Intel Mac; Apple Silicon (arm64) development,
packaging, and acceptance are deferred until test hardware is available. The
lock's arm64 resolution does not establish native support. Client 1.4 uses the
explicit `windows-x86_64` and `macos-x86_64` release targets. Its version-2 signed
installer contract requires a one-time manual upgrade from 1.3; see the
[target contract and transition](../docs/client-release-contract.md).

## Requirements

uv provisions the exact Python patch release declared in `.python-version` and
installs the locked project environment. Installer creation uses native tools;
Intel Mac source builds also need the toolchain in
[Intel Mac release gates](#intel-mac-release-gates).

- Python 3.13.15 (provisioned by uv; do not substitute another patch release)
- PySide6 Essentials 6.11.2 / Qt 6.11.2
- Windows 10 1809 or newer, or macOS 13 or newer
- [uv](https://docs.astral.sh/uv/)
- [NSIS](https://nsis.sourceforge.io/Main_Page) for Windows installers
- [create-dmg](https://github.com/create-dmg/create-dmg) for macOS installers

PySide6 replaced PyQt5 because ParseTrail is MIT-licensed while the freely
downloadable PyQt bindings are GPL-licensed. Desktop packages include the
PySide/Qt third-party notice and LGPLv3 text. Keep Qt libraries dynamically
replaceable when changing the packaging layout.

### Windows development environment

```powershell
cd client
uv sync --extra dev --frozen
```

### macOS development environment

```bash
cd client
uv sync --extra dev --frozen
```

## Run and test

Run the normal UI:

```bash
uv run --frozen python src/parsetrail/main.py
```

Run the automated suite:

```bash
uv run --frozen pytest
```

For the V2 import-to-reviewed-spending journey, run from the repository root:

```powershell
uv run --project client --extra dev --no-env-file --frozen python -m pytest client/tests/test_v2_qt_journey.py client/tests/test_v2_qt_category_navigation.py -p no:cacheprovider -q
```

This uses pytest-qt with PySide6, disposable profiles and synthetic source bytes.
Journey actions use widget mouse/keyboard events and real review confirmations.
Each of the four cases in `test_v2_qt_journey.py` runs its unchanged scenario in
a fresh Python process, with isolated settings and a bounded timeout. Child
failure, native crash or timeout fails the parent test; no retries or GC
suppression are used. A native heap failure during accumulated UI activity was
localized to the application-wide opening-focus path. V2 task windows now own
their focus filters; shared styled surfaces and explicit task constructors
register their own root. Do not restore a QApplication-wide event filter or
global widget discovery for this behavior. The unchanged diagnostic and both
Windows journey modes pass after the scope change; this bounded verification
does not establish universal long-session stability. Later reduction also found
GUI teardown on worker threads in saved native stacks; GUI-thread lifetime
correctness remains open, so treat the focus change as a mitigation. See the
[native investigation](../docs/work/2026-11-07-v2-core-desktop-journey.md#native-heap-capture-and-window-owned-opening-focus).
The deliberate [minimum crash diagnostic](../devtools/qt_heap_crash/README.md) is
preserved separately and excluded from normal discovery.

One-shot evidence previews, report drilldowns and original viewers now schedule
native deletion in their GUI event loop. Reusable import queues and embedded
reviews keep their own completion/cancellation lifecycle. Review/preview
back-references use weak references, and profile/inventory jobs release captured
operations, results and error tracebacks on the GUI thread after completion.
These lifetime safeguards do not establish that the historical heap fault is
eliminated; bounded verification and remaining limits are recorded in the
[lifetime cleanup](../docs/work/2026-11-07-v2-core-desktop-journey.md#november-14-gui-lifetime-cleanup).

PDF status/password UI handlers use queued connections: Qt/PDFium can reread
Windows thread-local error state after emitting those signals inside `load()`;
synchronous widget/focus work can overwrite it. Keep UI delivery outside that
native load stack and reject stale status/password notifications after retries
or closure. The [PDF-load diagnosis](../docs/work/2026-11-07-v2-core-desktop-journey.md#november-14-pdf-load-fail-fast-diagnosis-and-correction)
records the native fail-fast, causal controls and passing combined sequence.

The default run uses offscreen Qt. For actual platform rendering and retained
screenshots/runtime metadata:

```powershell
uv run --project client --extra dev --no-env-file --frozen python -m pytest client/tests/test_v2_qt_journey.py client/tests/test_v2_qt_category_navigation.py --journey-native --journey-artifacts scratch/qt-journey-review -p no:cacheprovider -q
```

Each test creates a unique artifact directory, leaving earlier captures available.
Custom artifact output is restricted to the repository's ignored `scratch/` tree.
Inspect the screenshots for readability, clipping, confirmation meaning and report
scope at the recorded window sizes. Qt software events and rendered screenshots
verify application behavior; human discovery, assistive technology, native file
pickers and installed operating-system integration require separate checks.

Exercise source plugins against local statement fixtures:

```bash
uv run --frozen python src/parsetrail/run_plugins_locally.py
```

The parser-development launcher explicitly enables unsigned local plugins and
logs that mode. The normal application has no unsigned mode.

## Local database and exact financial values

Client 1.3 stores monetary values as integer minor units with an explicit
currency code. Parser and application code use `Decimal`; conversion to float
occurs only at chart presentation boundaries. USD (two minor-unit digits) is the
only admitted currency today, so an unsupported currency fails explicitly
instead of being silently treated as dollars. Calendar-only statement and
transaction dates have no invented time zone. Generated import timestamps are
aware UTC values.

Transactions and statements have many-to-many membership. Overlapping CSV/XLSX
exports can therefore share one canonical transaction while both statements
retain their full row counts. Transaction identity uses a versioned,
length-framed SHA-256 fingerprint. New statement files use SHA-256 content
digests; migrated MD5 content digests remain only for duplicate-file
compatibility.

Database upgrades run against a same-directory shadow copy. ParseTrail validates
SQLite integrity, foreign keys, and the Alembic revision before atomically
replacing the original, and creates a collision-safe `.dbb` recovery copy first.
This precise-schema migration is intentionally not downgradable in place. To
recover, close ParseTrail, preserve the failed database for diagnosis, copy the
newest pre-migration `.dbb` beside it, and give the recovery copy the configured
`.db` filename.

Run a read-only, redacted preflight without printing account numbers,
descriptions, filenames, or balances:

```powershell
uv run --frozen python scripts/audit_client_database.py C:\path\to\client.db
```

## Offline startup and update checks

Parsing, categorization, clustering, and SQLite storage use bundled resources
and do not download package data. Description matching uses corpus-free NLTK
tokenization and ParseTrail's versioned English stop-word set. NLP dependencies
load only when matching is requested. Desktop build hooks exclude ambient user
corpora and override NLTK's eager freezer runtime hook; packaged smoke checks
must perform a successful match, rather than silently accepting exact fallback.

By default, ParseTrail schedules a client/plugin update check three seconds
after the window is initialized. It never delays construction or first paint,
and a network failure does not prevent local use. Disable **Check for Client and
Plugin Updates After Startup** in Preferences for a completely network-silent
launch; manual update checks and optional statement submission remain available.

Application logging uses the saved `log_file` path when the app starts, including
custom locations inside the staging profile. Restart after changing that path in
Preferences. The default is `logs/parsetrail.log` inside the active profile.

An empty profile still needs a signed parser catalog before its first import,
and automatic categorization needs a locally trained model. Installed plugins
and models remain usable offline. A bundled starter catalog is a proposal in
[the client review](../docs/client-development-review.md), not a current package
feature.

The [offline acceptance guide](../docs/client-offline-acceptance.md) documents the
automated real-entry-point probes and the installed-app walkthrough. From
`client/`, run `uv run --no-env-file --no-sync python src/parsetrail/main.py
--offline-session-smoke-test fresh`, then repeat with `cached` and
`network-failure`. Each diagnostic owns a temporary profile, denies real network
access, drives the V2 chooser/workspace and reports its checks as JSON. It verifies
local signed fixture catalog/import/retry, explicit review, reports and recovery;
all three modes require zero network attempts. Both native builders
run all three modes against the frozen executable before packaging/signing.

## Imports and recovery

Current V2 development keeps immutable embedded originals authoritative and adds
managed filesystem originals under its [single-store contract](../docs/client-v2-unified-store.md).
**Import files…** selects several PDF/CSV files; **Import folder…** includes
subfolders by default with an explicit shallow option. On Windows, successful
imports commit first, publish and verify a readable institution/year file in
`Originals`, then remove intake. Exact-byte duplicates are removed only after
the retained copy is verified. Failed/skipped inputs stay untouched. A saved
document with unfinished filing remains saved and reports the intake path and
idempotent retry route. No `FAIL` or `DUPLICATE` directory is created.

Any `Originals` folder can be imported. An old tree can drain into a different
workspace; importing the current canonical file retains it in place. Embedded
viewing, recovery and backups do not depend on this secondary folder. Filing
settings live beside the profile in `.import-settings.json`, outside financial
preferences/receipts; no archive links or cleanup journal are stored in SQLite.
Watching folders is deferred. Safe managed filing is currently Windows-only;
other platforms retain intake with an explicit unsupported/pending outcome.

The following archive/move choices describe the separately retained published 1.x:

One-off imports offer copy-to-archive, move-to-archive, and leave-in-place choices
before changing the original. The default retains the selected original and
creates a managed archive copy. Files placed in the managed import folder keep
the move-to-archive contract; managed failures and duplicates use `FAIL` and
`DUPLICATE` respectively.

`StatementImportService` commits statement rows, canonical transactions, and
statement membership before applying the source-file action. A failure to archive
after commit reports a recoverable pending archive. Keep the source in place and
retry: the committed file digest and canonical archive name let the retry finish
the archive without inserting the financial data again. Startup detects pending
archives in the managed import folder and directs the user to Import All
Statements. Recovery appears separately from duplicates in the import summary.

One physical multi-account statement has one file identity and canonical archive
but one `Statements` row per account. Overlapping statements reuse canonical
transactions and retain their own membership/row counts. Duplicate handling is
performed before inserting conflicting rows and is checked at flush time; a
fingerprint matching different canonical fields fails explicitly.

Tests inject failures around persistence and archive boundaries. The
[import acceptance sandbox](../devtools/import_acceptance/README.md) rehearses
overlap, multi-account import, cancellation, and failed-archive recovery on a
disposable copy of an authorized client database.

## First run and database backups

Help > Getting Started reopens the first-run guide. It explains local storage,
installed institution support, plugin installation, explicit contributions,
backups, and server-visible metadata. Parser errors distinguish unsupported
formats, missing/ambiguous matches, changed layouts, incompatible output, and
failed safety checks without including extracted statement contents.

File > Back Up Database uses SQLite's online backup API for a consistent copy.
File > Test Database Backup restores into a disposable database and checks
integrity and relationships. File > Restore Database writes to a new path and
preserves the active database. File > Database Location and Privacy shows the
database and managed statement locations. These backups are local plaintext and
exclude statement archives; back up the managed folders separately.

## Application service boundaries

Ordinary startup opens the fresh V2 New/Open/Restore chooser; `--v2` is optional.
It does not initialize the retained 1.x application. Cancellation writes no
profile/catalog/preferences and no last profile opens
automatically. `--profile <new.db> --catalog-cache <directory>` remains available
for automation; `--create-profile` deliberately creates that new profile.
Optional `--preferences <file>` provides a separate preferences path. Development
writes use disposable profiles, never the owner's daily profile.

V2 uses the [single authoritative store](../docs/client-v2-unified-store.md) and
[ledger contract](../docs/client-ledger-contract.md). It already supports narrow
reviewed posting/correction, transfer/opening/source review, common reports and
profile recovery. Imported evidence, interpretations, allocations, reconciliation
and coverage remain separate. V2 source imports use the finite
[signed parser catalog](../docs/client-v2-parsing.md), not the 1.x bytecode loader.
These implemented slices do not establish 2.0 release readiness.

Fresh format 34 stores complete typed SQL extractions with compact integer keys,
one embedded original-byte copy, durable unposted candidates,
normalized posted journals and an indexed journal date/key projection.
Import/open/audit/recovery verifies retained objects; ordinary browsing and
financial preflight query SQL without rebuilding evidence. One service thread
owns each open profile connection and revisions.
Startup admits it once with cancellable progress and hands it to the window.
Hidden views preserve choices and refresh on activation. Confirmed actions enter
the service queue immediately and survive view destruction or shutdown.
Format 34 is the forward Alembic baseline. Small changes migrate current work;
difficult restructuring/reset requires explicit owner authorization. Earlier
pre-baseline databases are refused; their accounts/history are not transferred.

The V2 workspace uses Documents, Accounts, Review, Transfers, Budget and Reports navigation.
Documents are searchable by saved account/source labels and qualified dates;
their primary action opens the relevant account confirmation or activity review.
New or ambiguous account suggestions require confirmation. Full source
identifiers, date provenance and overlap details remain available in Statement options.
No presentation mode changes matching preferences or accounting decisions.

During account assignment, a resizable original pane appears before choosing an
account. **Show original during import** controls this default; the pane can be
hidden or opened separately without losing drafts. Narrow windows stack the
scrollable form and PDF; wider/maximized windows place them side by side. Window
size, maximized state and splitter proportions are remembered within the explicit
workspace configuration directory. Unattended matched imports do not open it. **Import workers** chooses an
initial CPU/memory budget capped at eight, or an explicit limit of one through eight.
Import preferences also appear in Settings: abbreviated-number matching is opt-in;
**Import previews** defaults to **Only when attention is needed**, which skips the
preview for routine, uniquely matched existing accounts. New/ambiguous accounts,
explicit financial defects and changed inputs still pause for review. These settings
apply to subsequent files. A short Getting started guide before the first import
offers editable automatic loan-payment and statement-value settings. Both start
enabled for unconfigured preferences; saved choices remain unchanged. Eligible
automation may post principal/interest or record closing values after import.
Ordinary transactions and loan origination still need Review. Estimated posting
dates require separate permission. Replay the guide from Help → Getting started;
saving choices never processes documents already imported.
Estimated dates, unclassified content and unavailable balance checks are informational;
demonstrated financial defects require review with specific reasons and source detail. A known account can
skip account setup while still showing a necessary content preview. Institution and
product are locked for newly created PDF-import accounts; the nickname stays editable.

Review opens **Pending transactions** across the profile. Search descriptions,
filter by account/status/date/kind, and sort exact dates/amounts without loading
each statement. **Outlays & reductions** and **Receipts & credits** separate
compatible choices; **Needs attention** collects blocked rows with their recovery
actions. The tabs share one staged set. **Descriptions** offers **Ungrouped**,
**Exact matches** (case and repeated whitespace ignored), and **Similar descriptions**.
The selected view and matching strength are remembered locally as presentation
settings, separately from financial authorization preferences. Similar mode
suggests wording groups using offline tokenization, TF-IDF and cosine DBSCAN,
followed by deterministic coherence checks. **Matching options** offers Stricter,
Standard and Broader; Standard starts from the v1 verification defaults (distance
0.3, two transactions, no amount feature). Expand groups to inspect original rows;
**Group details** shows description variants and the matching explanation. Grouping
does not certify payees, assign categories or create future-import rules.
Search and sort only change what is shown. Account/date/kind/state/queue or matching
strength changes may recalculate groups. Header selection includes only shown rows;
Ctrl-click or **Deselect transaction** excludes an exception. A new result retains
only explicitly selected IDs still shown and preserves the staged set. Similar
groups separate incompatible review states and retain a permitted action common
to every member. Every source row remains available, including singletons.
Calculation runs in a separate cancellable worker over loaded description facts;
it never rereads PDFs or evidence objects. Resource limits or unavailable matching
show an explicit exact-match fallback. Cancel, retry and scope changes preserve
staged choices. No financial schema, duplicate determination or transfer matching
is changed by the description view.
Group amounts are exact signed source totals with an explicit total qualifier;
they do not represent posted spending.
Choose compatible rows across documents, set Type/Category, **Stage selected**,
then **Review set** for one explicit atomic confirmation. Hidden staged rows stay
in the visible set count; changing filters does not alter captured choices. The
whole review set is limited to 2,000 rows and retains each row's own source/date.
Original document and **Statement review** open evidence or specialist/correction
actions for a selected row while preserving the global set and filters. Blocked
dates and unsupported activity retain their explicit recovery requirements.
Possible repeats use same-day matching. **Review possible repeats** supports
multiple/all-shown selection, one decision and reason, an exact preview and one
atomic save. Equal daily purchases on different dates do not trigger that rule.
Pale blue marks selection, green marks staged or valid choices, and red marks
required input or pending repeat review; text also identifies each state.
After a confirmed posting, its exact rows leave the pending table immediately
while the remaining queue is refreshed; stale reads cannot reintroduce them.

The **Statement review** tab embeds a document's supported cash/card/register
activity and retains individual dates, specialist decisions and repair/history.
Search, status filters and exact sorting keep that document's task visible.
All new ordinary reviews use Stage selected → Review staged → Confirm and post;
there is no competing immediate-post action. Text and row cues distinguish staged
unsaved proposals from not-staged and reviewed rows, while blockers stay visible.
Review set options removes selected proposals or clears the set; later form edits require
restaging to update them. Ctrl/Shift selects multiple ordinary rows for a shared purpose,
category and note, with a visible selection count. Staging validates the whole
selection and preserves prior staged work on refusal. A successful Stage captures
the shared reason for the whole set, including filtered-out rows; later unstaged
edits do not change it. The Review set reason persists across selection and is
independent of the selected saved row's correction reason.
It starts with **Initial Review**, which can be edited and is retained until the
set is posted or discarded. The prefilled text alone is not an unsaved draft.
Explicitly staged ordinary rows share that captured batch reason and
receive one exact preview and atomic confirmation; each row retains its own
date and allowed purpose/category. Corrections remain individual or whole-event
operations. Already-consumed rows show their owning reviewed workflow rather
than requesting another ordinary posting. Related actions exposes transfers,
loan components, fees, account reassignment and evidence checks.

Choose **Transfer / card repayment** and stage it in the same review set to post
the evidenced source side against unresolved clearing. Matching is a separate task
in **Transfers**, available when the other statement arrives. Two posted sides link
without another journal; explicitly selecting an unposted counterpart adds only that
side. Proposals distinguish reviewed transfers from manual unreviewed alternatives.
Source dates and their assumptions remain visible. Corrections require fresh reasons.
Transfers prepares all eligible unresolved activity on entry, with **Ready matches**,
**Conflicts**, **Missing or blocked** and **History** views. Compatible ready pairs
start included; inspect or exclude any, add explicitly reviewed conflict choices,
then **Review prepared matches** and confirm the complete compatible set once.
Preparation itself saves nothing. The preview distinguishes links between posted
sides from any newly posted counterpart. Missing evidence, uncertain alternatives,
withdrawn/stale designations and date restrictions never become automatic matches.
The prepared payload keeps all posted history and every competing edge; raw rows
without a possible counterpart remain in Review. Source inspection returns to
the same prepared view and selections. Matching changes the current status label
without rewriting the original journal's description or dates.
Supported loan statements instead show payment total, principal and interest with
an explicit loan-payment action. Bank evidence is optional: principal and printed
interest can post while the gross payment waits in Transfers. A zero-value fee can
be reviewed and categorized without a journal or budget effect. Stage is disabled
when the selected staged choices and shared reason are unchanged.
The loan statement landing loads source facts and saved history in one verified
read. It prepares bank/funding candidates when financial review is requested;
pending preparation does not mean the bank evidence is absent.

Amount Financed opens **Review loan origination**, separately from repayment.
The destination may remain unestablished, refer to a financial account awaiting its
receipt, or allocate exact financing to a tangible asset. Estimated value is separate
and never supplies an inferred downpayment. After batch import, **Review loan setup**
opens outstanding Capital origination and Wells funding decisions grouped by account,
including blocked explanations. Reopen this queue with Review → Loan setup. A Wells
position-only statement waits for an equal dated bank receipt to establish the
accounting date; legal origination remains unknown. Setup is always explicitly reviewed.

Ordinary review at statement and whole-profile scope supports **Asset purchase**
with an existing or staged new tangible destination. The confirmation set shows
the complete cost and budget effect; cancelling creates no new asset. **Asset
purchase return** selects the original acquisition for an exact full return.
Split purchases, partial returns and sales remain unsupported. Expense-to-asset
correction is atomic. Recorded purchase cost/history, original documents and
independent dated estimates are available from tangible assets. Returns require
explicit estimate review rather than silently retaining a returned holding's value.
Budget uses a separate **Asset purchases** group/target, included in budget usage
and excluded from expense totals; financing and repayments add no second cost.
New assets can also stage an optional independent dated value and annual change
before confirmation. **Value / annual change…** reopens a draft without changing
its ID; accepted edits update its staged references explicitly. Confirmation shows
the initial estimate once per asset, and cancellation saves neither account nor
value. For saved assets, the same action or Accounts → **Tangible assets…** shows
the saved rate. **Edit saved value / annual change…** loads the actual original
date/value/rate/note for deliberate revision. Blank rate means unknown, zero flat,
negative decline and positive growth; these estimates create no depreciation
expense and never replace recorded purchase cost.
Accounts exposes **Value / annual change…** directly for a selected tangible asset.
The generic Dated values tab describes statement/manual observations separately
and offers the tangible estimate editor without claiming those observations are
the holding's estimated value. Report handoffs retain their explicit as-of date.

The Accounts menu exports and imports **account setup** as versioned JSON. Restore it
before importing documents to reuse account names, institution/product/scope and
matching identities without restoring any documents, transactions or authorizations.
The preview masks account numbers, shows conflicts and leaves identical accounts
unchanged; explicit conflict skipping preserves the remaining accounts. Treat the
JSON as private because it includes full account numbers. Schema 35 adds this
metadata and acquisition support through an additive migration from baseline 34.

First-review row selections default their editable note to **Initial Review**.
Deliberately clearing a note keeps it blank, pale red and visibly blocks staging;
nonblank notes are pale green. Stage availability guidance identifies missing
choices/notes or other blocks beside the action. Corrections still require a new
explicit reason, and filtering/queue restoration preserves authored note drafts.

Ordinary corrections show the active **Saved review note** as read-only context
and an initially empty **Reason for correction**. An unchanged saved selection
does not count as an unsaved draft or enable correction/withdrawal. Actual category
or supported card-date corrections require a newly entered reason; withdrawal
also requires explicit input and confirmation. Cancelling keeps the draft;
successful save refreshes the active saved context and clears the editable reason.
Drafts stay with their row and active entry, so a replaced entry cannot inherit
an older correction draft. Original evidence and prior journal history remain.

Accounts leads with routine management and optional balances/history. Budget and
Reports share one embedded report instance. Budget editing opens the selected
category/month; document handoffs seed spending dates and budget month, identifying
the month shown for multi-month activity. Ordinary navigation retains the chosen
month/dates and last non-budget report tab. Source correction returns to its exact
Budget/Reports origin. Entry drill-down leads with account/date/effect/reason;
full posting lines and identifiers remain available under details. Context persists when moving
between pages. Empty selected periods are distinguished from a complete zero-
activity claim. Statement-format setup explains the signed local package needed
before imports; signature verification is unchanged.

Ordinary and specialized reads/previews use worker-owned snapshots with loading,
retry and superseded-result guards. Confirmed review writes and backup/restore/
export/recovery jobs retain ownership through their real outcome. Independent
backup restore does not require a healthy current profile. Live-data and release
activation remain separately authorized actions.

Review account selectors include New account. The shared account form suggests
the selected document section's identity and scope, with institution/kind from
its exact verified catalog context when available. Account details are editable;
parser-known institution and printed document identity appear read-only.
Institution is selected from managed names, with an explicit unidentified choice;
users never type internal institution codes. Institution identity does not imply
support for every document from that institution. Unknown permits manual account
assignment and review, but never automatic institution-based matching.
Masked identifiers remain visible while unknown full numbers stay blank. Saving
selects the new account without assigning the document or posting transactions;
confirm the existing Use this account or Assign action separately.
The form also shows the selected document's dates, printed endpoint values,
tracking scope and source page. **View original document** opens the built-in
reader while preserving unsaved form edits. Missing product names remain unknown;
default account names use institution plus the last four visible digits rather
than a full account number. Existing account names and matching identities do
not change.

PDF/CSV imports validate installed signed formats, then ask for compatible existing
accounts or Create a new account for every complete source-account group. Matching
CSV headers never select an account. Creation keeps provisional nickname,
institution and managed product choices; product supplies accounting class and
supported tracking scope. Reliable identified context prepopulates what it knows.
CSV headers must match a declared structure exactly; institution/product choices
narrow compatible declarations automatically. Review import shows a read-only
preview. Unresolved format conflicts refuse rather than asking users to assign
columns. Conflicting account-group structures refuse before assignment. Import
and assign atomically saves originals/evidence, referenced new
accounts and assignments, with no journal/opening entry. Back keeps applicable
choices; Skip/Cancel discards unsaved drafts and retains completed batch files.
Source/catalog/account drift requires fresh confirmation, including changes during
final parsing. Exact-source retries retain their saved interpretation/assignments.
PDF keeps unique signed routing. XLSX remains excluded
from workspace imports. See the [parsing contract](../docs/client-v2-parsing.md).

Documents also offers **Assign document accounts** across all saved unassigned
sections. It reuses exact prior document-account associations and groups repeated
statements, raises a prefilled account form for unmatched groups, and stages new
accounts until the final summary's Apply action. Ambiguous or unsupported groups
remain explicit choices or individual review. Cancel before Apply saves nothing;
assignments never post transactions. Closing with edited choices or staged
accounts asks whether to discard them; **Keep working** is the default.

For exports without a printed account, saved individual row assignments already
associate the document with those accounts. Documents shows the assignment basis
and whether all rows have accounts; activity allocation remains a separate step.
You can reopen **Review row account assignments** without making a whole-file
assertion. Search includes every associated account. Returning to a document or
batch window refreshes changed profile data, including changes from another
window. Row selection and account choices use a cached review snapshot; saving
still checks current accounting/history protections.

**Review transfers** loads matches in the background and coalesces date-gap edits.
Its default **Plan transfers** page prepares the complete selected date window.
Ready pairs have no other candidate on either leg in that window; only pairs
without estimated dates are initially included. Suggested pairs use the best
overall date fit within a conflicting group and start unchecked. Dates alone do
not prove a transfer. Equally ranked alternatives, estimated-date conflicts and
groups too large to rank remain available for manual review in **All matches**.
Select the pairs to include, inspect both sources and review the exact batch
before one **Confirm and post** action. Planning and selection never post money;
best-guess posting-date permission remains a separate choice.

For a **Needs review** pair, choose **Review this pair manually** to compare the
same group's alternatives and both source descriptions, then explicitly confirm
one pair. A tie is never included automatically. **All matches** remains available.
In **Confirmed events**, select an active match and enter the visibly required
correction reason to enable withdrawal. Withdrawal retains the original entries,
adds inverses at their original dates and returns both movements for matching.
Replacement additionally requires loading alternatives and choosing a different
eligible pair. Earlier manual and later planner matches use the same correction
workflow; saved history does not need to be reset.

**Review pairs with no other matches** shows a final list of pairs that have no
competing match on either side in the current date window and reviewed context.
The list includes both accounts, source dates and their qualifications. Explicit
confirmation posts the whole batch atomically; ambiguity remains for individual
review. Equal amounts and nearby dates alone do not establish a transfer.

In a loan register, a printed payment offers **Review this repayment** to find its
paying-account counterpart. This navigates to whole-liability repayment review;
it creates no category entry or principal/interest split. Other credits retain
explicit refund/income choices. **Manage categories** beside the selector supports
interest and other category-based entries while retaining the selected row,
purpose, date and reason. A completed repayment shows **Reviewed elsewhere** and
opens its related history instead of asking for another category.

**Open original** in Documents, account review, batch assignment or evidence
preview opens verified database-retained PDF/CSV bytes in a built-in, memory-only
reader. PDF scrolls continuously with page gaps and supports page navigation,
fit/zoom, search and selectable page text;
CSV keeps original strings in a read-only table. No source temporary file or
external application is required. **Save selected source original** remains
available for a deliberate permanent copy. See the
[local preview lifecycle](../docs/privacy-and-data-flow.md#v2-retained-original-preview).

Right-click a transaction and choose **See in original document** (or use the
keyboard Menu key / Shift+F10) to inspect its retained PDF page or CSV record in
a separate window. The clicked row is inspected without changing the selected
or staged batch. The transaction's recorded row location opens directly;
supporting header/date locations do not add a page-choice prompt. Groups and
entries supported by different transactions or sources offer an explicit choice.
The window stays usable while its originating dialog is
open and after that dialog closes. Reopening the same document reuses its window;
up to four documents can remain open within a profile session.

CSV record numbers include the header and respect quoted multiline records.
Missing locations show a qualified whole-document view; entries without retained
source links explain why navigation is unavailable. Supporting originals for
corrections and derived entries remain distinct from their reviewed amounts.
PDF navigation targets the recorded transaction page and highlights a unique
full-description match there when searchable text and Qt geometry are available.
Repeated or missing descriptions keep that page with a clear qualification.
Manual navigation or Find takes over from automatic highlighting. Unsupported
formats receive an explicit notice. Profile changes close these source windows.

Document inventories and selected report tabs load through background read-only
connections. Loading/error states replace outdated results, and superseded
profile/date requests cannot publish totals. Account positions defaults to a
compact asset/liability and tracking-scope view; report/evidence details and
selected-account history can be expanded. Refresh rereads the profile; retained
tab results describe their read snapshot rather than a live bank balance.

The [cutover contract](../docs/client-v2-cutover.md) requires a clean profile and
new authored decisions, with no 1.x updater or category carry-forward. The
[legacy kernel](../docs/client-ledger-kernel.md), [recovery tool](../devtools/recovery/README.md),
[shadow conversion](../devtools/ledger_audit/SHADOW.md) and
[rebuild experiment](../devtools/ledger_audit/REBUILD.md) retain historical
development evidence; their separate stores are not another V2 runtime.

Read [ROADMAP](../ROADMAP.md) for remaining scope/gates and [TODO](../TODO.md) for
selected work. Plans, commands/results and acceptance belong in
[packet records](../docs/work/README.md), while the service table below describes
the ordinary 1.x services. Keep runtime-specific claims explicit.

### Statement coverage and freshness

`CoverageService` reads immutable per-account statement evidence, including
accounts with no statements. Inclusive date ranges merge only when overlapping
or adjacent; missing days remain explicit. A manual transaction or a balance
observation does not establish statement coverage. Statement IDs and import
timestamps remain attached to the snapshot for later explanations.

Freshness reports the latest covered date and its age against an explicit
reference date, separately from the most recent import timestamp. Importing old
history today does not make that history current. The latest covered date does
not imply earlier gaps are filled. Empty history has unknown freshness, not zero
spending, and no arbitrary stale/fresh threshold is imposed by this service.

Monthly comparisons require full coverage of both closed calendar months across
every explicitly selected account. Month-over-month uses adjacent months;
year-over-year uses the same month in the prior year, including leap-year month
lengths. The current calendar month is excluded. Missing accounts are an error;
selected accounts without statements prevent a complete comparison. The service
returns no comparison if the evidence is insufficient. Reference dates constrain
calendar periods; they do not reconstruct which imports existed at a past time.

The existing Completeness Grid uses the same interval merger through a display
adapter, retaining its date filter, three-month padding, and datetime painter.
Analytics use the full-history snapshot, not that filtered display. Coverage
means the dates declared by imported statements; it does not independently prove
that an institution's export included every transaction. This service adds no
schema, dependency, or financial-data mutation.

### Recurring analysis

Recurring analysis groups descriptions locally and optionally filters by mean
interval and amount dispersion. Dispersion is sample standard deviation divided
by the absolute mean: 10% in Identify Recurring equals a ratio of 0.1 in
Transaction Review. Equivalent debit and credit series receive equivalent amount
decisions. The comparison preserves exact money, including at the threshold;
optional numeric clustering features do not replace the stored amounts.

Amount filtering excludes singleton, nonfinite, zero-valued, and mixed-sign
groups, including purchases mixed with refunds. An infinite dispersion limit
removes the size-of-variation restriction, not those evidence requirements.
Descriptions with no usable tokens and noise-only results return a normal
no-match state. Failed/empty analysis clears the previous exportable result.

These are descriptive clusters, not confirmed bill schedules or forecasts.
Both Identify Recurring and Transaction Review run recurring analysis in a
background worker. Range queries open/close their database sessions in that
worker; review analysis uses a snapshot of scalar values and leaves editable
records on the GUI thread. Results are applied only after the worker exits.

Cancel Analysis discards the current result, including one queued for display.
Cancellation is checked during preprocessing, between calculation stages, and
between filter groups; an individual SQLite or scientific-library call may need
to finish first. While canceling, the UI remains responsive and explains the
wait. Closing a window (including Escape/Close in Identify Recurring) requests
cancellation and defers closing until the worker exits. Main-window close also
waits asynchronously for child analyses. Direct programmatic application quit
cancels and joins outstanding workers before Qt destroys their owners.

Inputs that can invalidate a running analysis are disabled until it settles.
Refreshing review rows programmatically cancels the old snapshot; old cluster
results cannot be applied to the replacement rows. The
[local-analysis acceptance launcher](../devtools/recurring_acceptance/README.md) exercises
both real windows with synthetic data or a disposable snapshot of an explicitly
selected database. C1 was accepted by the owner on Windows. Routine feature
acceptance uses Windows; targeted Intel checks remain appropriate for dependency,
packaging, OS-integration changes, or concrete compatibility concerns.

Both model-training actions also run database reads and fitting in a cancellable
worker with its own read session. Test training returns evaluation data; its
confusion-matrix window opens on the GUI thread. Deployment training serializes
and reloads a temporary candidate beside the chosen model, then atomically
replaces the destination only after the GUI accepts successful completion.
Cancellation, fitting/serialization/validation failures, and failed replacement
preserve the previous model. Cancel also discards a completed candidate awaiting
GUI delivery. An in-progress library call must finish before cancellation or
closing settles; the progress window remains responsive during that wait.

The default model preference changes only after a successful save. A preference
write failure is reported separately: the valid model file remains saved and the
previous selection is retained. Training still uses verified categorized rows,
the existing classifier, and the existing model bundle format; no dependency or
schema change is needed. The acceptance launcher supports synthetic training,
including a partial-write failure, without touching the owner's model or profile.

### Service ownership

GUI modules delegate database queries and mutations to headless services. Preserve
the characterization tests and explicit transaction owner when extending a flow:

| Service | Responsibility |
| --- | --- |
| `StatementImportService` | Parse/import persistence, deduplication, statement membership, and archive recovery; `StatementImportController` supplies Qt decisions/progress. |
| `CategoryService` | Category queries, atomic add/update/rename/merge, and archived-category behavior. |
| `AccountService` | Account queries/mutations, deletion constraints, and account-number assignment. |
| `BudgetQueryService` | Date ranges, grouping, signs, proration, and inactive-category semantics. |
| `TransactionReviewService` | Review filters, atomic edits, stale/missing references, and model-category compatibility retry. |
| `TransactionService` | Transaction ranges, latest balances, and atomic manual entry with truthful duplicate results. |
| `DashboardQueryService` | Deterministically ordered balances/checklists, chart/discrepancy inputs, and verified training data. |
| `CoverageService` | Statement interval evidence, missing days, per-account freshness, fully covered monthly comparisons, and the existing completeness-grid adapter. |
| `ArtifactService` | Account-config exports and spreadsheet reports; account-config files are replaced atomically. |
| `StatementSubmissionService` | File validation, memory-only encryption, cancellation, upload/response cleanup, and server confirmation. |

`PluginManager` and the plugin/client manifest/store modules own artifact trust
and compatibility. Reusable dashboard canvas/table models live in
`gui/dashboard_widgets.py`; review table/filter models live in
`gui/review_models.py`. Services expose typed failures, while GUI boundaries show
bounded messages and retain chained diagnostics. These boundaries do not imply
that every local calculation already runs in a background worker.

Networking uses bounded connect/read timeouts, bounded retries for idempotent
requests only, and centralized error translation. Submission encryption/uploads,
plugin synchronization, and installer downloads run off the Qt thread. Plugin
synchronization works with progress UI disabled. Rejected stored credentials
permit exactly one UI-thread login retry while preserving the selected signed
catalog. Cancellation never reports a partial installer as ready. Installer
launch adapters avoid command-shell interpretation, and the app quits only after
the launch call succeeds. There is no remote model-sync workflow.

## Desktop login storage

ParseTrail stores its API access token in the operating system credential store:
Windows Credential Locker, macOS Keychain, or a supported Linux Secret Service or
KWallet backend. The token is never serialized into `config.json`. On a Linux
desktop without a secure keyring backend, the login remains in memory for the
current run and ParseTrail asks again after restart rather than falling back to a
plaintext or app-decryptable file.

Client 1.3 migrates an existing file-encrypted token once, rewrites the config
without it, and removes the obsolete `~/.parsetrail.key`. Clearing or invalidating
the login also deletes the OS credential.

## Signed plugin releases

Plugins are compiled into `.pyc` files and authenticated as one catalog. The
release manifest contains each plugin's safe filename, exact byte size, SHA-256
digest, Python bytecode identity, plugin version, and minimum client version.
The exact manifest bytes receive one detached Ed25519 signature.

The server stores immutable release directories, but it never receives the
private signing key and cannot create a plugin or installer release an installed
client will trust. The same offline Ed25519 release key currently signs both
artifact types; distributed clients contain only its public key.
Python bytecode is not encryption or obfuscation: signing detects unauthorized
changes but does not prevent decompilation.

### Provision the initial signing key

Choose a private-key location outside this repository and outside any
server-synchronized artifact directory. An encrypted removable drive is
recommended.

From `client/`, run:

```powershell
uv run --frozen python -m scripts.plugin_release generate-key `
    --private-key "X:\ParseTrail\plugin-signing-key.pem"
```

The command:

- prompts twice for a passphrase;
- writes an encrypted Ed25519 private key only to the explicit external path;
- adds only its public key to
  `src/parsetrail/assets/plugin-release-keys.json`; and
- refuses to put the private key anywhere inside the repository.

Back up the encrypted private key separately and commit the public trust-store
change. Never copy the private key to `parsetrail.com`, CI, this repository,
`parsetrail-resources`, or a client package. Do not store its passphrase in
`.env`, command arguments, or logs.

The provisioned release key has separate password-manager recovery copies of
the encrypted key and its passphrase. Recovery copies follow the same separation
from the server, repository, and distributed client.

### Configure a local release builder

The release entry point is a standalone uv script with no project dependencies.
Its [inline script metadata](https://docs.astral.sh/uv/guides/scripts/)
requires stable uv >= 0.12.5. Before any project sync, it validates the native
Windows x64/Intel macOS host, explicitly provisions the exact `.python-version`
CPython with uv, and inspects the executable's version, implementation, OS,
architecture, bitness, and standard (non-free-threaded) ABI. All later build
commands use that verified interpreter path with automatic downloads disabled.
The native builders invoke the same bootstrap when run directly.

Check just the bootstrap, without client package installation, release config,
signing keys, or publication:

```powershell
uv run --no-env-file --script scripts/release_bootstrap.py check --platform windows-x86_64
```

On Intel macOS, substitute `--platform macos-x86_64`. This can download the pinned
interpreter; it does not build an installer or load the repository `.env`.
Use the script entry point below rather than wrapping the release module in a
project-aware `uv run`, which could install dependencies before preflight.

Copy `release-config.example.json` to the ignored
`release-config.json` and enter explicit local artifact directories, the
external signing-key path, and optional SSH deployment values. Build scripts do
not read the repository `.env`. The config contains no passphrase; signing
always prompts through the terminal.

For an Intel Mac, use [release-config.macos.example.json](release-config.macos.example.json).
It places build outputs under `~/parsetrail-release-artifacts` and has no remote
publication destination. Its signing key is ParseTrail's encrypted Ed25519 PEM,
used for parser catalogs and installer manifests. An Apple Developer certificate
is not required for this build; Apple signing/notarization remains deferred.

Restore the **existing encrypted PEM** from its separate backup. An encrypted
removable drive remains the recommended key location; set `signing_key` to its
mounted path if using one. For a local Mac copy matching the example, create
the private directory:

```bash
mkdir -p "$HOME/.local/share/parsetrail-release-keys"
chmod 700 "$HOME/.local/share/parsetrail-release-keys"
```

Copy the encrypted key there as `plugin-signing-key.pem`, then restrict it:

```bash
chmod 600 "$HOME/.local/share/parsetrail-release-keys/plugin-signing-key.pem"
```

Keep its passphrase in the separate password-manager entry; the build prompts
locally. From `client/`, prepare output directories and a new local config:

```bash
mkdir -p "$HOME/parsetrail-release-artifacts/clients" "$HOME/parsetrail-release-artifacts/plugins"
cp -n release-config.macos.example.json release-config.json
```

The copy preserves an existing config; update its paths explicitly if one is
already present. The private key stays outside both the checkout and artifact
directories. Restoring this key does not require generating a new key or
changing the bundled public trust store.

Every release requires a clean worktree and an exact tag at `HEAD`. Client tags
are derived from `src/parsetrail/version.py`, for example:

```powershell
git tag client-v1.4.2
```

Plugin tags are explicit operator-chosen identifiers, such as
`plugins-2026.08.29.1`. Push a tag only after the dry run succeeds.

### Run a plugin release

From `client/`, the same command works on Windows and macOS:

```powershell
uv run --no-env-file --script scripts/release_bootstrap.py `
    --config release-config.json plugins `
    --tag plugins-2026.08.29.1
```

The default is a dry run: it validates the clean tagged source, synchronizes the
locked Python patch release, runs all client tests, compiles the complete plugin
catalog, removes stale compiled output, prompts for the offline-key passphrase,
signs, independently verifies, and writes `release-inventory.json`. It does not
connect to or change the public server.

Preserve the dry-run directory and the printed inventory SHA-256. Use the shared
[publish-existing workflow](../docs/artifact-publication.md) to review those exact
bytes with public keys and explicitly activate them. Publication does not repeat
the build or signing step and does not require the signing drive.

For key rotation, first release a client that contains both old and new public
keys. Only start signing catalogs with the new key after that client is
available.

### Client trust behavior

The normal application:

- verifies the manifest signature before trusting catalog metadata;
- downloads every listed plugin into a staging release;
- enforces bounded reads, network timeouts, safe filenames, Python
  compatibility, exact sizes, and SHA-256 digests;
- changes the active release only after the complete catalog verifies;
- re-verifies every plugin before each startup and dynamic import; and
- rejects rollback, reused release sequence numbers, legacy unsigned plugins,
  partial downloads, and tampered local files.

Existing unsigned `.pyc` files are left in place but ignored. Cancellation or
any failed artifact preserves the previously verified release.

## Isolated staging profile

An installed client can target the LAN/VPN staging service without changing its
normal profile. Profile selection happens before settings, logging, database, or
keyring modules are imported.

Windows:

```powershell
& 'C:\Program Files\ParseTrail\ParseTrail.exe' --staging https://api.staging.parsetrail.com/api/v1
```

macOS:

```bash
/Applications/ParseTrail.app/Contents/MacOS/ParseTrail \
  --staging https://api.staging.parsetrail.com/api/v1
```

Staging uses a separate `ParseTrail-Staging` application-data directory, database
and managed archive, reports, logs, plugin catalog, submission-key cache,
downloads, config history, and OS credential service. All configurable staging
paths are constrained to that profile root. The window title and red status bar
remain marked `STAGING`; closing it and launching normally returns to the normal
profile. The complete server/client rehearsal is in
[docs/staging.md](../docs/staging.md).

## Build and release the desktop installer

Use the [short desktop release guide](../docs/client-releases.md) for the normal
workflow: GitHub Actions builds/tests both native installers, and
`scripts.desktop_release` retrieves, verifies, signs, and promotes the pair using
one saved release record. Signing remains local. The accepted 1.4.2 output can be
adopted unchanged; no new build/signing is needed for that release.

The native builder details below also support local diagnosis. CI invokes them
with `-BuildOnly` on Windows or `--build-only` on Intel macOS; these modes require
no signing key and produce an installer plus `build-record.json`. They retain the
source, architecture, frozen-runtime and offline gates.

Before building, update `src/parsetrail/version.py`, commit it, and create the
matching `client-v<version>` tag. Both platform builders refuse a dirty tree,
missing/mismatched tag, reused versioned installer, or empty public-key trust
store. The source commit is embedded in the installed app and included with tool
versions and file checksums in `release-inventory.json`.

Before launching the frozen smoke, both builders inspect the executable header
without running it. Windows requires a PE32+ AMD64 executable; Mac requires a
thin x86_64 Mach-O executable, with PyInstaller's target explicitly set to
`x86_64`. A wrong CPU/format, DLL, universal binary, or truncated header stops the
build before installer packaging/signing. To inspect a candidate directly with
the verified interpreter, use `scripts/release_architecture.py --platform
<target> --binary <executable>`; this package-free command does not launch it.

The frozen runtime smoke also reads `parsetrail/build-metadata.json` through the
same resource lookup as **Help > About**. Missing/invalid metadata or a version
or target mismatch stops packaging before signing. Windows stages the canonical
filename inside a unique temporary directory and cleans it up on failure as well
as success. A source checkout still reports development provenance normally.

Hosted source tests select Windows x64 and `macos-15-intel` explicitly, provision
the exact native interpreter before dependencies, and assert the final client
environment's target. Intel CI also runs the native toolchain/static-input sync.
The [GitHub runner matrix](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job)
identifies generic `macos-latest` as ARM, so it is not the Intel acceptance job.
CI source tests do not replace native frozen builds or the owner walkthroughs.

Windows:

```powershell
uv run --no-env-file --script scripts/release_bootstrap.py `
    --config release-config.json client --platform windows-x86_64
```

This synchronizes the locked environment using the exact Python patch release in
`.python-version`, builds the PyInstaller application, smoke-tests the frozen
runtime, packages it with NSIS, prompts for the offline release-key passphrase,
and independently verifies the signed installer manifest. Install NSIS normally;
`makensis.exe` may be on `PATH` or in its standard installation directory. No
`MAKENSIS_PATH` setting is used.

Builders now stop after a signed dry run. Preserve the directory and printed
inventory SHA-256, then use [publish-existing](../docs/artifact-publication.md)
for either installer target or plugins. The old `--publish` / `-Publish` and
Windows `-DeployOnly` switches are retired. The new command verifies saved
output without rebuilding, re-signing, or requiring the private key; its default
is a local review, and `--activate` adds an explicit typed confirmation.

An interrupted upload cannot replace the active release. Activation compares the
original pointer under a channel lock, so a competing publisher cannot overwrite
a newer activation. If SSH drops during activation, the publisher reads the
authoritative pointer; an unreadable outcome or a public smoke failure is
reported separately. See the publication runbook for recovery and prerequisites.

macOS:

```bash
uv run --no-env-file --script scripts/release_bootstrap.py \
    --config release-config.json client --platform macos-x86_64
```

This builds the `.app` and a drag-and-drop `.dmg`, signs its ParseTrail release
manifest with the same offline key, verifies it, and smoke-tests the actual
frozen executable. Run this gate on a real supported Mac. Apple signing and
notarization are separate from ParseTrail's application-level artifact signature
and are not yet enabled.

### Intel Mac release gates

The common client release entry point and the direct Bash builder check the Mac
toolchain before the first project dependency operation. Install Xcode command
line tools (`xcode-select --install`) and the Homebrew build prerequisites if
missing:

```bash
brew install openssl@3 rust pkg-config create-dmg
```

From `client/`, inspect the toolchain independently of a signing key, release tag,
or project environment:

```bash
uv run --no-env-file --script scripts/macos_release.py preflight
```

Success prints the Intel target and running macOS version, OpenSSL version/static
archive hashes, Rust, Cargo, clang, macOS SDK, pkg-config, and create-dmg versions.
The command installs no tools or project packages. It requires stable
Rust >= 1.83.0, Intel OpenSSL 3
static archives and headers, and available Apple `lipo`/`otool` commands. The
running OS must be macOS 13 or newer for the prebuilt Qt runtime.

The SDK version and the running OS version describe different things. An older
selected SDK is not by itself evidence that the installed client is unsupported:
ParseTrail packages prebuilt Qt libraries. Qt's documented Xcode/SDK build matrix
applies when compiling Qt; see [Qt for macOS](https://doc.qt.io/qt-6/macos.html).
The native dependency build, library audit, and frozen smoke still need to pass.
For an Apple toolchain update, first inspect `sw_vers -productVersion` and
`xcode-select --print-path`; the latter may reveal that an older installed Xcode
is still selected. Use Apple's
[command line tools installation guide](https://developer.apple.com/documentation/xcode/installing-the-command-line-tools/)
and [Xcode compatibility table](https://developer.apple.com/xcode/system-requirements)
to choose a stable version supported by the running OS. A tools-only update does
not change ParseTrail's minimum supported macOS version.

If Software Update offers nothing while the selected tools are old, use Apple's
[More Downloads](https://developer.apple.com/download/more/) with an Apple Account
to obtain a compatible **Command Line Tools for Xcode** installer. For the
accepted Intel Mac running Sequoia 15.7.9, the selected update candidate is
**Command Line Tools for Xcode 26.3**. Open its DMG and run the included package,
then rerun the preflight from `client/` to record the compiler and SDK actually
selected. When `xcode-select --print-path` already reports
`/Library/Developer/CommandLineTools`, no developer-directory switch is needed.
Do not delete that directory merely because Software Update offers no update.

Source builds receive `OPENSSL_STATIC=1` and explicit OpenSSL directories from
`brew --prefix openssl@3`, including the target-qualified Rust build variables.
The final builder reinstalls cryptography with uv's cache disabled so an older
locally built dynamic wheel cannot be reused. Upstream compatible wheels remain
eligible; source builds use the inspected static inputs. Subsequent project
commands use `--no-sync` to preserve that environment. See the upstream
[cryptography build instructions](https://cryptography.io/en/stable/installation/#building-cryptography-on-macos)
for the static-linking requirement.

Before DMG creation/signing, the builder inspects each packaged Mach-O image's
Intel load commands. It accepts system libraries and resolved bundle-relative
libraries, rejects absolute workstation paths, escaping/broken symlinks,
unresolved libraries and rpaths, and rejects a cryptography extension linked to
dynamic OpenSSL. The audit resolves each image's own rpaths and the main
executable's rpaths; an unusual layout requiring another loader's inherited
rpaths must be reviewed instead of bypassing the gate. The inventory records
these audit results and the native build inputs without local build-directory
paths. This is build evidence, not an additional signed attestation.

The frozen smoke then has a **30-second deadline**, a temporary profile, and only
system tool directories on `PATH`; it removes Python and dynamic-loader
overrides. It checks the native credential backend and executes synthetic
cryptographic signing, SQLite, XLSX, PDF text/rendering, Qt image, scientific,
and model fit/predict operations. Fixtures stay in memory and no financial files
are opened. A timeout or any failed operation stops packaging.

It then runs the three real-entry-point offline session probes, each with a
**75-second deadline**, using the same system-only `PATH`. These additionally
exercise the actual packaged icon/migrations/public keys, onboarding, cached
signed parser import, local model operations, and delayed update failures with
a live GUI heartbeat. The inventory preserves the offline mode results under
`native_build.frozen_smoke.offline_session`.

Owner acceptance remains necessary: run the preflight on the Intel Mac, then
run the normal tagged dry build and retain its `release-inventory.json`. Install
the resulting DMG and exercise startup/local use with networking disabled and
build-tool directories absent from `PATH`. The automated audit and sanitized
smoke do not replace a native installed-app walkthrough or prove acceptance on
a machine where the build toolchain is physically absent. Keep the latter gate
open until that environment is available; do not remove your development tools
just to run the smoke test. Apple Silicon remains deferred.

Client 1.3 understands the plugin manifest's signed source-commit field. Publish
the 1.3 client before the first plugin catalog generated by this release command;
older clients reject that catalog and retain their previously verified plugins.

See [artifact rollback](../docs/artifact-rollback.md) for restoring an earlier
immutable release without rebuilding or deleting release evidence.

## Plugin architecture

Plugins remain decoupled from the client release so parsers can be updated
without shipping a new application:

- Source lives under `src/parsetrail/plugins` for development and IDE support.
- Release plugins are loaded at runtime with `importlib` only after
  authentication.
- Plugins may import stable interfaces from the client codebase.
- The signed manifest carries compatibility metadata, so a plugin never needs
  to execute merely to determine whether it can be loaded.
- Parsing is headless: the core returns typed results, warnings, and redacted
  failures. GUI and batch adapters independently decide how to present or accept
  warnings.
- Optional [accounting declarations](../docs/statement-accounting-contracts.md)
  describe normalized evidence and select shared ledger workflows. New imports
  retain a validated copy per statement; parser updates never rewrite old declarations.
- Routing walks suffix, optional PDF metadata, normalized page-header markers,
  and body-text expressions, then refuses zero or multiple matches.
- Expressions use parentheses, then `&&`, then `||` precedence, with quoted
  literals supported. Strict syntax is validated at plugin build and load time;
  CSV, XLSX, and PDF use the same routing contract.

Native release and private-fixture acceptance history is preserved in the
[engineering acceptance record](../docs/engineering-acceptance.md). Current
unfinished release, offline, and workflow work lives in [TODO](../TODO.md).

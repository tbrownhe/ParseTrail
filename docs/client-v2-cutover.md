# Client 2.0 fresh-profile cutover contract

This document owns the fresh-profile, runtime and release-boundary contract.
[ROADMAP.md](../ROADMAP.md) is the sole ordered plan and release-gate list;
[TODO.md](../TODO.md) identifies selected work. Dated implementation and
verification belong in [work records](work/README.md). Earlier planning and
native acceptance narratives remain in the [archived cutover plan](work/archive/2026-10-25-client-v2-cutover.md).

## Owner-selected sole-client direction — November 30, 2026

The [sole-client implementation plan](work/2026-11-30-sole-client-cutover.md)
supersedes the retained V1 fallback/development runtime-copy policy below. Keep
one maintained application, remove V1 implementation from the tracked tree in
favor of Git history, adopt direct checkout/terminal execution and remove
generation names from Python modules/classes/functions. Implementation is planned;
the current format-37 profile and all authored work carry forward without reset,
reimport or row copying. Preserve stored revision/digest identities and explicit
catalog/configuration/public-trust selection. Public releases and private legacy
data are not mutated by planning this source cutover. Historical fresh-profile
decisions below describe earlier transitions, not a requirement to restart today.

## Development review policy

Follow the project-wide [design and human-review policy](../AGENTS.md#design-and-human-review)
and [workflow](../.agents/skills/parsetrail-workflow/SKILL.md). Desktop development
includes agent design and implemented-UI verification; integrated human review
remains at V2-UX without per-feature owner approval. Keep historical acceptance
intact and identify specifically missing platform/release checks separately.

## Release boundary

Client 2.0 uses a double-entry ledger and one new authoritative 2.x SQLite
profile. It does not open a 1.x database for writable initialization, migrate it,
import its authored transaction/category decisions, or add aliases for old IDs.
The owner re-enters accounts, categories, budgets, manual values and review.
Original documents chosen for 2.0 become new evidence and require new review.
There is no requirement to re-import all historical documents before first use.

The existing 1.4.2 application, database, archive, exports and recovery material
remain independent and unchanged. They are the historical reference and fallback.
Work in either profile is not synchronized or backported. A return to 1.4.2
opens only its retained 1.x profile; it never reads a 2.x database.

Unknown, damaged, newer and earlier disposable pilot formats are refused before
writable schema initialization. Schema 34 is the owner-adopted Alembic baseline:
small forward changes migrate existing work, including during development.
Difficult restructuring/reset requires separate explicit owner authorization;
migration failure never authorizes a reset. The
[single-store contract](client-v2-unified-store.md) defines lifecycle and storage.
Keep the application version unchanged during pilots. A version bump, production
signing, live-profile activation, installation/release, deployment or publication
requires its specifically selected release scope and acceptance.

Ordinary source/frozen entry now opens V2 New/Open/Restore without mandatory profile
or cache CLI paths. `--v2` remains an optional selector. Existing explicit paths and deliberate `--create-profile`
automation remain available. A chooser never activates the last profile by
default; cancellation writes nothing. Separate preferences/catalog configuration
is checked before creating/restoring, invalid selections preserve the current
workspace, and a failed staged refresh restores its prior selection. Ordinary
entry does not initialize legacy settings, auth or the 1.x window. The separately
retained published application remains the independent 1.x runtime; this cutover
does not authorize daily-profile activation or release.

Current development uses format 34 as the Alembic baseline, with integer storage
identities, complete immutable SQL extraction facts, durable unposted candidates
and separate normalized posted journals. Earlier development profiles are
refused. Existing exact format-34 profiles may
receive verified migration metadata and the registered additive upgrade to format
35 without transferring or reconstructing their authored data. The upgrade adds
portable matching identities, typed acquisitions, their planning targets and
valuation acknowledgments; prior source, review and journal rows remain unchanged.
Read-only access never stamps or upgrades an older revision. The earlier structural reset
transferred no database content, accounts, preferences or reviews from a retained/
reference workspace. The separately authorized compact-storage reset also copies
no database rows, accounts or histories; the installed catalog, independent
preferences and managed Originals remain in place. No adapter for continuing
pre-baseline workspaces is added.
One cancellable service admission is handed from the chooser to the window;
ordinary views and financial preflight then read admitted SQL data. Independent
audit/detail/recovery retain their thorough verification boundaries.
Settings exposes a default-on full startup audit. Disabling it selects pinned
structure/integrity checks and trusts saved relational facts on the next initial
open; complete original parity is deferred. Outside-change readmission, explicit
verification and recovery remain full, as specified in the single-store contract.

An import-ready disposable handoff includes a verified current statement-format
catalog and its explicit public trust configuration. Keep development trust
scoped to the disposable bundle and record any public-asset override. Verify
that both import actions are enabled in the actual pinned window; an empty
financial database alone does not establish readiness for fresh import.

Worker, fixture-verification, offline and native dependency diagnostics dispatch
before ordinary GUI startup. Unsupported options fail before V2 configuration/UI
imports. The splash closes before the modal chooser, and icon/signal setup avoids
legacy bootstrap. Offline diagnostics use synthetic disposable V2 data, scoped
fixture trust and denied networking; native dependency checks are separately
isolated and are not financial acceptance. See the
[runtime packet](work/2026-10-26-v2-runtime-cutover.md).

## Evidence and accounting rules

- Retain original source bytes/digest, exact parser definition/revision, engine
  and extractor versions, raw fields, exact money, typed dates and locations.
  Parser output and account matching are evidence, not authorized journal entries.
- Distinguish statement periods from export activity spans, and observed,
  derived, assumed and unknown values. Calculations never replace printed
  endpoints; missing history is not zero activity.
- Post only reviewed supported interpretations, with exact balanced entries and
  unique active evidence consumption. Expense/refund, income, transfer/card
  payment, loan components and openings have distinct rules. No balancing plugs.
- Retain immutable imports, append-only correction/review history and durable
  decisions across catalog updates. Exact-source retries reuse saved SQL facts;
  reparse produces a comparison rather than overwriting reviewed history.
- Preserve revised/overlapping sources for explicit evidence review. Follow the
  [bounded occurrence-review contract](client-v2-source-overlap.md). Supported
  existing double postings have an explicit atomic repair workflow; neither
  candidate detection nor repair claims complete deduplication.
- Reports/exports share ledger scope rules and show pending/uncovered work.
  Internal transfers and card repayments do not create a second expense.
- Keep source capture, independent arithmetic, allocations, interpretations,
  reconciliation, calendar coverage and freshness visible as separate dimensions.
  Unverified capture is an evidence limit, not a blanket balance-check blocker.

The [ledger contract](client-ledger-contract.md) defines accounting meaning.
Unsupported interpretations remain visible and unposted; unexplained history
must not become invented income, spending, interest or equity.

## Parser and decoder direction

V2 uses a shipped finite engine with signed versioned JSON definitions and fixed,
client-owned bounded decoder workers. All current parser families, including
recent Citi, remain in first-release scope. CSV/PDF imports use the authenticated
pipeline; XLSX decoding remains an isolated synthetic-tested capability, not an
admitted workspace format. The [parser contract](client-v2-parsing.md) and
[family inventory](client-v2-parser-inventory.md) own these details.

Native worker limits, packaged pipes, source parity, full-page capture and
installed/offline trust are separate claims. Record only platforms actually
checked. Keep client work on the active client branch; a service interface needs
the documented reviewed design and separate-branch handoff. The owner's October
25 DEC-2 permits local signed-catalog installation for the first release and
defers its service to separate later work.

## Implementation chunks

The authoritative milestones and dependencies are in [ROADMAP.md](../ROADMAP.md#initial-20-milestones).
This heading preserves earlier links; it does not maintain a second work queue.
The [archived plan](work/archive/2026-10-25-client-v2-cutover.md#implementation-chunks)
retains the earlier implementation and owner-acceptance history.

## Cross-source occurrence safeguard — October 25, 2026

Current matching, review and posting rules are in the
[occurrence-review contract](client-v2-source-overlap.md). Its completed packet
and dated verification are in the [work record](work/2026-10-25-v2-source-overlap.md).
Other implemented workflow details belong in their component contracts and code;
records distinguish automated/agent verification from actual owner acceptance.

## Current stop/go decision

Development within selected V2/P2 scope may continue under the repository review
policy. The application is not release-ready. Use the roadmap's
[release checklist](../ROADMAP.md#release-checklist) for current unmet gates,
including the resolved scope dispositions, consolidated UX, supported-platform,
production-catalog and installed/offline acceptance. Historical pilot success
never authorizes daily-profile activation or public release.

Forecasting, new ML insights and complete historical loan reconstruction are
later work. The owner's October 25 legacy-action deferrals remain visible in the
[action inventory](client-v2-menu-inventory.md); they are important future
capabilities, not permanently retired features.

<a id="client-20-clean-profile-cutover-plan"></a>
Earlier heading links are retained for the historical snapshot linked above.

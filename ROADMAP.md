# ParseTrail roadmap

This is the authoritative plan for outcomes, dependencies, scope decisions and
release gates. [TODO](TODO.md) identifies selected work; [work records](docs/work/README.md)
hold plans, decisions and verification. Component contracts define financial and
technical behavior. Historical plans do not select new work.

The owner approved this roadmap on October 25, 2026, selected V2-5 account
positions/history first, and authorized continued development until only human
review/action gates remain. Pending product decisions and release actions retain
their explicit boundaries.

## Product direction and boundaries

- Keep ordinary financial data, analysis and ML local. The separate account,
  artifact and explicit contribution service has its own scope and branch.
- Maintain one authoritative SQLite profile and exact double-entry accounting.
  Preserve the owner's current data through forward migrations. The November 30 sole-client
  direction retires 1.x to Git history; no 1.x migration, aliases, reset or
  re-entry of current work is part of the cutover.
- Show spending separately from account movement. Transfers and card repayments
  create no second expense. Unknown facts and unsupported interpretations stay
  visible; no invented balancing movements.
- Keep source capture, arithmetic, allocations, interpretation, reconciliation,
  calendar coverage and freshness distinct. Missing imports are not zero activity.
- Finish usable daily imports, review/correction, reports, account positions,
  budgets, export and recovery before richer forecasts or new ML insights.
- Target Windows x64 and Intel macOS. Preserve the [review policy](AGENTS.md#v2-development-and-human-review),
  [cutover contract](docs/client-cutover.md) and [release contract](docs/client-release-contract.md).
  Version changes, production signing, daily-profile activation, deployment and
  publication require their specifically authorized release scope.

## How to read status

**Implemented** identifies a completed development outcome, not release or owner
acceptance. **Partial** means useful slices exist and named work remains.
**Open** is unfinished program work. **Proposed** is unselected scope requiring
a scope decision; **deferred** is outside the current release. Only TODO marks a
packet active. Tests, platform evidence and human acceptance live in linked records.

## V2 review stability and migration baseline

[Effective evidence and structured imports](docs/work/2026-12-08-evidence-selection-structured-imports.md)
is implemented through synthetic verification: preserving schema 50, explicit
effective/supporting activity sets, retained saved-work roots, bounded OFX/QFX
and initially Vanguard/Fidelity CSV adapters. Independent integrity, Windows native and fresh
discovery checks pass; the disposable populated migration preserves all prior
table contents. The owner subsequently authorized local development catalog activation.
The [QFX account-closure follow-up](docs/work/2026-12-08-qfx-account-closure.md)
retires new Vanguard CSV intake in favor of QFX, exposes nonposting investment
evidence and explicit dated portfolio totals, and retains structured observed-zero
closure proofs through preserving schema 51. Independent financial/design review,
native Windows and fresh discovery/recheck pass. The local development catalog
is updated; the daily profile remains unmigrated and unchanged for the owner's
pre-CSV backup restore and QFX import.
Grouped account-value rollovers follow after
owner review of this foundation. QIF implementation, online banking and a
securities/lot ledger remain outside this phase.

[Accounts workspace](docs/work/2026-12-06-accounts-workspace.md) is implemented:
selected-account Overview / Activity / Documents, distinct observed and reviewed
history, tangible valuation/ownership charts and existing workflow links. Scoped
exact queries and reusable charts precede broader Reports work. Independent
financial review and native Windows checks pass; fresh discovery is recorded
separately. Payoff estimates remain deferred and schema46 is preserved.

[Reconstructed daily balances](docs/work/2026-12-06-reconstructed-daily-balances.md)
adds explicit dated-reference reconstruction, carry-forward through gaps and corrected
calendar presets. Its derived balance stays separate from source observations and
opening-based books; no schema or net-worth reporting policy changed. Independent
financial/design, native Windows and fresh discovery checks pass.

[Tangible gifts given and retirement](docs/work/2026-12-05-tangible-gifts-and-retirement.md)
is implemented and agent-verified: Gift given and Discarded / retired end tangible
ownership without payment, extra budget spending or loan payoff. Inheritance/donation
use existing gift directions and authored notes. Preserving schema46, independent
financial/design review, native/fresh discovery and final audit pass. Daily profile
unchanged; owner/platform/release acceptance remains separate.

[Asset event confirmation performance](docs/work/2026-12-05-asset-event-save-performance.md)
is implemented and independently verified: selected receipt-history validation
reduces populated confirmation from 100.6 s to 2.6 s without weakening selected
proof, atomicity or complete audits. Worker save/refresh is 2.33 s; focused/native
checks pass. No schema change or live-profile mutation.

[Tangible valuation history](docs/work/2026-12-05-tangible-valuation-history.md)
is implemented and agent-verified: separate observations, corrections and withdrawals
with a preserving schema45 migration and backward-date correction. History remains
independent of purchase accounting and ownership; observed rates never silently
become policy. Financial/migration/export, populated reads, native UI, fresh discovery
and read-only final audit pass. Daily profile unchanged; owner/platform/release separate.

[Asset claim review refinements](docs/work/2026-12-05-asset-claim-review-refinements.md)
are implemented and agent-verified: projected value at the disposition date,
explicit durable Yes/No claim choice and contextual complete-scope bank payout search.
Preserving schema44 migration, independent integrity, populated/native checks and
fresh uncoached discovery pass. Daily profile unchanged; owner acceptance and
platform/release activation remain separate.

[Tangible asset gifts, sales, losses and insurance claims](docs/work/2026-12-05-asset-loss-claims.md)
are implemented and agent-verified: gift ownership, whole-asset sale/theft/total loss, multiple assets
and actual bank/lender payouts, explicit corrections and a preserving migration.
Sales end ownership independently of optional cash-receipt links; missing proceeds
remain unknown. Sale proceeds and insurance recovery retain separate accounting.
Gifts need no payment; uninsured losses need no claim. A qualified estimated-net-worth
summary uses independently valued owned tangible holdings once, separately from books.
Claim status and optional recovery attribution remain separate from exact postings.
Replacement acquisition stays independent. Supporting-document attachments and a
general evidence store are deferred; this adds no new document-ingestion scope.
Financial/migration/report and native checks pass. Fresh native discovery exposed
scope, saved-state, correction-preview and sibling-search findings; fixes and the
informed recheck pass. No daily-profile migration or release activation was performed.

The owner-selected [sole-client cutover plan](docs/work/2026-11-30-sole-client-cutover.md)
defines checkout/terminal launch, V1 retirement and neutral Python module/API
names while retaining current data and stored format identities. Source retirement,
neutral APIs, the complete retained suite and preserving same-profile terminal
adoption are implemented and verified. Earlier fallback requirements are
superseded; private V1 data remains outside this implementation.

[Named profiles and scoped defaults](docs/work/2026-12-01-named-profile-defaults.md)
are implemented and verified: portable profile settings/Originals, OS app/local
configuration and installed catalog, explicit recent-profile startup and preserving
configuration adoption. Database schema/data remain unchanged; no permanent old
workspace fallback is introduced. Agent verification and owner acceptance remain
separate.

The Accounts workspace implements single-account overviews and history charts.
Cross-account spending-by-category/net-worth plots and a budgeting dashboard
remain subsequent Reports work over the current ledger and reusable chart readers.
Preserve source coverage, partial-account scope, transfers versus spending and
dated/unknown asset values in those read models. Reporting parity is follow-up
scope and does not block this source cutover.

[Guided loan resolution](docs/work/2026-12-03-guided-loan-resolution.md) is implemented
for MOHELA evidence that requires contextual interpretation. The coverage-first
journey searches saved/unreviewed bank activity, retains unexplained amounts,
supports explicit partial allocations and atomic classification corrections, and
flags later evidence without overwriting confirmed work. The plan includes a
preserving forward migration and shared capacity/reporting changes. Disposable
copies preserve all prior records; independent financial/UI review and 85 combined
native checks pass. Fresh native discovery completed, including partial payment,
cancel/save/history and explicit income-correction preview. A verified recovery
backup preceded the authorized daily format-41 migration; every pre-existing row
and journal was preserved and full audit/reopen passed. No test judgments were
copied into the daily profile. Existing exact workflows retain their rules;
reported-balance checkpoints are separate scope. Actual owner acceptance and
release remain separate.

[Loan-resolution usability refinements](docs/work/2026-12-03-loan-resolution-usability.md)
are implemented: concise selectable coverage/status summaries, complete-set
candidate ordering, readable inspection, unified bank linking with live
unexplained amounts, and automatic tabular review. Independent financial/UI and
native/fresh checks pass; observed scope-selection friction was resolved with
bulk controls. Existing schema 41, saved interpretations and daily data are
preserved. Actual owner acceptance and platform/release gates remain separate.

[Review columns and tag colors](docs/work/2026-11-29-review-columns-tag-colors.md)
are implemented: shared configurable review columns, independent remembered
profile/statement layouts, compact kind-colored tag badges and direct tag
management. Presentation-only format-37 settings migrate existing profiles
without invalidating financial or tag decisions. Native discovery and populated
performance checks are recorded separately from owner/platform acceptance.

[Transaction tags](docs/work/2026-11-29-transaction-tags.md) are implemented:
editable validated kinds and multi-tag transactions, independent
bulk metadata editing and exact contextual expense/income filters. An additive
format-36 migration preserves existing work; tags add no financial interpretation.

The [post-import follow-up](docs/work/2026-11-28-import-followup-loan-setup.md)
stabilizes compact progress geometry and removes unrelated rich-fact reconstruction
from loan setup, with scoped SQL and validated history reuse inside owned write
epochs. No schema or accounting-policy change; current authored work is preserved.
Portable fixed-schema JSON account setup (including explicit matching aliases)
and opt-in **Asset purchase / return** review are implemented with the additive
format-35 migration in that record. Asset purchases count in their own planning
group toward total budget usage while remaining outside expense totals. Fresh
native discovery/recheck, core/desktop checks and independent reviews pass with
recorded tooling/layout limits. After direct owner authorization, the same-profile
34→35 migration and pinned runtime update preserve all current sources, journals,
accounts, Originals, catalog and settings, with a verified offline backup.

The [compact-identity implementation](docs/work/2026-11-28-compact-profile-identities.md)
is complete: integer relational keys, separate content/logical identities, complete
immutable SQL extraction facts and canonical fingerprints replace extraction JSON.
Versioned assessments, derived current draft readiness and separate source
metadata/original BLOBs preserve fast downstream reads and exact provenance.
Format **34 / v2_0034** is the current forward Alembic baseline. General
parser-upgrade replacement activation remains deferred until cross-revision
occurrence/consumption and conflict handling are verified.
Fresh 946-original import, independent financial/evidence and backup/restore
checks, the full combined V2 regression and native screenshot discovery pass.
The explicitly authorized reset installs an empty parser-ready owner profile and
verified pinned launcher, preserving Originals/catalog/settings and an offline
old-database backup. No old financial rows, compatibility layer or old-runtime
fallback are carried forward. Owner import/categorization comes next; other
platforms, owner acceptance and release authorization remain separate.

The [managed import packet](docs/work/2026-11-27-managed-originals.md) is implemented
and independently reviewed on Windows: post-commit verified filesystem filing,
exact duplicate cleanup, recursive scope, clear recovery and long paths. Embedded
originals remain self-contained; no DB archive links or persistent cleanup journal.
Folder watching is deferred. Native synthetic checks and the owner-authorized
exact external handoff launcher/settings/folder check pass without data changes.
Owner originals remain untouched. macOS/Linux safe filing is unimplemented and
must be resolved before claiming that platform capability or release readiness.

The [earlier stability packet](docs/work/2026-11-27-review-stability-and-migrations.md)
established schema 33 as the initial forward Alembic baseline; compact format 34
above supersedes it after the authorized reset. Small forward migrations preserve
authored work; difficult resets require explicit owner authorization.
Shared ordinary bulk changes and discoverable category management must work at
statement and full-profile scope. Native new-profile/catalog/import/cancellation/
save/reopen/backup/restore checks precede one empty import-ready handoff; the owner
will import and configure accounts. No automatic checkpoint or disposable-workspace
product feature is added. Implementation, independent financial/persistence
review, Windows functional/scale checks and screenshot inspection are complete.
The empty signed-parser workspace is verified through its actual pinned launcher;
owner import/categorization comes next. That packet's live uncoached automation
limit is superseded by the compact packet's fresh native discovery evidence.
Other-platform, owner-acceptance and release gates remain separate.

## V2 optimization remediation

The [whole-V2 audit and remediation plan](docs/work/2026-11-27-v2-optimization-audit.md#remediation-plan)
addresses fifteen gaps against the root design rules across V2-3/4/5/6/UX.
**Implemented and measured:** all fifteen findings have tested implementation
commits, including bulk/scalar financial reads, scoped exact SQL reports, certified
digest reuse, shared atomic preflight, import-basis reuse, bounded transfer/evidence
work and snapshot-owned presentation. Format 33 is verified by a fresh 946-original
reimport with no reference-row copy or compatibility layer. The isolated test
launcher is prepared; the owner's runtime/profile and frozen baseline are unchanged.

Focused and independent financial/evidence checks, 118-module integration and
Windows native scale/journey checks are recorded in the single work record.
Measured p95 targets pass, including a 1,562-row confirmed save through paint below
one second and 10,000-row search/selection below 100 ms. Full legacy GUI tests retain
documented fixture/cancellation limits; uncoached discovery remains blocked by the
automation surface despite fresh screenshot critique and scripted native passes.
Other-platform checks, owner acceptance, daily-profile activation and release are
separate. Audit candidates outside the fifteen findings do not expand this scope.

## Initial 2.0 milestones

Work in bounded packets. Import/evidence and accounting services precede dependent
UI/report claims. Parser/platform/catalog work can proceed independently where
its dependencies allow; the table is not a requirement to restart completed slices.

| ID | Outcome and current state | Remaining work / dependencies |
| --- | --- | --- |
| <a id="v2-1"></a>V2-1 | **Implemented:** current profile lifecycle; the sole-client cutover retires 1.x to Git history. | Preserve [cutover rules](docs/client-cutover.md); release validation belongs to V2-7. |
| <a id="v2-2"></a>V2-2 | **Implemented pre-release:** one marked, verified profile; incompatible formats refused before writes. | Freeze the released schema/lifecycle after remaining workflows; follow [single-store rules](docs/client-unified-store.md). |
| <a id="v2-3"></a>V2-3 | **Implemented development within the bounded source policy:** signed-catalog selected-file/batch CSV/PDF imports with [automatic declared-format routing](docs/work/2026-11-07-v2-core-desktop-journey.md#november-8-automatic-declared-csv-routing-initial-focus-and-budgets), [account-first import/product defaults and atomic assignment](docs/work/2026-11-07-v2-core-desktop-journey.md#november-8-account-first-pdf-and-csv-import), [managed institutions/validated format previews](docs/work/2026-11-07-v2-core-desktop-journey.md#november-8-managed-institutions-and-csv-recognition), immutable snapshots, binding, retry/cancellation, [nearby-date/revised-description occurrence review](docs/work/2026-10-25-v2-wider-source-matching.md), [reviewed account-assignment correction](docs/work/2026-10-25-v2-binding-corrections.md) and [embedded-original recovery](docs/work/2026-10-25-v2-source-recovery.md). | Replacing an imported format remains an explicit recovery gap; pre-import preview/cancel and ordinary reviewed corrections are separate. Source-backed opening withdrawal under V2-4 is a prerequisite for correcting an anchored assignment. Changed amounts/signs and unknown dates stay outside candidate matching. Final integrated daily lifecycle belongs to V2-UX/7; managed originals use the owner-approved verified post-commit filing policy; embedded bytes remain authoritative. Coordinate with V2-4 and P2-4/5. |
| <a id="v2-4"></a>V2-4 | **Implemented development within the bounded accounting policy:** accounts/categories/budgets, [explicit cash/card purposes and stable categories](docs/work/2026-10-25-v2-category-purposes.md), [openings/manual values and closure](docs/work/2026-10-25-v2-account-anchors.md), [source closing values, withdrawal and scoped review guards](docs/work/2026-10-25-v2-source-values.md), [ordinary withdrawal/posted-repeat repair](docs/work/2026-10-25-v2-source-interpretation-repair.md), [whole transfer review/correction](docs/work/2026-10-25-v2-transfer-corrections.md), [fees and partial/multiple-receipt settlements](docs/work/2026-10-25-v2-settlements.md), [HSA cash components and owned outflows awaiting receipts](docs/work/2026-10-25-v2-hsa-cash.md), [evidenced loan principal/interest payments](docs/work/2026-10-26-v2-loan-payments.md), [account-total loan registers](docs/work/2026-10-26-v2-liability-register.md), [durable reconciliation decisions](docs/work/2026-10-25-v2-reconciliation-history.md) and [posted unresolved payments with finite vehicle origination/valuation](docs/work/2026-11-16-origination-transfer-resolution.md). | Unsupported/incomplete historical cases stay visibly pending. DEC-1/3 constrain breadth; arbitrary manual journals are excluded. Integrated UX/platform/release gates remain separate. |
| <a id="v2-5"></a>V2-5 | **Implemented development for admitted accounting shapes:** common reviewed spending/income, account movement, monthly budgets, journal workbook export, [explicit-scope cash movement](docs/work/2026-10-25-v2-cash-movement.md), [reviewed-entry drill-down](docs/work/2026-10-25-v2-reviewed-drilldown.md) and [inclusive as-of positions/history](docs/work/2026-10-25-v2-account-positions.md), with opening validity, pending scope and separate live/historical/current saved reconciliation cutoffs; HSA and both loan workflows integrate through V2-4. | Preserve explicit scope/unknown/coverage qualifications through V2-UX/7. Optional presentation remains deferred by DEC-3. |
| <a id="v2-6"></a>V2-6 | **Implemented development:** verified backup/restore-as-new, [explicit New/Open/Restore startup](docs/work/2026-10-25-v2-profile-startup.md), switching, embedded-original recovery and storage/privacy presentation. | Final integrated daily workflow, UX and supported-platform/recovery acceptance through V2-UX/7; backups exclude separate catalog/preferences. No old-profile activation. |
| <a id="v2-ux"></a>V2-UX | **Guided interface and core journey implemented in development:** [document review, dated spending and exact correction/return](docs/work/2026-11-07-v2-core-desktop-journey.md) connects the [embedded working views, atomic batches and responsive jobs](docs/work/2026-11-01-v2-guided-review-optimization.md). [First-use refinements](docs/work/2026-11-07-v2-core-desktop-journey.md#november-14-implement-first-use-clarity-refinements) clarify categories, shared/correction reasons and Budget return context. [Import/payment refinements](docs/work/2026-11-15-import-payment-refinement.md) add original access, guarded preview/matching preferences, loan component routing, whole-control dropdowns and durable pending-transfer designation with explicit confirmation. [Separate transfer resolution and origination](docs/work/2026-11-16-origination-transfer-resolution.md) adds a persistent Transfers task, lender-only posting, finite vehicle acquisition/valuation and the next review safeguards. Synthetic native checks and independent review remain separate from human acceptance. The [whole-archive pilot](docs/work/2026-10-26-v2-real-statement-pilot.md) retains its separate owner accounting review. | Direct native-input discovery, supported-platform/accessibility validation and broader cold/large-original/posted-history profiling remain. Specialist history readability and narrow-window density have recorded limits. Preserve financial/evidence qualifications; exact-candidate release acceptance remains under V2-7. |
| <a id="v2-7"></a>V2-7 | **Partial:** [default V2 startup/isolated diagnostics](docs/work/2026-10-26-v2-runtime-cutover.md), [independent installation identity](docs/work/2026-10-26-v2-installation-identity.md), [exact unsigned starter inputs](docs/work/2026-10-26-v2-catalog-signing-inputs.md) and [frozen Windows verification](docs/work/2026-10-25-v2-frozen-verification.md) completed within development scope; owner V2-UX walkthrough completed. | Intel/installed/no-build-toolchain checks and exact-candidate release checklist remain, including subsequent source UI follow-ups; version/signing/publication retain their separate authorization. Development artifacts do not establish release provenance. |

[Flexible financing destinations and tangible assets](docs/work/2026-11-16-flexible-origination-assets.md)
extends V2-3/4/5/UX in development: exact financing independent of full cost and
valuation, general tangible assets with signed value estimates, both signs of
liability transfer, precise legacy Citi source roles, seeded Loan interest and
completion-driven next-statement review. Existing private pilots stay pinned;
schema 27 requires a fresh profile. Human/platform/release gates remain separate.

[Loan review cues and import confirmation timing](docs/work/2026-11-16-loan-review-cues-import-timing.md)
adds consistent conditional form cues, destination-selector creation, a narrowly
qualified Capital import-warning policy with exterior source auditing, and measured
operation-scoped PDF decoding reuse. Financial verification/unknowns and owner
statement performance remain separate from synthetic timing and native UI checks.

[Prepared evidence through import confirmation](docs/work/2026-11-16-prepared-import-session.md)
extends V2-3/UX with bounded core-owned preparation, exact evidence retention and
zero source parsing after either interactive confirmation. Complete candidate,
source/catalog/profile, cancellation and account-intent validation remain active;
profile schema 27 and persisted reparse behavior remain unchanged.

[Opt-in loan payment posting and completion cues](docs/work/2026-11-17-loan-payment-automation.md)
extends V2-3/4/UX with explicit default-off authorization for future complete audited
Capital payments, lender-only posting with separate Transfers, automatic-selection
convenience and neutral completed-action cues. Existing profiles and evidence remain
unchanged until an authorized new import; financial/native verification and owner
acceptance are recorded separately in the work record.

[Fidelity retirement statement value review](docs/work/2026-11-17-retirement-summary-review.md)
connects the admitted source closing-value service to a dedicated summary Review
under V2-3/4/5/UX. Contributions and market changes remain period-summary evidence;
recording the source value creates no journal, transfer or budget effect. Separate
summary pending/completion status and source-value recovery close the cash-review
dead end without extending securities, payroll or per-contribution accounting.

[Opt-in statement value recording](docs/work/2026-11-17-statement-value-automation.md)
extends that journey with explicit default-off future-import authorization for
eligible nonposting Fidelity closing values. Exact source proof, current consent,
physical profile, conflict/history, cancellation and retry guards remain mandatory;
ordinary transaction/budget accounting and separate loan automation are unchanged.

[Statement-family imports and Documents table](docs/work/2026-11-18-import-families-documents.md)
extends V2-3/4/5/UX with finite Vanguard/HSA/Citi source-role refinements,
Vanguard and Fidelity HSA nonposting statement-value review and opt-in recording,
sortable/filterable document discovery, and PDF account provenance for sections
with balances but no activity. Unexplained money/date content and independent
capture qualifications remain visible; schema and immutable saved evidence stay
unchanged. Agent verification and owner/platform/release gates remain separate.

[Import review follow-up and batch safety](docs/work/2026-11-18-import-review-followup.md)
refines remaining named source layouts, audited empty HSA tables and printed Wells
product defaults under V2-3/4/UX. Stable batch actions, safe Alt shortcuts and neutral
current-file pending states prevent accidental Skip/stale evidence. Source repair
and a unified compact progress handoff remain design discussion; replacement card
identities retain explicit many-to-one associations. Human/platform/release gates
remain separate from agent verification.

[Account consolidation and unified import progress](docs/work/2026-11-18-account-consolidation-progress.md)
implements the subsequent V2-3/4/5/6/UX refinement: audited irreversible consolidation
of compatible records of one actual account, original-owner evidence/journal history,
conflict preflight, continuing identity in matching/reports and retained-number history.
The first version excludes named loan, lifecycle and saved-reconciliation histories.
The owner-selected [December 8 account identity continuity](docs/work/2026-12-08-account-continuity.md)
adds explicit per-account cross-institution authority for compatible cash/card
statement identities, preserving original owners and exact future matching scope.
Preserving schema 49, metadata roundtrip, independent integrity, Windows native and
fresh discovery checks pass; owner/platform/release acceptance remain separate.
One compact import progress surface now surrounds account/review decisions, with
guarded cancellation and final per-file outcomes. Fresh pre-release schema 28 replaces
27 for new development profiles; existing owner trials remain pinned. Synthetic
financial checks, native Windows journeys and independent design/integrity/acceptance
checks pass; owner, other-platform and release acceptance remain separate.

[Remaining Citi warnings and V2 directory audit](docs/work/2026-11-18-citi-warning-audit.md)
refines V2-3/P2-4 with finite repayment/disclosure source roles and a read-only
directory diagnostic using actual V2 recognition/import warnings. Unproven monetary
lines remain reviewable, financial row identities and saved evidence are preserved,
and reports exclude raw activity/account data. No schema change; agent verification
does not establish complete capture, owner acceptance or release authorization.

[Bounded parallel import preparation](docs/work/2026-11-18-parallel-import-preparation.md)
extends V2-3/UX/P2-4 with up to four concurrent source preparations and a worker-sized
lookahead including the current statement. Reviews, current account decisions,
automatic policies and writes remain ordered; cancellation joins decoder work and
keeps confirmed imports. Read-only auditing shares the queue. Synthetic benchmarks
show preparation gains with exact evidence parity; archive-wide throughput and
other-platform/owner/release gates remain separate. No profile schema change.

[Citi graphic provenance and remaining shared roles](docs/work/2026-11-19-citi-graphic-provenance.md)
implements the continuation under V2-3/P2-4: bounded image/region proof and complete
shared Wells context preserve exact financial identities. The same 945-source audit
reduces review files from 254 to 223 (originally 275), with no new review/failure cases.
Graphic envelope evolution uses fresh profile revision 29; no owner profile is
migrated or activated. Remaining unknown context and owner/platform/release gates
remain separate.

[Import review for concrete defects](docs/work/2026-11-22-import-review-policy.md)
implements the approved V2-3/UX/P2-4 policy: unfamiliar source content and missing
verification are information, explicit financial defects still interrupt, and
new preferences default to when-needed preview while saved choices are preserved.
Financial automation retains its separate prior source eligibility. The same
945-source audit moves from 223 to 0 source-review cases with metadata and the
two extraction failures unchanged. Schema 29 remains; continuity/integrity
remediation is deferred below. Agent checks do not attest owner/platform/release
acceptance.

[Family-level import-warning review](docs/work/2026-11-18-import-warning-family-review.md)
identifies pending V2-3/P2-4 refinements from the owner-selected audit: 17 strong
text/proof candidates, a shared Wells fee-section auditor and Citi benefit-caption
provenance/date-context extraction work. These are bounded family capabilities,
not per-document exemptions. Cohort counts are not clearance promises; parser
implementation and replay/negative-case acceptance remain pending.

[Shared Wells sections and HSA/loan warning proofs](docs/work/2026-11-19-shared-statement-warning-rules.md)
implements the first selected V2-3/P2-4 subset: shared bounded Wells tail/fee context,
explicit empty-source and origination qualifications with exact financial identity
preservation. The same945-source audit reduces review275→254 and introduces no
new review/failure cases. Remaining Wells context and Citi extraction/graphic
provenance remain unsupported work, not waived evidence. Schema unchanged; agent
verification, source-capture limits and owner/platform/release gates stay separate.

The [import closeout](docs/work/2026-11-23-import-closeout.md) makes folder import
primary and shows every extracted row in manual review without changing bounded
recognition or confirmation authority. Scoped loan validation reduces measured
summary-read cost, with a smaller measured import gain. The designated historical
post-import reference is frozen locally for disposable account-name/transfer-flow
tests next. Owner feedback on imports/Accounts/setup is positive; financial/native
and independent checks pass, with broader acceptance remaining separate.

The [transaction review and transfer resolution phase](docs/work/2026-11-24-transaction-review-transfers.md)
implements profile-wide historical review with sorting/filtering, description
grouping and atomic bulk decisions, plus full-scope transfer preparation for one
final confirmation. Measured populated-profile improvements include bulk writes
and coherent Wells loan reads. Focused/native/integrity checks and fresh screenshot
discovery/recheck pass; significant saved-result and native selection findings are
resolved. A new pinned disposable reference copy is verified. Human/platform/
release gates remain separate; no unattended posting or daily-profile activation.
November 25 refinements add readable state colors, compatible bulk-review queues,
same-day repeat discovery, atomic multi-pair occurrence decisions and coherent
saved-state refresh. Core/native/independent checks and fresh screenshot journeys
pass, with count clarity and saved-repeat discovery findings resolved. The owner
selected greenfield format 31: older development databases are refused, with no
migration or compatibility validators. All 946 frozen originals reimported
successfully into a fresh disposable baseline; the frozen capture stays unchanged.
Owner workflow testing and platform/release acceptance remain separate.
The owner confirms false repeat detections are eliminated and accepts the new
tab behavior. Immediate category return and filter/tab order are now fixed.
Further latency research isolates missing join indexes, repeated evidence-model
construction and hidden-page refresh competition. The owner has now agreed the
[transaction architecture roadmap](docs/client-transaction-architecture.md):
complete durable SQL facts and unposted candidates, separate balanced posted
journals, set-based reads and profile-owned revision-bound memory. Source metadata
needed downstream is materialized as typed SQL data at ingestion; each
review/posting phase produces a more distilled record with stable audit links.
Ordinary consumers, including posted metadata and financial preflight, must read
zero archive content blobs and construct zero evidence objects. Full evidence
verification moves to import/open/audit/recovery and relevant detail access;
ordinary clicks no longer replay or hash the archive. Nine dependent chunks
cover fresh schema/import, owned sessions, SQL reads, posting, specialist/transfer
workflows, remaining consumers/recovery, desktop integration, old-path removal
and populated independent verification. This supersedes the cache-first research
proposal. Fresh runtime format 32 now implements the relational source/candidate/
journal model and shared service cutover. Independent financial, populated growth,
consumer regressions and native/fresh UI checks pass. An empty pinned disposable
handoff is verified. Five native 1,562-row save/refresh/paint samples give p95
2.028 seconds against the two-second target; that narrow miss remains a measured
qualification. No reference data/account setup is copied
and no old-development migration or compatibility layer is provided.

The [similar-description review groups](docs/work/2026-11-24-transaction-review-transfers.md#similar-description-implementation)
are implemented with offline approximate matching, exact source-row selection and
preserved staging/financial checks. Frozen-reference scale, independent integrity,
native integration and fresh screenshot critique pass; compact decision/date and
active-filter findings are resolved. Fresh live discovery completes after desktop
availability; captured-versus-new-choice and recovery feedback fixes pass targeted
live recheck at both sizes. The existing development launcher is updated without a
financial schema reset; owner acceptance and platform/release gates stay separate.

The [document browsing and sustained-import follow-up](docs/work/2026-11-23-document-browsing-import-followup.md)
adds retained-original panes to Documents and account-scoped statement browsing,
draft-safe review return, setup status colors and persistent loan setup recovery.
Summary-history validation takes about half the measured time with exact proof/
financial parity and preserved corruption refusals. Financial/native/design and
independent checks pass; schema unchanged. Owner archive timing and platform/
release acceptance remain separate.

The approved [import scale and first-run refinements](docs/work/2026-11-23-import-scale-onboarding.md)
are implemented and agent-verified: persistent responsive original/account layout, OCCU section
defaults, remaining Citi refusals, actionable loan setup, editable onboarding and
measured serial import improvements. All 946 files recognize without source review
or failures; exact evidence/financial parity, integrated/native/independent checks
and fresh pinned first-import startup pass. Owner/platform/release acceptance
remains separate; no owner-profile activation is selected.

The approved [import experience refinements](docs/work/2026-11-22-import-experience-discussion.md)
are implemented and agent-verified: resource-budgeted workers, integrated continuous original
viewing, Wells printed product/name defaults, and pending loan setup resolved by
dated bank funding. Documents mouse-header sorting is fixed. Financial integration,
native/independent checks and fresh pinned profile-30 startup pass. Owner/platform/
release acceptance remains separate; statement continuity and general source
remediation stay deferred.

V2-5 distinguishes newly computed live reconciliation checks from explicitly
saved decisions and their current/stale input versions. The
[durable-history packet](docs/work/2026-10-25-v2-reconciliation-history.md) completed
development and independent verification; owner UX and release gates remain open.
The [code and checks map](.agents/skills/parsetrail-workflow/references/code-and-checks.md)
links component contracts, implementation entry points and verification guidance;
it does not maintain another candidate queue.

The requested [client UI/UX and performance evaluation and implementation](docs/work/2026-10-26-client-ux-performance-evaluation.md)
completed a single guided workspace with discoverable details and background
document/report reads. Profile schema and financial rules are unchanged; existing
owner pilots/runtimes were not activated or replaced. Release status is unchanged.
The subsequent [archive-backed demo](docs/work/2026-10-26-archive-ui-demo.md)
imports all 946 owner-selected originals into a new pinned f92c025 workspace for
review, with verified original preservation and no authored accounting decisions.
[Inline account creation](docs/work/2026-10-27-inline-account-creation.md) now lets
reviewers create an editable document-backed account without leaving assignment
review; source assignment and posting remain separately confirmed.
The subsequent [batch assignment and original preview](docs/work/2026-10-27-batch-account-assignment.md)
reuse exact institution/printed-account associations across saved documents,
stage new accounts for one confirmed atomic batch and expose retained originals
through managed default-app handoff. Parser-known institution is read-only.
The [embedded reader and account-context follow-up](docs/work/2026-10-27-embedded-originals-account-context.md)
replaces default external handoff with memory-only PDF/CSV viewing, adds selected
document facts inside account creation, shortens new names to visible last-four
digits and protects unapplied batch work with discard confirmation.
The [accountless review follow-up](docs/work/2026-10-27-accountless-review-performance.md)
removes selection-time database reads, makes confirmed row-based document
associations explicit and refreshes changed document/batch views on activation.
The [transfer/register follow-up](docs/work/2026-10-27-transfer-performance-register-review.md)
adds background transfer review, transaction-scoped verification reuse, explicitly
confirmed batches of isolated matches, repayment navigation and inline category
management while retaining whole-liability accounting and correction history.
The [populated transfer performance follow-up](docs/work/2026-10-28-transfer-populated-profile-performance.md)
removes repeated history/binding scans within a verified transaction; actual-demo
read-only parity and representative posted-history checks cover the previously
missed workload. Broader review polish and platform/release gates remain separate.
The [full-window planning packet](docs/work/2026-10-28-transfer-planning.md) adds
automatic preparation, explained tentative conflict proposals and one explicit
confirmation of selected compatible pairs; unresolved alternatives remain pending.
The [transfer review recovery follow-up](docs/work/2026-10-31-transfer-review-recovery.md)
makes manual resolution and correction prerequisites explicit while retaining
the same reviewed accounting history and profile-scoped confirmation safeguards.

### Parser and catalog track

The [parser contract](docs/client-parsing.md) and [family inventory](docs/client-parser-inventory.md)
define the technical scope. All current parser families, including recent Citi,
remain required for the first 2.0 release.

| ID | Outcome and current state | Remaining work / dependencies |
| --- | --- | --- |
| <a id="p2-1"></a>P2-1 | **Implemented:** engine/family inventory and operation review. | Maintain the family matrix as supported operations change. |
| <a id="p2-2"></a>P2-2 | **Implemented:** strict finite declarations and provenance-preserving evidence design. | Extend only for selected supported source/accounting shapes. |
| <a id="p2-3"></a>P2-3 | **Partial:** client-owned finite handlers, bounded fixed decoder workers, [reviewed family source-fact dispositions](docs/work/2026-10-25-v2-readiness-audit.md#family-source-fact-dispositions) and [final frozen Windows worker/resource verification](docs/work/2026-10-25-v2-frozen-verification.md). | Targeted Intel native resource-limit checks; preserve disclosed capture/unclassified-item limits. XLSX has synthetic decoder evidence only and is not a workspace import format. |
| <a id="p2-4"></a>P2-4 | **Partial:** current family definitions, source-fact disposition inventory, signed routing/import path and successful synthetic admission for all declarations in [source](docs/work/2026-10-25-v2-family-source-admission.md) and the [final frozen Windows probe](docs/work/2026-10-25-v2-frozen-verification.md). | Intel/installed successful family admission remains open; synthetic admission and execution replay are not private-source parity or accounting acceptance. |
| <a id="p2-5"></a>P2-5 | **Partial:** local verifier/cache, atomic activation, signed-release install interaction and [exact final-source unsigned starter inputs](docs/work/2026-10-26-v2-catalog-signing-inputs.md) prepared for review. | Production detached signing and installed offline/rollback/compatibility checks, under explicit signing/release authorization. Unsigned inputs cannot activate. |
| <a id="p2-s"></a>P2-S | **Deferred from first release by DEC-2, separate service handoff:** immutable declaration-catalog API/storage/publication contract. | Reviewed design, accepted client integration and documented separate-branch handoff. Local signed-catalog installation suffices initially; service work remains required later and separately scoped. |

### Release checklist

- Complete or explicitly disposition the selected initial-release V2/P2 outcomes;
  invalid journals and misleading financial claims block release. Incomplete
  historical reconstruction can remain visibly unresolved under the contracts.
- Apply resolved DEC-1/2/3 and retain every remaining 1.x action's disposition in the
  [action inventory](docs/client-menu-inventory.md).
- Complete the required supported-family, signed-starter-catalog and installed
  offline checks, plus Windows/targeted Intel decoder, packaging and OS integration.
  Preserve the R2 no-build-toolchain environment check when that environment is available.
- Complete V2-UX and final supported-platform/native acceptance for the exact
  candidate. Old 1.4.2 acceptance and offscreen V2 success do not accept 2.0.
- Verify fresh-profile reopening/recovery and the independent 1.x fallback.
  Follow the release runbooks for the separately authorized release actions.

Full-page capture remains an evidence dimension requiring honest review and
disclosure; it is not a newly imposed blanket balance-reconciliation blocker.
Forecasting, new ML insights and complete historical loan reconstruction are
outside the initial 2.0 release gate.
The owner's Wells Fargo personal-loan parser-change deferral remains in force;
retained legacy synthetic origination/opening uncertainty is not new source fact
or permission to reconstruct that history.

<a id="unresolved-owner-decisions"></a>

## Owner decisions

| ID | Decision needed | Dependent scope |
| --- | --- | --- |
| <a id="dec-1"></a>DEC-1 | **Resolved October 25:** reviewed openings/dated values only; arbitrary manual journals are outside scope. Owner use cases are missing opening information on new loans and missing final statements on recently closed loans. [Decision record](docs/work/2026-10-25-v2-account-positions.md#scope-and-controlling-decisions). | V2-4/7; retain explicit origin/review and unknown settlement facts; closing metadata cannot invent a payment or zero a balance. |
| <a id="dec-2"></a>DEC-2 | **Resolved October 25:** local signed-catalog installation suffices for first 2.0 release; the catalog service follows separately. [Decision record](docs/work/2026-10-25-v2-account-positions.md#scope-and-controlling-decisions). | P2-5/7 remain initial-release work; P2-S is later separate scope. Production signing/publication remain specifically authorized actions. |
| <a id="dec-3"></a>DEC-3 | **Resolved October 25:** defer the listed legacy capabilities for now, preserving them as important future product work, preferably in a future context run. [Action dispositions](docs/client-menu-inventory.md#approved-initial-release-deferrals). Account setup JSON is reopened by the approved November 29 task. | ML training, recurring detector, appreciation calculator, standalone backup test, export presets/pivots, dashboard charts, server sign-out/contribution. First-release omission approved; permanent removal is not approved. |

## Later local spending and cash planning

These outcomes remain in the approved long-term client program. They are later
bounded assignments, not currently selected packets or initial-release gates.

| ID | Outcome / dependencies |
| --- | --- |
| <a id="cf2"></a>CF2 | Finish ledger cash-flow semantics under V2-5: account scope, refunds, transfers/payments, loan treatment and unresolved matches before forecasts use those totals. |
| <a id="cf3"></a>CF3a/b | Comparable-period spending service and UI, merchant/category drivers, uncategorized scope and transaction drill-down. Use fully covered comparable periods; default month versus prior month, then year-over-year when available. |
| <a id="cf4"></a>CF4a/b | Fixed/variable monthly obligation suggestions with evidence, abstention and persisted confirm/correct/dismiss feedback. Backtest without future-data leakage; missing/stale imports do not establish missed/stopped bills. |
| <a id="cf5"></a>CF5 | Exact account-level projections using confirmed schedules, income and card autopay account/due date/payment basis. Backtest forecasts, reserve each obligation once, expose assumptions/uncertainty and distinguish recorded/estimated values; show low balance/date and initial 30-day obligations. Available-to-spend discloses horizon, reserved obligations, buffer and freshness. Payment basis is not assumed to be current total card debt. Dated balance observations do not fill missing spending history. |

## Unselected proposals and deferred work

Retain scope decisions before implementation. Similar V2 functionality does not
automatically approve or complete an older proposal's broader/1.x scope.

| ID | State and disposition |
| --- | --- |
| Statement continuity | **Deferred November 22:** compare printed closing/opening balances across unambiguous adjacent statements for the same assigned account, currency and balance scope. Gaps, overlaps and competing sources leave the check unavailable. Later derived anchors remain separate calculations; never overwrite source evidence or create journals. Present continuity separately from internal transaction arithmetic and routine import preview. |
| Source integrity remediation | **Deferred November 22:** a focused issue/comparison workflow with linked originals and meaningful account/source recovery actions. Routine transaction preview is not a substitute for remediation. This does not select editable parser evidence or manual balancing entries. |
| R2 | **Remaining platform check:** Intel operation on a machine physically lacking build tools when available; prior system-only PATH acceptance remains historical evidence. |
| C2b | **Proposed legacy responsive-import work:** V2 already has worker/batch cancellation slices; reassess remaining need under V2-3 rather than open a duplicate implementation. |
| C3 | **Proposed:** measure frozen dependency graph, separate extras and improve scripts/migration lint; preserve devtools and native offline behavior before dependency removal. |
| W1 | **Proposed, separate website scope:** duplicate asynchronous theme loader/jQuery ordering; delayed-load/browser verification and separately authorized website release. |
| F1 | **Proposed broader offline onboarding:** map required V2 starter-catalog work to P2-5; no-model guidance and additional UX need selected scope. |
| F2 | **Proposed import history:** durable added/reused counts, archive/recovery states and restart-safe explanations; unstored historical counts remain unknown. Coordinate with V2-3. |
| F3 | **Proposed categorization rules:** ordered local rules, deterministic read-only preview and atomic application; preserve manual verification unless explicitly selected. After first insights. |
| F4 | **Proposed broader backup GUI:** legacy database/archive bundle and independent restore; V2-6 implements its fresh-profile scope, not automatic approval of all F4 scope. |
| ARM-CI / Apple Silicon | **Deferred native support:** bounded CI feasibility investigation is permitted separately. Native hardware, architecture-specific artifacts, Keychain/install/offline/update checks precede support claims/publication; no Windows/Intel release gate. |
| P3.1 | **Deferred:** device-loss encryption/recovery design for database, archives, backups, logs and swap/crash data; evaluate platform-backed storage and owner recovery tradeoffs before enabling it. |
| P3.2 | **Deferred:** Linux packaging, desktop/file-launch/data-location integration and testing on Debian-family and immutable desktops before advertising support. |
| P3.3 | **Deferred decision:** purpose or retirement of the account/download/admin dashboard; normal finance remains local. |
| P3.4 | **Deferred distribution trust:** Authenticode/timestamping and Developer ID/hardened runtime/notarization when adoption justifies vendor costs. |
| SERVER-1 | **Unselected, separate server scope:** non-root backend/bind-mount ownership hardening; staging permission/recovery rehearsal before separately authorized production changes. Server P0 remains closed. |

## Legacy IDs and historical evidence

L1/L2/L3/L4/L4R/L5b describe accounting audits, recovery, kernel/rebuild and
interpretation work from the earlier development sequence. Their completed
experiments are [historical evidence](docs/work/archive/2026-10-25-TODO.md#existing-ledger-and-insight-implementation-sequence).
Map surviving obligations to V2-2/3/4/5/6; do not reactivate migration or category
carry-forward. C1/C2a and 1.4.2 release acceptance are historical completed work.
V2-3a–c, V2-4a–b, V2-5a–b and V2-6a–b remain recognizable subtracks of the IDs above.

## Maintenance

The primary integrator updates status and dependencies when a packet closes,
links its work record, updates affected contracts, and clears the active TODO
entry. Keep validation logs out of this file and TODO. Record substantive owner
decisions in the packet record and apply their current rule to the relevant
contract or this roadmap; do not maintain competing decision logs or handovers.

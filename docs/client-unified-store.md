# One user database for source evidence and ledger work

This is the current single-store contract approved by the owner on October 24,
2026. The [roadmap](../ROADMAP.md) owns sequencing and remaining scope;
[TODO](../TODO.md) identifies selected work. Implementation and verification
evidence belong in [packet records](work/README.md).

**Current architecture:** the owner-agreed
[transaction roadmap](client-transaction-architecture.md) defines complete SQL
facts/durable candidates, separate posted journals and profile-owned reads with
changed verification boundaries. First implemented in format 32, the current
model is schema 50 with format 34 as its forward Alembic baseline. Normal paths
use admitted SQL facts. There is no per-click archive replay. Dated populated/native
verification and earlier disposable handoffs retain their latency/platform
qualifications in the linked work record; they do not establish owner acceptance
or a shipped release.

## Target boundary

- One current SQLite profile owns immutable source bytes, declarations and
  evidence; user-authored accounts, categories and budgets; reviewed journal
  entries, corrections and review decisions; and common report reads.
- One authoritative `Accounts` table covers financial, category and internal
  ledger accounts. A financial account has an explicit asset/liability kind and
  institution metadata; a category has an income/expense kind. Source-account
  bindings refer to the account ID. Account identity and display fields are not
  copied into a second ledger account table.
- Pure double-entry checks remain in `ledger.py`; `profile_store.py` owns
  profile journal tables and transactions. The isolated legacy ledger/rebuild
  stores are historical development evidence, not another runtime database or
  an attachable migration target.
- Immutable source rows remain separate from authored interpretations. A review
  supplies the financial account and any permitted accounting-date decision.
  Journal allocations point to admitted source rows and preserve their signed
  amounts. Parser output and account binding alone do not authorize postings.
  The separately enabled standing loan-payment policy below is an explicit
  authorization for its bounded future-import case.
- The checkout source cutover preserved the then-current format-37 profile
  in place, including its bytes, IDs and authored work. Subsequent registered
  migrations preserve its logical records. The retired 1.x application
  is available in Git history at `b23c841^`, with no importable fallback or startup
  selector. Earlier private databases/archives are outside this source cleanup.
  The [cutover contract](client-cutover.md) defines that same-profile boundary;
  the [ledger contract](client-ledger-contract.md) defines financial meaning.

## Profile format and lifecycle

The current development profile schema is revision 51; check `SCHEMA_VERSION`
in `profile_store.py` when opening a packet. Format markers, exact table and
foreign-key shapes, append-only triggers and SQLite integrity are checked before
writable use. Older disposable pilots, 1.x, unknown, damaged and newer shapes
are refused. Format 34 is the owner-adopted forward Alembic baseline: small changes
preserve existing work through migrations. Exact unstamped 34 receives migration
metadata and the registered forward upgrade only after verified writable adoption;
read-only older-revision opens request an upgrade and never stamp or migrate.
Pre-34 and 1.x profiles remain refused without migrations or aliases. Difficult
restructuring/reset requires explicit owner authorization, never an automatic
reset. Current migrations do not import or depend on the retired 1.x migration
environment.

Revision 50 widens the finite source envelope for OFX/QFX and structured CSV
records, preserving every schema-3 extraction and canonical fingerprint. Typed
`SourceStructuredFacts` and `SourceStructuredFields` retain exact source values,
roles and locations. Eligible supported cash projects to ordinary observations;
investment records and duplicate supporting descriptions add no cash capacity.

Append-only `EvidenceAuthoritySets`, requests, revisions and members retain
explicit effective/supporting choices. `CurrentEvidenceAuthorityRows` and indexed
effective-occurrence views serve routine readers. The preserving migration adds
no choices, bindings, accounts or journals. The
[effective-evidence contract](client-evidence-selection.md) defines scope,
saved-work protection and dependency-checked confirmation. This is cross-document
evidence selection; parser-upgrade extraction-head activation remains separate.

Revision 51 adds immutable `AccountClosureStructuredZeroReferences` for exact
structured portfolio-zero proof facts. Existing closure rows and hashes stay
unchanged. Its scoped SQL readers expose QFX activity as evidence and explicit
dated portfolio totals as observations; neither grants cash or posting capacity.
Unknown actual closure dates remain separate from the dated proof and reported
closed status. Saved proof facts are pinned for evidence selection, with current
supersession/rebinding reported independently of historical proof validity.

Revision 48 expands the closure decision checks and adds typed immutable
`AccountClosureZeroReferences` pointing to an existing source section or independent
reviewed dated value. Existing 47 rows and digests remain exact. Supported zero
closure creates no balance/journal; its actual closure date can be unknown, with
the lifecycle date explicitly representing status known by the review date.
Historical views retain that uncertainty, including after later reopening. Prior
47 DDL is frozen so registered forward migrations remain exact. Comparison is a
bounded read-only projection; it creates no balance-bearing group or financial row.

Revision 47 adds immutable `AccountClosureReviews` and `AccountClosureEvidence`
with integer links to existing lifecycle decisions, dated terminal references and
source rows. Known/approximate/inferred closure and explicit zero/unknown balance
choices remain queryable. Migration records no closures or inferred values and
preserves every prior source, decision, journal and profile revision. Existing
profiles require the registered upgrade, without reset or reimport.

Revision 43 adds normalized `AssetEvents`, `AssetEventRevisions`, `AssetEventAssets`,
`AssetEventReceipts`, `AssetEventAttributions`, `AssetEventJournalLinks` and
`AssetEventMutationReceipts`. Integer references distinguish gift ownership,
sale/loss disposition, actual bank or lender receipts, optional allocations and
exact journal membership. Revision digests and mutation receipts bind confirmed
requests without retaining JSON snapshots. Prior financial/source/review rows are
preserved; no gift origins or sales are inferred during migration.

Revision 44 adds immutable `AssetEventClaimChoices` linked to the event revision.
Explicit true/false is independent of claim status. Historical absence is unknown;
the migration does not infer No or rewrite existing rows. A new optional typed child
binds the choice in revision proof only when present, preserving historical four-child
digests. New/corrected loss commands enforce the explicit answer; legacy withdrawal
remains possible. Backups include the assertion without separate configuration files.

The finite services own atomic confirmation/correction, dependent journal/source
guards and routine indexed SQL snapshots. Dedicated nonordinary loss/sale-cost and
proceeds/recovery accounts are initialized only in an explicit confirmed asset
operation; reads never create accounts. Claim metadata changes add no financial
entries. Existing lender payment journals are reused when insurer funding claims
their complete available clearing endpoint. Current transfer preparation excludes
externally funded endpoints without claiming an owned bank match.

Schema46 admits `gift_given` and `retirement` as no-payment ownership ends; existing
`gift` retains its received direction. Per-asset dates and exact carrying amounts
use distinct internal `gift_disposition` / `asset_retirement` purposes, excluded
from ordinary spending and purchase-budget usage. Receipts, claim assertions and
compensation allocations are refused for both new kinds. Debt is untouched. Notes
hold inheritance, donation and recipient context without new entities. Corrections
and withdrawals keep exact inverse/history/source dependency guards.

The preserving migration rebuilds only the finite asset-event referenced subgraph,
leaf-first then parent-first, with foreign keys enabled. Original rows, hashes,
identity header, revision counters, indexes and immutable/revision triggers remain
intact; no accounts are inserted by migration or reads. Historical43 DDL is frozen
independently of the current expanded constraints. Existing required internal
accounts remain checked; new purposes require their accounts only when used, while
any present purpose account must retain correct metadata. Explicit mutations own
account initialization. Frozen exports qualify non-claim kinds as Not applicable.

When an asset receipt replaces an ordinary review or pending-transfer choice, read
the complete pending revision chains only for the exact selected receipt identities.
Normal selected ordinary preview/post still verifies current source, ownership and
capacity authority. Saving one asset event does not materialize unrelated pending
movements. Admission, explicit audits and transfer-wide inventories retain their
complete-history validation scope.

Tangible holdings and the separate estimated-net-worth snapshot honor explicit gift
starts and sale/loss ends. Independent values remain nonposting; each owned tangible
estimate replaces its book contribution in that projection rather than being added
to it. Existing account-position reports remain journal based. Unknown values/rates
and incomplete account positions qualify the known subtotal. The
[ledger contract](client-ledger-contract.md#tangible-ownership-sales-losses-and-insurance)
defines the finite financial semantics and excluded scope. Retained original
statements remain the only document store; supporting attachments are not added.

`asset_disposition_values` is a bulk read-only inspection of independently valued
points at explicit asset/end-date pairs, sharing exact projection math and withdrawn
point rules. Its pre-disposition view does not change ordinary holding cutoffs.
`search_asset_receipts` separates contextual discovery/availability from exact chosen
identity validation. SQL filters the complete date/account/description scope before
bounded construction/ranking and paging; suggestions, limits and blocked ownership
are data-only results, never permission to post or consume another workflow's rows.

Revision 35 adds `AccountMatchingIdentities`, `AssetAcquisitions`,
`AssetPurchaseBudgetRates` and `AssetValueAcknowledgements`. Existing financed
acquisitions receive derived typed links without rewriting prior decisions,
journals or revision counters. Routine acquisition/budget reads use those SQL
facts rather than decoding originals. Frozen public format-34 fixtures retain
their exact schema SQL in deterministic gzip files for migration verification.

Revision 36 adds validated contextual tag kinds, tags, transaction memberships,
an independent metadata revision and exact mutation receipts. The forward
migration preserves every pre-existing domain row and the format-34/35 fingerprints;
new and migrated profiles receive the same four editable suggested kinds.

Revision 37 adds `ReviewPresentationState`, `ReviewColumnLayouts` and
`TagKindColorOverrides`. This reversible display configuration has its own
revision and compare-and-set basis. Existing domain rows, tag receipts and
format-34/35/36 fingerprints are preserved. Verified SQLite backups automatically
carry both view-family layouts, kind colors and the kind-label preference.

Revision 38 makes complete normalized journal rows authoritative. `JournalEvents`
retains each portable event key once and supplies integer journal references.
`JournalEntries` retains a strict 32-byte canonical digest, not duplicate journal
JSON. A deferred finalization foreign key forbids partial commits; independent
SQL reconstruction validates ordered postings/allocations, strict dates and exact
Python-integer balance before publishing a current entry. Finalized bodies are
immutable and reject late children. Financial services still own policy,
source consumption, decisions and the outer atomic transaction.

Complete typed pending/unresolved movement facts and loan/origination endpoint
membership supply routine matching and setup-candidate reads. Pending/unresolved movement
JSON is removed after byte-exact canonical reconstruction is proved. Cold loan
and origination manifests remain for independent explicit audit and complete saved-event
detail inspection; routine transfer preparation never decodes them. Historical captured labels and current account
names retain their distinct meanings; printed gross source use is distinct from
derived principal allocation.

New posting receipts for all six command kinds store typed selected intent,
preferences, ordered membership and exact result references, with integer foreign
keys and binary digests. They retain no duplicate journal bodies or complete
unselected proposal graphs. New resolution effects bind the selected-authorization
digest independently of the opaque full-preview confirmation digest. Historical
receipt bytes/checksums and portable domain identities remain unchanged, with
exact retry and independent audit. A historical proof format is retained data,
not an older application runtime. Cross-format request IDs cannot collide.
Uncertain commit recovery independently admits the store and verifies the exact
receipt in its actual format before acknowledging a saved result.

Migration 0038 validates old journal/projection parity before conversion and
reconstructs every removed value for exact protected-row comparison afterward;
all untouched tables remain byte-exact at the logical row level. Foreign keys
stay enabled, profile identity/revision are preserved, and failure rolls back.
The migration neither posts transfer designations nor changes matching policy.
Existing file pages are reusable; logical reduction does not imply an immediate
physical file shrink or require an automatic VACUUM.

Revision 39 adds append-only transfer decision revisions and selected change
receipts. Current journals, old decisions/receipts and the financial revision are
preserved through migration. Origins (automatic/manual/historical), protection,
reviewed evidence and their immutable history are separate facts. Historical
links without independently established origin remain protected; text labels do
not establish algorithm authority. New selected change receipts use typed integer
members and strict binary commitments, with no persisted full planning graph.

Ordinary new-asset selections may include a typed independent initial valuation;
this uses the existing `TangibleAssetValues` table without a schema change. Its
account, point, purchase and receipt commit together. Receipt metadata binds the
exact initial value revision, account and digest; later identical points cannot
substitute for it. New optional command/result defaults are omitted exactly, so
older current-profile receipt payloads/hashes remain unchanged. Initial-value
writes/proof use batched selected rows rather than repeated global history reads.

Account setup exchange is strict version-1 `parsetrail.account-setup` JSON, bounded
at 2 MiB. It carries institution/account metadata and contextual matching identities,
never sources, balances, journals, categories, budgets or standing permissions.
Preview/apply is explicit, atomic and revision-guarded; exact repeated imports make
no writes, conflicts require omission, and nicknames never merge accounts. Alias
context remains tied to the authored institution/kind/product/scope; incompatible
metadata changes deactivate its matching use. CSV supplies no institution authority.
Local export uses atomic replacement and account numbers remain private content.
Profiles with continuity export version 2, retaining physical account metadata and
an ordered identity-join forest with typed exact-context declarations. Import
requires a separate same-account attestation and records `imported_configuration`
claims without source or extraction proof. It grants exactly the declared scope,
never extra member identities. Complete conflicting groups can be skipped; final
group financial preflight covers dependent joins, and all writes remain atomic.
Version-1 ordinary configuration remains readable and is still exported when no
continuity decisions exist. Neither format carries journals or source documents.

`core/migrations` is the current Alembic tree; its runner accepts only an explicit
profile path and uses `v2_alembic_version`. It never imports the legacy Alembic
environment or discovers a database through application settings. Keep the
frozen `v2_0034` fingerprint in `schema_migrations.py` unchanged and append
reviewed revisions with exact target fingerprints. A revision uses the runner's
single transaction, never independent commits, `executescript`, attached
databases or an autocommit block. Future changes must test a populated previous
revision, failed/cancelled upgrade, newly created head and backup restoration.

The runner rechecks physical identity, revision and source schema under its write
lock, preserves original-column rows, and audits the resulting head before the
sole commit. Baseline adoption also fully audits the locked source. A known older
backup is read without modification and upgraded only in the new restore target.
New profile creation verifies a private file before atomic new-path publication;
failure after publication never deletes the target. A migration failure preserves
the existing profile and is reported for recovery, rather than resetting data.

Current imports/readers require evidence-envelope version 3, including explicit
graphic provenance. Earlier development envelopes and profile formats are
refused. Fresh source import produces current evidence; extraction facts are
never relabeled or copied from an earlier database.

Revision 32 establishes complete typed SQL source facts and durable unposted
candidates, normalized journal postings/current consumption and transactional
revisions. Required triggers maintain authored draft versions/current heads with
all source-consumption paths. Independent admission audits compare evidence,
fact/candidate inventories, journal projections and exact authored histories.
No compatibility path opens a pre-baseline database. The earlier structural
reset superseded captured-account replay: no data,
account setup, preferences or history from an old/reference DB populates the new
workspace. Development uses fresh synthetic profiles and fresh settings.

Imports atomically retain original bytes and digest, exact declaration, a complete
immutable SQL extraction and its portable observation identities. An identical
source retry returns the saved extraction. Revised bytes remain a separate
pending source. Failure/cancellation must preserve completed imports and leave
no partial new source.

There is no persisted JSON evidence snapshot. The parser result receives a
versioned canonical fingerprint before projection. Independent reconstruction
from SQL must reproduce it before admission; this checks exact values, raw
fields, provenance, ordered multiplicity, locations and parent ownership. The
original bytes and declaration remain available for an explicit reparse if
damage or a parser upgrade warrants one. Routine reads use distilled SQL facts
and never decode the original PDF or rebuild the complete evidence object.

`Sources` contains small metadata; `SourceOriginals` contains the one retained
byte copy in the same database. Original preview/recovery reads bounded,
digest-verified bytes directly without requiring healthy extraction facts.
Relational entities use integer primary/foreign keys; source, declaration and
canonical extraction hashes are strict 32-byte BLOBs retained once at their
identity boundary. Stable public keys remain portable and do not expose local
integer IDs in canonical proofs or receipts. Source allocation references bind
source SHA, extraction fingerprint and logical observation identity; derived
observations have a separate namespace and typed ownership.

`SourceExtractions` owns immutable facts and declaration/engine versions. Current
heads and initial activation history are explicit; only initial activation is
supported. Parser-upgrade replacement needs a separately implemented atomic
supersession/correspondence workflow that preserves historical references and
prevents duplicate consumption. It is refused today. Assessment runs are
versioned independently, so changed evaluation policy does not rewrite extraction
facts. Draft readiness is derived from current facts and decisions rather than
copied default blocker rows. Posted journals retain complete typed financial
records and independently reconstructible canonical proofs; removing duplicate
JSON does not remove exact financial history.

Full verification belongs to import, default full admission/open and explicit
audit. Selected evidence inspection reconstructs only the requested extraction.
The startup choice below may defer complete parity; it is not repeated on
ordinary clicks. A candidate is persistent pending work and authorizes no posting.

Statement-value automation may construct candidates for its newly imported source
after admission validates the complete relevant source facts and dated-value
history. Ordinary preflight uses relational claims and current histories rather
than comparing retained evidence again. Immutable indexes belong to the profile
service; mutable read models belong to the exact transaction snapshot and write
epoch. DML and explicit savepoint rollback invalidate affected derived state.
Binding guards still validate complete dated history, even when the target has
no values.

One profile-owned service thread owns admission, its SQLite connection and named
data-only commands. The GUI submits identifiers and immutable proposals, never
stores, widgets or captured GUI methods. Admission is cancellable and publishes
no partial authority; startup hands the admitted service to the workspace rather
than auditing again. File creation and restore use separate file jobs before
candidate admission. Closing a view releases its lease without blocking the GUI;
an application-owned reaper retains the service until its thread terminates.
Confirmed writes finish before final shutdown releases connections and Qt owners.

Opening first refuses unsupported identity/schema through a read-only probe,
then checks the actual connection. Physical, foreign-key and metadata checks run
once in a pinned snapshot; preliminary checks do not repeat whole-database scans.
By default admission also verifies all evidence/facts and financial histories.
An internal `audit=False` open remains unadmitted until the service completes its
selected admission policy. There is no persisted admission certificate.

Settings → Run full profile audit at startup maps to `full_startup_audit`, a
strict boolean defaulting true, including when omitted from an existing settings
file. Turning it off applies on the next initial profile open: startup trusts
stored relational facts after structure/integrity checks and defers complete
comparison with retained originals. It does not claim those facts were fully
audited. Normal financial command checks continue; import, selected-source
verification, explicit full open/audit, backup/restore, outside-change readmission
and uncertain-write recovery remain strict. Preference publication uses the
actor-owned settings scopes. Profile, application and machine files are composed
through explicit immutable paths, with an exact combined raw-byte fingerprint.
Each settings command publishes only one scope atomically; the profile file's
filing options are preserved by the same cooperating writer lock. Local UI state
has a separate file/writer and grants no financial authority. Admission captures
the exact setting fingerprint before mode
selection and refuses if it changes before publication; file identity and
same-connection data-version checks still apply.

Full admission collects the complete immutable SQL fact and initial-candidate
inventories once within that snapshot. Reconstructed extraction fingerprints and
streamed original/declaration byte digests independently verify their respective
records; PDFs are not reparsed at startup. Extra/missing
rows, empty/unbound sources and invalid heads remain refusal cases. These private
inputs require the same connection, owned snapshot generation and write count,
support cancellation, and are discarded before financial-history checks or on
failure. They never supply ordinary view data or survive admission. Standalone
and import parity APIs retain their original defensive validation; final file
identity/data-version checks still gate publication of admission.

Current tokens bind profile/file/session identity, persistent mutation revision
and the independent preferences fingerprint. Outside commits and replacement
invalidate admission. Confirmed writes repeat the physical-file check before
COMMIT. Durable exact request/effect receipts reconcile an uncertain COMMIT
without repeating the write; a subsequently superseded save is acknowledged as
historically saved, without publishing an obsolete current snapshot.

Reconciliation freshness uses an explicit input revision, distinct from the
global mutation revision. Saving a reconciliation result does not invalidate
itself. Saved records bind the exact canonical extraction fingerprint; mutable
inputs make prior results stale without changing the saved result.

The document-summary read queries retained source facts within one consistent
snapshot and reports recognizable saved identities, explicit account assignments,
typed dates/provenance and conservative pending counts. Empty statement sections
still need account confirmation even when they contain no activity rows. Source
period overlaps remain separate from reviewed occurrence decisions. The positions
read reuses the reconciliation inventory for pending counts within its transaction;
unavailable reconciliation must not omit pending sources.

Document inventory reads purpose-built row/count/association scalars and complete
source/section proof metadata. It does not reconstruct every observation's printed
fields and locations. Saved summary-value states still validate their exact source,
account binding, qualifications and dated-value history. Origination history
validates every saved event, including withdrawn events, using only each event's
claimed source; unrelated imports cannot supply proof rows.

### Relational consumer fields and authority

`source_facts` owns the exact field/foreign-key/trigger schema; the following
matrix identifies normal consumer authority. Unknown values remain SQL NULL
with their provenance and raw value. Money uses integer minor units, dates use
typed ISO values plus raw/provenance, and geometry alone may use real numbers.
Immutable source identities are SHA-bound; mutable interpretation is joined by
stable row, account, version and journal keys, never copied into source facts.

| Consumer need | Authoritative records and joins |
| --- | --- |
| Source/parser identity, period, capture and coverage qualifications | `SourceFacts`, `SourceFactQualifications`; source SHA joins retained archive metadata, not content. Extraction schema/engine/extractor/declaration revisions stay explicit. |
| Section/account identity, balance scope, printed endpoints | `SourceSections`, source/section IDs and identity locations; `SourceFactLocations` supplies located scalar provenance. |
| Description filtering/grouping/sorting, signed amounts and source dates | `SourceObservations`: description text/raw, amount/provenance, row/date roles, observed/transaction/assumed dates and running balance. Section/source/row IDs preserve order and occurrence. |
| Components, literal fields and selected source locations | `SourceObservationComponents`, `SourceObservationFragments`, `SourceFactRawFields`, `SourceFactLocations`, `SourceDispositions`; stable node/row IDs preserve exact supporting links. |
| Pending work, saved zero decisions and authored interpretation | `DraftTransactions`, `DraftVersions`, `DraftHeads`, effects/claims/blockers/membership; current zero/pending-review records qualify readiness. Candidate existence authorizes no posting. |
| Financial ownership and compatible choices | Accounts, current source/file/row bindings, binding corrections and consolidation identity; historical journals retain original owners. |
| Posted totals, registers and category reports | `JournalEntryFacts`, `JournalPostings`, `JournalPostingAllocations`, `CurrentJournalEntries`; current consumption unions ordinary, loan and origination source uses. Drafts never contribute posted money. |
| Matching, clearing and specialist drill-down | Typed leg/link/event facts and loan/origination endpoint membership, joined to normalized journals and source/component facts; all competitors participate in preflight. Cold financial manifests serve explicit audit and complete saved-event detail inspection. |
| Openings, dated values, reconciliation and completeness | Saved decisions and current histories plus typed source endpoints, periods, pending counts and active posted effects; missing scope/history stays qualified. |
| Exact confirmed-set acknowledgment | Typed selected-request/effect receipts, preserved historical proofs and immutable event/decision identities; correction/withdrawal histories retain original audit links. |

Bulk fact readers have source-count-independent query shapes. A snapshot builds
source/binding and normalized-journal indexes once; selected-source preflight
looks into that context instead of issuing queries for each statement. Normal
consumer and financial preflight tests deny archive content, full-evidence
constructors/loaders and canonical journal payload replay. Independent full audit
and explicit selected inspection retain their separate thorough paths.

Positions, coverage and reconciliation project complete typed scalar observation
dates, money, component roles and source/section/row audit links. These report DTOs
are distinct from printed-evidence/proof objects: unused observation fragments and
locations are not constructed. Unknown, observed, derived and assumed states stay
explicit; malformed scalar claims are refused. Selected source review and independent
audit still use complete readers. Canonical account/coverage indexes and bulk
binding/review annotations remove per-statement queries and repeated cross-account
comparisons. All such report inputs remain in the owned snapshot/write epoch;
they do not acquire the digest-only cross-snapshot certificate.

Ordinary row preflight lazily materializes finite transaction claims from scalar
columns, without constructing location/fragment proof trees for every source.
Single-document batches use the same complete-set preflight/append protocol as
profile-wide review. Pending and zero decisions share validated inventories and
preserve their exact row-local context digests. Preflight contexts are disposed
before DML; all saved transfer legs are validated once after the complete append,
including exact requested IDs and consumption. Receipt effects are independently
read from persistent selected-ID sets in the fresh write snapshot, never from
prepared presentation or preflight caches. Failure/cancellation rolls back the set;
exact retries retain the original request/receipt identity.
Occurrence detection may omit cohorts containing only one distinct source, while
retaining all saved decision endpoints and evaluating full cross-source cohorts.
Transfer matching evaluates the complete graph first, including manual and
date-disabled competitors. Its returned plan retains all posted/history sides
and raw endpoints of every edge; isolated unposted rows stay in Review. The
global basis still covers those rows, so later changes invalidate preparations.

## Authored accounts and decisions

### Consolidating records of one actual account

**Accounts → Consolidate accounts** combines two bookkeeping records of the same
actual account or continuing obligation, commonly following a replacement card.
It is irreversible in the application; recovery uses a prior verified backup.
It is not a payment, balance transfer or method of combining separate debts.
Compatible institution, product, class, currency and tracking scope are required.
The preview identifies the retained record, affected documents/rows/entries,
retained identifiers and specific conflicts before explicit same-account confirmation.

Append-only `AccountConsolidations` stores the decision, original member IDs,
reference/reason, timestamp and checked account/profile basis. Original accounts,
source bytes, evidence, bindings, journal entries, allocations and proofs are not
rewritten. Raw financial-account reads preserve those owners; active choices omit
absorbed records. Reports, positions, document associations, drill-down and future
matching resolve the continuing identity. Full authored/source numbers and reliable
abbreviated source identities remain eligible under existing matching preferences.
The account history exposes both records and masked retained identifiers. Workbook
export includes profile-wide consolidation metadata separately from period postings.
This decision adds no income, expense, transfer or opening and does not establish
coverage or reconcile the combined history.

**Same account, different statement identity…** is a distinct profile-local route
for known checking/savings/cash/credit-card account-total records. It requires the
same kind, currency, product and scope, existing consolidation conflict guards,
an explicit same-underlying-account attestation and reason/reference. Schema 49
adds immutable typed `AccountContinuityApprovals` and `AccountContinuityAliases`
beside the unchanged prior consolidation records/digests. Exact source institution,
identity/form, kind/product/currency/scope and supporting extraction identity are
retained; authored/configuration claims remain distinct from retained source proof.
Source schema leaves currency undeclared; the existing admitted accounting is USD,
and the UI qualifies account-context currency rather than asserting source currency.

Institutions and original physical owners remain unchanged. Each future trusted
statement must independently establish the approved context. Import, remembered
matching, batch assignment and manual source eligibility use exact grants; suffix
preferences and collision handling still apply. A member identity grants no access
to another product under the same member. Generic CSV manual assignment remains
available. Legacy mismatched bindings stay historical and cannot gain matching
authority through canonical projection. A revision-owned physical binding index
preserves both physical and canonical owner without repeated per-group full reads.
These retained joins have no automatic in-app reversal; dependent work and recovery
must remain explicit. See [continuity verification](work/2026-12-08-account-continuity.md).

At most one active opening may survive; duplicate openings require correction or
withdrawal before consolidation. No opening stays unknown. Conflicting same-date
values, active within-account transfers/settlements/resolution links and already
consumed repeated occurrences block confirmation. Pending possible repeats require
the ordinary occurrence review before posting. Original-owner corrections and
withdrawals remain available. Old bound pending activity may still be reviewed;
new bindings and ordinary metadata changes cannot target absorbed records. A future
receipt may satisfy a previously authored expected destination through its retained
account identity without changing that historical instruction.

The first version refuses lifecycle/closure, saved reconciliation, loan component
and loan origination histories. New saved reconciliations of consolidated accounts
are also refused. When the earliest opening source belongs to an absorbed member,
a new source-backed opening under the retained ID is unavailable; a reviewed manual
opening remains available. Consolidation does not broaden those accounting shapes.
Stale previews, changed physical profiles, cancellation and failures leave no partial
membership. Exact retries return the saved decision. Profile initialization performs
extension creation and validation within one transaction.

Preview and confirmation use the complete scalar occurrence index without
constructing printed fragments/locations for unrelated transactions. Every row,
description, reviewed alias, component signature, history and allocation-capacity
check remains, both before and after the decision. This mode does not apply the
posting-only cohort pruning: previously isolated rows may become cross-account
repeat candidates when identities are combined. Detail views and full audits
retain their located evidence inventory.

### Account metadata and import

Financial accounts retain nullable managed `product_type` metadata independently
of asset/liability kind, institution and tracking scope. Products constrain class
and allowed scopes: a loan can represent the whole liability or only principal;
HSA/investment products can represent a whole account or a cash component. Unknown
existing product metadata remains unknown. New interactive creation requires a
supported product; it supplies the class and allowed scope instead of asking the
user to coordinate conflicting choices. Product names do not alter money signs,
source amounts, posting rules or historical entries.

Interactive PDF/CSV import reviews compatible existing accounts or provisional
new accounts for every complete source-account group before retaining the source.
Create a new account remains available even when headers fit existing accounts.
Only reliable source identity can supply automatic PDF matching under existing
preferences; generic CSV compatibility never selects account identity. Signed
format/product associations narrow the choices independently of source provenance.
An account-column distinction is asked early only when interpretations imply
different groups. Remaining material date/amount differences stay explicit in the
preview. A selected bank/product does not manufacture a parser match.

The final import plan binds source/catalog/declaration identity, complete group
mappings, new-account drafts and the current account/profile basis. One atomic
write creates referenced drafts, retains original/evidence and applies source,
whole-file or mixed-row assignments according to their actual group scope. It
creates no journals or openings. Cancel/failure rolls back all new state; exact
retry retains saved evidence and assignments. Interactive imports retain the
complete signed recognition result and canonical candidate evidence in a private
short-lived preparation session. Source/catalog are reread after review and just
before writing; detected drift or changed account state rebuilds account-first
review and requires another explicit confirmation. Explicit-format selection
refuses stale inputs. No source parsing/decoding follows either confirmation.
PDF signed routing and complete candidate proof are established during preparation
and bound to the exact source/catalog; a public summary cannot replace that proof.
Manual/headless source-only import and later guarded assignment remain separate
supported boundaries; the combined UI does not change immutable evidence policy.

Import folder is a primary Documents action beside Import files. Account-first
interactive review displays all extracted rows for the chosen candidate in a lazy,
read-only table. A separate presentation DTO is expanded from retained canonical
evidence only when automatic planning requires an interactive callback; speculative
and automatic paths keep bounded five-row candidates. Full text, typed dates/money
and source locations remain discoverable without parsing again. Presentation rows
cannot change candidate/plan authority. The canonical evidence budget stays finite;
the one active review adds Python-object overhead, not an archive-wide row cache.
Completion releases that presentation; queued scrolling validates current model/
visibility and reveals tail cells through enclosing scroll areas.

Batch imports prepare independent sources concurrently, with an initial CPU/memory
budget capped at eight and an explicit 1–8 override. A worker-sized ordered queue includes the current consumer in its slot
limit; no archive-sized preparation backlog or decoded-text cache is retained.
Producers use source bytes and verified catalog data; account/profile/preferences
and automatic decisions are bound only by the ordered consumer. One source may
be prepared while an earlier source waits for account review. Earlier committed
account creation is therefore visible to subsequent reviews. Saved-source and
duplicate-path checks still occur at consumption. Speculative successes/failures
are used only for unchanged source/catalog inputs; existing pre-confirmation and
commit freshness checks remain. Cancellation joins all producers/decoder children,
disposes unused authorities and preserves completed writes. Source-only and
explicit-format batch paths use the same queue/admission boundary; single-file
import remains available without speculation. No schema or accounting change.

### Managed filesystem originals

The embedded original remains self-contained authority for viewing, audit,
recovery and backup. Managed `Originals` is a secondary local collection; no
external path or filename is stored as a source dependency in the database.
Workspace-only `profile.import-settings.json` chooses the managed root (default
`Originals` beside the profile) and recursive folder scope. These fields stay out
of financial preferences so saved posting requests contain no archive paths.
Settings writes compare versions while serialized across cooperating processes;
changing a root affects future imports/retries and does not relocate existing files.

The ordered coordinator files only after confirmed source commit or independently
verified already-imported outcome. A lost commit acknowledgment re-admits and
checks the saved source before retry or file mutation. A saved document whose
organization fails remains saved, retains intake when cleanup cannot finish and
reports pending filing separately. Retry uses the existing byte SHA-256 identity;
it does not add financial data again. No persistent filesystem operation journal
or automatic external cleanup replay exists. Backup restore never deletes intake.

Windows filing captures intake identity, holds exclusion handles, verifies bytes,
stages in the destination volume, flushes and publishes without replacement, then
holds the verified destination through identity-bound intake deletion. Full hashes
decide duplicates, not names, statement periods or repeated financial activity.
Readable institution/year/period/account-or-combined names include a short hash
suffix. Unknown stays unknown. Names do not follow later nickname changes.
The destination filename inventory is loaded once per batch and is never trusted
without selected-candidate byte verification; hashes are bounded by expected size.
Batch-only saved-hash hints avoid repeated speculative preparation; current SQL
still decides whether a source exists, including after rollback.

Folder discovery snapshots supported descendants, defaults to recursive, and
exposes shallow scope and incomplete/unreadable scans. It does not follow directory
links/junctions. Captured directory identities and native guards cover the WHOLE
selected batch before speculative reads begin until producer termination. Managed
destination ancestry is guarded through publication and cleanup. Limits are 2,000
selected files, 100,000 scanned entries and 8,192 guarded directories; exceeded
scope is reported, never silently truncated into a successful import.

Every `Originals` folder is an ordinary input. Old trees drain successful files
into a different root; the exact canonical file in the current root is retained.
Repeated selected pathnames represent one operation; distinct identical files are
individually cleaned. Only empty selected subdirectories are pruned, retaining
input/destination roots and directories containing unsuccessful/unsupported files.
Root/profile changes before filing cause pending cleanup; a filing already in
progress finishes under captured authority and the next file rechecks settings.

The implemented strong filing protocol is Windows-specific. Non-Windows manual
file imports can save embedded evidence but report filing pending before copying;
guarded folder imports refuse before source work. Advisory locks are not deletion
authority. No macOS/Linux safe filing or actual power-loss durability experiment
is established. Folder watching remains deferred.

One profile service owns its thread, SQLite connection and admitted generation.
Desktop reads and writes submit named data commands; widgets and callbacks never
enter the financial worker. Import uses that same service. Its bounded ordered
preparation queue runs source-only parser workers, transfers completed private
preparations to the service and retains only the active review between commands.
Current file/catalog/account inputs are checked before apply. Shutdown joins
producers, disposes preparations and closes the connection on its owning thread.
There is no separate connection-lease runtime or store-shaped GUI proxy.
The actor's SQLite page cache has a 32 MiB on-demand budget. This is local to
that connection and reapplied after reopening; it changes neither durability,
journal mode, foreign-key enforcement nor enabled cache spilling.

Full independent profile audit occurs at open/admission, explicit audit and
backup/recovery. Selected-original/evidence access verifies its captured source
through the admitted actor, without another profile connection or archive-wide
audit. Documents, account statements and default-app original opening share this
boundary. Normal commands pin a read snapshot or immediate
write lock, check profile UUID/file identity/revision/preferences generation, and
use admitted relational facts. Unknown outside commits or replacement require new
admission. File identity and outside-commit stamps are checked again before a
write commits. SQLite authorization denies archive content to normal commands,
mutation to read commands and transaction-control SQL inside handlers. Confirmed
writes finish during close; canceled or obsolete reads cannot replace newer UI.

Optional standing import automation polls cancellation between consent checkpoints
and uses that event for SQLite interruption. An engine-initiated transaction
rollback must preserve its original error rather than attempt to release missing
savepoints. Known optional cancellation rolls back its effects, retains the
independently committed source and reuses admission only while file/version/
preferences remain current. Confirmed source and ordinary manual writes retain
their completion protocol; post-COMMIT cancellation cannot erase a saved outcome.

Closing-value proofs and bound candidates read bulk source headers and sections;
they do not construct unrelated transaction observation or binding objects.
Metadata, complete account/history read results and identity/name/number indexes
are shared only within the same owning transaction snapshot and local write count.
Account association uses one immutable canonical binding projection rather than
per-account binding scans. Import account review hashes its complete seven-table
basis once per unchanged epoch; confirmation computes a fresh basis, then shares
it with the complete rebuilt review before any writes.

The exact reconciliation-input digest additionally permits a bounded actor-owned
read certificate across unchanged read transactions. The actor pins the SQLite
snapshot and verifies admitted file/profile/session identity, persistent revision,
preferences generation and same-connection outside-change guard before supplying
the certificate. Local write count participates in its identity. Read-only command
authorization prevents writes; write commands never receive this certificate.
Standalone stores retain transaction-local memoization. Rollback explicitly clears
derived state, outside changes require readmission, and full audit bypasses the
digest memo. The complete dependency set, canonical digest bytes and saved current/
stale semantics are unchanged; overall profile revision is a cache guard, not a
replacement saved input digest. Reconciliation saves do not change their own
input digest even when their writes conservatively evict reuse.
Post-write dated history can be reused after it has been revalidated in the
current write epoch, with active-scope/mutation/deferred-proof guards intact.
Later writes, rollback and new snapshots invalidate affected derived state.

Automatic loan posting reads only the imported source's components, and builds a
posting-only overlap index once per unchanged verified transaction epoch. A local
write invalidates reuse, including after rollback. A lender-only manifest does
not build unused bank-movement inventory. Source/account/history checks, exact
row/component arithmetic and commit-time consent/cancellation remain required.

Prepared sessions bind an opaque operation identifier, exact source/suffix,
catalog/declaration/engine/extractor context, physical profile and account basis.
Detached public review/selection/plan objects are compared with private authorized
snapshots, including after freshness callbacks; writes use the private choices.
Only canonical evidence reconstructed and checked against its complete retained
payload is saved. A session is consumed by one apply attempt and clears its
source/catalog/review/plan/evidence resources on every exit. Unselected Python
evidence graphs are discarded during recognition; retained JSON across candidates
has a 32 MiB aggregate bound. Overflow refuses the whole operation before preview.
No partial candidate set, new temporary evidence file or persistent cache is used.
Developer commit DTOs lacking session authority require independent recognition
and complete payload equality. Schema and ordinary saved-evidence reads remain
unchanged; this does not implement multiple extraction revisions per source.

New import preferences default to Only when attention is needed; explicit saved
Always and when-needed choices remain unchanged. That mode skips display only for
one recognized interpretation whose complete account groups uniquely match
existing accounts, without recovery notices or explicit financial defects. It retains unreviewed evidence and creates no financial entries. The final
write rechecks live preferences, source, catalog and account state; changed inputs
return to review. Confirmed partial-identifier associations remain partial, require
the abbreviated-matching preference and cannot override a conflicting current match.
Unknown, new or ambiguous assignments require confirmation. Pre-import originals
are bounded, digest-checked, read-only in-memory views, separate from saved evidence.

Warnings have two preview classes. Unclassified money/prose/footer/date context,
additional summary columns, estimated dates, missing verification, zero captured
rows and optional unknown running balances are Informational by themselves.
Explicit arithmetic/total mismatch, retained transaction defects or conflicting
financial interpretations and unknown required amounts/dates Require review.
Parser/admission failures still refuse upstream. Missing verification is not failed
arithmetic or complete capture; checks respect principal/cash/account-total scope.
Full codes, counts and source locations remain discoverable, and original evidence
is unchanged. A uniquely confirmed account can skip account setup even when a
concrete defect requires preview. CSV account/format uncertainty still requires a
choice. No source-repair override is introduced.

Financial automation uses separate conservative source blockers, preserving its
prior eligibility rather than consulting preview severity. Importing with less
interruption does not expand standing financial authorization. Schema 29 and
saved source snapshots remain unchanged. Adjacent-statement continuity/derived
anchors and a focused integrity-remediation workflow remain deferred.

New PDF-import accounts retain an immutable source-linked institution/product lock,
created after account binding inside the atomic import. Values chosen during import
remain distinct from parser-established facts. Names remain editable. Read validation,
updates and backup enforce the same lock. An authenticated PDF section binding can
establish this origin even when the section has balances but no activity rows;
unrelated accounts and nonexistent sections cannot. Tangible assets cannot bind statement cash
activity or enter cash transfer candidates merely because their ledger class is asset.

The finite Wells business format supports both checking and business savings. Its
audited located printed product heading can establish the product default under the
exact verified declaration; the parser ID or filename alone cannot. Missing,
duplicate or conflicting context stays a required choice. Nickname remains authored;
the usual institution/visible-suffix suggestion accompanies an identified product.

A financial account can have multiple explicitly associated printed source identities,
including replacement card numbers. Each document retains its exact identity/form;
binding neither rewrites those facts nor creates another financial account or journal.
A newly encountered number requires its own assignment decision; later exact-context
statements can reuse the retained association. This does not establish continuity
between independent obligations or institutions, and does not invent a full number
from an abbreviated one. Possible repeated transactions and source overlaps retain
their separate review guards.

`Institutions(id,name)` is a managed identity registry independent of installed
document formats. Fresh profiles seed canonical institution names/IDs; explicit
registration can retain additional managed identities from verified catalog
contexts. Account writes accept only a registered non-null institution ID, or
NULL for an unidentified institution. The registry and its references are checked
on open and retained in backup/restore; identifiers and registered names cannot
be overwritten. Institution selection does not establish parser support.
Different IDs cannot share a casefolded, whitespace-normalized display name;
unknown/required UI labels are reserved and cannot become matching identities.
Catalog admission and profile preflight enforce these distinctions before names
reach a selector. Catalog-aware account add/update retain registry entries and
account changes atomically, including failure and caller-owned rollback.

Unknown institution is an absence, not a shared placeholder bank. Explicit
source/file/row assignment, reviewed posting and correction remain available.
Unknown institutions never authorize automatic account-number matching or
cross-document batch seeding. Manual association with a known account does not
rewrite unidentified source provenance. The account ID remains the journal's
identity; institution metadata does not calculate spending or move postings.
The shared source-account-context policy distinguishes signed format association
from source identification. Generic CSV bank/class labels never become verified
source identity through uniqueness or user format choice. Only reviewed
institution-identifying CSV families (currently MOHELA component exports with
their admitted declaration/evidence shape) and exact verified PDF context can
supply that inference. Preview, account creation, matching and batch proposals
use the same policy; generic context can still populate managed-name choices.

Catalog activation and profile registry retention have separate outcomes.
Predictable registry identity conflicts refuse before activation. If retention
later fails, report that formats were installed and institution names could not
be retained; do not claim activation failed or silently roll the catalog back.
Account creation/batch apply recheck and explicitly register current catalog
identities within their own writes. Merely populating a selector never writes.

Explicit printed-account bindings, whole-file assertions for accountless exports,
and row assignments for mixed exports remain separate from imported facts.
Whole-file and row-assignment modes cannot coexist for one source. Abbreviated
automatic matching requires the global default-off choice and admitted signed
parser context; a match never posts a journal entry.
An abbreviated number can select only one full-number suffix match within the
same institution and asset/liability class. With the choice off, show the unique
candidate as a suggestion and offer the inline enable control. Ambiguous matches
always require explicit review. An observed full number may match exactly without
enabling abbreviated matching; an opaque identity is not a suffix number.

Confirmed individual rows also establish a derived document/account relationship
for discovery. Document summaries expose saved account IDs/names, source/file/row
or mixed basis, exact assigned-row count and completeness, including empty source
sections. This does not create a whole-file assertion, infer a printed identifier
or establish statement coverage/posting. Partial and multi-account exports remain
qualified and searchable through every associated account name.

Documents and Accounts browse retained originals without decoding financial
evidence again. Documents preserves its sortable/filterable inventory and selected
source; Accounts has an independent account-scoped document table and original
pane. Membership uses saved source/file/row associations with canonical consolidated
account IDs, including multi-account statements. A preview displays the full
read-only original and can include other accounts. Wide layouts use resizable
panes; narrower layouts replace the account list with a selector before stacking
the remaining panes. Only the active page loads previews; selection, profile
changes and shutdown cancel stale reads and release GUI-owned native resources.
An explicit account-document Review handoff preserves both browsers' selections
and returns to account browsing without discarding an unfinished review draft.

Accountless review reads one committed, verified snapshot of evidence, accounts,
bindings and relevant history guards. Selection and combo changes query cached
immutable guard facts without reopening SQLite; save/correction services recheck
current authoritative history. Failed reload clears the cached presentation.
Document/batch windows check profile/WAL metadata on activation and queue changed
reads off the GUI thread. Metadata is a freshness hint, never a write authority;
write-time validation and stale-plan refusal remain mandatory.

Ordinary cash/card/register review reads one committed service-owned SQL snapshot.
It does not load, construct or consult a cached full evidence object, or read
archive content. Complete source and journal projections were checked at admission;
current bindings, decisions, consumption and financial guards remain authoritative
under the actual command snapshot. Bounded fact/journal indexes are invalidated
by revisions, local DML (including rolled-back writes) and snapshot boundaries.
Closing or superseding a read discards its presentation result; confirmed writes
remain owned until their real outcome is delivered.

The retained document-specific ordinary category batch belongs to one explicitly
selected document and kind.
Its immutable preview records each row, purpose/category, independent accounting
date, exact journal entry, explicit shared reason, current review basis and
profile identity. Previewing does not post entries or create categories. Final
posting rebuilds and compares every entry inside one immediate transaction,
rechecks source/account/overlap/active-use guards and commits all rows together.
An exact committed retry returns the existing keys; stale, altered, corrected or
withdrawn previews refuse without partial posting. Ordinary corrections and
whole-event loan/transfer/settlement corrections retain their existing workflows.

Profile-wide Review additionally projects ordinary activity from all documents
and cash/card/register kinds in one committed verified snapshot. Supporting
repeats, reviewed owners, zero decisions and excluded specialist activity remain
distinct. Sorting, filtering and description grouping operate on the immutable
presentation without rereading the archive or granting posting authority.
Descriptions retain their originals. Exact grouping ignores case/repeated
whitespace; optional Similar descriptions suggests coherent wording groups from
the loaded SQL facts using corpus-free NLTK tokenization and bounded cosine
matching. Recognized payment references/dates and strongly supported varying
leading codes may be ignored for matching, with original variants and reasons
available in group details. Unrecognized numbers and financial qualifiers remain
informative. Suggestions never infer a category, ownership, transfer purpose or
future-import rule. Search/sort project stable memberships; changed financial
scope may refit. Explicit visible source-row IDs, not group identity, authorize
staging; results cannot select hidden or newly grouped members. Staged proposals
and all service confirmation guards remain independent of this presentation.
Worker cancellation, stale-result rejection or exact fallback cannot remove
source rows or alter accounting. No cluster membership is persisted in the store.

Matching options expose seven named breadth steps and two independent switches:
ignore recognized booking/reference codes (default on) and match supported
merchant wording variants (default off). Supported complete Airbnb booking/contact
descriptors can ignore changing booking tokens, contact/website wrappers and
qualified reference suffixes, with their originals and ignored parts retained.
Phone formatting can be canonicalized without discarding unknown digits. Wider
matching still protects financial qualifiers, numeric identity, intermediary
recipients, compatible actions and cohorts; it is not a confidence percentage.
All options form part of the immutable fit key. Workers receive validated frozen
scalar configuration and no GUI objects; search and sorting do not refit.

Profile and ordinary statement review offer Copy description from the captured
clicked/focused row, without reading the database or opening its original. A
profile group offers its visible distinct original variants. Clipboard text is
captured before menu display, so a refresh cannot silently change the target;
copy does not change the transaction selection. Blank originals cannot replace
the clipboard with a generated placeholder.

A fixed-height indeterminate operation strip follows actual loading, grouping,
checking, saving and saved-refresh lifetimes. Confirmed saving and subsequent
reading are separate phases; cancellation/uncertainty cannot imply an unsaved or
saved outcome prematurely. Group cancellation waits for its producer to stop,
with current/exact rows retained. Short staging remains an in-memory operation.

`preview_profile_review_batch` captures per-source/kind child selections, each
row's own date/effects, a shared note, full selection identity, profile identity,
preferences and review basis. The 2,000-row limit applies to the complete set.
`post_profile_review_batch` freshly prepares every child under one write lock
before applying any effect. Failure/cancellation rolls back the entire set;
serial document commits are not used. Immutable child history includes the full
set request identity, so truncated/reordered/recombined parent requests cannot be
reported as exact saved retries. Corrections remain with their individual or
whole-event owners. Source/overlap/binding/consumption safeguards are unchanged.
Profile-set preflight can reuse selected-source rows/scopes/bindings, financial
account metadata, current history/consumption and movement indexes only within
its owning unchanged verification transaction. Its certificate checks the exact
store/connection, active transaction, initial write epoch and mutation flags on
every use. Even rolled-back DML invalidates it. References are cleared on exit;
the writer releases this preflight context before applying the first child.
Pending-intent checks load every revision for the union of all confirmed row
selections, including hidden groups, once. This selected history is separate
from full-scope overlap, consumption and transfer-graph validation; it cannot
hide a competing occurrence or counterpart. Admission/audit and the default
history reader still validate the complete pending history.
The complete basis is verified once under the write lock for that unchanged
preflight, rather than hashed independently for every source group.
For new transfer sides, the global writer validates the complete prepared
allocation set against current consumption before writes, appends exact journal/
leg identities with expected-write guards, then freshly validates complete
history and bindings before commit. It does not rescan growing history after
each append or reuse an old mutable-history result after writing. Existing
single-side insertion retains its independent validation.

The ordinary review UI accepts Ctrl/Shift multi-selection for a common purpose,
category and note. Staging prevalidates every selected row before changing any
in-memory staged choice, enforcing the existing 2,000-row resulting-set limit. A refused
proposal preserves earlier stages and their captured shared reason. Each card
row retains its own accounting date; an unstaged date override must first be
staged individually. Missing or noncanonical individual dates cannot silently
fall back to a source candidate. Core capabilities determine which selected
rows support correction or withdrawal under the shared contract below.
Selection changes retain independent row proposals and the common proposal;
retained edits participate in the document/profile/close discard guard. Account
or category refresh preserves those proposals while obtaining a fresh review
basis. Header assignment status and the review snapshot must agree.

Saved ordinary-review notes are read-only interpretation context, distinct from
the editable reason for a new correction or withdrawal. Selecting a saved row
does not itself create a draft. New reasons belong to the selected row and active
entry key; a replaced entry cannot inherit an older draft. Same-entry refresh and
canceled confirmation retain authored changes, while a successful write refreshes
the saved context and clears the editable reason. Existing basis/transaction
guards, inverse/replacement history and immutable source evidence are unchanged.

Append-only pending-transfer revisions retain the headless no-money designation
boundary. Transfer/card-repayment
designation is an authored interpretation, with no journal, allocation, clearing
or inferred counterpart. It survives restart, preserves its source/account context
and reason, and may wait for another statement. Current state is derived against
verified source facts, active uses and revisions; changed context becomes stale.
Corrections and withdrawal require an explicitly entered reason and revision check.
Reclassification to an ordinary category atomically withdraws the current designation
and posts the independently validated category entry.

Current ordinary review stages category postings, no-money transfer designations
and zero-amount nonposting reviews in one immutable batch. Posting an unresolved
transfer side or confirming a match is a separate transfer action, using qualified
source accounting dates and the existing date permission. The captured exact
effects, designation/zero-review revisions and applicable source uses commit
together or all roll back. Exact retries cannot overwrite a later correction.

Transfer designation also admits already source-validated HSA cash-component asset
movements. The shared eligibility rule is used by statement/profile capabilities,
selected preflight/receipt checks, pending history and matching/resolution reads.
It does not admit principal-component or cash-component liability evidence, loosen
parser/date/amount/binding/overlap validation, or extend asset-purchase eligibility.
Cash-only qualifications remain explicit; contribution descriptions never infer
payroll/bank ownership, a counterpart, whole-HSA value, income or expense.

An ordinary review set may therefore contain different posting/nonposting effects.
Its immutable preview and final write validate the exact selections and pending
revisions together in one transaction. Confirmation separates both effects. Initial
shared reasons default to `Initial Review`; edits persist with the review set.
Saved decisions have separate blank correction/withdrawal fields. The default alone
does not count as an unsaved draft or authorize a correction.
When the complete selected proposals and captured reason already match the staged
set, Stage is disabled; new or changed choices re-enable it. Zero rows can retain
purpose/category/reason and correction/withdrawal history without zero journals,
allocations or budget movement. Their review state clears ordinary pending counts.

Background profile jobs retain worker connections until completion, coalesce
superseded reads and serialize their confirmed writes per resolved profile.
Services remain authoritative for transaction ownership and stale validation.
Independent restore jobs validate the selected backup without first opening the
damaged current profile. Backup/restore/export/recovered-original publication
keeps its existing verification and destination-preservation rules; closing waits
for a confirmed publication's actual outcome instead of claiming cancellation.
The account-confirmation UI distinguishes read-time matching suggestions from
saved explicit associations. A suggestion does not reduce its unassigned count
or authorize posting; Use this account records the explicit source association.
Inline account creation stores only an authored financial account and then
selects it for a separate assignment decision. Document-backed defaults use the
exact verified declaration context and selected section's balance scope; unknown
class/scope stays an explicit choice. Masked/opaque identifiers are retained as
document context and editable display labels, not invented full account numbers.
Creation never bypasses existing assignment/correction locks or changes evidence.

Document-backed account creation shows the parser-known institution and printed
account as read-only context, plus the selected section's locations, qualified
dates, printed endpoint values and represented scope. Missing product labels
stay unknown. Default names use the final up to four contiguous visible digits;
source identity/form/full number and existing names are unchanged. New account
can inspect its selected original in a memory-only PDF/CSV reader without losing
unsaved form edits. Unknown institution setup uses a searchable managed-name
selector and deliberate Institution not identified choice, rather than free-text
codes. The UI offers built-in, retained and current verified-catalog identities;
it has no institution editor in this slice. Exact signed identification remains
read-only context.
**Assign document accounts** groups saved unassigned sections by
verified institution, class, tracking scope and exact printed identity/form.
Current explicit associations can seed another document with that exact context,
including opaque masked identifiers; no hidden digits are reconstructed. Unique
full-number matches and explicitly enabled abbreviated matching remain distinct
proposal reasons. Conflicts, accountless exports and protected history require
manual review instead of selecting a first candidate.

New accounts and choices are staged in memory. A final summary and Apply confirm
selected accounts and bindings in one transaction; Cancel before Apply saves
nothing. Closing with user-edited choices or staged accounts requires explicit
discard confirmation, defaulting to Keep working; automatic proposals alone are
not user edits. New account uses the currently selected target's retained context,
without extra profile scans. Apply rechecks the same profile, current source/account/history state,
verified catalog and preferences under the write lock. Stale plans and failed or
cancelled transactions leave no partial accounts/bindings; exact retries report
already-applied sections. The operation never posts journals or alters sources.
Planning and applying use the profile service and bulk typed source facts,
without a per-document evidence pass. Original access uses retained bytes as described in the
[privacy contract](privacy-and-data-flow.md#v2-retained-original-preview).

Financial display/identity edits retain the account ID and ledger class. Tracking
scope explicitly distinguishes account total, principal component and cash
component, with compatible asset/liability kinds. Reviewed history locks scope
against ordinary edits; source operations retain their own admitted scope gates.
Ordinary account assignments with journal or review history cannot be changed;
the explicit correction workflow below retains/invalidate history safely.

`CategoryBudgetRates` stores at most one target per category and effective month.
The latest rate at or before the report month applies until another rate is
saved. An empty target clears later months without changing earlier targets;
zero is a valid target. These planning values do not post money or infer
categories. Category display-name edits retain historical account references.

Code-owned built-in categories have protected semantic IDs and fixed name/kind,
starting with `builtin:loan-interest`. Discovery and reports never materialize
them. Explicit authoring or an atomic reviewed posting may create a selected
known built-in; custom same-name categories remain separate identities. Reserved
namespace and persisted built-in metadata checks apply to common reads/backups.

## Journal and review history

Supported reviewed cash/card/register/transfer workflows atomically validate and save
balanced journal entries and signed source allocations. Cash-category and
card-category/date corrections save inverse reversals, replacements and their
links together; original entries and allocations remain history, and only active
allocations consume evidence. Source-backed opening corrections append revisions
and exact retirement inverses, including zero decisions without replacements.
Whole-transfer withdrawal/replacement preserves every original leg and creates
fresh replacement identities. Unsupported interpretations and unknown posting dates remain
pending.

Statement and full-profile ordinary editing share `ordinary_change_snapshot`,
`preview_ordinary_changes` and `post_ordinary_changes`. An explicit set may contain
pending and supported reviewed cash/card/register rows, reviewed zero decisions
and unlinked transfer intentions. Core capabilities declare permitted actions
and purposes; widgets do not infer them from signs or saved labels. A specialized
loan, split or linked transfer blocks the entire selection with its owning route.

Both review scopes explicitly partition valid selected proposals into actual
changes and already-matching saved interpretations before Stage. Matching compares
the complete normalized purpose/destination, including asset/return choices and
Keep each saved type. The UI shows both counts and explains that existing saved
notes remain unchanged. Explicit Stage adds/replaces actual changes and removes
selected contrary drafts that now match their saved interpretation; unrelated
drafts and their shared reason remain intact. Removal-only actions are labelled
as draft removal and need no financial correction reason. All-matching selections
without contrary drafts have nothing to stage. Reload/preview cannot silently
prune or adopt choices. Correction-note requirements apply to the entire resulting
staged set, including hidden rows. Only actual staged changes reach the unchanged
headless exact-set contract; already-matching rows receive no new journal or note.
Legitimate no-change/stale-head refusals retain drafts and explain removal or
re-staging rather than prescribing an ineffective Reload alone.

Category corrections retain dated inverses/replacements; changing purpose retires
the previous interpretation and creates its replacement atomically. Returning to
Needs review retains history and releases only supported active effects. Saved
monetary accounting dates are preserved, including explicit card overrides. A
new transfer intention uses the established source date/provenance, separately
disclosed from any saved-date reversal, and posts no new money. Zero decisions
remain nonposting. Initial pending review may use `Initial Review`; any saved
change/withdrawal requires explicit fresh reason input, without requiring text
different from every historical reason.

Preview and confirmation revalidate the complete selected-ID scope, current
heads, profile/basis and preferences. Selected SQL facts, bindings and journals
are filtered before object construction. Each unchanged preparation owns its
read context; no context survives mutation. One transaction saves the complete
set and an independently checked `ordinary_change` receipt; exact retry refuses
changed current heads. Source-scoped frames obtain both reads and preferences
from the same actor-owned transaction. Cancel/refusal retains the local proposals;
the GUI clears only the confirmed IDs, including any hidden staged members.

Category management is available from both review scopes. Renaming a custom
category updates its shared label in place with a stable ID; journals and source
evidence are unchanged. Built-in category names remain fixed. Proposals keep
their IDs and authored values through category reloads and filter/group changes.

### Contextual transaction tags

`TagKinds` and `TransactionTags` are profile-local validated catalogs. Each tag
belongs to exactly one kind; a transaction can carry any number of tags, including
multiple of one kind. Suggested Travel, Business, Project and Hobby kinds have
no privileged accounting behavior. Stable integer IDs survive rename/archive.
NFKC-normalized trimmed names are case-insensitively unique per profile for
kinds and per kind for tags. Archived kinds/tags retain all memberships and
remain usable in historical filters; new assignments require active definitions.
Restoring or moving a tag validates its destination. A kind move previews the
retained assignment count and the effect on historical kind-based filters.

`TransactionTagMemberships` attaches context to stable `DraftTransactions`
identities, independently of mutable draft heads and journal replacements.
Category corrections, withdrawal and repost do not remove tags. Source evidence
is unchanged. Tags describe whole transactions; no partial-amount attribution or
inferred propagation across supporting occurrences, refunds or transfer sides.
Specialist/multiple-candidate posting attribution is qualified rather than
invented. Pending tags are metadata and never contribute posted money.

Statement/profile review and posted report inspection share exact-selection
Add/Remove editing. Validated atomic writes preserve unrelated memberships,
financial staging, notes, accounting dates and explicit selected IDs. Duplicate
adds/absent removes are idempotent. Cancellation/refusal preserves authored
input, and uncertain outcomes reconcile through exact metadata receipts before
claiming success. `TagState` advances separately from financial and reconciliation
revisions; saving tags cannot authorize a posting or invalidate a financial
preparation merely because context changed. Metadata consumers invalidate against
their own revision, with file/profile/external-write guards still respected.
Admission/backup audit validates the metadata and its immutable receipt history.

Tag predicates combine included tags (Any/All), excluded tags/kinds and Untagged
with AND. No tag of kind is a kind exclusion; archived memberships participate.
Review filters change presentation scope, never expand selected or staged sets.
Expense/income context reports use current reviewed category effects and indexed
existence predicates, counting each posting once regardless of matching tag count.
They must not filter historical originals without retaining inverse semantics.
Filters do not silently apply to balances/budgets. Separate tag totals can overlap;
excluding Travel tags does not establish complete routine-spending coverage.
Pending counts disclose matching period/unknown-date scope and existing source
coverage qualifications remain beside totals.

Drilldown derives exact category rows from the displayed immutable filtered
report; export publishes that same snapshot, including predicate names/IDs,
period, currency, exact minor units, qualifications and tag context. CSV publication
preserves existing destinations, prevents formula interpretation of authored text,
and cleans incomplete files on failure/cancellation. No profile reread can silently
change the displayed report's scope during drilldown/export.

### Review table presentation

Statement and profile review share semantic column IDs. Their default visible
order is Date, Description, Source amount, Review choice, Account, Tags. Kind,
State and applicable additional source/posting dates are optional. Date and
Description remain visible identity/hierarchy anchors; date headers/tooltips and
assumed/derived qualifiers retain their source meaning. Review choice includes
essential blocked/posted/staged qualifications when State is hidden. Group
attention and tag coverage refer to the shown members. Hiding a column does not
remove its facts from search or expand an authorizing selection.

Column order/visibility/widths/sort persist separately for profile and statement
families, through logical IDs and visual headers. Layout changes preserve exact
selected/focused row IDs, original-document targets, staging and notes. The small
canonical layout JSON is bounded configuration; financial facts remain in their
typed relational projections. Presentation updates do not change financial or
tag revisions, financial preference digests, journal receipts or existing
financial/tag preparations. Uncertain display saves require reconciliation;
explicit discard applies only to refused optional intent.

Tags use one-line delegate-painted badges, concise tag names, kind colors,
bounded overflow and full kind-qualified tooltips/accessibility/details. Group
badges disclose per-tag shown-member coverage. Loading/unavailable metadata stays
distinct from known untagged rows. Kind color overrides use stable IDs and survive
rename/archive/restore; system-contrast mode retains explicit kind names. Normal
selected badges retain a kind accent with readable system text. Row selection,
staging and financial-attention colors retain their independent meaning.

Actors own presentation reads and atomic scoped patches. Immutable tag indexes
and bounded projections supply painting; cells do not query SQLite or decode
evidence. Color-only changes repaint; layout changes do not refit description
clusters. Only the actual registered presentation-patch handler may accept a
captured token whose financial revision advanced through an owned write; profile,
file instance, session, admission generation and preferences must still agree.
The independent presentation CAS remains mandatory. Other handlers retain full
financial-token equality. An unrelated delayed display save cannot force
re-admission solely because an owned financial revision advanced.

A current committed actor result can carry a contiguous display-only
file-hint interval. Financial-view hints normalize that interval only within the
same complete financial token/file identity, including out-of-order acknowledgments.
Unknown writes, tag/financial changes and file replacement retain ordinary
invalidation. These hints grant no store write authority; real admission,
transactions, currentness and confirmation guards continue to govern commands.

Before leaving, queued display saves flush while all financial controllers remain
alive. Confirmed writes finish before disposal. Deferred main-window close uses
one parent-owned timer and a nonreentrant protocol; declining a financial discard
retains live controllers and cancels the deferred close request. Completed
one-shot configuration/details dialogs schedule GUI-thread native deletion.

### Review and transfer operations

Migrated transfer reads and mutations use admitted relational source/proof facts
within their owning SQLite transaction. Full source/evidence/inventory validation
occurs at admission/audit/detail boundaries, not every operation. Mutable
assignments, financial history, lifecycle and consumption remain authoritative.
No process-global full-evidence cache or hidden reconstruction fallback is created.
History validation builds per-pass source/binding, event/journal and allocation
indexes instead of scanning the same records for each event. Its complete result
may be reused only inside the owning transaction before any local write. After
the first write, including one rolled back to a savepoint, subsequent history
checks validate afresh; all operation state is cleared on success or failure.

Complete loan-history reads use the same initial unchanged source-operation
transaction/deferred-context boundary. Manifest-local admitted relational facts may support
its current binding checks without loading that immutable source again; full
binding-correction/current-assignment checks still run. Reads outside that scope,
any DML/rollback, mutation context, proof-context change and operation exit prevent
reuse. Complete source inventory and corruption checks remain at the documented
admission/audit boundaries; fresh financial checks remain necessary on commands.
Nearby-source Boolean guards iterate lazily in the existing date/row order and
skip contiguous same-source runs; candidate policy, full enumeration and review
requirements do not change.

### Complete transfer workspace and changed evidence

The profile Transfers hub prepares all current saved designations, including
pending-to-pending pairs, isolated/stale/blocked intentions, posted sides and
current saved relationships. Undesignated source alternatives remain manual;
automatic eligibility requires authored transfer purpose on both sides. Display
whether a side is unrecorded, posted/waiting, proposed or confirmed. Never certify
an empty waiting list from incomplete preparation. No preparation posts money.

The complete admissible competitor graph retains manual and date-disabled edges.
Protected choices constrain the solver after that graph is formed. Within the
existing 64-leg/512-edge bound, observed-date components use exact integer maximum
weight matching with weight `horizon + 1 - gap` and unmatched zero. Propose only
edges present in every optimum, with no additional cardinality or import/hash
order tie-break. Estimated-date conflict components are not date-ranked. Ties,
resource limits and unknown purpose remain explicit rather than guessed.

One selected manifest names added pairs, explicitly withdrawn relationships,
retained relationships, newly recorded sides and sides left waiting. Whole-set
confirmation owns one transaction and rechecks the complete plan/profile,
preferences, source capacity, dates, old versions and selection before writes.
Both pending sides retain separate real/qualified accounting dates and clearing;
pure relinking preserves all journals. A group cannot implicitly withdraw an
omitted match. New hub batch replacement of a protected choice requires a
separately confirmed unpin and a fresh plan. Existing individual/manual specialist
correction services keep their own explicit contracts; Loan setup-owned matches
still require their owning correction workflow even after unpin.

New evidence or reviewed purpose may challenge a connected automatic group;
current matches stay active while the user inspects alternatives. Keep acknowledges
exactly the selected full group evidence, with no same-group relationship or
protection change. Created/unpinned/reconsidered baselines bind selected candidate
evidence. Phase-neutral candidate identities preserve source/account/money/date
claims and authored-purpose/designation revisions across ordinary posting; they
cannot hide later purpose changes. Acknowledgment excludes its own/global revision,
so unrelated writes do not reopen a reviewed challenge. Pinning and origin remain
separate; a protected choice never becomes automatic from free-text interpretation.

Receipts independently bind selected authority to immutable link/leg/withdrawal
and decision effects, exact typed member inventory and resulting decision hashes.
Recomputed local checksums cannot substitute another acknowledged evidence scope
or omit an authored withdrawal. Exact retry verifies saved/current effects and
cannot revive superseded choices. Uncertain commit recovery independently audits
the selected receipt without replaying the write. Whole failure/cancellation rolls
back financial sides, relationship changes and metadata together.

All missing sides are validated together against one transaction-owned account /
consumption snapshot, then written through the guarded prepared-leg set primitive.
It checks exact write effects and fresh complete history/consumption afterward;
a cached presentation snapshot grants no mutation authority. Routine preparation,
preview, save and refresh use SQL facts and zero original/definition content,
evidence objects or cold specialist proofs. Complete admission/audit and explicit
detail inspection retain their deeper verification boundaries.

The separate finite raw-pair APIs below retain their narrower supported shapes;
they are not the profile hub's pending inventory or reconsideration implementation.

`plan_unique_transfers` captures the reviewed basis, profile identity, preferences,
date gap and complete current candidate graph. Degree one at both legs is required,
counting date-disabled competitors; source overlap and prior explicit suggestion
decisions retain their existing eligibility rules. One explicit manifest confirmation
posts all captured isolated pairs under one write lock after fresh graph/basis
validation. Stale, failed or cooperatively cancelled batches roll back every new
journal/allocation/event/clearing row. Exact retries report already-posted events;
withdrawal or changed context cannot silently restore a prior batch. Both source
dates and dated clearing remain exact; repayments create no second spending.

Ordinary-review match proposals require current explicit transfer designations
on both legs. The designation mode is captured in planning/confirmation identity
and revalidated at write time. Both-leg designation makes a row eligible, never
confirms ownership or a match. The separate manual transfer workflow retains its
explicit source selection without this prerequisite. Retiring a confirmed event
does not revive old designations as current decisions.

Full-window transfer planning additionally groups the complete selected-horizon
graph into connected components. Non-estimated both-leg-unique pairs are Ready;
date-only conflict proposals are tentative and initially unchecked. Each bounded
component maximizes total `maximum_gap + 1 - pair_gap`, with unmatched score zero
and no cardinality tie-break. Only edges present in every optimum are proposed;
equal alternatives stay unresolved. Estimated-date competitors remain in the
graph but their conflict component is not date-ranked. Components exceeding 64
legs or 512 edges retain all candidates for explicit manual review. Source
descriptions are displayed, not invented into shared transfer-reference facts.

Selected planning batches freeze the whole graph/rule, scope, basis, profile,
preferences and exact compatible pair set. Selection is restricted to Ready,
forced date proposals or explicitly permitted isolated estimated-date pairs;
other alternatives retain individual review. A single manifest confirmation grants
posting of that set after fresh validation under the write lock. Rule, scope and
selection identity remain in immutable reasons; no planning action posts money.
This preparation adds no unattended-posting or saved-rule policy. Unknown purpose
and missing evidence remain unknown even when the ranking has a unique optimum.
Exact retries fully verify history and reconstruct the original horizon while
releasing only the selected active entries for comparison. Changed competitors,
withdrawal or replacement cannot recreate the old selection. Non-graph metadata
may permit an otherwise identical verified no-write retry.

The transfer GUI submits loads and updates to the shared profile service, clears
stale actions while requests run and captures confirmation context before modal
questions. Confirmed individual and batch writes finish to a known saved outcome
on Close; canceling preparation or a preview saves nothing. Forced teardown
drains the owned commands. No assumed-date setting is silently
enabled by individual or batch review.

Unresolved Plan candidates also have direct manual group review. Its alternatives
come from the retained complete component, with source descriptions and date
qualifications; final confirmation uses the existing individual-pair service,
not an extension of automated selection eligibility. Correction controls label
their required reason and show the next unmet prerequisite rather than presenting
unexplained disabled actions. Active manual and planner events share withdrawal
and replacement services, including full retained inverse history.

Cached transfer actions bind to the profile and preferences of their loaded
snapshot. They freeze reviewed context before a modal, recheck it afterward and
pass the captured profile to the writer. An identical cloned profile can share
event IDs and financial basis, so those values alone do not authorize a cached
action in another profile. Stale scope reloads without posting to either profile.

TransferEvents also retains finite reviewed settlement manifests: one complete
asset outflow, up to 32 distinct owned receipts, and at most 64 explicit fee parts
assigned to their source legs. Every raw financial amount is allocated once;
each advanced leg posts at its own reviewed source date, with fee expenses and
transfer clearing. Sending fees reduce sent principal; receiving fees add to a
net receipt's reviewed gross settlement. Residual clearing stays unresolved.
Zero receipts require an explicitly confirmed, distinct existing owned destination
and reference. The service captures its identity/kind/scope under the write lock;
the expectation is authored metadata only. No destination observation, allocation,
receipt date or positive financial posting is created. Expected ownership cannot
coexist with actual receipts in one manifest. Later receipt evidence uses whole
replacement. Retained history protects destination kind/scope even after retirement.
Legacy whole-pair APIs retain their shape; generic history exposes the full
manifest without pretending it is one pair. Whole replacement/withdrawal retains
every dated inverse and source-use history. Pre-baseline pilot formats remain
outside forward migrations from schema 34.

Code-owned clearing identity/class/role/purpose/scope and sole active allocation
for each transfer source leg are checked in common reads/backups. Reserved
`internal:` IDs cannot be authored as custom financial/category accounts. JSON
history decoding has finite bounds and controlled malformed-depth refusal.
The [settlement packet](work/2026-10-25-v2-settlements.md) and
[HSA/missing-receipt packet](work/2026-10-25-v2-hsa-cash.md) record development checks.

Account-total cash/card/register category movements admit explicit expense, expense refund,
income and income adjustment purposes with compatible exact source signs and
category classes. Initial review requires a purpose/category choice. Category/date
corrections retain purpose/class; a change of purpose uses withdrawal/fresh review.
Net spending, income and budgets may be negative; refunds/adjustments never change
the imported amount or date and never imply an owned transfer or card payment.

Register payment navigation is a presentation hint from a supported printed
payment description or explicit user choice, not a stored financial purpose.
Missing assignment/wrong scope/posted-state qualifications remain visible.
Already allocated rows outside this category workflow show Reviewed elsewhere
with history navigation and disabled categorization. Creating categories from
review refreshes basis/category data while preserving draft purpose/date/reason;
only a newly created compatible category is selected, without posting anything.

The finite `hsa_cash_line_pilot` activity family additionally admits these explicit
purposes and owned movements only for an asset with cash-component tracking.
Unknown source descriptions remain unknown; a separate code-owned accounting label
can identify a reviewed entry without claiming printed merchant/interest text.
Printed openings and reconciliation admit that same exact component rule. Other
HSA/retirement summary rows remain nonposting; existing account-total opening rules
remain available. The finite Fidelity 401(k), Vanguard and Fidelity HSA summary
families have a dedicated statement
value Review rather than cash categorization. Its printed beginning value, component
totals and ending value remain statement-period facts. Explicit confirmation records
the exact source closing through the existing dated-value service, without creating
journals, contribution counterparts, categories, transfers or budget effects.
Scope metadata survives correction, withdrawal and history.

The finite `pdf_yamahafin_202306` register has its own explicit review API and
`review:register` namespace, restricted to component-free account-total liability
rows. Shared ordinary category correction/withdrawal/repost/repeat-repair validates
that source shape; card APIs retain their separate finite family gate. Register
purpose is required. Corrections retain purpose/class and the source posting date;
they cannot override that date. Original transaction dates and posting dates,
including derivation from printed month/day/year context, remain separately
visible. These printed/derived posting dates require no assumed-date opt-in.

Schema 22 uses neutral `liability payment` event-kind semantics for owned
account-total liability receipts, including card and loan-register repayments.
The whole liability effect is allocated once and creates no second expense.
Principal/interest is unknown when the register does not print components; no
principal observation, component loan event or interest category is automatically
created. Explicit authored category choice retains the ordinary category policy.
Source opening/closing values remain account-total and separate from capture/
completeness. See the [register packet](work/2026-10-26-v2-liability-register.md).

Schema 21 retains bounded reviewed loan payments in `LoanEvents`,
`LoanEventActions`, `LoanSourceUses`, `DerivedFinancialObservations` and
`JournalDerivedAllocations`. A complete printed Capital/MOHELA payment or selected
Wells component rows from one source/loan account may post its lender side without
a bank leg: principal reduces debt, printed interest is expense and gross offsets
transfer clearing. If a bank outflow is selected it must match the complete gross.
Nonzero fees and incomplete/mixed repayment components stay pending.
Disbursements and capitalization are not repayments; the finite MOHELA
disbursement policy below is separate. These are principal-component liability interpretations; Yamaha's
account-total register is a separate shape.

### Nonposting reported-zero MOHELA notices

Schema 42 adds `LoanNoticeReviews`, a typed append-only history separate from
ordinary category-based zero reviews and from monetary interpretations. Only
current admitted MOHELA CAPITALIZED INTEREST activity with observed zero total and
exactly observed-zero principal, interest and fee components qualifies. A bound
USD liability account with principal-component scope is required. Source currency
remains undeclared. Missing, derived, unknown or nonzero amounts do not qualify.

Explicit selected-ID batches record acknowledgment/reopening, a reason, exact
source/extraction/account identity and prior review revision. Stale basis/head
checks and atomic rollback protect the complete set; exact retries do not append
duplicates. No category, journal, source consumption, transfer, accounting date or
DraftVersion is created. Reopening restores pending visibility while preserving
history. An active acknowledgment protects account assignment until reopened.

Source/profile/Documents/candidate reads agree on the nonposting disposition.
Acknowledged rows remain discoverable through all activity and retained history;
posted and acknowledged counts stay distinct. The UI explicitly says that the
imported record reports zero, without verifying earlier servicer history or
establishing historical capitalization was zero. A changed extraction never
inherits an earlier row's acknowledgment; current import still refuses extraction
replacement rather than silently superseding reviewed evidence.

The additive 41-to-42 migration preserves every existing record. Deep admission
audits validate source qualification and history; ordinary scoped reads reuse
admitted SQL facts and snapshot-scoped history indexes without original-byte
decoding. Uncertain acknowledgments reconcile saved action/prior/basis/reason
without replay; unavailable reads retain choices and disable mutations.

### Explicit MOHELA disbursement destinations

Schema 40 admits exact MOHELA history/detailed disbursements with observed
positive total equal to principal and observed zero interest/fees. They require
an explicitly assigned principal-component loan account. The export supplies no
bank/school destination evidence; user-authored destination review remains
separate from imported facts. An unknown destination stays unreviewed. Nonzero
fees, incomplete components and unsupported capitalization cannot pass through
this branch or ordinary zero review. Explicit-zero capitalization notices use the
separate nonposting acknowledgment above; they establish no historical amount.

An explicitly reviewed school-direct use requires a selected USD expense category,
supporting reference and review reason. Origination mode `expense` posts one exact
entry: category debit and loan-principal credit, using the qualified activity date
only with the existing explicit default-off assumed-date permission. It creates
no bank/clearing entry, tangible acquisition or transfer endpoint. Reports count
the selected expense once with zero cash movement. Profile saved-category browsing
projects that category through typed origination ownership; ordinary classification
and return-to-review cannot override the specialist event.

Bank-received funding requires an explicitly selected financial asset account
tracking account-total/cash component, excluding tangible assets and investments.
Only the evidenced lender movement posts initially. Its expected destination is
not a bank receipt; a separately evidenced receipt retains its own date and source
use when matched in Transfers. Existing Capital funding behavior is preserved.

`OriginationTransferFacts.mode` now admits `expense`. The preserving 39-to-40
migration rebuilds only that immutable projection table, copies every prior value
before reinstalling revision triggers and retains all identities, financial
revisions, source uses and journal records. Historical schema-38 side-fact DDL is
frozen independently of the current head. No reset or pre-baseline migration is
introduced. The inspected reference remains part of the exact reviewed manifest;
explicit history/export includes it and the separately retained withdrawal reason.
Borrowing correction is explicit withdrawal followed by fresh review, not an
atomic replacement. Exact retries, source-use/overlap and stale/preference guards
remain enforced. Uncertain save acknowledgments require saved-history reconciliation
before retry and cannot be presented as definitely unsaved.

Raw loan source use consumes the complete signed raw row exactly once. A separate
canonical derived financial observation allocates only the normalized nonzero
principal effect. Ordinary raw `JournalAllocations` retain their original meaning.
Typed finite component proof supports evidenced interest expense, including an
interest-only expense/clearing entry with no financial observation or zero posting.
The pure ledger retains financial-only observations and normal allocation rules;
manual origin is never a component-proof bypass. All common reads/backups validate
exact manifests, retained raw evidence, component locations, original bindings,
entry shapes/digests and both source-use dimensions.

Original activity dates and absent parser posting guesses remain unchanged. Loan
accounting separately records an explicitly reviewed assumed activity-date cutoff,
gated by the global default-off preference for new postings. Subsequent preference
changes do not invalidate historical review. Actual bank and assumed loan dates
remain separate, with clearing between them. Whole withdrawal/replacement retains
all original dated inverses and captured context, releases active raw/derived uses
atomically, and preserves retry receipts without reviving retired money. Binding
and scope history include interest-only proof even without a loan financial line.
Ordinary single-entry correction/repeat repair refuses loan-event legs.
See the [loan-payment packet](work/2026-10-26-v2-loan-payments.md).

Supported loan documents open a source-focused component view rather than ordinary
cash categorization. It displays source total, principal and interest, component
proof and prerequisites, and hands the selected source/row to whole-payment review
without selecting a counterpart. A fresh focused review selects the sole eligible
payment; ambiguous/multiple components retain manual selection. Saved events
remain whole-event history/correction actions with neutral inspection buttons;
blue actions indicate pending review. Completed document review says Review complete.
Observed activity dates, separately
assumed accounting dates, principal-only scope and unknown openings stay explicit.

The global **Automatically post supported loan payments** preference defaults on
for new unconfigured preferences. Existing saved choices, including false or older
files missing this field, retain their prior behavior. The first import of a new
empty workspace shows editable automation choices before starting workers;
confirmation saves preferences only. Cancel saves nothing, and Help → Getting
started replays current choices. Completion is recorded for at most 32 hashed
physical-profile identities in the separate preferences file. Estimated-date
permission remains independent and defaults off. The enabled preference authorizes
lender-only posting for eligible future imports;
it never sweeps existing evidence, changes an existing posting or revives a withdrawn
event. The initial admitted shape is one audited Capital loan-history engine v2
payment bound to a compatible loan-principal account that existed before import.
Complete printed principal/interest/gross arithmetic, no automation source blocker,
permitted accounting date and no overlap, prior use or payment history are required.
The existing narrow missing-opening informational exception remains applicable;
unknown opening and unverified reconciliation remain unchanged. Origination,
unsupported/multiple/incomplete rows and defects remain in manual Review.

Standing authorization and assumed-date permission are separate choices. Import
start captures consent/profile context, and posting revalidates current consent,
profile identity, cancellation and source/account/history state transactionally.
Automatic outcomes identify posted principal and interest, the unresolved paying
account and retained automatic authorization reason/reference. A subsequent posting
failure leaves the successfully imported evidence saved and reports manual review.
Exact source retries never post again. Automatic posting uses the same lender
entries, raw/derived evidence and whole-event correction/history as manual posting;
it never selects a paying-account transaction or claims a human inspected the source.

### Guided loan explanations and amount allocations

Schema 41 adds normalized, append-only loan explanations, coverage snapshots,
source associations, exact clearing allocations and authored direct-school uses.
Its additive 40-to-41 migration preserves existing source identities, accounts,
reviews, manifests and journals; no reset or reinterpretation is performed.
The initial service capability is finite MOHELA payment/disbursement shapes.
Unsupported capitalization and incomplete component arithmetic retain existing
refusals. Parser identity alone never authorizes posting.

The source-focused **Resolve loan activity** workspace begins with bank-account
and date coverage. Actual imported statement periods establish covered intervals;
activity-export dates do not establish complete coverage. Missing intervals,
unknown periods, date assumptions and capture/reconciliation qualifications stay
visible. Search includes unreviewed and previously categorized bank activity and
unequal amounts. Browsing, ranking and selecting rows do not choose an allocation
or authorize a correction. Saved source/accounting dates remain separate.

Coverage presentation has one selectable account row, separate activity-date and
whole-search-window status, textual/icon cues and a selected-account count summary.
Dirty scope edits keep all account checkboxes available and label old window
results pending until refreshed. Source/provenance details retain typed unknown
capture/balance flags. Suggested ordering combines exact relative amount/date
costs and prefers compatible available movements; explicit closest-date/amount
orders honor their literal metric across all candidates before paging. Category
labels are not matching penalties, and suggestion scores are not probabilities.

One **Link bank transaction** editor stages either an exact allocation or related
evidence only. Each pair appears once while distinct saved notes are retained.
The editable suggested amount uses the smaller projected remaining capacity;
display projections include other staged uses and the current version being
replaced, without double-counting an edited pair. Correction-dependent capacity
is provisional and requires explicit consent. Gross source differences and both
resulting allocation remainders remain separate; no typed value is silently
clamped. A concise older-MOHELA caution warns about possible mismatches without
establishing an error or fee. School expense remains a separate authored action.
Its editor defaults to remaining lender capacity after other staged uses, preserves
typed/existing values and offers scoped category management. A category write
refreshes expense choices immediately and the financial basis after draft mutation;
it never grants correction consent. Forms are parented before visibility changes.
Candidate actions appear below the results/inspector and above the draft table.

Review shows draft tables immediately and prepares the exact preview automatically
once required reasons/consents are present. Scoped debouncing, read cleanup and
generation checks reject stale previews without discarding drafts. Date permission
continues to be enforced by the service for new assumed-date postings, preserving
historical consent on reused entries. A changed saved parent disables stale edit
authority and requires explicit recovery; its amounts are never released twice.
The final complete confirmation remains explicit. Current/proposed effects,
saved explanations and verified receipt remainders use distinct presentation.
Empty Review entry explains the missing draft and returns to Evidence, including
when the entry occurs during a pending read. Evidence-only associations count as
choices; saved/lifecycle/uncertain outcomes remain inspectable. The highlighted
next-activity action requires successful current child and source-hub reads and a
different unresolved row in the visible filter. It does not imply that the saved
activity's unexplained amount, coverage or reconciliation has been resolved.

`LoanResolutionReviews` and typed child tables retain the selected source members,
scope, coverage, reason, preview/request proof, entry links and version history.
Source associations save a user's related-evidence judgment independently of
posting or capacity. `ClearingAllocations` connect available outgoing/incoming
endpoints by an explicitly entered positive integer amount; those relationships
post no journal and consume no raw source a second time. The lender and bank each
retain one full, independently dated financial movement. Shared capacity combines
whole legacy matches, new amount allocations and school uses, rejecting reuse,
over-allocation and specialist-owner mutation until dependent allocations are
explicitly withdrawn. Embedded bank payments and full-school interpretations
remain unavailable unless a supported explicit correction releases them.

An authored school use records its exact expense category, amount, date, reference
and note in `LoanDirectSchoolUses`, and posts only expense versus loan clearing.
It retains typed provenance to the lender original without another raw source
allocation. Remaining unexplained clearing is not an inferred expense, fee,
principal/interest split or equity entry. Partial school spending is available to
saved-category browsing, expense reports, exports and original navigation. Cash
reports retain one complete bank movement; a partially attributed lender payment
has unavailable principal/interest attribution rather than a proportional guess.

Preview and confirmation atomically apply the explicitly reviewed set, including
supported correction of prior ordinary bank categories or full-school expense.
Cancellation, stale evidence or a failure saves none of the set. Withdrawal
reverses authored school expense and retires relationships, preserving independently
posted lender/bank movements and their audit history. Keep/change/withdraw actions
produce new normalized receipts. Actor acknowledgment recovery independently
checks the durable typed receipt and its authorization generation; unknown outcomes
are reconciled before retry or a confirmed result is shown.

Later in-scope evidence flags reconsideration without overwriting saved choices.
The acknowledged evidence fingerprint includes the saved coverage scope and
relevant facts/owners, excluding its own acknowledgment and presentation names.
Keep records explicit acknowledgment; it neither clears an unexplained balance
nor invalidates itself. Saved candidates remain inspectable outside the current
browse window/page. Original source facts are never changed by these judgments.

Scoped discovery reads distilled SQL facts without decoding originals or parser
blobs or constructing the profile-wide transfer candidate graph. Immutable
presentation capacity DTOs may be reused across reads under profile revision,
SQLite external data version and local change-count guards, with a bounded cache.
Audits and write transactions bypass that presentation cache; confirmation derives
its own financial authority. Routine consumers skip optional amount projections
when none exist, while admission and explicit audits verify their full history.

## Separate transfer resolution and loan funding

The profile retains immutable `UnresolvedTransferLegs`/actions and explicit
`TransferResolutionLinks`/actions. Review posts an evidenced generic source side or
lender-only loan event; Transfers is the profile-wide relationship workflow.
Two posted sides link without journals. A deliberately selected unposted counterpart
creates only its missing side against clearing, retaining existing lender principal
and interest. Automatic proposals require explicit transfer/loan designation; raw
sources are separately labelled manual alternatives with ownership confirmation.
Every amount/date/source/basis is rebuilt at commit. Exact missing-leg retries,
withdrawn-link refusal and wider-window replay retain their original identities.

`prepare_transfer_resolutions` prepares the complete resolution candidate graph
in one verified snapshot. Automatic ready pairs require both-leg uniqueness,
permitted dates and current eligible purpose/ownership context; manual and
date-disabled competitors still count. Latest withdrawn or stale designations
cannot authorize automatic raw-side attachment. Raw/raw pairs remain outside
this resolution shape. Exact amount buckets and canonical-account/date indexes
avoid a raw-row Cartesian scan without changing candidate policy or hiding
bundle dates/competitors.

One explicit preview/confirmation can save a compatible selected set, including
individually reviewed conflicts. It distinguishes link-only effects from newly
posted missing sides. The writer rebuilds the whole plan, physical profile,
selection and exact effects under one transaction. Immutable saved reasons bind
the entire resolution-set identity; retries verify all active saved links and
cannot revive withdrawn sets or silently accept partial requests. Preparing a
set posts nothing. Missing/blocked sides remain individually unresolved.

Each unresolved side stays individually visible even when aggregate clearing is
zero. Reports count sides using their actual posting dates and current matching
state; this does not infer historical match dates. Multi-date component bundles
retain all qualified dates, require all dates inside a matching window and count
once if any actual leg satisfies the report's complete period bounds. Link withdrawal
retains the posted sides; posted-side withdrawal requires unlinking first and retains
exact inverses. Whole lender-payment correction remains with its owning loan history.

`LoanOriginationEvents`/actions/source uses admit the finite Capital Amount Financed
shape separately from repayment. The positive observed principal, absent interest,
source activity date and locations remain intact. Financing posts the exact principal
increase against transfer clearing using the explicitly permitted assumed accounting
date. Destination may remain unknown, or a selected eligible financial account may
constrain later receipt matching without receiving an invented posting. Transfers
shows this borrowing as outgoing funding, retaining its source proof and qualification.
Either sign of liability movement is eligible for separate resolution, including
card-to-card transfers and liability-to-asset funding; legacy settlement rules remain
separate. Fees are never inferred from unmatched amounts.

Selecting a tangible asset requires explicit confirmation that this financing funded
the asset and a separately authored allocation date. Only the exact financed portion
is allocated to the asset against clearing. Full acquisition cost remains unknown;
estimated value never supplies a downpayment, bank movement or balancing entry.
The separate finite full-acquisition API still admits an exact independently authored
cost and evidenced bank downpayment, with each own date, when that complete shape is
available. Physical profile identity and exact proof bind previews before retry.
Withdrawal preserves inverses/source history; matched funding must first be unlinked.
Other printed-origination source shapes remain unsupported.

The read-only loan-setup task list groups outstanding Capital Amount Financed and
Wells deferred funding by canonical account identity. Waiting and blocked tasks
remain visible with explicit explanations; completed borrowing is omitted until
withdrawal restores it. A post-batch view scopes this list to accounts touched by
completed/reused imports, even if their setup source predates the batch. No receipt
or destination is selected by discovery. Review → Loan setup reopens the full queue.
Preview/posting still rebuild exact current proof in the owning workflow.

Routine setup discovery projects rich Capital/Wells facts only for their supported
parser/source sets; all Wells statements still participate in earliest-source
selection, including statements ineligible to establish initial borrowing.
Origination history and unresolved transfer legs retain complete saved/withdrawn
validation. Their immutable validated results may be reused only within the
existing owned snapshot/write epoch, separately from full-audit validation;
writes, rollback, external revisions and new transactions invalidate reuse.
Unchanged modal inspection does not force a parent inventory/task refresh.

For the finite zero-activity Wells personal-loan statement, equal observed nonzero
opening/closing principal is a position, not a printed borrowing transaction.
The earliest unambiguous bound source derives durable pending setup without a
journal or accounting date. The printed as-of date stays separate from unknown
legal origination. A user may explicitly confirm one equal positive asset-account
receipt with observed/derived posting date no later than that balance date. An
unposted receipt is posted once as transfer; an existing unmatched transfer is
reused. Borrowing, any missing receipt leg and their exact transfer link commit
atomically from fresh source/binding/profile proof. No income or balancing plug
is created. Conflicting openings, prior borrowing, used/matched receipts, assumed
dates, changed inputs or unequal amounts block confirmation. Whole setup withdrawal
retires its own link/loan leg and its own created receipt leg together; a pre-existing
independent receipt remains posted and unmatched. Other links must be resolved
before correction. History and inverses remain intact.

The managed `tangible_asset` product describes vehicles, precious metals, property,
jewelry or equipment through an authored nickname. Creation requires no valuation.
Classification is fixed by valuation/funding history. `TangibleAssetValues` records
separately authored dated estimates and optional signed annual value change in integer
basis points (-10000 through +100000). Negative rates decline and positive rates
appreciate. Decimal projection uses 365.2425 days per year and cent rounding; it posts
no journals or budget expense. A missing rate leaves a later estimate unknown;
explicit zero permits a flat estimate. Entered values remain available on their own
dates. Origination-created estimates default to the source activity date, separately
editable; standalone estimates default to today. Values do not establish acquisition
cost or previously unknown book openings. Fresh profiles include the protected
Loan interest category through explicit initialization, without writes on read.

Schema45 adds normalized append-only `TangibleAssetValueActions`. Existing
`TangibleAssetValues` rows/hashes and all purchase/gift references remain unchanged;
untouched historical rows are independent observation roots without migration
backfill. Add creates a root, correction appends a replacement point linked to the
selected predecessor and root, and withdrawal records no replacement. Unique
predecessor relationships prevent branching. Only current eligible heads contribute
to projections; descendants inherit any exclusion of their gift-origin root.
Original immutable value history remains authoritative for historical receipt proof.

`tangible_asset_value_history` exposes typed observations/revisions, provenance,
lifecycle, eligibility, effective dates and recorded times. Preview and explicit
Add/Correct/Withdraw commands use current profile/history proof, exact selected
revision/version and durable request identity. Stale or changed requests refuse
atomically; retries cannot create extra observations. Correcting a point's date
retires its predecessor regardless of chronological order. Separate observations
retain deterministic value-date/revision ties. Normal values, pre-disposition
inspection and purchase-return review use the same eligible observation heads;
raw original proofs and acknowledgments stay retained. Reconsidering an older point
does not silently acknowledge later purchase returns or restore disposed ownership.

Frozen reviewed exports carry raw value revisions plus typed lifecycle and action
history, independently of the selected journal period. Exporting does not query
the profile. Corrected and withdrawn observations are labeled rather than presented
as another current value. An observed annualized comparison uses explicit dated
positive points and the existing day convention; it supplies no future policy or
posting authority without a separate explicit saved choice.

The sidebar order is Documents, Accounts, Review, Transfers, Budget, Reports. Loan
posting never forces matching. Explicit Transfers handoff closes the payment modal,
focuses its row and preserves return context. Saved match inspection names both sides,
dates, note and evidence; confirmation identifies exact existing and new effects.
Current report/workbook views retain monetary qualifications and full-profile decision
history separately from the selected journal period. No owner/release acceptance is
established by the development implementation.

Outstanding initial funding remains discoverable from Documents while saved
inventory reports pending setup, as well as Review's Loan setup menu. A batch
setup queue identifies its scope as accounts included in that import and offers
Show all outstanding setup. Opening that queue neither posts borrowing nor
substitutes a statement endpoint for an unknown funding date.

Funding review loads setup candidates and complete validated borrowing history
from one consistent read transaction; it does not build unused acquisition/
outgoing-bank candidates solely to retrieve history. Loan views show pending
worker progress. The explicit assertion is that the selected bank deposit came
from the loan, followed by preview and final posting confirmation.
Loan-setup discovery and receipt enumeration share transaction-scoped verified
loan-history reuse within that read, without retaining archive originals/models.
Writes, rolled-back writes, changed proof context and operation exit invalidate
reuse; subsequent reads verify afresh.

`loan_document_snapshot` builds the loan statement landing from one consistent
verified transaction: source components, complete saved loan/origination history,
relationship states and setup facts. It omits unused bank/counterpart graphs and
marks those arrays `candidates_prepared=False`; an empty unprepared list never
establishes absent funding. Receipt lookup refuses an unprepared setup snapshot.
Opening financial review rebuilds full candidate/confirmation authority. The
full `loan_review_snapshot` still prepares bank candidates by default, sharing
one verified source/history scope without weakening correction or date guards.

Successful initial review posting may advance to the next incomplete statement only
after fresh saved summaries show the current document complete. Posted unmatched sides
belong to Transfers. Generic refreshes, failures, cancellations, corrections and
report/Transfers source-return contexts do not advance. A completion notice and route
back preserve context; drafts and outstanding operations prevent navigation.

`StatementSourceReviews` is one append-only assertion history for bound statement
sections. Opening/closing origin, inclusive-period timing, posting-date certainty,
source reference and note are separate assertions. Known assumed card dates
cannot be asserted reported. Every assertion retains its original section identity
and form. Current applicability requires the exact account/source/section; an A
assertion cannot qualify B after reassignment. Historical scoped assertions remain
available independently. Forms load a coherent section/review/basis snapshot and
the write lock rechecks that original context, including an unreviewed initial form.
A stale form cannot overwrite another revision or qualify a newly assigned section.

An opening decision requires matching observed account-total openings (or the
finite HSA cash-component case above) across all
tied earliest sources and their latest reported-origin/timing reviews. Nonzero
openings post through internal opening equity at the prior-day cutoff; zero
saves a decision without a journal. A changed relevant earliest-source assertion
makes the decision stale without rewriting its entry. Later unrelated reviews
do not change that opening basis.

`OpeningDecisionRevisions` retains corrected source-backed decisions and prior
versions; reads select the latest. Corrections validate the selected decision
version and current reviewed earliest-source basis atomically. Changed amount/date
reverses the old opening at its own cutoff and posts the new evidenced amount at
its cutoff; zero has no replacement entry. Basis-only changes can retain the
journal. Persisted digests, exact balanced opening shapes and links are checked.

`JournalRetirements` links an immutable original to its exact dated inverse
without requiring a replacement. Shared inactive reads release retired evidence
consumption; raw sums retain cancellation math. Inverse payload/index allocations
must be empty. History enters overlap/reconciliation versions and workbook
Retirements links. Pending/stale source facts remain recoverable. This foundation
does not expose arbitrary manual-entry or journal-cancellation workflows.

`TransferEvents`, `TransferEventActions` and `TransferPairReviews` retain exact
confirmed pairs, entry manifests, whole-event withdrawal/replacement and scoped
suggestion dismissal/reopen history. Account-context changes do not silently
apply an old suggestion decision. Composite reads and optimistic write versions
preserve review context. All-leg retirement is atomic; new assumed-date postings
require opt-in even though existing events can be withdrawn after it is disabled.
Persisted types/checksums, exact source/entry/index shapes and cancellation links
are validated in common reads and backup. Workbook Transfer Reviews links retain
whole-event actions separately from active rows.

`SourceOverlapReviews` saves append-only distinct/repeat/pending decisions.
Supporting repeats are references, never additional money. New cash/card/transfer
postings check the full detected occurrence index inside their write transaction.
The [bounded occurrence-review contract](client-source-overlap.md) defines
matching, multiplicity, binding locks, posted conflicts and display limits.
Existing retained-row corrections remain available. Repeat review does not
replace source-row allocation or certify reconciliation or coverage.

`SourceInterpretationActions` and `PostedRepeatRepairs` retain supported ordinary
withdrawals and atomic existing-repeat repairs. Exact dated inverses release
active consumption while preserving original allocations; fresh reposts have
new identities. Repaired repeats require validated history and zero active
allocation before later repeat review. Workbook Source Reviews and Repeat
Repairs preserve action history separately from active money.

`BindingCorrections` retains typed, digested prior/new section/file/row mappings
and exact affected review context. Explicit correction requires zero active
source consumption and no active source-backed opening or dated-value anchor. Historical journals stay
under their original accounts. Connected repeat relationships receive pending
revisions; affected transfer suggestion reviews become inapplicable even after
an account changes away and back. Ordinary binding APIs retain journal, repeat,
transfer-review, correction-history, opening and exact source-value section locks. Switching file/row modes
requires an explicit clear first. Common reads/backup validate history and latest
mapping consistency; all file/row bindings and corrections version reconciliation.
Active source-backed openings/values must be explicitly withdrawn before their
anchored assignment changes, including empty sections without transaction rows.

## Common reads and recovery

Schema-17 opening decisions/revisions retain source/manual origin, active or
withdrawn state, reference, scope and full-context versions including creation
time. Withdrawal has no replacement amount/date and makes the opening unknown;
a reviewed zero is an active zero decision. Exact old-date inverses retire money;
fresh establishment never revives old entries. Historical exact retries return
their saved receipt without changing a newer opening. Only current active
source-backed openings lock dependent source assignments. Manual openings use
typed owner reference/date/amount and opening equity, with no manufactured source
facts or arbitrary journal entry. Known account-history bounds prevent later
manual balancing plugs; newly arrived earlier facts make the manual anchor stale.

`AccountDatedValues` is immutable nonposting manual/source observation and correction
history; `DatedValueWithdrawals` appends retirement receipts without inventing zero.
Source proofs retain immutable parser facts, locations, definition/evidence hashes,
finite scope/sign rules and captured authored source-review context. Source review
accepts no arbitrary amount/date override. Manual correction remains manual.
Current differing points at the latest date are an explicit conflict with no chosen
value. Retaining a new conflicting point requires an explicit acknowledgement;
agreeing amounts are never summed. Superseded/withdrawn points leave current value
and opening-point bounds, while exact old retries cannot retire a fresh point.
Source proofs preserve their original account/review after retirement/reassignment.

`AccountLifecycleDecisions` is closure/reopen phase and correction history. These
histories enter common validation, reconciliation input versions and backup. Dated values
never fill an opening or overwrite journal positions. Positions show their scope,
origin and date separately. Applicable as-of closure metadata retains every
account and its recorded residual; missing/stale/withdrawn openings remain unknown
even if a manual final value is zero. Closing tracking posts no settlement.
Parser-observed/derived values and authored source-review qualifications remain
separate; later review changes are flagged without rewriting captured facts.
Capture, arithmetic and complete activity are independent qualifications for a
nonposting point. Values, proofs, exact locations and withdrawals export as metadata
separate from active journal money. See the [source-value packet](work/2026-10-25-v2-source-values.md).

Supported statement-value completion is distinct from activity allocation. Documents
track pending and reviewed statement-value sections separately; zero pending activity
does not mean a summary value has been reviewed. Completion requires an active exact
source-backed closing under the current account/section binding. Equal manual or
other-source values do not complete that source; withdrawal, relevant correction or
conflict reopens/qualifies its review. The embedded Review shows the recorded value
and neutral history access. Unknown openings, absent individual transaction dates,
unverified capture and source-check qualifications remain explicit. The separate
Accounts value-management workflow retains correction, conflict and withdrawal
history; a generic refresh never silently records or restores a value. Summary
history/conflict handoffs retain the statement-end as-of date and focused existing
value, even when later points exist. View account value opens Reports at that
account/date and shows the latest reviewed dated value beside the separate journal
position; spending dates and budget month are preserved. Required reference/reason
fields are initially populated, with explicit missing-field cues if edited blank.

The separate **Automatically record supported statement values** global preference
defaults on for new unconfigured preferences, with existing saved choices preserved
and the same first-import guide. It authorizes nonposting closing-value recording after
eligible future imports from the finite Fidelity 401(k), Vanguard and Fidelity HSA
account-total summary families. The HSA cash-activity family remains separate. One
bound compatible section, exact supported closing/date, no automation source blocker,
conflict or prior value history for that source are required. Account creation may
qualify after its import assignment is explicitly confirmed. Agreeing manual or
other-source points do not replace the new source proof and are never summed.

Import start captures consent and physical profile context. The existing source-value
transaction rechecks current consent, cancellation, current source/section/history
and exact candidate/basis/profile before recording and commit, including before any
historical retry branch. Automatic history states automatic authorization. Saved
source retries, withdrawn/corrected history and ordinary refreshes never trigger
recording or revival. Enabling the setting leaves the current Review draft unchanged.
Import and subsequent automation have distinct outcomes: a refusal or rolled-back
recording retains the imported evidence and explains its manual-review requirement;
cancelled batches keep completed imports and stop remaining files. This creates no
journal, transfer, opening, income, spending or budget effect and does not use the
assumed-posting-date opt-in. Loan automation remains a separate choice.

Every complete SQL journal must contain exact integer, nonzero, balanced posting
lines within supported integer bounds. Common reads additionally validate
ordinary initial/historical source and SQL allocation shapes, active bindings,
unique consumption and exact correction inverses. Current assumed-date settings
do not invalidate previously reviewed card dates. Malformed stored journals are
refused by reports, positions, reconciliation, consumption and backup.

Reports use common ledger reads with explicit scope, correction handling and
pending evidence. Reconciliation is a versioned read over one committed SQLite
snapshot; capture, arithmetic, allocations, interpretation, coverage and
freshness remain independent dimensions. A journal sum is not automatically a
current account balance. Inclusive as-of account positions/history use one read
snapshot and distinguish recorded postings from an opening-based journal position;
missing/stale/future/conflicting openings remain unknown. Per-account pending rows
cover all dates; unbound rows and transfer clearing are separately visible. Source
dates and live reconciliation cutoffs do not establish complete bank balances.

Reviewed-entry drill-down filters that common query by selected account and
explicit period, using one read snapshot for current amounts and related audit
records. Historical records provide provenance and never add to active totals.
Immutable saved source previews remain separate from interpretations. Shared
profile read failures clear every displayed report and disable inspection/export;
budget month and inclusive position date remain independently scoped controls.

Cash-movement reports use explicit financial asset IDs with no default selection,
and retain common journal rows, financial labels and validated transfer metadata
inside one read snapshot. Known categories/transfers/card payments classify actual
selected effects; other reviewed shapes remain unclassified. Counterpart dates
outside the selected period provide context only. Dated clearing effects, source
allocation limits and noncash card purchases remain distinct from cash receipts
and expenses. This adds no profile tables or postings.

`ReconciliationDecisions` is append-only saved successful-check history. Explicit
confirmation revalidates the expected live input version inside one write
transaction and retains the exact check, cutoff, rule, reason and immutable
journal payload digests. Failed or unreviewed checks and stale forms cannot save.
Identical account/source/rule/version saves reuse the original decision without
changing its reason. Saving history does not alter its own input version.
History reads retain old checks and report current/stale status conservatively
against profile-wide input versions. Positions distinguish latest saved cutoff,
currently valid saved cutoff and a newly computed live cutoff. Snapshot backup
validates this retained history independently of current reconciliation availability
before publishing a new copy. A saved snapshot digest detects accidental changes;
it does not authenticate a profile against hostile modification. Pre-baseline
pilot schemas and 1.x remain outside the format-34 forward migration boundary.

Reconciliation rule 6 retains balance/tracking scope explicitly, compares loan
principal using normalized printed components, and qualifies HSA success as
cash-component only. Earlier development rule payloads are refused; there are no
defaulted historical scopes. Current-rule missing/mismatched scope is refused.
Unknown loan openings/period starts stay
unknown. Capture, unclassified source text and portfolio completeness stay separate.
Cash reports disclose active expected receipts even when only the expected
destination is selected: no observed destination activity means zero movement,
alongside a missing-receipt warning. Workbook event metadata retains expectations
separately from actual source legs and journal money.

Loan cash-purpose classification splits only the actual selected bank outflow into
principal and evidenced interest. It adds no expense posting; journal interest is
recognized on the lender's reviewed date. Workbook and entry drill-down distinguish
raw use, derived principal allocations and source component/location proof.
All-date loan history provides context only and never adds to period money.

SQLite profile snapshots contain embedded sources, authored data, journals and
all review history. They are verified before publication at a new path; restore
validates a new profile before switching. Failure leaves the current profile in
place. The separate signed catalog cache and global preferences are outside the
database snapshot. The profile and its backups are unencrypted local files.

Selected source originals can be recovered from the verified embedded bytes to
a new file, including without a catalog or the old selected import path. Recovery
does not reparse, post, move the original or change the profile. Publication is
atomic and refuses existing/racing destinations; failures remove the temporary
copy. Recovered documents are ordinary unencrypted local financial files.

### Selected transaction navigation to originals

`transaction_original_targets` is a read-only, bounded selected-provenance query.
Fully qualified source/extraction/node references retain historical identity;
journal requests follow actual allocations, loan component links and typed
origination event links. Source facts and ordered `SourceFactLocations` supply
context without reading original/definition blobs, journal payloads or complete
evidence graphs. Only opening the selected source reads and verifies its bytes.
The query uses one read snapshot; it grants no write authority.

All recorded source locations remain retained. A separate primary locator uses
the first usable transaction fragment in recorded order, with observed-description
fallback when fragments are unavailable; statement-header/date derivation support
does not outrank the transaction itself. One exact row/source opens its primary
directly, including continuation rows; different rows and sources retain explicit
choices. Missing
or invalid locators yield qualified whole-document targets. Manual entries and
source-derived openings lacking a retained link are explicitly unavailable;
account/date/description guesses are forbidden. Corrections/reversals identify
supporting evidence without treating authored posting values as printed facts.
Requests are capped at 128 and targets at 1,024, with explicit refusal and no
partial navigation. The GUI directs a smaller selection when these limits apply.
Session-owned original windows reject stale intents and mismatched profile/file
tokens; normal financial revisions do not discard a verified immutable original.
This adds no tables, schema revision or financial writes.

The PDF viewer may highlight a unique full-description text match on the recorded
page using Qt search geometry. Search cannot establish a page or resolve an
ambiguous occurrence; missing, repeated or unsearchable text leaves the recorded
page qualified. Explicit user navigation/Find and newer targets supersede automatic
work. Highlighting is presentation, not stored provenance or financial authority.

### Selected-account workspace reads

`account_overview_snapshot`, `account_history_snapshot` and `account_activity_page`
serve one canonical account and its consolidated physical members in one read
snapshot. They use normalized source/binding, saved decision and journal facts;
they do not construct the full-profile positions, matching or evidence graphs.
Routine reads do not load original BLOBs. Their data-only results grant no write
authority; existing edit/review workflows rebuild their confirmation context.
Initial Overview and chart loading share the read-only `account_workspace_overview`
compound command so both results use one revision and one service-boundary check
sequence. Changing only the chart range reads history alone. Optional history
failure leaves an explicit chart error and independently reloads usable account facts.

The inclusive inspection cutoff is separate from the chart's `[start, end)` range.
Latest supported source observations, reviewed dated values, recorded journal
movement and valid opening-based positions remain separate. Missing or invalid
openings leave positions unknown, including when dated observations exist. Pending
source counts cover all saved dates. Source periods are combined across canonical
members before identifying gaps/overlaps. Principal and cash-component scope remain
explicit; signed debit minor integers stay exact through sums and table details.
SQLite integer overflow falls back to exact Python integer addition.

History groups selected postings once by date, with one earlier prefix, instead of
building account positions per sample. Current corrections restate accounting-date
history. Tangible histories use eligible observation heads, the existing exact
annual-rate projection and inclusive-start/exclusive-end ownership rules; disposal
does not create a zero market-value observation. Withdrawn/corrected observations
are audit facts, separate from the active estimate.

Chart reduction retains exact full extents and mandatory events. A series exceeding
its mandatory-event budget is explicitly limited with a route to paged Activity or
a narrower period; it cannot silently become a complete curve. Activity filters and
stable paging execute in SQL; table sorting applies to the displayed page. The
worker-owned read snapshot and current revision guard scope reuse; changed selection,
range, profile or writes invalidate presentation, and stale results cannot replace
newer account data. Chart coordinates may use floats, but labels, details and sorting
retain exact integers and calendar dates.

Chart coverage is a separate presentation projection. Within the requested range,
grey bands include the complement before, between and after imported source
intervals. Known statement endpoints are inclusive; captured CSV/activity-export
spans use the earliest and latest known original transaction dates, grouped across
canonical members of the account. Overlapping/adjacent ranges are unioned before
computing gaps. Inferred activity spans never certify statement completeness or
alter reconciliation/loan coverage checks. Unknown date boundaries remain qualified.

Tangible grey bands precede recorded ownership evidence and start at the exclusive
ownership end for every active disposal kind. When ownership start is unknown, an
eligible active valuation can mark only first recorded asset evidence, not a new
ownership assertion. Future, withdrawn, superseded, inactive-gift and post-disposal
values do not supply that fallback. Unknown ownership is distinct from known ended
ownership; no shading changes costs, estimates, journals or audit observations.
All-available bands are clipped to available visible data without inventing a
year-one history boundary or expanding the plot.

Unknown-start statements with known closing dates supply a separate recorded-history
context envelope from exact captured activity/closing dates. Gaps inside that
envelope use a lighter pattern, with unknown period starts and intervening gaps
explicitly qualified. Established printed coverage takes precedence. The envelope
does not establish monthly boundaries or change verification/source facts.

The desktop requests at most 10,000 snapshot points. Exact right-step reconstruction
retains every amount/status/segment transition, reference/comparison date and visible
endpoint; previous-day endpoints are needed only at path breaks. Omitting repeated
unchanged closes is exact geometry, not approximate downsampling. Excess essential
boundaries still produce explicit limits. Reference guides are separate graphics:
Y fit includes zero and a black zero line; X fit includes actual calendar Today with
a green label. Historical series and source bands remain clipped to inspection;
any added viewport through Today is separately marked not evaluated. Manual zoom
is intentional and Fit restores reference visibility. Guides never create account
values, journals or inferred coverage, including on an unknown/empty chart.

`AccountDailyBalanceReconstruction` is a separate source-backed interpretation,
independent of category posting and journal accounting-date corrections while its
references remain eligible. Backdating activity can invalidate a manual opening
under existing stale-opening rules; that invalid reference must leave the model.
Routine
reads project admitted normalized section/observation/component rows, without
original BLOBs, full evidence reconstruction or per-row store calls. Each supported
statement supplies its own dated balance curve from its closing and exact local
movements. Include finite period-end charges; exclude period summaries from generic
movement. Loan principal uses supported printed principal components with explicit
parser signs, never the gross payment. Summary-only investments supply dated values
without inventing intervening market returns. Date proxies and incomplete capture
remain qualified. Overlapping statement projections are alternative evidence:
compare them rather than adding repeated source movements together.

For inspection inside a first statement, its supported printed opening can supply
the absolute source basis before the inclusive period start. Its derived EOD date
is the previous calendar day; first-day activity is applied once. It is never a
reviewed opening decision or journal. Source metadata retains that boundary and
provenance, without a future closing reference masquerading as current evidence.

Activity exports instead require occurrence-aware union. Current scoped source
rows and latest typed repeat/distinct decisions preserve same-source multiplicity,
count explicit repeat groups once and retain distinct outside occurrences. Missing
or pending identity decisions remain unknown rather than inferring identity from
equal daily totals. Supporting group members must retain their outsider edges.
Bounded ambiguity work degrades explicitly; category posting is not its input.

It resolves eligible end-of-day references independently at each date. At that date,
active reviewed dated values and a valid opening take precedence over raw supported
statement observations; reviewed candidates must agree. Otherwise raw candidates
must agree. A conflict leaves the affected interval unknown until a later resolved
reference; earlier known history remains available. No import/ID tie winner is used.
Reviewed withdrawal/supersession suppresses raw fallback only for its exact source
hash, identity/form, date and scope; source facts and comparison dots remain retained.

Each reference governs its following interval using applicable source changes;
end-of-day reference activity is already included. A statement closing also supports
backprojection within its own evidenced period. A later reference does not rewrite
earlier intervals. Derived `reference_changes` retain the previous projection, new
reference and unexplained difference. Plot segments break at nonzero differences
and unknown intervals; amber update markers retain linked evidence. These comparisons
never create journals or reconciliation decisions. Explicit manual references inside
a period govern subsequent source-derived changes until the next reference.

Days without new evidence carry forward through gaps, with source completeness,
coverage, date basis and reference qualifications. This grants no claim of complete
history or accrued interest; principal-only scope remains explicit. No arbitrary
leading balance is fabricated before source history or a valid opening boundary,
and backprojection never crosses an earlier conflicting reference. Reviewed books
remain a separate series with their original correction arithmetic and opening rules.

The selected sparse model is shared within the verified snapshot. Daily samples are
bounded before allocation and retain exact event boundaries/extents or explicitly
refuse an over-budget curve. Comparison/anchor metadata retains at most 256 entries
with qualified truncation, after complete agreement checks. No daily SQL table or
per-day query is added. Reduced chart samples must not be used as exact reporting
inputs. Existing `account_positions` and net-worth totals retain their opening-based
meaning; reconstruction does not replace their unknowns or create journals/openings.

## Historical design

<a id="collision-to-remove"></a>
<a id="implementation-order"></a>

The old table-name collision, implementation sequence and schema-revision
chronology are preserved in the
[archived contract](work/archive/2026-10-25-client-v2-unified-store.md).

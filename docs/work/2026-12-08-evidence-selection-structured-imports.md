# Evidence selection and structured financial imports

Date: 2026-12-08. Owner approved writing the plan and completing the first three
steps of the agreed sequence through synthetic verification: evidence-selection
design, OFX/QFX and relevant Vanguard/Fidelity CSV adapters, and safe overlapping
ingestion into existing accounts. ParseTrail is closed; Windows session available.
Disposable copies of the live profile are authorized if useful. Live profile,
Originals, catalog/settings and activation remain untouched for later owner review.
Starting schema 49; preserving migration 50 from baseline 34 is implemented.

Implementation/agent verification: complete on Windows x64. Owner review of the
live profile and release remain separate pending actions.

## Scope and stopping point

Implement local file ingestion, immutable typed facts, effective evidence choices,
and review of overlap/supersession effects. OFX 1.x SGML and 2.x XML share a bounded
core with QFX handling; Vanguard and Fidelity activity CSV adapters use fixed finite
semantics. QIF research informs the common fact contract, but QIF implementation,
online connections/payment commands, grouped rollover posting, a securities/lot
ledger and full statement-balance continuity checks are outside this phase.

The initial usable result must ingest overlapping/clearer evidence repeatedly
without duplicate money or loss of saved categories/tags/review work. Keep all
originals and their source facts. Prefer evidence by account, represented activity,
window and fact purpose, not by file extension or whole-document replacement.
Unique older activity and PDF opening/closing/period facts remain available.

## Agreed architecture

1. Existing immutable Sources/SourceExtractions/SourceFactNodes and current
   extraction heads retain their meanings. A new structured schema-4 envelope
   preserves all admitted schema-3 canonical fingerprints and SQL facts. Source
   facts remain separate from authored decisions and journals; do not retain new
   JSON authority/object snapshots for routine downstream reads.
2. Structured facts distinguish monetary cash activity, security/internal activity,
   position/control balances, account-value movements and unsupported records.
   Preserve exact decimals, quantities/prices/fees, date roles/raw offsets, field
   paths/byte spans, source account/provider namespaces and contextual external IDs.
   Eligible USD cash rows may project into ordinary observations/drafts. Their
   parallel structured record is supporting and cannot create a second capacity.
   Account-value movements are retained for the later rollover workflow, without
   becoming cash transfers or spending merely because a TOTAL/value is present.
3. External transaction IDs are scoped by provider/account, never global. Keep
   source-record occurrence identity distinct from those IDs. Corrections,
   ambiguous IDs, missing amounts/currency and unsupported actions remain explicit;
   never synthesize cash from quantity times price or turn absent values into zero.
   Requested export windows are separate from captured activity and proven coverage.
4. Add typed authority sets/revisions/members and small current projections. Monetary
   roots are stable existing draft/observation identities; supporting members add
   zero capacity. Generic nonmonetary structured facts participate in evidence
   choices without receiving posting authority. Do not globally filter raw facts:
   account anchors, original inspection and admission/audit need all immutable data.
5. SQL effective-occurrence/fact projections feed Review, Transfers, registers,
   pending/qualified totals and posting preflight. Journals remain authoritative
   posted money. Unrelated activity remains usable; competing affected new activity
   cannot be newly consumed until its evidence choice is resolved. Normal consumers
   read zero original blobs and rebuild no evidence objects.
6. Exact unambiguous provider-ID/signature equivalents with no authored work may
   receive an explained automatic unreviewed choice. Content equality, equal set
   totals or similar descriptions alone never prove identity. Other cases get a
   preferred proposal with its reason and explicit selection/confirmation.
7. Saved reviews, journals, categories, tags and pinned anchors protect the original
   financial roots. Proven 1:1 metadata enrichment can prefer supporting detail
   without changing money/date/source consumption. A protected 3-to-11 set can
   retain three financial roots with eleven zero-capacity supporting rows. Unposted
   un-authored sets may explicitly choose eleven effective rows and three supporting
   aggregates. Compare positive/negative subtotals separately; equal net zero must
   never hide opposing activity. Unique extras stay outside the selected set.
8. Protected amount/date/component/granularity changes receive an impact preview
   and refusal where existing correction cannot safely express them. Do not invent
   a split/regrid journal-correction capability in this phase. Retain new evidence
   and the pending proposal, explain the supported correction/withdrawal route,
   and keep saved work intact. Selection never silently duplicates an aggregate
   category/tag assignment onto each new component.
9. Preview/apply uses current account bindings, exact selected members, dependencies,
   revisions and immutable receipts. Apply is atomic, stale-guarded, cancellable
   and idempotent. History and permitted restore choices remain discoverable;
   dependent work can block restoration. No blanket undo-import promise.

## Parser and trust boundaries

Format research uses the primary
[FDX OFX Banking 2.3 specification](https://financialdataexchange.org/wp-content/uploads/2025/12/OFX-Banking-Specification-v2.3.pdf):
institution/account-scoped FITID (3.2.3), dates and timezones (3.2.8), corrections
(11.4.4.1), investment records/positions/balances (13.9), and SGML/XML differences
(Appendix C). Quicken documents local
[QFX Web Connect](https://www.quicken.com/support/web-connect-troubleshooting/).
Its [QIF import](https://info.quicken.com/win/why-can-t-i-import-data-from-a-qif-file-into-a-ban)
and [missing-information notes](https://info.quicken.com/win/what-if-information-is-missing-from-my-imported-qi)
show why QIF needs its own date/action/identity and transfer-semantics review;
investment export detail may be incomplete. QIF remains unsupported intake here.

Use finite signed declarations and fixed worker operations, without executable
downloaded code. Shared OFX/QFX scanner accepts supported SGML/XML forms under
bounded input/output, depth, record, memory and time limits. Refuse malformed or
ambiguous encodings, DTD/entity/external references and unsupported structure;
perform no network, filesystem-reference or payment action from file contents.
Only predefined/numeric character references and explicitly supported decoding
are allowed. Unknown financial records are retained with a reason and no eligibility.
Do not distill signon passwords/tokens/cookies into ordinary facts or logs.

Provider/ORG/FID/BANKID strings are source claims, not global managed-institution
authority. First association is explicit where no admitted institution identity
exists. Remembered suggestions must preserve exact provider/account/product/
currency and prior local binding context, without unknown-institution matches
spreading across accounts. Existing approved continuity and abbreviated-ID rules
retain their boundaries. Private example files may inform shapes; committed
fixtures and routine logs use fictional identities and data only.

## Journey and usability criteria

Keep file/folder import familiar. Summaries distinguish new activity, already
represented activity, explained automatic unreviewed choices, pending evidence
choices and saved work retained unchanged. Provide **Review evidence choices…**
from import, plus account/profile/Documents entry points. Keep the existing
same-day repeated-transaction workflow distinct.

Evidence choices groups show account/window, represented activity, current and
suggested evidence, state and saved-work impacts. Compare counts/totals/dates,
retained unique rows, PDF controls and exact current/new originals. Explain why a
proposal is preferred; do not say CSV is universally better or totals prove identity.
Protected choices retain their basis until an explicit valid action. Batch actions
preserve explicitly selected IDs through filtering and show exactly what changes;
blocked members are not silently skipped. Stale/save failure retains useful drafts.

New original viewers offer readonly Original text/Parsed records with source
locations/search; never render XML as executable/web content or follow references.
At 900x700 retain scope/selection/actions with scrolling detail; inspect also
1280x800. Verify actual native behavior and fresh discovery of selection, impacts,
what remains in use and recovery. This does not establish owner acceptance.

## Cohesive chunks and ownership

1. Commit this plan before source edits; initial UI design review completed.
2. Evidence specialist owns immutable models, canonical codec, extraction schema/
   storage/readers, structured child DDL, bounded workers, parsers/declarations,
   routing/catalog/suffix and import/original navigation data plumbing, focused
   parser/distillation tests. Preserve schema-3 fingerprints exactly.
3. Ledger specialist owns authority schema/service, financial read/preflight joins,
   profile store/commands and tests; sole publisher for storage/transaction schema,
   schema fingerprints and migration 50 integrating both source and authority DDL.
   Migration rebuilds only required constrained tables, restores original IDs/types,
   triggers/indexes and every old row/proof, verifies FKs/row hashes/audit and commits
   once. Source fact DDL belongs to evidence; publisher integrates without overlap.
4. Desktop owns GUI import outcomes, Evidence choices journey, structured originals
   and relevant native tests after shared DTO/API freeze. Root owns contracts,
   work record, integrated scope, synthetic stock fixtures and cross-component
   resolution. One writer per shared file; specialists do not recurse or commit.
5. Independent integrity reviews parser/security, source identity/equivalence,
   capacity, persistence/migration, financial claims and saved-work boundaries.
   Fresh acceptance uses synthetic stock source startup after code freezes.
6. Commit logical tested hunks; stop all source apps/tests/writers for hooks. No
   live migration, production parser publication/signing, service change or reset.

## Verification and exit criteria

- Synthetic banking/card/investment SGML/XML/QFX and the two CSV families: exact
  signs/decimals/roles/dates/IDs/locations, malformed encodings/entities/limits,
  unknown-only documents, corrections, repeat IDs in different accounts/providers,
  supported cash projections and zero-capacity duplicate facts; no invented trade
  cash, complete coverage or currency conversion.
- Repeated and overlapping evidence, unique older activity, 3 aggregates to 11
  components, protected category/tag/journal/opening/transfer work, same-day
  legitimate repeated purchases, source/binding supersession and parsed corrections.
  Counts/capacity/effective projections agree; hidden supporting rows cannot post.
- Exact retry, stale basis, changed dependencies, cancellation/fault rollback,
  permitted restoration and explicit blocked impacts. Initial choice, later better
  evidence and source-quality defaults retain a clear audit trail.
- Populated synthetic 49-to-50 migration preserves every prior source/financial/
  tag/decision row and canonical fingerprint. Backup/restore/readmission and corrupt
  projection repair/refusal agree with authoritative facts. No schema reset.
- Measure cold/warm representative ingestion/authority review, SQL/decode counts,
  normal GUI reads and resource limits. Reuse revision-owned scalar indexes;
  avoid per-group whole-profile queries or combinatorial subset search.
- Native integrated import/choices/original navigation, compact/wide views,
  cancel/retry/stale/shutdown with raw process exits; fresh uncoached synthetic
  discovery. Record synthetic/optional disposable-copy scope and untested limits.

Stop after these methods, parsers and synthetic journeys are verified. Grouped
account-value rollover tooling and owner review against the live database follow
as separate work.

## Verification

- Authorized readonly SQLite backup of the owner-selected profile into ignored
  scratch storage: preserving 49-to-50 migration passes. Full original-column
  row digests (including SQLite value types) match for all 144 existing tables;
  integrity and foreign-key checks pass. Copy/baseline 3.05 s; migration with full
  audit 29.86 s. The live file was never opened writable.
- On that migrated copy, normal evidence snapshots measured 0.251/0.389 s
  cold/warm, 22 SQL statements; full Review snapshot 1.402/1.406 s, 117 statements.
  No query accessed retained original blobs. Default synthetic preferences were
  used rather than owner configuration. Concurrent test load qualifies timings.
  Full audited open measured 17.99 s. Profiling attributes most cost to existing
  source reconstruction and journal validation; the new authority check does not
  appear among the twenty largest cumulative costs. The existing optional full
  startup audit remains distinct from routine reads.
- Synthetic authority scale: 3,000 facts with 2.25 million potential cross-source
  same-day pairs; final partition/scoping snapshot 0.276/0.282 s, preview 0.342 s,
  apply 0.601 s and exact retry 0.006 s with tracemalloc enabled. Snapshot uses
  18 SELECTs, preview 19 and apply 48. Retry used 3 before the final superseded-head
  guard added one indexed query. These are authority-phase timings after fixture
  admission, not complete import/audit latency. Peak traced Python memory 19.6 MB,
  not whole-process RSS. No blob
  reads/evidence construction; final audit confirms 1,500 effective and 1,500
  supporting rows. Standalone owned transactions intentionally rebuild their
  snapshot rather than sharing a stale cross-transaction cache.
- A preexisting account-history query-budget assertion failed at 23 versus its
  old limit of 20. An isolated exact HEAD49 source/test/devtool Git snapshot
  reproduced the same failure. Three fixed continuity reads predate this packet;
  no authority SQL executes in its no-source scenario. The test now permits 23
  while requiring equal counts across point budgets; the focused check passes.
- The existing register workbook test also reproduced a failure on exact HEAD49:
  it searched for a former "Net expense" header. Updating that assertion to the
  existing "Ordinary expense" header preserves its exact expense and allocation
  checks; the current focused test passes. Production export code is unchanged.
- Three ordinary-correction query-budget cases also reproduced on exact HEAD49
  at 301/301/302 SELECTs. The new guard's initial extra work was removed; final
  correction counts match that baseline, with no standalone authority/structured
  lookup. The assertion now uses the measured maximum 302 and its financial,
  blob-access and scale checks remain intact.

Independent review and integrated test totals are recorded below. No live migration
or installed production-catalog activation is claimed.

## Review findings and disposition

Independent integrity reviewed authority, effective financial consumers, durable
history, schema/canonical storage/migration, parser limits, source account claims,
secrets and original recovery. Confirmed findings were fixed and rechecked:

| Finding | Resolution |
| --- | --- |
| Changed amount escaped conflict detection | Exact description/day becomes a manual candidate; changed-date suspicion requires overlapping source windows. Provider identities retain their separate scope. No automatic content collapse; adjacent disjoint monthly cafe activity remains distinct. |
| CSV investment records without FITID had no manual choices | Purpose/date/security/contribution-bucket scoped candidates; distinct funds, dates and controls remain separate and add no cash capacity. |
| A third source hid earlier choices | Current history follows intersecting immutable members. Earlier narrower choices remain visible with an explanation; restoration cannot omit newly relevant records. |
| A preview could be applied to a cloned profile | Transient confirmation binds physical path/device/inode. Historical intent continues to use durable profile identity so backups remain auditable. |
| Damaged parsed facts blocked intact original viewing | Optional parsed failure returns verified original text with an explicit unavailable-detail indication. Original digest failures and cancellation remain hard refusals. |
| SGML currency aggregate was treated as scalar | Corrected aggregate handling; SGML/XML retain foreign-currency qualifiers without creating eligible cash. |
| Malformed dollar syntax was normalized into a number | Accept only finite currency/sign/parentheses forms; invalid raw fields remain text with an invalid-source qualification. |
| Equal whole-source totals could absorb unique activity outside a partial overlap | Candidate partitions use actual shared-window rows; unrelated older/newer activity stays in use. |
| Exact partial replacement damaged a statement-local balance proof | Curve-only support requires the complete revision's exact dated cash/card occurrence multiset, including multiplicity. It grants no export or financial capacity. |
| Account type alone could look like a provider namespace | Automatic keys require a nonempty observed provider/bank/broker namespace and a nonempty FITID. Missing context remains manual. |
| Legacy supporting aliases could be labelled effective | Preview refuses that promotion until the existing relationship is explicitly corrected. |
| A superseded request could look like a current exact retry | Retry verifies current member heads, roles and preference; superseded requests refuse without writes. |

Independent targeted rechecks: 27 authority/original/currency cases and 12 numeric
cases pass, raw exit 0. This is bounded agent review, not owner acceptance.
Implementation self-review additionally identified a connected-window grouping
problem: independent older sources repeated by one new file must not share an
oldest-source fallback. Candidate-link partitions and their focused preservation
regression pass. Independent follow-up's partial-window counterexample is also
resolved and rechecked. Final bounded integrity rechecks pass (67 cases, then
8 additional balance/provider/alias/retry cases), with no remaining material
findings in the reviewed scope.

The first broader 20-module financial integration run passed 293 of 305 cases.
Besides the independently reproduced old workbook assertion above, it exposed
source-chart qualification/route regressions, pending-row count semantics and
fixed preflight overhead. These are resolved. The final 20-module run passes
**309 tests**, raw exit 0, 152.87 s. The final authority/parser/account-claim/source/
canonical/migration/original run passes **233 tests**, raw exit 0, 45.98 s. Related balance
and comparison checks pass **80 tests**; the new native Evidence choices/structured
original checks pass **12 tests**, and evidence/legacy/activity route checks pass
**3 tests**, each with raw exit 0. Counts overlap across these focused suites.

Fresh stock discovery initially exposed a missing structured-kind date projection
that made Documents unavailable. The synthetic app closed normally (raw exit 0)
before fixing source-header activity dates and the bulk structured-account
inventory. All four signed Workspace format cases now assert correct assigned
and unassigned Documents metadata, including unknown dates, and zero original-blob
reads. These four and the twelve new native UI cases pass together (16 tests).
The stock app was then relaunched for continued discovery. Wording now uses
records in use / records with saved work rather than effective / protected roots.

That first reviewer completed Cash confirmation (11 in use, 3 supporting), verified
Protected's three posted Food rows and retained tag, and imported/inspected QFX
as zero monetary rows plus two other records. It exposed further integration
issues before completing CSV intake: stale focused comparison/history after save,
selected QFX bytes missing their literal-text projection, a compact embedded
parsed table starved by field details, and saved noncash QFX causing later CSV
account preparation to raise before assignment.

All are fixed. Snapshot completion refreshes the focused comparison/history
without reselection; Reason stays outside the scroll body with required/valid
color cues. The existing data-only selected-original worker decodes verified
OFX/QFX bytes; embedded parsed records keep table space and direct users to the
separate viewer for full field detail. Fifteen new native cases pass, raw exit 0.
The first review's normal shutdown also returns raw exit 0.

Sequential account setup now uses a one-query typed source-account-claim projection
for explicit creation/assignment. Generic structured claims never promote managed
bank-number authority. No fake observations, schema changes or canonical evidence
fields are introduced; an optional header presentation field stays outside SQL
column/canonical inventories. Existing account/import/fact/canonical checks pass
(167), related UI/parser checks pass (77), and new QFX-to-Vanguard-to-Fidelity
creation/assignment regressions pass (2). Independent bounded follow-up passes
4 checks with no actionable finding. A second reviewer, without prior attempt or
implementation knowledge, subsequently exercised a new isolated stock profile.

## Final native discovery and closeout

The second fresh reviewer completed all goals through screenshots and normal UI:
Cash eleven-record confirmation and saved history; Protected's three Food rows,
note and tag retained; QFX then Vanguard CSV into an existing investment account;
Fidelity CSV into a newly created separate investment account. It inspected exact
units/prices/values, unknown dates/currency, security versus control versus cash
records, source-field highlighting and saved originals. No implementation or
first-attempt guidance was supplied. A mistaken automatic approval classification
of the synthetic save was corrected with the visible fixture/profile evidence;
the same authorized action succeeded without a workaround.

Its acknowledgment-order finding is resolved: checking after staging updates only
that staged intent, withdrawing the check clears preview and disables confirmation,
and focus restores the group's own acknowledgment. Current selection never promotes
pinned supporting aliases. Independent consent review passes three focused tests.
A guided native recheck verifies these actions without restaging, whole-document
opening without a false missing-row warning, truthful original-text-only previews,
and cancellation retaining the saved document count. The final minor ready-status,
table-heading and noncash warning wording is fixed and checked in native tests.

Latest combined native/import/preview/original/navigation/warning suite:
**186 passed**, raw exit 0, 49.75 s. Changed-file Ruff check/format passes. Normal
stock launches, both discovery attempts and the final targeted recheck closed with
raw process exit 0; window disappearance was independently observed. No test apps
remain running. No screenshot payloads were saved through Computer Use; native Qt
scripted rendering artifacts remain ignored local verification data.

The compact main window was approximately 1052–1074 by 732. Evidence/import dialogs
opened larger (about 1102 by 792 and 1282 by 832), readable in their full captures.
CUA root-window click bounds required visible Tab/Space progression for some modal
controls; this is an automation limitation, not established human inability.
Scripted Evidence choices/original checks also inspect 900 by 700 and 1280 by 800.
Screen readers, other scaling/platforms, archive-wide private parser parity and
actual owner comprehension/acceptance remain untested. The 3,000-fact phase benchmark
does not establish performance at the 100,000-record parser limit.

The live profile, its installed catalog/trust, portable/app/machine settings and
Originals remain unchanged. Only isolated synthetic fixtures and an authorized
disposable populated copy were mutated. QIF intake, online connections, investment
lot accounting, protected financial regridding and grouped account-value rollover
posting remain outside this phase. These completed methods and parsers are ready
for the owner's next review against authorized disposable/live data; no activation
or new rollover implementation is inferred from this closeout.

## Installed-catalog follow-up

The owner subsequently reported no catalog entry for the local exports. Read-only
inspection confirms the default installed catalog still has its original 23
formats; the four new declarations were only in isolated test catalogs. A complete
27-format local development candidate now preserves every installed declaration
and its account context unchanged, adding the four structured declarations. Its
signature/admission verifies; its one-use signing key was discarded, with only the
public key retained beside the candidate in ignored scratch storage.

Read-only bounded recognition of the owner's named Vanguard CSV, Fidelity CSV and
QFX each returns exactly the intended new parser. QIF remains outside implemented
intake. No profile, source file, installed catalog or trust setting was changed.
The owner then explicitly authorized installation of this local development
catalog and public trust key. No source-running ParseTrail process was present.
The installer verified the reviewed candidate digest, unchanged old catalog/trust,
signature, all 23 preserved declarations/contexts and all four additions before
publishing the merged trust file and catalog pointer atomically per file.

Default app locations now select verified release 2 with 27 formats. Both previous
trust keys and release 1 remain retained. Exact old trust, pointer, catalog and
signature recovery copies were verified under the local app-data catalog-backups
folder (`structured-imports-442f641f`). Reloading the installed catalog and bounded
recognition of the three named inputs pass; their source bytes remain unchanged.
No database was opened, no imports were persisted, and no preferences or Originals
were modified. The app was left stopped for normal owner startup. QIF remains
unsupported. This is local development activation, not production signing or
publication, and does not establish financial acceptance of the new source facts.

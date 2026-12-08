# Evidence selection and structured financial imports

Date: 2026-12-08. Owner approved writing the plan and completing the first three
steps of the agreed sequence through synthetic verification: evidence-selection
design, OFX/QFX and relevant Vanguard/Fidelity CSV adapters, and safe overlapping
ingestion into existing accounts. ParseTrail is closed; Windows session available.
Disposable copies of the live profile are authorized if useful. Live profile,
Originals, catalog/settings and activation remain untouched for later owner review.
Starting schema 49; preserving migration 50 from baseline 34 is planned.

Implementation/agent verification: planned. Owner acceptance and release: pending.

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

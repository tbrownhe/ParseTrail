# Relational recordkeeping before transfer resolution

Date: 2026-12-01. Baseline: `3c874a6`, current schema 37 / Alembic baseline 34.
Authorization: owner approved schema normalization, preserving reviewed work;
owner confirmed the checkout-running application is closed before source edits.
Implementation: planned.
Automated verification: pending.
Design verification: storage-only change; existing desktop journeys must regress.
Independent review: active financial/migration integrity review.
Owner acceptance: pending migration confirmation before transfer algorithm work.
Release authorization: no publication/signing; current-profile migration follows
verified disposable-copy migration and preservation checks, without reset.

## Scope and boundaries

Normalize the write/audit recordkeeping left behind the current fast SQL reads.
Transfer matching behavior, eligibility, proposals, reconsideration, pins and new
workflow interactions are explicitly deferred until this migration is confirmed.
Do not post the existing transfer designations or modify any financial decision.

- Make complete immutable normalized journal rows authoritative, with independent
  canonical reconstruction, compact stored digests and transaction-owned sealing.
  Remove redundant stored canonical journal JSON only after exact parity proves
  every header, ordered posting/allocation, source/derived use and history field.
- Materialize typed transfer-side and loan/origination endpoint facts, membership
  and all relevant dates, with integer foreign keys and complete historical
  provenance. Routine transfer preparation must not decode proof manifests.
  Remove pending/unresolved movement JSON if its exact canonical representation
  is independently reconstructible; preserve cold authored proofs whose unique
  semantics are not fully covered by relational records.
- Store new command receipts as compact, versioned exact selected intent and
  result membership, without complete preview graphs or duplicate journal bodies.
  Preserve all authorization-bearing fields and independent retry/effect audit.
  Existing historical receipt bytes/checksums stay unchanged and audit-capable.
- Use integer ownership and 32-byte digests for new structures. Existing external
  domain identities remain stable; changing their canonical generation and
  historical identity bindings is not a cosmetic schema cleanup. Do not introduce
  another runtime, workspace lookup, pre-baseline migration or reset.

The current primary-key normalization is retained. Source originals, declarations,
all extracted facts, categories, tags, accounts, notes, review decisions, source
uses, dates, money, corrections, financial histories and existing identity/digest
bindings must preserve their meaning and current IDs. Distinguish gross printed
source use from derived principal allocation. Ordinary JSON proof retention is
not permission to fall back to decoding it for routine relational queries.

## Cohesive chunks and ownership

1. Commit this record and selected work before runtime changes. Capture the
   stopped profile's read-only baseline into an authorized disposable SQLite
   backup, with logical record fingerprints and semantic accounting snapshots.
2. Ledger owns `storage_schema.py`, `schema_migrations.py`, revision 0038,
   `storage_journals.py`, `profile_store.py`, `transaction_posting.py` integrations
   and focused migration/journal tests. One shared schema/store writer.
3. Primary owns new typed side facts/schema fragment, `pending_transfers.py`,
   `resolution.py` read providers only, documentation and integrated verification.
4. Receipt specialist owns compact receipt module/schema fragment,
   `ordinary_change_receipts.py`, `ordinary_changes.py`, `resolution_batch.py`
   receipt plumbing only and focused receipt tests. Shared posting hooks go
   through the ledger writer; no overlapping schema/store edits.
5. Independent integrity review examines journal finalization, consent/retry,
   migration proof coverage, current ownership, historical reconstruction and
   actual failure paths. Native acceptance and preserving owner migration follow
   passing focused/integrated tests and logical commits.

Specialists are not alone; no recursive delegation, independent commits or live
profile access. All tests use synthetic data or the authorized disposable copy.
Private source content and reports remain outside Git and routine logs.

## Required migration and verification guarantees

The migration owns one SQLite transaction and refuses unknown/damaged schemas.
Before conversion, independently validate existing authored records and capture
canonical journal/receipt/source-use proofs. After conversion, prove complete
logical parity for specifically transformed columns and byte-exact preservation
of all untouched rows. Do not broadly exempt rewritten tables from protection.
Failure, cancellation, unexpected trigger effects or changed input rolls back.

Journal sealing must prevent committing an incomplete header and prevent late
children from being appended after validation. Independently read SQL to verify
ordered membership, >=2 postings, Python-exact balance, allocation references,
dates/provenance and canonical digest before publishing current heads. Preserve
outer atomicity with claims, decisions and receipts.

Test missing/extra/reordered children, integer overflow boundaries, source versus
derived allocation, stale/wrong/retired retries, uncertain acknowledgment,
withdrawal/replacement, malformed proof backfills, failed migration before commit,
backup/restore and complete old/current profile preservation. Routine reads have
zero old movement/loan-proof decoder calls; explicit inspection/audit remains
independent. Include existing category/tag/review/import/native lifetime journeys,
normal GC and raw process completion; do not waive combined native failures.

Record schema/space/query/decoder measurements proportionately. Native Windows
verification is separate from untested platforms and actual owner confirmation.
No transfer algorithm implementation begins until the requested migration gate.

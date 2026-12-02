# Relational recordkeeping before transfer resolution

Date: 2026-12-01. Baseline: `3c874a6`, schema 37 / Alembic baseline 34; implemented head 38.
Authorization: owner approved schema normalization, preserving reviewed work;
owner confirmed the checkout-running application is closed before source edits.
Implementation: complete and committed; owner-authorized Tobias profile migrated in place to schema 38.
Automated verification: disposable migration, native and final affected-module integration pass.
Design verification: storage-only change; existing desktop journeys must regress.
Independent review: complete; financial, migration, receipt, recovery and provenance findings resolved.
Owner acceptance: pending migration confirmation before transfer algorithm work.
Release authorization: no publication/signing. Owner-authorized current-profile
migration completed after disposable-copy, preservation and integrated checks; no reset.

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
3. Evidence specialist owns new typed side facts/schema fragment, `pending_transfers.py`,
   `resolution.py` read providers and typed origination/loan setup consumers. The
   primary owns documentation, fixture modernization and integrated verification.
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

## Implementation and independent findings

All six new posting-receipt kinds use normalized selected controls/results;
historical format-one receipt bytes remain unchanged. Journal bodies and complete
pending/unresolved movements no longer have duplicate stored JSON. Portable
external keys are deliberately preserved: rekeying them would rewrite existing
financial integrity bindings. `JournalEvents` and new relationships use local
integer IDs and strict binary digests. Small cold loan/origination authored proofs
remain explicit audit material, not routine matching inputs.

Independent integrity review found that self-consistently rewriting selected
resolution authorization could leave the opaque full-preview marker unchanged.
New saved effects now bind a separate canonical selected-authorization digest;
rehashed preferences, profile proof, manual/automatic flags and pair-order attacks
are refused. Old proof dispatch and old resolution identities are unchanged.
No transfer matching algorithm changes are included.

A populated stopped schema-37 profile was captured through SQLite's read-only
backup API into ignored scratch. The source file signature stayed unchanged.
The disposable schema-38 migration took 45.646 seconds; independent full audit
then took 14.996 seconds. Every prior logical row is preserved, with removed
columns reconstructed byte-exactly: 4,130 journals, 1,494 transfer-review history
rows and 90 historical receipts. Profile UUID/revision and foreign-key integrity
are unchanged. Routine transfer preparation took 1.005 seconds / 74 SELECTs,
with cold-proof decoders forced to fail and archive-content reads denied.
The physical file remains 287,059,968 bytes; SQLite reuses freed pages rather
than shrinking the file during migration. These are disposable-copy checks,
not yet owner-profile activation or owner acceptance.

The independent reviewer ran 127 journal, SQL-authority, migration, typed-side,
common-integrity and compact-receipt checks with raw exit 0, reviewed narrow
conversion proofs and found no remaining financial issue after the fix.
Integrated uncertain-COMMIT testing additionally found the service's receipt
routing still selected the historical table. Recovery now resolves the exact
compact/historical receipt format, rejects cross-format collisions and requires
the same proof after independent re-admission; eight independent lost-ack,
competing-receipt and tag checks pass. No write is replayed.

Windows native integration passes at 1050x700 and 1280x800: import, review,
category correction, evidence inspection, backup/restore and reopen; refused and
cancelled imports; and 32 focused tag, transfer, repeated-dialog and embedded-PDF
checks. Actual screenshots are readable Segoe UI with normal focus and scope.
A stale fresh-start fixture expected the old file chooser and timed out at 180
seconds (parent exit 1). The test now drives the real named-profile dialog; its
fresh-start/catalog/reopen recheck exits 0, with normal GC and all owned windows
destroyed on the GUI thread. Initial failure artifacts remain in ignored scratch.
This is scripted behavior and agent screen inspection, not owner acceptance or
uncoached human discovery. Other operating systems and release are untested.

Final focused financial/history regression: 347 passed, raw exit 0 in 129.45
seconds, covering openings, account consolidation, loan payments, coherent
forgeries, retirement/correction graphs, exact source use, transfer history,
reconciliation, reports and receipt preflight. An additional 90 receipt,
profile-review and uncertain-ack integration checks pass. Synthetic 400-row
ordinary snapshot/preview measured 0.0891 seconds / 106 SELECTs; correction
snapshot/preview/save measured 0.8065 seconds / 262 traced top-level SELECTs,
retaining the existing bounded query budget and exact committed effects. Each
new journal also has one mandatory independent SQL seal read inside its trigger;
the top-level query metric excludes those callback-internal reads.

On the disposable populated profile, journal-header allocated pages fell from
5,701,632 to 1,306,624 bytes. Net allocated-page reduction is 2,887,680 bytes after
adding complete typed side facts and event indexes; historical receipt pages
remain 10,600,448 bytes unchanged. SQLite retains these freed pages for reuse;
no automatic file compaction or historical-authorization rewrite is included.

The broad run exposed older test assumptions about unowned internal write calls,
physical mutation counts, schema-37 read-only opens and loan-history caching.
Fixtures now use owned write transactions and explicit preserving migration.
The frozen schema-37 database and golden metadata remain untouched: every
historical table's logical columns still match its original row hash after
independent canonical reconstruction, and migrated physical rows stay unchanged
through reads, backups and retries. The focused follow-up gate passes 25 cases.

A separate boundary regression now proves that tampering only with a cold
origination manifest does not change typed routine account-position results;
explicit audit, full reopen and verified backup all refuse it, with unchanged
source bytes and no backup destination. Independent review reproduced these
assertions. Complete saved-origination event detail inspection still validates
its retained proof; routine matching and setup-candidate discovery use typed
endpoint facts. The combined funding/typed-side recheck passes 23 cases.

Two pre-existing managed-originals teardown errors were caused by mocked global
`os.scandir` remaining active during temporary-directory removal. The two tests
now scope the mock to discovery; all 38 cases pass with one platform-capability
skip. Production managed-import code and all refusal assertions are unchanged.

The broader run found a missed provenance consumer: two original-navigation
fallback joins compared the now-integer journal event ID to a portable text key.
Fallback now follows actual `OriginationTransferEntries` integer membership;
explicit allocations retain precedence, and authored/derived qualifications and
historical extraction identity remain unchanged. All 16 unchanged navigation
assertions pass, independently repeated; navigation/command/adapter integration
passes 63 cases. An AST scan found no other unconverted runtime event-key reads.
The older format-36 preservation fixture also now invokes the exact declared
conversion proof when comparing its old logical columns; all 49 presentation
checks pass without modifying the frozen data or rollback assertions.

## Final integrated regression gate

The complete client run completed in 1,376.24 seconds with 4,338 passed, 9 skipped,
20 failed and 2 teardown errors (raw exit 1). Its collected modules predated the
focused fixes made while it ran. Every reported failure/error is accounted for:
owned internal-kernel fixtures and exact physical counts; explicit migration of
frozen 35/36/37 fixtures with declared logical conversion proofs; the cold-proof
routine/audit boundary; the missed origination source-navigation join; benchmark
instrumentation expecting the removed journal payload; and the two global
filesystem-mock teardown leaks. No native process crash was observed.

All eleven affected modules then ran together against the final code: **208
passed, 1 capability skip, raw exit 0 in 46.38 seconds**. No assertion or native
failure was suppressed, no tests were retried as a success policy, and frozen
fixtures/golden claims remain unchanged. The whole client run was not repeated
after these narrow fixes; the final combined affected-module result and prior
4,338 unaffected passes are distinct evidence.

The benchmark now requires successful independent typed-journal audit and
canonical-digest/body reads during admission/recovery, alongside retained source
reconstruction and archive verification. Ordinary commands forbid full audit,
evidence reconstruction and archive access. Exact money, source claims and
saved/retry effects remain asserted. The retired payload column must be absent.
Historical tag migration has the same exact conversion-proof handling; its 22
focused cases pass. All changed Python files and commit hooks pass.

## Preserving owner-profile activation

The owner-confirmed closed Tobias profile matched its original stopped-file
signature before backup. A fresh read-only SQLite backup was verified against
every original table hash, exact schema-37 fingerprint, quick check and foreign
keys under `Tobias/offline-backups/before-schema38-20261202T033740Z/profile.db`.
The source was unchanged during backup. The real profile then migrated **in
place**, with no copied test/reference rows, reset, reimport or compatibility
runtime.

Owner migration completed with raw exit 0: 44.697 seconds for migration and
17.217 seconds for independent full audit plus complete old logical-row parity.
Every original logical row, profile UUID and financial revision is preserved;
foreign-key checks pass. The 287,059,968-byte file now has 2,887,680 bytes of free
reusable pages and 284,172,288 bytes of allocated used pages. Managed Originals,
catalog, trust, preferences and account/tag/presentation metadata were not changed.
Recovery verification and private aggregate metadata remain outside Git.

Commits: docs-first `e82dbe5`; normalized persistence `3c67299`; preservation and
failure fixtures `4ca2366`; provenance query integration `7e6a55a`; benchmark and
final regression evidence `3aa2c86`. Focused commit gates and hooks passed.

The existing terminal command can reopen the same named profile. **Owner
confirmation of existing review/report/document behavior remains pending.**
Transfer matching, pending-to-pending eligibility, late-evidence reconsideration
and group replacement algorithm work has not started and will wait for that
confirmation. No agent test or data-preserving migration is owner acceptance.

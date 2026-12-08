# Scoped account identity continuity

Date: 2026-12-08. Owner approved implementation after the comparison/zero-closure
phase. Implement profile-local same-underlying-account continuity across specific
statement identities, without corporate genealogy or global institution aliases.
Implementation/verification: planned. Owner acceptance: pending. Live profile and
original documents remain untouched; app-close confirmation requested before source
edits. Current schema 48, forward migration baseline 34.

## Journey and accounting boundaries

Add **Same account, different statement identity…** in Accounts and the account
context. Ordinary same-institution consolidation retains its current rules. The
continuity journey selects two compatible bookkeeping records and the record to
use in lists, then shows their institutions, masked source identities, scope,
currency/product, source date/balance boundary and existing conflicts. Matching
numbers/balances support human review but do not establish identity. Require an
explicit same-underlying-account attestation and reason/supporting reference.

Confirmation authorizes exact institution + source identity/form + kind/product/
currency/scope contexts to resolve to this continuing account. It does not declare
the institutions interchangeable or authorize other accounts under a member number.
Source/parser institution facts, physical accounts, bindings and journals stay
unchanged. No transfer, opening, balance, coverage or missing transaction is created.
Keep current ordinary account-total cash/card limits and conflict checks, including
openings, same-day values, duplicates and transfers between proposed members.
Loans, rollovers, lifecycle/reconciliation expansions and business histories are
outside this phase. Existing joins remain retained decisions; do not promise a
generic undo that silently rewrites dependent work.

Show the exact approved contexts and effect of confirmation before saving; failures
and stale previews retain the draft. After success show one active account and
discoverable prior statement identities/history. Future import suggestions and
manual choices use only the scoped authority and current trusted source context.
Abbreviated identities retain existing preference/collision gates. Missing product
or ambiguous wrapper context cannot grant broad automatic matching.

## Cohesive implementation and ownership

1. Commit this plan before source edits. UI design review establishes selection,
   evidence, confirmation/result and correction limitations before GUI work.
2. Ledger owns typed continuity parent/alias facts, schema 49 preserving old records,
   consolidation/history validation, store/command APIs and focused migration/core
   checks. Ordinary consolidation is not weakened. No JSON authority snapshots.
   Confirmation is explicit, stale-guarded and atomic; typed retained-source aliases
   preserve provenance while authored/configuration claims are labelled as such.
3. Evidence owns import/matching/batch/workspace integration and focused tests.
   Validate exact scoped aliases at suggestion, manual eligibility and commit/apply
   revalidation. Prevent aggregated member numbers from inheriting the canonical
   institution's matching authority. Keep immutable snapshots and no routine blob
   redecoding. Ledger owns shared store changes; API dependencies are serialized.
4. Root owns account_setup/configuration and docs/integration. Version-2 configuration
   carries physical member metadata and explicit continuity contexts; version-1
   ordinary metadata remains readable under its existing contract. Import creates
   explicit local configuration claims, not absent source-backed proof, inside the
   existing confirmed atomic metadata import. Preserve preference/collision gates.
5. Desktop owns continuity dialog and workspace/menu integration with focused/native
   tests. One writer per file; no recursive agents or independent commits. Independent
   integrity reviews financial/evidence/persistence and matching boundaries.
6. Verify the actual integrated Windows UI and fresh uncoached discovery using
   isolated synthetic profiles with all settings/catalog/keyring scopes isolated.
   Commit logical hunks only after relevant passing checks, with apps/tests/writers
   stopped for hooks. No live migration/activation or database reset is selected.

## Verification criteria

Use synthetic parsed LendingClub/Happen evidence where supported and explicit
negative controls. Verify one combined account with unchanged physical source
owners/journals, prior identity visibility, correct history/coverage and no invented
transfer. Refuse incompatible kinds/products/scopes/currency, conflicting openings
or posted self-transfers, wrong institution/member/product, ambiguous suffixes,
tampered/withdrawn authority, stale confirmation, missing catalog context and foreign
numbers presented under the canonical bank. Test new and remembered imports,
batch assignment and low-level authority calls with atomic rollback/cancellation.

Migration preserves every schema-48 financial row and prior consolidation digest;
backup/restore/deep audit retains typed new authority. Configuration roundtrips
metadata/contexts without copying source proof or broadening identities. Test
fresh and populated isolated profiles proportionately; routine matching/rendering
must not fetch/decode originals or repeatedly rebuild unbounded profile objects.

Native journey at compact/wide sizes: find action, understand two records/one real
account, review both identities and evidence, resolve/discover blockers, explicitly
confirm, find result/history and understand future-import authority. Exercise
cancel/stale/retry, source viewing while modal, repeat and clean shutdown; record
raw exits and distinguish agent checks, fresh discovery and owner acceptance.

# Scoped account identity continuity

Date: 2026-12-08. Owner approved implementation after the comparison/zero-closure
phase. Implement profile-local same-underlying-account continuity across specific
statement identities, without corporate genealogy or global institution aliases.
Implementation: complete; fresh usability discovery and final audit passed. Owner acceptance:
pending. Live profile and original documents remain untouched. Source edits began
after a direct process check verified zero running ParseTrail clients, consistent
with the previous close confirmation. Starting schema 48; implemented head 49,
forward migration baseline 34.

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

## Implementation and review result

Plan committed as `ab3e1e4` before source edits. Typed parent/child authority rows
preserve prior consolidation digests and physical owners; independent checks
verify exact current parser context and source/extraction hashes. Supported
continuity products are checking/savings/cash/credit_card, account-total USD under
the existing finite accounting contract. The source schema does not declare
currency, so boundary balances display account-context currency with a qualification.
No business-registry relationship, new transfer, opening or balance is created.
Approvals are retained append-only decisions without automatic in-app reversal.

Future import, batch and manual source assignment rebuild exact eligibility under
the write transaction. Production manual assignment reloads the installed catalog;
standalone APIs can use their explicitly supplied verified catalog snapshot.
Missing/mismatched statement catalog context refuses rather than falling back to
all accounts. Generic activity/CSV keeps ordinary manual assignment. Original
physical bindings are retained; legacy mismatched bindings cannot acquire the
canonical bank's matching authority. An epoch-owned physical binding index avoids
full per-group reads while retaining both physical and canonical owners.

Version-2 setup metadata carries physical account records and ordered joins with
exact contextual identities. Import requires a separate explicit confirmation and
creates only `imported_configuration` claims, without source/extraction proof.
Configured scope is exact; no unlisted metadata aliases are silently added.
Full typed contexts and values are discoverable with selection and the existing
reveal control, while routine labels remain masked. Version-1 ordinary metadata
continues unchanged. Dependent joins preflight the final complete existing group
using readonly shared guards; writes always recheck actual membership. Entire
conflicting groups can be skipped, and failed/stale/cancelled operations roll back.

Independent review found and resolved these concrete issues before closeout:

- A historical wrong-institution binding could be projected to the continuing
  bank's numbers/remembered suggestions. Both physical and canonical contexts are
  now checked, with explicit continuity as the only cross-context authority.
- Manual known-statement assignment listed all accounts and omitted authority on
  save. The selector and fresh worker validation now use exact options/proof.
- Chained configuration adoption on preexisting metadata, reordered identity-list
  idempotence, and final-group opening conflicts now have dedicated regressions.
- Configuration decoding repeatedly walked whole membership chains. Compressed
  group indexing reduced a valid 4,096-account/4,095-link, 1.54 MiB parse to 0.040s
  in an independent probe; 1,024 was 0.011s, compared with 6.06s before correction.
- Exact opaque configuration claims were not exposed by the reveal control. Typed
  context/member details and full-value reveal now cover the continuity table.

New fixtures use fictional identities throughout. No user originals, identifiers,
private profile content or signing material are committed.

## Verification so far

All development data/settings/catalog/keyring scopes are isolated. Windows x64,
locked Python/Qt tooling, normal GC and explicit native disposal.

- Ledger: 59 combined core/export/command checks passed in 23.98s; migration suite
  53 passed in 21.62s. Format 48 rows/digests survive forward migration, failure
  rollback, restore/audit and exact retries. No live migration was performed.
- Matching: 63 final focused checks passed in 19.45s, 78 surrounding/parser checks
  in 18.71s and 32 final smoke checks in 9.68s. Tests include wrong institution/
  product, wrapper ambiguity, suffix preferences, physical-owner authority,
  remembered matching, missing/changed catalog, stale/forged choices, cancellation
  rollback and one physical index build per owned snapshot.
- Primary integrated core/config/matching/import/batch/command/service run:
  **212 passed in 52.29s**, raw exit 0. Additional configuration cases cover exact
  claims, ordinary-then-cross-bank chains, stable replay, conflict skipping,
  preserved journals and absence of sources/proof in fresh metadata imports.
- Independent final selected run: **67 passed in 21.84s** (UI offscreen only), with
  no remaining actionable integrity finding after the reported fixes. Other
  independent focused sets passed during review; their counts overlap.
- Native continuity, ordinary consolidation and setup/UI integration:
  **16 passed in 16.35s, raw exit 0**. Original inspection above the modal,
  cancel/stale retained drafts, visible blockers, close-during-write cleanup,
  read-only reopened history and masked configuration views checked at 900x700
  and 1280x800. Artifacts `scratch/continuity-native-final`; primary inspected
  representative 900px main/configuration images. The previously recorded Windows
  COM startup diagnostic remains; no GC or assertions were suppressed.

Fresh discovery uses a stock `pythonw -m parsetrail` launch on a separately
generated synthetic profile. The first fixture launch exited 2 due to using the
catalog key-ID convention in the public-trust file; correcting the fixture's trust
format required no application change. Current source is frozen throughout the
walkthrough. Goals include combining the two savings records while retaining
unrelated checking, viewing originals/history and importing an older statement
into the continuing account. Actual discovery and shutdown results follow below.

## Fresh native discovery and closeout

An unfamiliar acceptance agent used native screenshots/input only, without reading
implementation, tests, profile DB or private data. At approximately 1052x732 for
the workspace and 902x732 for the dialog it independently found Accounts/More and
the new same-account action. It inspected both originals while keeping its draft,
reviewed the exact three contextual identities, entered its own reference/reason
and explicitly confirmed. Account choices changed from three to exactly continuing
savings plus unrelated checking; both original statement periods and four pending
rows remained. Coverage gaps and unknown reviewed opening stayed qualified.

The supplied older PDF initially failed `catalog_no_match`, correctly saving no new
source. The synthetic generator had omitted Creator metadata required by the signed
route. Primary corrected only that intake file's metadata and verified recognition;
no application/catalog/profile change was needed. This is assisted fixture recovery,
separate from uncoached workflow discovery. On retry the statement imported without
account-selection assistance, moved to isolated Originals and joined the continuing
account. Three statement periods and seven pending rows were visible; no former
record was recreated and unrelated checking stayed separate.

Minor discovery friction: originals dropdown shows the selected evidence record's
documents; selecting the other record exposed its source. The reviewer recovered
unaided. Required fields below the fold were found through scrolling and the named
incomplete-fields message. No significant task-completion blocker remained. This
does not establish human comprehension, owner acceptance or another platform.

All managed viewers and workspace closed normally; **raw process exit 0** and no
remaining client windows. Post-run read-only deep audit passed. Original physical
Accounts and their bindings match the baseline; journals/postings/allocations and
dated values are unchanged. New source binds to the continuing account, typed
authority remains savings-only, and exactly two active accounts remain. A separate
core fixture with posted money tests journal/opening preservation; this native
fixture intentionally has no reviewed journals.

Final changed-file Ruff/format, whitespace and private-identifier scans passed;
new tracked content contains none of the flagged owner account/member identifiers.
Logical commits run only with all writers, tests and source clients stopped.
Daily profile, live Originals, catalog/settings and release artifacts remain
unchanged. Migration 49 is available through the normal verified profile lifecycle;
no live migration, signing, publication or release was performed. MacOS/native
scaling beyond the tested Windows sizes and large populated native identity reviews
remain unverified. Deferred rollover, payoff and provider-genealogy work is untouched.

Implementation commit: `51f1a4f` (integrated schema/authority, matching, portable
configuration, UI and focused regressions). The feature's shared APIs are committed
together; all affected tests and source clients were stopped for hooks. Plan and
lasting contracts/verification are separate commits. Working-tree closeout follows.

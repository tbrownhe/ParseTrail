# QFX evidence and observed-zero account closure

Date: 2026-12-08. Owner selected Vanguard QFX instead of the experimental CSV
importer; broader investment-account accounting remains deferred.
Implementation: complete; source changes committed in logical tested chunks.
Verification: focused, related integration, populated-copy preservation, native
Windows checks and fresh discovery plus targeted recheck pass.
Independent design and financial review: complete within this bounded slice.
Owner acceptance: not performed. Daily-profile migration/restoration: not performed.
Installed local development catalog: updated and verified. Release: not authorized.

## Outcome and boundaries

Make the supported Vanguard QFX useful in Accounts and the existing account
closure workflow. Retire new Vanguard CSV intake, preserve Fidelity CSV and PDF
support, and preserve inspection/audit of already admitted source facts. Do not
change canonical parser output merely to rename fields already retained in SQL.

The owner's QFX has explicit outgoing security transfers, investment expenses,
purchases, reinvestments and a later dated zero account-total control. Direction
is not absent: transfer actions and record types provide meaning independently
of amount signage. Purchases have positive source totals; never normalize their
raw evidence destructively or interpret them as account-value inflows.

Use the exact response as-of date for the portfolio control. That observation
does not prove a zero balance on the last transfer date or a known closure date.
The existing observed-zero closure path can record closed status with Unknown
actual closure date, without posting money or inventing a historical balance.
Grouped rollover postings, security/lot accounting, HSA cash-versus-investment
policy and investment market-value reconstruction remain separate work.

Authorized test data: synthetic isolated profiles and read-only named Vanguard
exports/profile facts, with disposable profile copies for preserving migration
and bounded integration. No daily-profile restoration, imported evidence removal,
financial decisions or Original-file mutations are authorized by this packet.
The owner may restore their pre-CSV backup independently. Installed catalog/trust
activation must be coordinated with the source cutover; source app stays stopped.

## Cohesive implementation chunks

1. **Retire Vanguard CSV intake.** Remove its operation/declaration and replace
   new-intake fixtures with QFX equivalents. Preserve exact output for OFX/QFX
   and Fidelity CSV. Verify old admitted CSV facts/originals remain inspectable
   from SQL without keeping a retired executable parser. Prepare a signed local
   development catalog excluding only the retired declaration; never edit signed
   installed bytes or leave the old incompatible catalog as a usable handoff.
2. **Expose admitted QFX account facts.** Add a scoped, set-based SQL reader over
   current effective structured records and explicit account bindings. Interpret
   only unambiguous direct INV401KBAL/TOTAL plus response DTASOF, explicit USD,
   exact cents and compatible account-total investment scope as portfolio values.
   Keep security transaction amounts/units/prices descriptive and nonposting.
   Surface records in Account Activity with exact original navigation. Add dated
   portfolio observations to existing chart/overview projections, preserving
   same-day conflicts and unknown market changes. Export windows/activity ranges
   do not become complete statement coverage.
3. **Retain structured zero proofs.** Add a preserving schema-51 migration for
   typed structured-fact closure references. Keep old closure hashes/rows valid.
   Reuse observed-zero closure, show QFX source/date explicitly, keep Unknown
   actual closure date available and never default to a fabricated historical
   endpoint. Protect active proof facts in evidence choices. Later rebinding,
   supersession or contradictory evidence flags attention without erasing history.
4. **Verify and hand off.** Focused parser/financial/migration/native checks,
   independent financial review and fresh screenshot-based synthetic discovery.
   Prepare the exact catalog/config update and any separately authorized daily
   migration only after checks pass. Commit logical tested hunks. Do not restore
   a backup or resolve the owner's account for them.

## Observable usability and correctness criteria

- A QFX imported into the existing investment account appears in Documents and
  Accounts Activity; its outgoing transfers are discoverable with source dates,
  explicit direction and original field detail. No trade total is presented as
  a signed account-balance change.
- An explicit QFX portfolio total appears at its actual as-of date. Original
  navigation reaches the retained structured record/field. Sparse observations
  do not imply reconstructed daily investment performance or verified coverage.
- Close account identifies the dated QFX zero and skips unnecessary payoff search.
  Review clearly separates observed balance date, actual closure date and reported
  closed status. Cancelling leaves no decision. Unknown actual date remains unknown
  in charts, history and earlier inspection cutoffs.
- Preview/confirmation stale guards, atomicity, retry, correction/reopening and
  historical proof validation remain intact. No ordinary drafts, observations,
  journals or cash capacity are created from security records or a value control.
- Missing/duplicate/malformed dates or totals, nested component totals, unsupported
  currency, non-exact cents, supporting facts and wrong account scope cannot establish
  an observed account total. Empty positions and outgoing transfers alone never
  establish zero. Later contradictory evidence remains visible.
- Routine reads use typed SQL facts with bounded query work and no original-blob
  parsing. The 50-to-51 migration preserves pre-existing values and financial work;
  failed migration leaves the original profile unchanged.

## Ownership and verification record

Primary integrator: scope, work record/contracts, integrated UI/catalog handoff,
commit gates and user conversation. Evidence specialist: parser retirement and
focused declaration/intake checks. Ledger specialist: structured SQL projections,
account readers and preserving closure proof schema. UI design and independent
financial/native review remain distinct from implementation and owner acceptance.

## Verification

- Plan committed before source work (`9be4251`). Parser retirement committed as
  `ff93c94` after 58 focused checks and 74 catalog/admission/pipeline checks
  (one skip), raw exits 0. OFX SGML/XML, QFX and Fidelity CSV extraction
  fingerprints remain exact. A frozen admitted CSV remains reconstructable,
  inspectable and auditable with decoder entry points disabled.
- Independent financial review identified nested as-of date handling, currency
  qualifiers, mutable binding dependence in historical proofs, and original
  navigation pointing to the fact rather than TOTAL. All are fixed and bounded
  counterexamples rechecked; 25 independent focused checks pass, raw exit 0.
  Subsequent implementation tests add checking-account isolation and further
  closure protection cases.
- Native-capable offscreen Accounts/closure integration: 16 pass, raw exit 0,
  including 900x700 and 1280x800 QFX activity, exact original handoff, explicit
  closure confirmation and unknown actual date, with unchanged financial rows.
  These are not native screenshot discovery or owner acceptance.
- Authorized readonly SQLite snapshot of the owner's populated format-50 profile
  migrated only in ignored scratch storage. Original-column row/type digests
  match for all 152 pre-existing tables; foreign-key checks and full audit pass.
  Copy/digest 3.257 s; migration including required admission/audit 24.412 s.
  Importing the owner's named QFX into that disposable copy makes activity and
  the dated zero visible and permits an explicitly synthetic unknown-date
  closure. No ordinary observations, drafts, journals, postings or dated values
  are added. Nothing is copied back to the daily profile.
- On that populated copy, combined overview/activity/closure routine reads take
  0.1214 s cold and 0.1093 s warm, 64 SELECT/WITH queries per run, with original
  and definition BLOB reads denied. These samples are headless readers, not full
  native painting latency, and do not claim performance at parser resource limits.
- Broader related financial integration initially passes 187 cases with one
  fixed-query-budget regression: an unnecessary structured query for ordinary
  cash history. The reader now skips incompatible accounts using the owned account
  index. All 32 new core checks plus the original populated query-budget test
  pass (33), raw exit 0. The existing query budget was preserved.

The initial catalog candidate was prepared and verified without activation:
local release 3, 26 definitions, preserving every other installed definition/context
exactly and retiring only Vanguard CSV. Its bounded offline prior-definition
reader adds no runtime compatibility handler. The final committed-source candidate
and actual activation are recorded below.

## Integrated review, refinements and closeout

Core implementation committed as `b986e52`; Accounts UI committed as `455e8ae`.
Related financial regression covers account workspaces/source families, comparison,
daily balances, evidence authority, migrations and structured imports. The sole
extra-query regression above is fixed without relaxing the existing budget.

Fresh stock-client Windows discovery used a new entirely fictional profile,
locked `pythonw`, isolated profile/app/machine settings, catalog, trust, OS data
directories and null keyring. Without implementation guidance, the reviewer
imported QFX into the existing fictional account, found its activity/value evidence,
inspected the original through Documents, cancelled and reopened closure, saved
Unknown actual date and verified retained history. It correctly distinguished
investment evidence, observed zero, unknown books and incomplete coverage.

The fresh attempt exposed an actual navigation failure that mocked handoff tests
missed: the profile service's finite scalar/location boundary did not allow
`StructuredSpan`. Add only that frozen locator; full structured evidence remains
restricted to explicit inspection operations. Investment original links now select
a unique record-local TOTAL, transfer action, units or trade-date field, avoiding
shared account metadata. Ambiguous/missing useful fields fall back to whole-document
inspection. Independent review caught invalid duplicate fields omitted from this
uniqueness check; raw source-name projection now includes those fields too.

Native screenshots also exposed collapsed Description columns. Compact Type/Status
labels retain useful description width, and the no-balance-movement qualification
appears first in selected details. Overview now says Latest observed balance/value,
distinguishes statement coverage from the QFX date, and names pending transaction
reviews separately from investment evidence. Empty-state and unsupported-format
copy now include OFX/QFX. Raw original XML remains literal and horizontally
scrollable; no speculative pretty-printing changes source offsets.

These fixes are committed as `67fd9f4`. Verification after the service/navigation
changes: 138 affected service/original/workspace/structured/closure/migration checks
pass, raw exit 0; 27 focused reader/viewer checks pass after the malformed-duplicate
refinement, raw exit 0. Counts overlap. The final combined native Windows run
passes **17 tests**, raw exit 0, including actual actor-to-manager-to-viewer
navigation at 900x700 and 1280x800. It selects exact OUT and 0.00 source text,
opens directly without a chooser/error, preserves cancellation and closes native
resources normally. Windows native pytest emits diagnostic `0x8001010d` during
the initial inventory event wait, continues all checks and exits 0; it is recorded
rather than suppressed. The stock pythonw discovery/recheck stderr is empty.

Independent integrity rechecks the narrow location boundary, exact source-field
selection, invalid duplicates and whole-document fallback, with no remaining
actionable finding. Independent static review of the final native renderings
resolves the compact-layout and qualification findings at both sizes; long security
IDs may still elide, with full details/original available. No remaining significant
visual finding was reported in that bounded review.

A guided native recheck of the fresh attempt verifies Activity Open original
highlights OUT and Closure Show zero reference highlights 0.00. Saved Unknown-date
closure and reason remain intact; no new decisions were saved. Both stock launches
closed normally with raw process exit 0 and observed window disappearance. This
targeted recheck is separate from the uncoached discovery and owner acceptance.

The final readers also pass on the already migrated/closed populated disposable
copy: 0.1297 s cold and 0.1141 s warm for overview/activity/closure together, 91
SELECT/WITH queries per run, with original/definition BLOB reads denied. This state
includes retained closure-proof/history checks, unlike the earlier open-account
64-query sample. Actual QFX original resolution produces one exact field target
that crosses the ordinary service boundary. These are routine headless measurements,
not full painting/startup timings or resource-limit certification.

## Local catalog activation and owner handoff

After all stock test apps stopped, installed development release 3 selects 26
formats, removing only Vanguard CSV. All other signed definitions/contexts remain
exact. Final catalog SHA-256 is
`fa7cd7b651c914fe547047d434fbb7afdbc002716942bfc3821b99fd606def21`, tied to source
`67fd9f4bfad14de4f6944189c1b7589e3909bc83`. The one-use local signing key was
discarded; only its public key was added to existing public trust. This is local
development activation, not production signing/publication.

Verified exact prior trust, pointer, catalog and signature are retained in local
app-data `catalog-backups/qfx-cutover-8ec7adaa`. An initial activation attempt
refused the retired operation while checking the old pointer and restored the
previous configuration. The offline retirement installer now uses its bounded,
exact prior-definition reader only for that transition, followed by normal strict
runtime admission of the new catalog. Final strict reload and recognition of the
owner's named QFX pass. No runtime compatibility handler remains.

The daily database is confirmed unchanged at format 50. No backup was restored,
no owner account was closed, and no Originals or profile settings were changed.
The owner can restore their pre-CSV backup, open the chosen profile normally
(which applies the registered preserving 50-to-51 migration), and import QFX into
the existing Vanguard account. The later dated zero may support closed status
with Unknown actual date; it does not reconcile the grouped rollover or establish
an earlier zero. Broader investment-account accounting and grouped rollover
postings remain deferred. Other platforms, screen readers and actual owner
acceptance remain untested.

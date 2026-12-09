# QFX evidence and observed-zero account closure

Date: 2026-12-08. Owner selected Vanguard QFX instead of the experimental CSV
importer; broader investment-account accounting remains deferred.
Implementation: planned; source-running client closure requested.
Verification: not performed for this packet.
Independent design: scoped review in progress.
Owner acceptance and live activation: pending, separate from agent verification.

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

Results, measured limits and final activation status will be recorded here.

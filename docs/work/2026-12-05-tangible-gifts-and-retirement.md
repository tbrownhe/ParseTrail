# Tangible gifts given and retirement

Date: 2026-12-05. Branch: `feature/client-financial-insights`. Client only.
Authorization: owner approved Gift given and Discarded / retired after the tangible
lifecycle discussion. Inheritance remains Gift received with an authored reason;
donation remains Gift given. No supporting-document feature or tax calculation.
Implementation: planned. Automated/native verification: pending.
Design: independent preimplementation journey review complete.
Independent integrity and fresh discovery: pending. Owner acceptance: not performed.
Daily-profile mutation/release: outside this task. Normal-app closure pending.

## Scope and financial decisions

- Persist new event kinds `gift_given` and `retirement`, retaining existing `gift`
  for Gift received, plus Sale, Theft and Total loss.
- Each new kind ends ownership for selected tangible assets at their explicit
  individual dates. Remove only supported recorded carrying amounts through
  distinct internal noncash gift-disposition/retirement accounts. No bank receipt,
  insurance, receivable, extra ordinary spending or second purchase-budget expense.
  Existing financing and liabilities remain owed. Unknown complete cost/value stays
  unknown; zero carrying can be a qualified nonposting ownership event.
- Keep purchase/source/valuation history and exact prior journals. Corrections show
  inverse entries and replacement effects; withdrawing an ownership end restores
  eligibility subject to the original holding facts. Stale, duplicate and reverse
  dependency guards, source allocation and receipt capacity stay authoritative.
- Existing Review note holds “Inherited,” “Donated,” recipient and retirement
  context. No recipient entity or separate inheritance/donation workflow/schema.
- Preserving schema46 from45 expands event/purpose constraints. Retain every prior
  value, hash, foreign key, immutable/revision trigger and profile revision. Freeze
  historical migration DDL where a live import would otherwise alter old schemas.
  Prefer a bounded asset-table rebuild over widening general admission exceptions.
  Do not create new accounts during migration or reads; explicit writes own creation.

## Journey and observable criteria

Accounts → Asset history → **Record event...** directly offers Gift received, Sale,
Gift given, Discarded / retired, Theft and Total loss. Tangible assets broadens its
outgoing action to **Record ownership end...**. Preserve selected account scope.

Gift received uses Ownership → Review changes. Gift given and retirement use
Ownership end → Review changes; hide payment/claim/attribution controls and label
proceeds Not applicable. Sale and insured-capable losses retain their appropriate
three steps. Use plain asset-event/ownership-end labels rather than sale/loss
assumptions. Preview/saved feedback names the event and says loans remain unchanged.

Changing to an incompatible kind must retain the old type/draft until the user
explicitly removes incompatible receipts/allocations/claim metadata or confirms
clearing the named details. Cancel preserves all choices; no hidden field silently
disappears from a saved correction. Multiple selected assets retain individual dates.

At 900/1280 widths, long labels/qualifications and primary actions remain readable
and reachable. Test no eligible assets, unknown cost/value, pending inspection,
cancelled clearing, refused/uncertain save, correction and withdrawal. Hidden controls
receive no keyboard focus. A fresh uncoached native reviewer gives one asset away,
retires another, corrects the first date and explains the absence of payment, extra
budget spending and loan payoff. Agent verification is separate from owner acceptance.

## Owned chunks and gates

1. **Core/migration:** ledger owns all core except root-owned `report_export.py` /
   `report_drilldown.py`, headless tests and frozen synthetic45 fixture. Add exact
   kind/purpose behavior to writer, validator, ownership/dependency and reporting
   consumers. Test known/unknown carrying, multiple dates, unchanged cash/debt/budget,
   exact inverse/retry/stale/rollback and protected45 migration/reopen/recovery.
2. **Desktop:** one desktop writer owns GUI and GUI tests. Implement the reviewed
   journey and non-destructive kind switching, with data-only workers and native
   lifetime checks. Root owns integrated contracts/docs and workbook serialization.
3. **Review/closeout:** independent integrity reviews financial/persistence effects;
   UI/UX inspects actual native screens; fresh discovery uses an isolated synthetic
   profile/settings/catalog. Audit final saved state read-only and record raw exits.

Use synthetic/disposable profiles only; no private profile/originals needed. Confirm
normal source app stopped before runtime edits. Commit this plan before implementation
and logical hunks after passing focused tests. Specialists do not recurse or commit;
one writer per shared file, no reverting others' changes. Update current contracts,
roadmap and only this task's TODO at closeout.

## Result and verification

Pending implementation. Current event/purpose CHECK constraints require a preserving
forward migration; existing negative-ownership paths mostly generalize to new kinds,
but request validation, purpose selection, reverse-dependency filters, history/export
qualification and editor type switching need explicit updates.

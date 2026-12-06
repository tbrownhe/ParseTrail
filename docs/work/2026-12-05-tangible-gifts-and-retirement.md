# Tangible gifts given and retirement

Date: 2026-12-05. Branch: `feature/client-financial-insights`. Client only.
Authorization: owner approved Gift given and Discarded / retired after the tangible
lifecycle discussion. Inheritance remains Gift received with an authored reason;
donation remains Gift given. No supporting-document feature or tax calculation.
Implementation: active. Automated/native verification: focused checks underway.
Design: independent preimplementation journey review complete.
Independent integrity and fresh discovery: pending. Owner acceptance: not performed.
Daily-profile mutation/release: outside this task. Normal-app closure confirmed.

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

Implemented new kind/purpose request validation, exact writer/validator paths,
reverse-dependency filters, ownership/history/export qualification and explicit
non-destructive editor switching. Inherited/donation/recipient context uses notes.

Schema46 rebuilds the seven referenced asset tables under FK=ON without broad runner
exceptions; the AssetEvents header remains untouched. Original43 DDL is frozen so
the historical migration cannot import expanded current constraints. Independent
migration probes verify real45 fingerprint, exact protected rows/revisions/account
count, foreign keys, audit/reopen/backup, byte-identical final-failure rollback and
actual cancellation during the first DROP TABLE. No migration finding.

Root public-service export/report selection passed 12 in 3.99 s: both new kinds remove
401 minor units carrying rather than 100,000 independent estimate, leave the original
401 purchase budget usage unchanged, create no ordinary expense/receipt and export
claim applicability correctly. Serialization uses a frozen snapshot after profile
closure; authored formula-like event names remain literal strings.

### Integrated review and focused verification

Core implementation: 118 focused checks passed in 39.06 s across new noncash cases,
schema/current events/acquisitions/reporting/export, uncertain outcomes and existing
read performance. Migration/valuation/claim/source-save selection passed 83 in 31.93 s.
Independent integrity selection passed 57 in 15.63 s, plus 4 selected switching/
performance checks in 4.67 s. Verified financed assets retain exact cash, debt,
clearing and budget; acquisition withdrawal remains blocked while a new ownership
end depends on it. Exact correction/withdrawal/retry and unknown carrying cases pass.

Native Windows combined GUI suite passed 41 in 37.23 s, raw exit 0. Subsequent native
13 checked long-name details/tooltips; native 35 checked shared preview additions.
Visual review found complete-cost qualification clipped in the confirmation table,
which prompted a persistent fresh-preview warning and full selected-effect detail.
Withdrawal wording explicitly restores holding for outgoing events. Incompatible
switch clearing names receipts/allocations/claim details and defaults to Cancel.
Relevant stale/duplicate/dependency refusals now give next actions with diagnostic
codes retained in tooltips. Uncertain-outcome presentation is separately exercised
by injected `ProfileCommitUncertain`; stale refusal uses a real second writer.

Review also found a material pre-existing qualification mismatch: disposition
`_carrying` treated `recorded` cash acquisition rows as complete asset cost, unlike
acquisition summaries. It now requires explicit `complete` evidence and matching
sum. Exact amounts/journals are unchanged; old immutable saved qualifications stay
admitted unchanged. Eight financing/mixed-coverage scenarios and independent 13
targeted probes verify cash/partial/mixed unknown versus explicit full-financing
complete. Updated frozen export assertions passed 12 in 3.72 s. New migration tests
retain historical schema45 flags/hashes exactly.

The qualification integration batch passed 119, with one unrelated stale funding
test expecting a valuation before its unchanged ownership start. Baseline comparison
confirmed no boundary implementation changed. A test-only correction now asserts no
holding on January 15 and the actual dated January 16 estimate; isolated test and
all 10 funding checks pass. No runtime widening or invented projection expectation.

Final relevant native selection passed 16 in 14.53 s, raw exit 0, after authoritative
cost qualification/refusal copy changes. UI/UX rechecked actual 900/1280 captures and
closed all material findings: both unknown-cost asset names appear beside the exact
review, long labels/details are accessible, correction inverses remain readable,
the six-choice menu is legible and each new kind retains two steps. Windows Qt6.11.2,
Python3.13.15, Segoe UI9pt, 96DPI/100% scaling; ignored evidence under
`scratch/gift-given-retirement-native`, `-final`, `-review` and `-verified`.
The ownership tests assert GUI-thread destruction and controller/service cleanup.

Current schema46 fingerprint:
`7b6ec734d4df742c640ff39e2a33f548ff51c75dbf0194de8065afb1bd148e28`.
Source-save scoped validation remains covered. No private data, live-profile change,
new dependency, general evidence store or release action. Fresh stock-client
discovery and final read-only fixture audit remain pending.

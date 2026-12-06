# Tangible gifts given and retirement

Date: 2026-12-05. Branch: `feature/client-financial-insights`. Client only.
Authorization: owner approved Gift given and Discarded / retired after the tangible
lifecycle discussion. Inheritance remains Gift received with an authored reason;
donation remains Gift given. No supporting-document feature or tax calculation.
Implementation: complete. Automated/native verification: focused checks pass.
Design: independent preimplementation journey review complete.
Independent integrity, native visual recheck, fresh discovery and final audit: pass.
Owner acceptance: not performed.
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
the six-choice menu is legible and each new kind retains two steps. Windows Qt 6.11.2,
Python 3.13.15, Segoe UI 9 pt, 96 DPI/100% scaling; ignored evidence under
`scratch/gift-given-retirement-native`, `-final`, `-review` and `-verified`.
The ownership tests assert GUI-thread destruction and controller/service cleanup.

Current schema46 fingerprint:
`7b6ec734d4df742c640ff39e2a33f548ff51c75dbf0194de8065afb1bd148e28`.
Source-save scoped validation remains covered. No private data, live-profile change,
new dependency, general evidence store or release action.

### Fresh native discovery and final saved-state audit

A fresh acceptance agent used the stock `pythonw.exe -m parsetrail` client through
supported native Computer Use, reading only skill/runtime instructions. No source,
plan, tests or implementation walkthrough and no navigation coaching. The fixture
under ignored `scratch/gift-retirement-usability/3d7724ccd4` explicitly isolates the
profile, every preferences scope, home and ephemeral signed catalog/public trust.

The reviewer initially checked Accounts/Review/Reports menus, then recovered unaided
through Accounts navigation → Asset history → Record event. One later Escape closed
history during a scope change; reopening recovered without assistance.

- Recorded **Vehicle donation**, Gift given, event date May 1, 2025, note **Donated
  to community workshop**. Preview removed $8,000 recorded carrying, qualified
  complete cost unknown and separately displayed the $8,727.06 dated estimate.
  No payment/insurance/extra budget charge and unchanged loans were explicit.
  The supplied $2,000 debt was not quantified by this editor; saved-state audit
  verifies it independently rather than inferring its value from the UI text.
- Reopened and corrected the vehicle row's End ownership to May 2. Preview restored
  the prior holding, reversed the prior $8,000 cost/asset postings on May 1 and
  replaced the ownership end on May 2. Name/note survived save and reopening.
  The event date stayed May 1; individual end date May 2 controls accounting and
  holding. The guide now explicitly distinguishes event defaults from row dates.
- Recorded **Monitor retired**, Discarded / retired, June 1, 2025, note **Broken,
  discarded**. Preview removed $400 carrying, qualified complete cost unknown and
  separately displayed $261.81 estimated value. Only Ownership end → Review changes
  was visible; history showed proceeds Not applicable and no claim/payment step.
- In an unsaved Sale draft for the **Inherited watch**, linked the exact synthetic
  $500 receipt on June 10, 2024. Cancelling the Gift given switch warning retained
  Sale and its receipt. Explicit clear/switch produced an unsaved two-step Gift given
  with date/watch/name retained. Discarding left only the original inherited event
  and note; no extra transaction or ownership event was saved.

Native captures covered saved/reopened events, exact correction effects, dates,
qualifications, linked receipt, cancelled/confirmed clearing and discarded draft;
images remain tool-local. Workspace 1052×732, editor 1002×792. Fonts/focus, Tab, date
entry, dropdown arrows and Escape worked. Title area extended above the workspace
view, but all required fields/review/save/close controls remained reachable; no
task-blocking size finding. Initial AX geometry/index limitation and occasional focus
lag recovered with supported screenshot actions. No unperformed screen-reader,
full keyboard-only or human comprehension acceptance is inferred.

The app closed normally via Alt+F4; final inventory had no ParseTrail window. Collector
raw exit 0 after 418.496 seconds, empty stderr. The primary then opened the fixture
read-only: full audit passed; source, purchase, valuation, account and debt-opening
facts matched original protected digests. Three current events and four retained
revisions are correct. An initial audit-harness assertion assumed presentation
snapshots include superseded revisions; corrected to check three snapshot heads
and four retained SQL revisions, without app/data changes.

Saved-state assertions verify exact $8,000 gift/$400 retirement carrying, no receipts
or claims, unchanged -$8,400 cash and -$2,000 loan, unchanged original purchase-budget
usage, zero new spending in disposition months, and zero current net-worth contribution
from the ended holdings. Ignored `closeout-audit.json` and `process-result.json` retain
local evidence. No private profile or originals were opened or mutated.

Plan commit `fdfd4f7`, core `ad43cf0`, desktop `01e2641`. Focused checks gated logical
hunks; commit hooks pass after formatting-only line-ending normalization. Current
contracts/guide and planning status are updated. Ordinary next profile startup uses
the preserving schema46 upgrade; no reset or copied runtime. Other platforms/scaling,
installed/offline behavior, peak memory and full accessibility remain untested.
Owner acceptance and release are separate; no new per-feature approval gate.

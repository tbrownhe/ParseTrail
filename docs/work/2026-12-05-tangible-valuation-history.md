# Tangible valuation history and explicit corrections

Date: 2026-12-05. Branch: `feature/client-financial-insights`. Client only.
Authorization: owner approved Add / Correct / Withdraw valuation history after a
misdated November 30 observation could not be replaced by moving its date backward.
Implementation: complete.
Automated/native verification: focused core/migration/export and combined native GUI pass.
Design review: independent journey/native inspection and informed recheck pass.
Independent integrity and fresh discovery: pass; final read-only audit passes.
Owner acceptance: not yet performed. Release/live-profile mutation: not included.

## Scope and decisions

Existing `TangibleAssetValues` records and all hashes, journals, purchase/gift proof
and source evidence remain intact. A preserving forward migration from schema44
adds explicit observation correction/withdrawal relationships. No reset, copy of
the daily profile, legacy alias, attachments or general evidence store.

- **Add valuation** records another independent dated observation.
- **Correct selected valuation** replaces its amount, effective date, annual rate
  or note while retaining the original in history. Moving backward or forward in
  date must retire the selected old point, not leave it winning current estimates.
- **Withdraw selected valuation** excludes a mistaken point without a replacement.
- Stable observation identity and immutable revisions distinguish correction time
  from valuation date. Stale selected revisions refuse atomically. History makes
  active, corrected, withdrawn and provenance restrictions discoverable.
- Routine projections use the latest eligible active observation on or before the
  requested date, then its explicit signed annual rate. No future observation is
  used to fill earlier unknowns. Corrections update affected historical estimates;
  no journals, acquisition cost or ownership cutoff changes. Superseded/withdrawn
  gift-origin points and purchase-return review qualifications remain authoritative.
- Show observations beyond the current as-of date and for disposed assets in the
  management history; that discoverability does not include them in net worth.
- Observed annualized change between two distinct active positive observations can
  be shown as a labeled comparison, never silently adopted as projection policy.
  Any application requires an explicit user choice and ordinary saved revision.

The owner confirmed the normal source-running app is closed before runtime edits.
Use synthetic, isolated profiles/catalogs and every preferences scope. Do not read
or mutate the daily profile or originals. Root owns integration/docs/export; ledger
owns all other core/schema/headless tests; desktop owns GUI and GUI tests; UI/UX
reviews journey and implemented screens; integrity independently reviews material
financial/persistence changes. Specialists do not recurse or commit.

## Cohesive chunks and gates

1. **Preserving observation history:** additive schema45, immutable correction/
   withdrawal assertions, typed snapshot and atomic guarded mutations. Update all
   valuation consumers, admission/audit, command registry, frozen export and source/
   purchase/gift dependencies together. Test backward-date correction, multiple
   observations, same-date rules, withdrawal, stale refusal, old44 preservation,
   rollback, reopen/backup and unchanged journals/ownership/unknown qualifications.
2. **Explicit desktop journey:** selected-asset history with readable dates,
   values, rates, notes/status and clear separate actions. Distinguish add/correct
   drafts, preview affected old/new values, confirm withdrawal and preserve choices
   on refusal. Discover old future-dated values even after disposal. Worker-owned
   SQL, generation/revision checks, explicit selection and lifetime cleanup.
3. **Integrated verification and closeout:** actual native 900/1280 layouts, long/
   empty histories, unknown rates, correction/withdrawal/cancel/reopen and repeated
   close with pending work. Independent integrity plus fresh uncoached screenshot
   discovery on a synthetic misdated bicycle. Audit final saved fixture read-only;
   record raw process exits. Update current contracts, roadmap and selected TODO.

Commit this document plan before runtime edits, then logical hunks gated by focused
checks. Record actual platform and owner/release limits separately.

## Result and verification

Existing bug confirmed from `TangibleAssets._edit_saved_value`
loading an old point without a correction identity, then `origination.set_value`
inserting another dated point; latest-effective-date selection keeps the erroneous
recent point authoritative. No private data was needed for diagnosis.

Independent design selected an asset-specific history/editor from the existing
Accounts value entry. History includes all effective dates, including future and
disposed observations, with lifecycle separate from date eligibility. Add is blank;
Correct names the exact point; Withdraw has a reason/preview. The confirmation shows
old/new fields and the actual resulting as-of winner, rather than promising that an
earlier correction overrides another later independent point. Dirty drafts require
Keep editing/Discard, inactive rows stay inspectable, and stale targets require a
new preview. Existing optional initial estimates stay in asset creation.

Ledger design retains original eight-field raw history for immutable receipt proof.
One normalized action table supplies stable root identity and append-only chains
without backfilling legacy roots. Snapshot/preview and guarded Add/Correct/Withdraw
APIs separate write authority from the displayed history; frozen exports carry both
raw facts and typed lifecycle/actions. All valuation consumers share eligible heads.
Independent integrity review runs alongside implementation; meaningful checks and
final native/fresh results will be recorded below.

### Verification checkpoints

- Frozen export and existing report/asset-event export integration: 9 passed in
  2.25 seconds, synthetic profiles, raw exit 0. Exact minor units above 2^53 remain
  text, authored formula-like notes stay literal, old dates/amounts are retained,
  and corrected/active/withdrawn statuses plus actions survive profile closure.
- Independent synthetic probes verify identical same-date separate roots, another
  later observation retaining precedence after correction, stale/concurrent proof
  refusal, exact request retry after withdrawal, cancellation rollback, read-only
  reopen/backup audit and gift-descendant exclusion after both gift withdrawal and
  supersession. Original purchase points, acquisition facts, journals/postings/
  allocations and compact receipt proof remain unchanged; original purchase retry
  still reports already saved after correction. Final review remains pending.
- Review found a presentation qualification gap: frozen valuation rows did not
  expose outstanding purchase-return review beside the affected observation.
  Export now includes an explicit row flag and qualification. A public purchase →
  estimate → return regression plus frozen-history export passed 2 in 1.82 seconds.
  GUI preview likewise retains before/after return-review flags; a backdated point
  does not silently acknowledge a later return.

Populated admitted-profile measurement on Windows: 1 asset/1 point/no source rows
versus 25 assets/2,000 points/5 corrections/2,000 source rows.

| Operation | Small profile | Populated profile | SELECTs |
| --- | ---: | ---: | ---: |
| Fresh history | 1.15 ms | 11.90 ms | 25 |
| Warm separate history command | 0.40 ms | 10.25 ms | 25 |
| Reuse in the same owned snapshot | 0.010 ms | 0.013 ms | 0 |
| Preview | 0.37 ms | 10.60 ms | 29 |
| Confirm | 13.43 ms | 32.62 ms | 45 |

Zero `SourceOriginals` reads or source-object reconstruction. These measure
operations after admission, not cold-disk startup. Read/lineage reuse is
scoped to an owned verified snapshot; writes and rollback invalidate it. Schema45
fingerprint `600b9c7a0430948e324377cb81f573683c8714fb479e508ff477c5b5f9efed5b`;
the frozen44 fixture retains its actual header and known schema fingerprint.

Core final gates: 63 schema/migration checks passed in 20.40 seconds; 10 new
headless history checks and the populated read-cost check pass. Existing targeted
financial regressions passed 57; stale tests asserting an older current schema
were corrected to distinguish historical fingerprints from the current head.
All 14 owned core/test Python files passed Ruff check and format checks. Independent
integrity review found no outstanding financial/persistence issue after the
gift-comparison, purchase-return preview and export qualifications were addressed.

GUI adds `valuation_history.py`, routes the existing tangible manager's selected
assets into it, and keeps optional initial estimates separate in creation. Required
history forms use the shared value form without its optional checkbox. Correction/
withdraw previews show the actual winner and both purchase-return flags. Refused
or uncertain writes retain their exact request for explicit replay; draft edits
stay blocked until replay/reload rather than issuing another Add. Optional comparison
requires two active observations, labels the 365.2425-day convention, bounds display
of extreme rates, and only populates a draft through explicit Use. Offscreen combined
GUI checks passed 56 with raw exit 0; final native and fresh discovery remain pending.

Native combined GUI checks then passed 56 in 33.07 seconds, raw exit 0. Informed
design review inspected real Segoe UI screenshots at 900×700 and 1280×800: date
correction, old/new confirmation and retained history are readable, with reachable
bottom actions and a scrollable body at the smaller size. Review found misleading
selected-asset instructions referring to a now-hidden optional form, a corrected
row inheriting its observation's withdrawal qualification, ambiguous Unknown/
excluded lead text and ungrammatical confirmation verbs. Desktop is resolving these
before the final targeted native recheck and fresh uncoached task.

A final core read-through found a gift-link deduplication edge: an active gift could
reference its corrected point while the original point's historical link wrongly
excluded the same observation root. Exclusions now subtract current gift roots
from historical gift roots before expanding descendants. Both regression cases
reproduced the old defect, then passed; direct withdrawal and supersession still
exclude appropriate descendants. The 55 focused history/gift/acquisition/claim/
event-migration checks passed in 24.50 seconds after the fix; schema/query structure
and the populated measurements are unchanged. Independent warmed-cache probes
within one write transaction verified active reuse, another correction, replacement
and withdrawal; audit and both targeted regressions pass with no remaining finding.

Final native combined GUI checks passed 56 in 33.27 seconds after the core fix.
All visual wording findings were resolved and rechecked. A layout-timing observation
also led to a parent/context-scoped queued editor reveal: Add and Use comparison
now bring fields into view after Qt relayout. The final native history recheck
passed 10 in 6.97 seconds, raw exit 0; informed UI/UX recheck finds no material
remaining design issue. Evidence: ignored `scratch/valuation-history-native-final`
and `scratch/valuation-history-native-recheck`. Windows Qt6.11.2, Segoe UI9pt,
100% scaling. Fresh stock-client discovery and read-only final audit follow below.

### Fresh native discovery and final saved-state audit

A fresh acceptance agent used the stock `pythonw.exe -m parsetrail` client with
only native Computer Use and its skill/runtime instructions. No implementation,
plan, source or test inspection and no navigation coaching. All profile/settings/
home/catalog scopes were explicitly isolated under ignored
`scratch/valuation-history-usability/4d3f114973`.

The reviewer first tried Reports → Estimated net worth, then Accounts → Asset
history, before recovering unaided through Accounts → Value / annual change →
Valuation history. These were two recoverable wrong turns, not coached completion.
The manager's current-as-of Unknown fields alone do not advertise retained points;
its enabled history action and selected-asset instruction provide that route.

- Corrected the disposed bicycle's observation 1 from November 30, 2026 to
  September 9, 2020, retaining $3,000, -10% and the note. Cancelled confirmation
  once; the draft survived. After saving/reopening, the original was Corrected,
  revision 4 Active, with its predecessor and recorded correction audit visible.
  Confirmation explained exact replacement, retained history, other observations
  unchanged, and no journal/cost/ownership effect. Both estimates remained excluded
  from current ownership scope, rather than implying resurrection of the bicycle.
- Added a separate $1,800 observation on September 9, 2024 with a blank rate
  (Unknown), then withdrew only that new observation with the authored reason.
  History simultaneously showed the original Corrected, the new point Withdrawn
  and the earlier corrected point Active. Unchanged asset history still showed the
  September 9, 2025 theft, no claim, $3,000 recorded cost and ended ownership.
- Selected the vehicle's $40,000 September 9, 2021 and $30,000 September 9, 2024
  observations. Comparison showed -9.1418% over 1,096 days and the 365.2425-day
  convention, with -9.14% for a draft. Applying required an unsaved Add draft.
  Close → Keep editing retained it; Discard followed by reopening retained exactly
  the two original observations/rates and unchanged $23,701.06 current estimate.
  No projection policy was silently saved.

No blocking discovery, completion, comprehension or recovery finding. Native CUA
captures covered confirmation, reopened history, withdrawal audit, unchanged theft,
comparison, unsaved rate, Keep editing/discard and unchanged reopened vehicle;
captures remain tool-local. Main window 1052×732, valuation window 1002×772, working
fonts/focus. Date entry, Tab, dropdown arrows, Escape and normal close exercised.
Modal accessibility limitations recovered through supported screenshots/coordinates.
This is agent verification, not owner acceptance or a full accessibility audit.

Normal process shutdown: raw exit 0 after 333.540 seconds; empty stderr. The primary
then opened the synthetic profile read-only. Full audit passed. Every nonvaluation
protected table remained unchanged (apart from the legitimate profile revision),
including source evidence, journals, acquisition and ownership facts. Original three
valuation rows were byte-for-byte preserved. Exactly three valuation actions exist:
Correct, Add, Withdraw. Vehicle observations remain untouched. Saved bicycle date
is September 9, 2020; pre-loss inspection gives 177,158 minor units and its current
net-worth contribution stays zero. Ignored `closeout-audit.json` and
`process-result.json` retain the local evidence.

Implementation commits: plan `382c447`, core `342b6c0`, desktop `356ca31`. Focused tests
gate logical hunks; repository hooks pass after formatting-only metadata/test
normalization. Current contracts, guide and planning status are updated. The daily
profile and originals were never opened or mutated. Its ordinary next startup uses
the preserving schema45 upgrade; no reset/reimport or copied runtime. Other platforms/
high-DPI, installed/offline behavior, full keyboard/accessibility coverage and peak
memory were not established by this task. Owner acceptance and release remain separate.

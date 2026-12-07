# Reconstructed daily account balances and calendar ranges

Date: 2026-12-06. Client only; branch `feature/client-financial-insights`.
Owner approved reconstructed daily balances carried forward through activity/coverage
gaps, together with the Past year selector correction. Source app confirmed closed
before edits. Implementation and agent verification complete. No owner/release
acceptance is inferred.

## Scope and journey

Financial Accounts Overview should lead with a separately named reconstructed daily
balance, its reference and account scope. Observation dots and opening-based reviewed
books retain their existing meanings. Tangible valuation/ownership behavior, Reports
and net-worth totals remain unchanged. This creates no new journal, opening or
automatic reconciliation decision, and requires no profile reset/schema change.

Read-only investigation confirmed the authorized MOHELA account has activity-export
facts without running balances, reviewed opening or dated balance reference. Daily
posting sums already exist; without an absolute reference those sums cannot establish
an absolute loan balance. The detailed MOHELA export can contain principal observations,
but admitting new transaction-level balance families/end-of-day ordering is separate
from these two requested corrections. No original is reparsed for routine charts.

Select account/cutoff, inspect reconstructed result and reference, then inspect exact
daily values/originals. Missing reference gives an actionable Unknown result and
**Record balance reference…**, opening the existing account's Dated values tab. For
principal-only loans, ask for positive remaining principal owed at end of that date,
excluding accrued interest/payoff fees. The form and confirmation explain that the
date's activity is included and recording a dated value does not post money or replace
an opening. Cancel preserves current work; confirmed save refreshes the caller's
account/range. No balance is recorded on the owner's behalf.

## Financial/read contract

- Select the latest eligible reference date through the inclusive inspection cutoff,
  even when outside the visible chart range. Eligible references come from supported
  normalized statement observations, active reviewed dated values and a valid reviewed
  opening. Scope must match the canonical account and consolidated members.
- At that date, active reviewed dated values/valid opening take precedence over raw
  observations for this derived interpretation; reviewed candidates must agree. Without
  reviewed candidates, raw candidates must agree. Latest-date conflict makes the curve
  unavailable; never select by import time, row ID or silently use an older date.
- A raw point previously superseded/withdrawn by review of that exact source hash,
  identity/form, value date and scope is not a fallback anchor. Manual withdrawal does
  not suppress raw source facts. Explicit corrected/reviewed values retain their existing
  eligibility, including corrections across dates; raw points remain comparison evidence.
- References are interpreted at end of day for reconstruction. For anchor date A and
  day D: balance(D) = balance(A) + reviewed non-opening movements through D minus those
  through A. This includes the anchor date's activity exactly once. No linear interpolation
  or additional interest/depreciation forecast is introduced.
- Exclude opening journals AND their retirement/reversal lineage from movement sums.
  Preserve ordinary correction originals/inverses/replacements so current accounting-date
  history is restated exactly. Existing reviewed book fields/authority remain unchanged.
- Carry forward through days without recorded reviewed changes, including coverage gaps.
  Keep pending activity, missing coverage, reference date/origin and source timing
  qualifications visible: this is reconstruction under that assumption, not certification
  of complete bank/servicer history. Principal component is not total debt.
- Backward reconstruction begins at the earliest eligible reference or nonzero net
  reviewed movement. Do not draw an arbitrary flat history back to year 1. When a valid
  opening exists, its cutoff remains the earliest available balance date even when a
  later reference is selected. Future references are
  excluded. Incompatible-scope, withdrawn/corrected heads never establish a current anchor.
- Other dated references remain independent comparison points with exact disagreement
  residuals. Do not splice/re-anchor the line at every observation or create hidden plugs.
  A newer observation/correction may restate derived history; disclose current-restatement
  semantics rather than claiming knowledge-at-the-time history.
- Group selected postings once, retain exact integer prefix totals (SQL overflow fallback
  to Python integers), and evaluate bounded calendar samples without per-day queries or
  a new persisted daily table. Preserve exact extents, movement/anchor/discontinuity days
  or return an explicit limited curve. Caches stay snapshot/revision/scope owned; cooperate
  with cancellation and reject stale account/range completions.

## Calendar range correction

Past year means the same calendar date one year before the inspection cutoff;
Past 3 months/Past 5 years use calendar offsets too. Leap-day subtraction clamps to
the last valid day in the target month. Derive relative starts on initial load,
restoration, cutoff changes and profile switches; an old saved start cannot override
an active relative preset. Preserve Custom dates and All available semantics. The
inclusive inspection cutoff and exclusive query end remain distinct and unchanged.

## Ownership and chunks

The integrator owns this record/contracts, representative read-only/disposable-copy
measurements, integration, commits and closeout. Ledger owns scoped core DTO/read
changes and headless tests; desktop owns GUI/range/reference entry and focused UI
checks after the data interface is agreed. One writer per file, no specialist commits
or recursive delegation. Independent integrity reviews financial behavior; UI/UX
reviews source journey and actual renders; fresh native discovery uses goals only.

1. Commit this agreed scope/design record before runtime edits.
2. Implement exact reconstruction/reference selection and meaningful synthetic tests.
3. Integrate compact financial overview/chart controls, existing reference workflow and
   calendar-range correction; preserve 900×700 and 1280×800 chart visibility.
4. Independently review edge cases, measure populated reads, inspect native interaction
   and fresh missing-reference/disagreement discovery. Resolve material findings.
5. Commit logical verified hunks, update current contracts/status and record actual
   results separately from owner acceptance/platform/release gates.

## Verification plan and data boundaries

Synthetic cases: EOD anchor day, daily no-activity gaps, backward/forward values, leap
dates and restored presets, exact overflow, source/reviewed precedence, same-date
conflicts, duplicate observations not added, future/withdrawn/corrected references,
opening/reversal exclusion, consolidation, current accounting-date corrections,
missing reference, residuals, bounded samples/cancellation and revision invalidation.
GUI checks include cancellation/save return, stale reads, source evidence routes,
principal/natural amount direction and actual native cleanup/raw process exit.

Only synthetic fixtures enter Git. Authorized current profile remains read-only;
mutating/performance experiments use disposable system-temp copies. Isolate every
PreferencesPaths, home/app/machine state, catalog/trust and null keyring. No ordinary
finance upload, live mutation, installed/signing/deployment or reset is authorized.
Windows native evidence does not establish Intel macOS or installed acceptance.

## Results and remaining work

Implemented in the existing account reader/DTOs, overview/chart and dated-value
workflow. No schema, migration, posting or net-worth policy changed. A separately
labelled reconstructed series is default-visible for financial accounts. The existing
opening-based series remains independently available; tangibles retain their own
valuation/ownership presentation. Calendar restoration now blocks control signals
while loading and always derives active relative starts, including same-index presets,
invalid/partial saved state, profile changes and leap dates.

Core verification: 16 focused daily tests; final integrated run of daily/workspace/
supported-family/positions/anchors/source-values suites **166 passed in 66.10 s**.
Independent integrity review and additional synthetic counterexamples confirmed EOD
math, latest-date/reviewed precedence, future exclusion, source-review suppression,
exact overflow, opening/reversal exclusion, consolidation, correction restatement,
unknowns and cache invalidation. A conflicting 601st reference still refuses a curve
when metadata retains only 256 candidates; caps are applied after agreement checks.
Anchor/comparison metadata caps are explicit. No material financial finding remains.

The plotted-step implementation also needed a correction: PyQtGraph's `left` mode
extends the next value into the preceding interval. Both new reconstruction and the
existing reviewed-books curve now use `right` steps. Tests assert actual QPainterPath
vertices hold the previous close until the actual change date. Chart checks: 16 pass,
including exact liability residuals, evidence routes and toggle/legend consistency.
Full qualifications remain in Scope details behind a compact visible summary.

Populated measurement used a read-only SQLite backup into system temp, removed after
the run. A deliberately synthetic principal reference was added only in the copy to
exercise MOHELA's otherwise missing-reference branch. Missing-reference overview:
21.7 ms/12 SELECTs; default combined overview/history: 16.2 ms first, 15.2 ms warm,
20 SELECTs; all available dates: 46.6 ms at budget 1,000 and 63.4 ms at 10,000, both
13 SELECTs. Zero original BLOB reads; default combined peak traced allocation 234 KB.
These are admitted reader/DTO timings, excluding actor/startup/native painting.

GUI focused tests verify cancellation, final confirmation No/Yes, no journal/opening
creation, restored caller/range, stale preset recovery and keyboard navigation. Native
Windows run: **52 passed in 31.66 s, raw exit 0**, at 900×700 and 1280×800. A first native
run found a 3 px narrow-axis overflow; grouping dated-value actions with the other
reference actions removed an unnecessary row without shrinking text/plot or weakening
assertions. Final actual 900×700 reference form supports scroll-to-focus, keyboard
amount/date/reference/reason/review/save and visible Close; final confirmation No
retains the draft. UI/UX inspected final native captures and closed visual criteria.
The known nonterminal Windows COM `0x8001010d` diagnostic remains in the raw test log;
the process continued with normal GC/lifetime assertions and exited 0.

Fresh uncoached stock `pythonw` discovery completed on a fully isolated synthetic
loan profile. The reviewer found the reference action, cancelled a partial draft,
then confirmed the one permitted nonposting principal observation. Keyboard entry,
explicit EOD/principal/no-journal comprehension, backward steps, flat later gaps,
unknown opening-based books, exact latest close and current/leap Past year ranges
were verified. Actual 900×700 screenshots were dimension-checked. The brief supplied
synthetic numeric/calendar expected results, so those checks were directed; task
navigation itself was uncoached and the reviewer read no implementation or plan.

Minor wording finding resolved: the secondary card now says **Latest statement
balance / value** and **No imported statement balance**, distinguishing absent imported
balances from the saved manual reference. Post-wording native workflow: 10 passed in
7.68 s, raw exit 0. The stock process closed normally, raw exit 0, empty stderr. Its
final explicit audit passed; journal/posting/fact/opening/source/account row digests
match baseline and exactly the permitted manual principal reference exists. Initial
fixture launch refused an incorrectly generated public-trust key ID; the synthetic
harness was corrected to the existing public-trust format, without relaxing checks.

Limits: no live balance reference was saved, no live profile/catalog/preferences or
Originals were changed, and no reset/migration is required. Windows native/agent
evidence does not attest human acceptance, another platform/DPI/screen reader,
installed/offline behavior or signing/release. Reports/net worth remain separate
follow-up scope. The completed Accounts workspace work record remains closed.

Verified logical commits: `58f4b77` scope/design before runtime work; `102bbb3` exact
core reconstruction; `6e87ca9` daily chart/step-direction correction; `36c697d`
reference workflow and calendar presets. Applicable focused/native checks and all
pre-commit hooks passed before each implementation hunk. Current guides/contracts
and planning status are updated in the closeout documentation change.

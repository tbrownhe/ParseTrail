# Align reconstructed balances and chart dates

Date: 2026-12-06. Components: desktop account read models and charts.
Authorization: owner-reported OCCU/Citi discrepancies and future chart padding;
owner confirmed the source-running app is closed. No live-profile writes.
Implementation: complete, including saved future inspection cutoff protection.
Automated verification: 215 core integration tests, final 51 daily/source tests
and 51 native UI tests pass; changed-file hooks pass.
Design verification: existing account journey retained; native screenshots independently
inspected at 900x700 / 1280x800 and standalone chart sizes; no significant findings.
Independent review: financial policy, independent 47-test source/daily execution,
separate invariance reproduction and final safeguard code review pass; no remaining
actionable findings.
Owner acceptance: pending.
Release authorization: not applicable; checkout maintenance only.

## Scope and controlling decisions

The former latest-reference-only reconstruction distorts earlier balances when
reviewed activity is incomplete. The owner clarified that categorization must not
gate evidence-based balances: use admitted parsed dates, amounts and applicable
loan components independently of journals. Reconstruct each statement from its
own evidence, comparing overlapping projections rather than summing repeated
statement activity. Keep reviewed books as a separate optional series. Unsupported
source shapes and contradictory evidence remain explicitly qualified or unknown.
No original-document decoding is needed for this routine projection.

Within a first statement, the parsed opening supplies a before-period basis
(derived EOD on the preceding day), with first-day movement applied once. Activity
exports use scoped occurrence identity, latest repeat/distinct decisions and all
supporting-member outsider edges; equal daily totals do not establish duplicates.
Unresolved source identity has its own recovery action, separate from category
review and recording a new balance reference.

Resolve references independently for each date,
retaining same-date reviewed precedence, exact source suppression and scope/sign
rules. Each resolved end-of-day reference governs its following interval. Include
that day's applicable source movements once in the prior projection, then compare that
projection with the new reference. Show any difference as a derived **Balance
reference update**, never a transaction, accounting adjustment or reconciliation
success. Later references must not rewrite earlier intervals.

A conflicting reference date ends known history on the previous day. History stays
unknown until the next resolved reference. Backprojection of the earliest reference
over source history remains available only when that earliest reference resolves;
never cross an earlier conflict or a valid opening lower bound. Preserve source
completeness, coverage and principal-only qualifications. Separate plot segments
at unexplained updates and unknown intervals; retain exact reference/projection
details and provenance. Source-based curves must remain unchanged by category
posting. Explicit source corrections and balance-reference edits can change them.
Existing manual-opening validity remains enforced: an explicit backdated journal
correction that invalidates an opening can remove that absolute reference. This
does not make source movement depend on category selection.

The X viewport must end at the selected inclusive cutoff (bounded by requested
exclusive end), without future padding. All-available starts with available history;
calendar presets retain their existing dates. Verify the actual ViewBox after fit,
render and repeated changes, not only requested query dates.

Root owns chart/presentation tests, contracts and this record. Ledger owns
`core/account_workspace.py` and daily reconstruction tests. Integrity independently
reviews financial behavior. All work uses synthetic profiles or authorized read-only
queries/disposable reference copies. No schema, parser, original BLOB or journal
mutation is required. Private evidence and logs stay outside Git.

## Verification plan

- Synthetic statement-local reconstruction before/after category posting,
  overlapping evidence without double counting, unsupported source qualifications,
  multi-reference alignment, unchanged history after later references,
  same-day precedence, once-only movement, conflicting dates/recovery, opening
  bounds, withdrawal/suppression, exact integers and bounded output.
- Actual plot limits for past-year/all-available/single-day ranges; separated paths
  at handoffs; consistent liability sign for dots and lines.
- Focused account integration/native checks, read-only populated comparison and
  proportionate actual Windows screenshot inspection. Independent financial review.

## Result and remaining work

The chart cutoff correction is committed as `37229c9`, source-backed reconstruction
as `1f515c9`, and integrated presentation/recovery as `38318b2`. The initial date
checks passed; independent review tightened endpoint assertion tolerance and wording
for retained historical segments. No owner-profile mutation or activation occurred.

Read-only aggregate diagnostics found that all 83 selected Citi sections and all
32 selected OCCU sections satisfy their exact printed opening + parsed movement =
closing equation. OCCU includes 32 period-end header-charge rows. The original
discrepancy was reconstruction from incomplete reviewed journals, not a general
source-sign inversion. The future axis was 8% visual padding over long history,
not a future-year data calculation.

The implemented default now reads admitted source facts, with reviewed books kept
separate. Finite source movements include OCCU header interest and supported loan
principal components. Overlapping statement projections agree or become explicitly
unknown; exports retain occurrence identity and saved decisions. Explicit reference
updates break the curve and expose exact differences without posting money. A
source-identity conflict routes to the existing focused repeat review; an identity
resource limit offers source Activity instead of asking users to redo saved reviews.

Independent financial review found and resolved missing initial export backprojection,
out-of-period proxy dates, unsupported export components/scope, partial-period source
opening metadata, export repeat/distinct union including supporting-member outsiders
and statement-retained roots, stale recovery actions and mixed-date support wording.
The final review also found silent anchor truncation and unsafe unsupported-root
metadata. Both are fixed and covered by four additional regressions. Agreement and
conflict checks include every anchor before presentation truncation.

## Verification

Windows x64, locked Python 3.13.15 / Qt 6.11.2 / PyQtGraph 0.14.0. Tests use isolated
profiles, all preference scopes and null keyring. No parser, schema, source evidence,
journal or owner configuration is changed by this read-model correction.

- Core integration: `client/.venv/Scripts/python.exe -B -m pytest` with
  `client/tests/test_account_daily_balances.py`, `test_source_daily_balances.py`,
  `test_account_workspace.py`, `test_account_workspace_source_families.py`,
  `test_account_positions.py`, `test_source_values.py`, `test_account_anchors.py`
  and `test_account_consolidation.py` (all under `client/tests`),
  `-q -p no:cacheprovider`: **215 passed in 95.84 seconds**, raw exit 0.
- Integrated native: the chart, source-balance UI, daily-balance UI and account
  workspace UI modules with `--journey-native --journey-artifacts
  scratch/balance-reference-workspace-native`: **51 passed in 28.87 seconds**,
  raw exit 0 through shutdown. The environment's known Windows COM diagnostic
  was printed without a failing exit. Assertions and GC remain enabled.
- Independent integrity execution: **47 daily/source tests passed**, raw exit 0;
  public-API posting/recategorization invariance and stale-manual-opening exception
  separately reproduced. Principal payments, disbursements and capitalized interest
  use actual fixtures for both MOHELA exports. Exact aggregate source values above
  SQLite's signed integer range remain Python integers.
- Final owned daily/source suite after the last two safeguards: **51 passed in
  25.02 seconds**, raw exit 0. The independent reviewer inspected the final repair
  diff and gave financial integration readiness; those last four regressions were
  author-run rather than independently rerun. No DTO/UI/arithmetic changes followed
  the native run.
- Native screenshot inspection covers an imported, completely uncategorized
  statement: source balance and chart available with pending activity, separate
  unknown reviewed books, aligned dot/curve, readable date axis ending in 2026.
  Separate handoff screenshots show amber markers and broken paths with exact
  differences. These are scripted native inspections, not new uncoached journey
  discovery or owner acceptance; navigation is unchanged.
- Disposable populated copy: **83/83 Citi and 32/32 OCCU closing observations
  align**, at both 1,000 and 10,000 total-point budgets. At the UI budget the
  first/warm reads were Citi 90.02/78.305 ms and OCCU 68.875/69.016 ms; 13 SELECTs,
  zero original-byte reads and zero database changes. Original file size/mtime
  unchanged; disposable backup removed.
- Across 30 financial accounts, first/warm all-history reads had median
  68.389/67.858 ms and p95 116.303/122.907 ms. All overview reads peaked at about
  8.1 MB traced allocation. No original-byte reads. Six long all-date histories
  exceed the existing mandatory-point budget and explicitly require a narrower
  range; this bound is retained rather than drawing an incomplete exact curve.

Other-platform/native installed behavior remains untested. Source completeness,
date proxies, current reference eligibility, graph-work and presentation-point
limits remain explicit. Reduced chart samples are not exact reporting inputs.

## Follow-up: saved future inspection cutoff

The owner supplied a screenshot whose inspection date is actually 2027-12-06,
with a correctly derived Past-year start of 2026-12-06. Read-only selected
presentation metadata confirms those dates, while Python and Qt both report today
as 2026-12-06. A standalone Qt reproduction changes an unfocused date edit from
2026-12-06 to 2027-12-06 with one mouse-wheel tick over its year section. This
identifies a concrete accidental-edit path independent of the repaired plot padding.

Plan: ignore wheel input on the account inspection and chart-start date controls,
letting page scrolling continue; bound historical inspection to today, including
restoration of saved future cutoffs; provide a clearly labelled Today reset. Keep
intentional past cutoffs and Custom ranges, derive relative ranges from the actual
cutoff, and preserve leap-day/year-one safeguards. No accounting data or core
calculation changes. Source editing waits for owner confirmation that the app is
closed. Commit this plan before runtime changes, then run focused range/restore/
wheel/Today tests and proportionate native screenshots against an isolated profile.

Follow-up result: the Accounts date edits ignore wheel events, historical inspection
is capped at today, restored future cutoffs clamp before relative-range derivation,
and Today refreshes the maximum for windows left open overnight. Intentional past
and Custom dates retain their behavior. This changes presentation only; the owner
confirmed the app was closed before editing and its saved settings were not edited
externally. The repaired runtime corrects the cutoff during ordinary startup.

Follow-up verification: 13 focused date/reference tests passed offscreen. The date,
account workspace, source-balance UI and chart modules then passed **54 native
tests in 30.07 seconds**, raw process exit 0. Real window-targeted wheel events
verify focused and unfocused year sections leave dates/presets unchanged while
the containing page still scrolls. Keyboard dates, calendar maximum, Today after
an older retained limit, profile switching, leap-day/year-one bounds and persisted
future-state recovery pass. Native screenshots at 900x700 and 1280x800 show Past
year starting 2025-12-06 and inspection/plot ending 2026-12-06, with Today visible.
No financial/core change or additional core regression run was needed for this
small date-control correction.
Independent acceptance reviewed the follow-up GUI/test diff and both native
screenshots: no significant findings, with the Today action and corrected year
range readable at both sizes. This remains agent verification, not owner acceptance.

Owner acceptance remains the next normal-use check; no new per-feature approval
gate or release claim is added.

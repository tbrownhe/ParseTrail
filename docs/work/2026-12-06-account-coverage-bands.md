# Complete account chart coverage bands

Date: 2026-12-06. Components: selected-account read models and charts.
Authorization: owner requests leading/trailing missing-coverage shading, tangible
ownership boundaries and CSV transaction-span coverage. No live-data writes.
Implementation: complete (`28190dc` core, `5f4116c` presentation).
Automated verification: 115 core checks and 59 native UI checks passed; two targeted
native caption rechecks passed; changed-file lint/hooks passed.
Design verification: native source, CSV and tangible charts independently inspected
at 900/1280 widths; minor caption overlap fixed and rechecked.
Independent financial review: 11 focused tests and separate boundary checks passed;
no remaining actionable findings.
Owner acceptance: pending.
Release authorization: not applicable; checkout development only.

## Scope and decisions

Financial charts shade the complement of imported source ranges within the visible
date range, including before the earliest range and after the latest. Statement
period endpoints are inclusive. Activity-export CSV ranges are inferred solely
from the earliest/latest known transaction dates, including a single-day range;
they do not certify complete or verified statement coverage. Union overlapping or
adjacent ranges before computing gaps. Retain evidence provenance and existing
source-overlap/unknown-boundary information. Do not change loan coverage admission,
reconciliation, balance reconstruction or journals.

Tangible charts shade before first ownership evidence and from the existing
exclusive ownership end onward, for every disposal reason. Before first evidence
means unknown ownership, not proof the user did not own it. Keep established
ownership separate from a valuation-only first-evidence hint; do not change actual
ownership dates, costs, holding estimates or retained valuation/audit dots.
Unknown boundaries must not become invented dates. Existing blue ownership and
grey outside-span shading must not overlap.

Root owns implementation, tests, contracts and this record. Integrity reviews the
financial/evidence semantics independently; acceptance inspects native screenshots.
Use synthetic/disposable profiles, bounded scalar queries and current-extraction/
canonical-account bindings. No schema, parser, original-byte or live-profile changes.

## Observable criteria and verification

- Leading, internal and trailing gaps correctly clipped to requested dates/cutoff;
  printed endpoints unshaded, all-available range not stretched by bands.
- CSV span based on bound activity rows rather than declared export dates; same-day
  CSV, canonical members, overlaps, missing dates and no sources remain explicit.
- Tangible acquisition/value-only evidence, missing ownership boundaries, ended
  ownership and withdrawn/corrected evidence; no zero value or changed accounting.
- Proportionate focused core/chart checks and native screenshots at 900/1280 widths;
  clear legend distinguishes source coverage, inferred activity and ownership.

## Result and remaining work

Financial charts now include outer gaps and compute inferred CSV spans with one
scoped grouped query across current extractions and canonical members. Statement
verification and reconstruction remain unchanged. Tangible bands distinguish first
asset/ownership evidence, unknown ownership and confirmed ownership end, preserving
original blue ownership intervals and all valuation/audit points. A disposed asset's
line ends before the shaded end day; no zero market value is created.

All-available bands use unknown leading boundaries and clip to visible data, avoiding
an invented year-one date or oversized graphics. Inferred activity details explain
their limited basis. Grey means **coverage not established**, not absence of source
activity or a claim of complete history. Ownership-event captions alternate vertical
positions so nearby events remain readable at 900 pixels.

Before editing, read-only process inventory confirmed no running profile client or
ParseTrail window; the preceding owner closure authorization remained in effect.
No external profile/settings edits, schema migration or runtime copying occurred.

## Verification

Windows x64; locked Python 3.13.15, Qt 6.11.2 and PyQtGraph 0.14.0. All tests use
isolated synthetic profiles/preferences/catalogs and normal GC/assertions.

- Core: `client/.venv/Scripts/python.exe -B -m pytest` with the account coverage,
  account workspace, source-family workspace, daily/source balance and account
  position modules, `-q -p no:cacheprovider`: **115 passed in 52.16s**, raw exit 0.
  Tests cover inclusive statement endpoints, leading/trailing/internal gaps,
  overlapping/adjacent unions, single/multiple CSV dates, ignored declared export
  windows, assumed-date refusal, no sources, valuation-only assets and all five
  disposal kinds plus withdrawal. Profile bytes/authoritative fields remain unchanged
  under reads; no journal is created for coverage.
- Native: account charts, source-balance UI, account workspace UI and daily-balance
  UI with `--journey-native --journey-artifacts scratch/account-coverage-native`:
  **59 passed in 31.52s**, raw exit 0 through shutdown. The environment's known COM
  diagnostic printed without a failing exit. Actual source-to-window scenarios show
  the correct 2026 cutoff and source carry continuing through grey regions.
- After separating nearby ownership-event captions: **2 native asset checks passed
  in 1.98s**, raw exit 0, at both sizes. Independent acceptance inspected the revised
  screenshots and closed the minor overlap finding. These are scripted native
  inspections of the existing journey, not new live discovery or owner acceptance.
- Independent integrity: **11 focused coverage tests passed**, plus separate checks
  that authoritative ownership dates override valuation hints, future/post-disposal
  values cannot reopen ownership, and near-maximum dates do not overflow. Review
  found no remaining accounting/evidence issue after precise grey-band wording.
- Authorized disposable populated backup, 30 financial accounts: all-date history
  first/warm median **80.241/79.496 ms**, p95 **138.957/136.739 ms**, at most 15 SELECTs
  and zero original-byte reads. Approximately 8.1 MB peak traced overview allocation.
  The original remained read-only and the disposable copy was removed. The existing
  six mandatory-point-limited long histories remain explicitly limited.

No implementation work remains. Other-platform installed behavior and owner normal
use remain separate checks; no release or owner acceptance is implied.

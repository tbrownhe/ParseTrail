# Reliable EOD charts and visible reference guides

Date: 2026-12-06. Scope: selected-account history/core and chart presentation.
Authorization: owner reports Wells loan coverage bands and missing EOD lines for
Citi AAdvantage, OCCU Checking, US Bank REI and Wells Everyday Checking; requests
visible black zero and green Today guides. Authorized reference profile remains
read-only; disposable copies permitted. Process inventory found no profile client
or native ParseTrail window before edits.
Implementation: complete (`06bb13b` core, `3761f16` desktop presentation).
Automated verification: 126 core checks and 65 native UI checks passed, raw exits 0.
Design verification: six native screenshots at 900/1280 independently pass; no
significant remaining visual finding.
Independent financial review: exact sparse steps independently verified; coverage
and reference-guide semantics reviewed with no remaining actionable findings.
Owner acceptance: pending.
Release authorization: not applicable.

## Scope and implementation decisions

Measure why each named account lacks a curve at current and all-available ranges.
Prefer exact sparse right-step geometry and an adequately tested bounded point
budget over approximate EOD sampling. Preserve every value change, conflict/unknown
interval, segment end and reference update. Do not reconnect across unavailable
data or discard material extrema. Queryable admitted source facts remain the basis;
no categories, original-byte reads or per-day SQL are required.

Investigate Wells loan coverage using actual normalized date facts and the finite
parser contract. Unknown printed period starts must not become invented calendar
months or previous-statement boundaries. Distinguish absence of source coverage
from uncertain period bounds, and label any evidence-derived span explicitly.
Do not change imported evidence, loan/reconciliation verification or source facts.

Keep zero visible in fitted Y bounds and draw a black horizontal reference guide,
without creating a zero balance point. Draw green Today at the actual calendar
date with its label anchored inside the plot. Fitted historical views may extend
to Today to show that guide, but source series and coverage must stop at the
selected cutoff. Identify the extra region as after the inspection cutoff and
not evaluated; never carry balances or shading into it. Manual zoom remains an
intentional user action; Fit chart restores both references.

Root owns GUI, integration, docs and this record. Ledger investigates and then
owns assigned core/test changes after implementation direction is settled.
Integrity independently reviews financial/evidence changes; acceptance reviews
reference-guide semantics and native charts. No schema or live profile writes.

## Verification and remaining work

Reproduce affected accounts with aggregate-only disposable measurements. Verify
exact step paths at scale, absence of fabricated connectors, zero and Today for
positive/negative/zero-only/unknown data, historical cutoff isolation, Wells
date-boundary qualifications and readable native charts at 900/1280 widths.
## Findings and result

All four named accounts had known daily balances. Their all-available curves were
refused solely because the GUI requested 1,000 points: required old mandatory
counts were 1,384 (Citi AAdvantage), 2,472 (OCCU Checking), 1,302 (US Bank REI),
and 1,547 (Wells Everyday Checking). Past-year requests worked. Removing redundant
ordinary previous-day samples and unchanged daily filler preserves exact right-step
geometry. The desktop now requests a bounded 10,000-point snapshot; strict refusal
remains for genuinely excessive essential boundaries.

All 45 Wells loan sections have unknown starts and observed closing dates. Selected
text extraction from two actual originals (activity and explicit-empty examples)
found statement/since-last-statement/due-date context, but no explicit dated period
start or range. Each two-page original was decoded with the existing bounded worker
in memory; no private text, amounts or PDFs were written. This is selected text
inspection, not visual PDF inspection or a parser-upgrade claim.

The chart distinguishes lighter patterned **Recorded statement history; coverage
uncertain** from darker missing/unestablished coverage. Its envelope uses exact
captured activity/closing dates; unknown period starts and internal gaps remain
explicit. Printed known coverage takes precedence. An empty statement contributes
only its dated closing. No monthly boundaries or verified coverage were invented.

Zero and Today are separate reference graphics behind the data. Fit includes zero
and real calendar Today. Historical data/source shading stop at their original
cutoff; later display is labelled not evaluated. Unknown/empty charts explicitly
say there are no plottable values, so the zero reference is not an account value.

## Verification

Windows x64; locked Python 3.13.15, Qt 6.11.2 and PyQtGraph 0.14.0. Synthetic tests
isolate profiles, all preference/catalog scopes and keyring. Normal GC and existing
lifetime assertions remain enabled.

- Core: `client/.venv/Scripts/python.exe -B -m pytest` with exact-step series,
  daily/source balances, coverage bands, account workspace/source families and
  positions modules, `-q -p no:cacheprovider`: **126 passed in 61.89s**, raw exit 0.
- Native: chart, source-balance UI, account-workspace UI and daily-balance UI modules,
  `--journey-native --journey-artifacts scratch/chart-guides-native`: **65 passed in
  35.65s**, raw exit 0 through shutdown. The known Windows COM diagnostic printed
  without a failing exit; no assertions or GC were disabled.
- Independent financial verification: **8 exact-step tests** and **14 coverage
  tests (9.09s)** passed, and a separate
  40-day synthetic every-day comparison verified spikes above 2**53, zero crossings,
  unknown intervals and reference-update breaks. Coverage code review confirms
  original source/verification/ownership facts are unchanged. Coverage checks include
  actual parsed Wells activity/empty examples and known-period precedence.
- Independent native inspection: zero/Today guides, actual parsed synthetic Wells
  pattern, historical not-evaluated context and source-backed account workspace at
  900/1280 widths. All six screenshots pass without significant comprehension or
  layout issues. This is scripted native inspection of the existing journey,
  not owner acceptance or new uncoached discovery.
- Authorized read-only disposable backup: the four curves are nonempty/unlimited
  with 969/2,093/817/1,208 exact daily samples respectively. All **68/113/97/62**
  closing observations align; every old mandatory boundary compares exactly.
  Cold/warm reads are approximately **101–143 ms**, with 14 SELECTs and no original
  byte reads for routine history. Across 27 financial accounts, zero curves or
  snapshots are limited; maximum daily samples 2,093 and total samples 2,206.
- All four Wells loan envelopes exactly match their captured evidence bounds and
  have zero overlapping dark gaps. SourceFacts tuples and SQL change counts are
  unchanged. Original file metadata unchanged, disposable backup removed.

No schema, parser, category, journal or owner-profile configuration change is
required. Other-platform installed behavior and owner normal-use acceptance remain
separate. No implementation work remains within the selected correction.

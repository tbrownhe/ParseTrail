# Complete account chart coverage bands

Date: 2026-12-06. Components: selected-account read models and charts.
Authorization: owner requests leading/trailing missing-coverage shading, tangible
ownership boundaries and CSV transaction-span coverage. No live-data writes.
Implementation: planned; source edits wait for the owner to close the app.
Automated verification: pending.
Design verification: read-only design review complete; actual UI pending.
Independent financial review: pending.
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

Implementation and verification pending.

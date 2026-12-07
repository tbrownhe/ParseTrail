# Reliable EOD charts and visible reference guides

Date: 2026-12-06. Scope: selected-account history/core and chart presentation.
Authorization: owner reports Wells loan coverage bands and missing EOD lines for
Citi AAdvantage, OCCU Checking, US Bank REI and Wells Everyday Checking; requests
visible black zero and green Today guides. Authorized reference profile remains
read-only; disposable copies permitted. Process inventory found no profile client
or native ParseTrail window before edits.
Implementation: investigation/planned.
Automated verification: pending.
Design verification: preliminary read-only review complete; native verification pending.
Independent financial review: preliminary constraints reviewed; implementation pending.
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
Implementation and checks pending.

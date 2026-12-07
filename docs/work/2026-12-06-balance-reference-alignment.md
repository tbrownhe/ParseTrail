# Align reconstructed balances and chart dates

Date: 2026-12-06. Components: desktop account read models and charts.
Authorization: owner-reported OCCU/Citi discrepancies and future chart padding;
owner confirmed the source-running app is closed. No live-profile writes.
Implementation: planned.
Automated verification: pending.
Design verification: existing account journey retained; actual chart inspection pending.
Independent review: financial policy reviewed; integrated implementation pending.
Owner acceptance: pending.
Release authorization: not applicable; checkout maintenance only.

## Scope and controlling decisions

The former latest-reference-only reconstruction distorts earlier balances when
reviewed activity is incomplete. Resolve references independently for each date,
retaining same-date reviewed precedence, exact source suppression and scope/sign
rules. Each resolved end-of-day reference governs its following interval. Include
that day's reviewed movements once in the prior projection, then compare that
projection with the new reference. Show any difference as a derived **Balance
reference update**, never a transaction, accounting adjustment or reconciliation
success. Later references must not rewrite earlier intervals.

A conflicting reference date ends known history on the previous day. History stays
unknown until the next resolved reference. Backprojection of the earliest reference
over reviewed history remains available only when that earliest reference resolves;
never cross an earlier conflict or a valid opening lower bound. Preserve incomplete
review, source coverage and principal-only qualifications. Separate plot segments
at unexplained updates and unknown intervals; retain exact reference/projection
details and provenance. Reference differences can change as review proceeds.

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

- Synthetic multi-reference alignment, unchanged history after later references,
  same-day precedence, once-only movement, conflicting dates/recovery, opening
  bounds, withdrawal/suppression, exact integers and bounded output.
- Actual plot limits for past-year/all-available/single-day ranges; separated paths
  at handoffs; consistent liability sign for dots and lines.
- Focused account integration/native checks, read-only populated comparison and
  proportionate actual Windows screenshot inspection. Independent financial review.

## Result and remaining work

Implementation and verification pending. No owner-profile mutation or activation.

# Next import experience discussion

Date: 2026-11-22. Scope: owner-requested discussion of ten follow-up ideas.
Implementation: Documents mouse-sorting fix complete in `bc8deb4`; broader refinements remain design scope.
Verification: code/installed Qt API and bounded read-only source inspection; nine native Windows Documents tests pass.
Design review: proposed journey below; integrated UI not implemented or inspected.
Independent review: evidence specialist investigated the loan/setup distinction; no implementation acceptance claimed.
Owner acceptance/release: not performed/not authorized.

## Findings and proposed direction

- Worker preparation has an explicit four-slot cap. Host reports 24 logical CPUs.
  Benchmark four/six/eight workers, choose an automatic CPU/RAM budget with a hard
  cap and ordered writes/cancellation preserved; utilization feedback can follow.
- Original PDF is currently a separate dialog. Prefer a resizable original pane
  alongside new-account setup, automatically shown by default with a disable
  preference. Share one viewer component with the optional pop-out. Show the
  selected account section when located evidence provides a page.
- Installed QPdfView supports MultiPage and page spacing; runtime selects
  SinglePage. Continuous mode is feasible with existing search/page controls;
  repeated batch switching, scroll/navigation and native cleanup need verification.
- Business product recognition currently admits only limited exact headings;
  personal Wells supports two products without a comparable printed-title resolver.
  Retain account-level product-heading evidence once and use it for both product
  defaults and editable nicknames. Account creation currently names institution
  plus visible last four digits without the product word, explaining omitted Loan.
- Wells loan identities are already retained in full and matched exactly. Shared
  final digits are a display/nickname problem, not evidence of suffix-based matching.
  A masked distinguishing segment can improve names while full identity remains
  the matching key. Missing full identity should require assignment, not an invented key.
- First-known balance and origination need distinct setup paths. Do not reinterpret
  a zero-activity statement as new borrowing merely because it is imported first.
  Existing manual opening supports principal scope; dated funding evidence could
  support a deliberately extended borrowing review without a duplicate opening or receipt.
- Documents implements typed sorting and filters for all five visible columns,
  but its replacement header had sectionsClickable false. A native mouse probe
  reproduced the indicator staying at Period Descending after a column click.
  Explicitly enabling header clicks fixes mouse sorting. Regression clicks every
  column in both directions, verifies actual row order and selected-source identity,
  and checks refresh retains ordering. All nine Documents tests pass with native
  Windows Qt/software events, raw exit 0; existing keyboard/filter/draft checks pass.

## Owner follow-up decisions

Items 1–6 are agreed design intent. For loan setup, defer accounting date and
posting until dated funding evidence is available; preserve pending setup across
the workflow rather than backdating a journal or requiring a database edit.
Keep the statement's printed balance date separate from an unproven origination
date. A linked bank receipt can supply an evidenced accounting date without
claiming the legal origination date is known. Resolve and post one borrowing
event; do not also create a duplicate opening or cash receipt.

The owner found the existing filters, so new filter controls are not selected.
Item 10 is a confirmed mouse-sorting regression, not merely discoverability.

## Proposed sequence and limits

Prioritize loan setup/identity, then Wells product/name defaults, import/original
integration and continuous viewing, with worker benchmarking alongside. The broader
refinements have agreed design intent; their implementation is not claimed here.
Originals were read-only/in memory; no source text/images or populated trial
profiles were copied or inspected. No new financial facts or journals were
created. The sorting fix changes presentation only. Source
inspection/native agent checks do not establish owner acceptance or another platform.

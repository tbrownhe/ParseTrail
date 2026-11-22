# Import experience refinements

Date: 2026-11-22. Scope: approved follow-up items 1–9, with personal checking and
savings explicitly reaffirmed; item 10 Documents sorting already fixed in `bc8deb4`.
Implementation: complete in `4c4db1a`, `e20e7ef` and `2284512`, starting from `6204a41`.
Verification: integrated financial, source audit and native Windows checks below.
Design review: journey and observable criteria agreed before implementation;
integrated UI inspected and findings corrected.
Independent review: completed; receipt correction finding fixed and rechecked.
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

Items 1–9 are approved for implementation. For loan setup, defer accounting date and
posting until dated funding evidence is available; preserve pending setup across
the workflow rather than backdating a journal or requiring a database edit.
Keep the statement's printed balance date separate from an unproven origination
date. A linked bank receipt can supply an evidenced accounting date without
claiming the legal origination date is known. Resolve and post one borrowing
event; do not also create a duplicate opening or cash receipt.

The owner found the existing filters, so new filter controls are not selected.
Item 10 is a confirmed mouse-sorting regression, not merely discoverability.

## Implementation ownership and criteria

- Primary: integration, preferences, runtime worker budget and benchmarks,
  Documents/review discovery, workspace service adapters and lasting contracts.
- Evidence specialist: located Wells product headings, names and full-identity
  matching, with exact financial parity across the 222 report-selected Wells PDFs.
- Ledger specialist: durable derived pending loan setup, dated equal bank-receipt
  borrowing proof, atomic one-time posting/correction and history validation.
- Desktop specialist: reusable original viewer, continuous PDF mode, automatic
  account-creation pane and funding review. No specialist recursively delegates.
- Design specialist established the journey before implementation; independent
  integrity review and actual integrated UI reinspection follow implementation.

Use one original pane beside account creation, with a default-on preference and
optional pop-out. At 1280×800 the form and PDF should be usable together; at
1050×700 the pane may collapse without hiding the form or bottom actions. Async
loading must preserve nickname focus/drafts, show the current file/account, and
clear old PDF/search state between files. Known-account automatic import opens no
viewer. PDF scrolling crosses page boundaries continuously while page/search/jump
controls remain coherent. Repeated password/failure/cancel/close must release native
objects on the GUI thread in dependency order and exit normally.

Zero-row loan statements must remain discoverable as pending funding in Documents
and Review. Keep the printed balance/as-of date visible, accounting date unknown,
and the next action blue. Never preselect a receipt or infer legal origination.
Only observed/derived dated, equal positive bank receipts qualify; preserve an
existing unmatched transfer or create it once, with atomic borrowing/link posting.
Correction withdraws owned event effects together and preserves prior independent
receipt history. Existing openings, reuse, conflicting dates and ambiguous evidence
must block posting through the headless service.

Profile codec changes from 29 to 30 for the borrowing-proof mode; no migrations or
owner-profile mutation. Source financial evidence and bank receipt identity remain
immutable. A fresh disposable pinned test will be prepared after verification.

Auto chooses an initial CPU/available-memory budget capped at eight; manual 1–8
limits remain available. Ordered review/writes and bounded retained slots are
unchanged. Dynamic utilization feedback remains deferred. Benchmark four/six/eight
on public synthetic statements, reporting timings and exact evidence parity.

Permitted private inputs are only the specifically selected read-only originals
under the authorized SUCCESS directory and the prior ignored audit report. No
populated owner profiles/trials, root environment, raw PDF output or screenshots
are inspected, copied or committed. Synthetic profiles/screenshots are used for UI.

## Verification and findings

- Evidence specialist checked all 222 authorized Wells originals read-only: 177
  bank statements have exact prior/new financial payload parity, including every
  ID, value/sign, date, period, declaration/extractor identity and verification flag;
  only engine/dispositions changed. All 177 retain located product proof (business
  checking 21, business savings 8, joint savings 50, personal checking 62, personal
  savings 36). All 45 loan identities/nicknames checked; original hashes unchanged.
- Same 945-file eight-worker audit: 943 recognized, zero source-review prompts,
  the same two extraction failures. All 945 source hashes and summary/outcome fields
  equal the prior permissive audit. Candidate changes are engine version on 177
  files and informational warnings on 149; all other metadata is unchanged.
  Private ignored report: `scratch/import-audit-20261122-refinements-b97a21.json`.
  Exit 1 reflects the unchanged two source failures, not setup failure.
- Public 24-file/100-row benchmark on Windows 11, Python 3.13.15: preparation
  4/6/8 workers = 2.0980/1.4852/1.1458 seconds; full import =
  4.0332/3.7422/3.7060 seconds. All evidence/bindings exactly equal, one account
  review and zero journals per trial; slots and active decoder calls bounded by
  selected workers. Canonical retained bytes exclude model/decoded-text/RSS.
  Report: `scratch/import-worker-benchmark-20261122-4f63b/benchmark.json`.
  Native memory probe succeeds; Auto chooses eight on this 24-logical-CPU host.
- Root integrated suite: 383 passed, one Windows symlink-permission skip, raw
  exit 0. Covers profile/startup/snapshot, exact funding/origination/resolution,
  openings/consolidation/export/reconciliation, source recognition/import,
  automation eligibility, preferences and bounded preparation. Final discovery
  follow-up separately passes all 17 setup checks and independent recheck.
- Independent integrity review reproduced a receipt-ownership defect: manually
  unlinking then withdrawing a used receipt could leave borrowing active and
  permit income reuse. Normal receipt withdrawal now requires correcting its
  owning borrowing first, and active history independently verifies the receipt
  leg. Whole setup withdrawal handles its own link and owned legs atomically.
  Reviewer passed 87 focused checks, 27 correction checks and final 17-case
  read-model recheck; no unresolved material findings.
- Review/correction remains available when an earlier statement arrives after
  posting. Pending discovery still follows earliest evidence after withdrawal.
  Discovery prefilters definitions and loads each selected Wells source once,
  with no unrelated checking evidence loads in its regression.
- Desktop specialist passed 88 combined native checks (one external Windows
  clipboard assertion excluded), 62 offscreen checks including clipboard, plus
  eight final native cases. An early native failure preceded explicit dialog-host
  cleanup; subsequent combined native sequences exited normally. Root native
  shell/Documents checks passed 21. Final combined root native recheck passed
  102 tests with raw exit 0, one external clipboard assertion deselected; a
  timing-sensitive old assertion was corrected to accept a fully released
  reader as well as an emptied reader, preserving its no-retained-bytes contract.
- Design review inspected public 1050×700 and 1280×800 captures, then positive
  funding preview and history. Corrected compact auto-original wording to say
  “when space allows”, replaced saved-receipt conflict text with “Used by this
  borrowing · receipt counted once”, and removed saved-state selection instructions.
  Final reinspection found no blocking findings. Native shared-reader content was
  separately captured and inspected with readable public two-page PDF text;
  scroll/page-counter/no-jump behavior has interaction checks.

Public screenshot roots: `scratch/public-desktop-refinements-complete-20261122`,
`scratch/import-refine-funding-final-20261122`,
`scratch/public-pdf-readability-20261122`, and root combined native recheck.
Windows Qt 6.11.2/Segoe UI/96-DPI software-test events establish agent verification,
not owner acceptance, uncoached human discovery or another platform's behavior.
Originals stayed read-only/in memory; no owner financial facts/journals were
created and no populated trial was inspected. Production signing, installation,
publication and daily-profile activation are outside this pass.

## Fresh disposable handoff

Prepared `scratch/v2-owner-fresh-20261122-import-experience-48f2a9/` from exact
code `2284512`, profile 30, 330 verified read-only public runtime files and 23
development definitions. The local signing key was discarded. Profile has zero
sources, financial accounts, budgets, journals, transfers, originations, values
and consolidations; only the protected Loan interest category is present.
Defaults are attention-only preview, original pane enabled, Auto workers and
financial automation off. No owner profile or earlier trial was read/updated.

Actual pinned helper Windows startup passed with raw Qt/process exit 0: empty
Documents, import enabled, all six sidebar destinations, expected preferences,
and byte-identical profile before/after. Inspected public empty-workspace capture.
Launcher: `Open-workflow-test.cmd` inside that folder. Reusing it preserves this
new test's future owner imports; after handoff its populated contents are private.
Owner acceptance, native Intel macOS/installed behavior and release authorization
remain separate. Future continuity and general source remediation remain deferred.

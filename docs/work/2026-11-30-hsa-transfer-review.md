# HSA cash-component transfer review

Date: 2026-11-30. Branch: feature/client-financial-insights.
Status: implemented and agent-verified; standalone runtime handoff superseded by
the [sole-client cutover](2026-11-30-sole-client-cutover.md).
Owner acceptance: pending.

## Scope and plan

An HSA cash-activity row cannot currently choose Transfer because ordinary review
and pending-transfer designation restrict it to account-total movements, despite
the transfer source reader already admitting exact HSA cash-component movements.
Enable explicit transfer review for supported cash-component asset evidence at
both statement and profile scopes, through preview, confirmation, history and
the existing matching/unmatched workflows. Preserve the cash-only qualification;
never imply a whole-HSA balance, infer purpose from a contribution description,
invent a payroll/bank counterpart or post an additional expense/income.

Keep asset-purchase eligibility separate and unchanged. Preserve unknowns,
source/date/amount/ownership validation, explicit confirmations, stale and overlap
guards, atomicity and retained history. No schema change, reset or reimport.

Primary owns implementation, synthetic tests, this record and affected contracts.
Ledger investigates the existing source-to-resolution path read-only; integrity
independently reviews the accounting/evidence boundaries. Agents do not delegate,
edit outside assignment or revert others. Verify focused headless designation,
post/match/withdraw/reopen and negative-scope cases, then both actual desktop
review scopes with public synthetic HSA data and native screenshots/process exit.
Commit logical hunks after passing focused checks. Owner profile is not a test
fixture; any authorized preserving runtime update waits for a stopped app.

## Findings and verification

The account nickname/description do not participate in eligibility. Existing
`_transfer_movements` and its exact source validator already admit the finite HSA
cash parser and component-bound asset account. Eight downstream gates restricted
designation to account-total scope: ordinary capability/preflight, pending
inventory/draft/history, selected receipt validation, ordinary eligibility hints
and the resolver's pending-intent filter. The shared `transfer_review_scope`
predicate now accepts account-total assets/liabilities and cash-component assets
only after those existing source checks. Asset purchase/return stays restricted
to account-total scope. No parser, schema or posting-manifest change is needed.

`a96498b` contains the six-core-file fix and seven headless regression cases:
all three synthetic HSA rows (positive, negative, unknown-description), no-money
batch designation, exact retry, withdrawal, literal backup/reopen/full audit,
both-intent matching on different dates, dated clearing, zero expense/income,
withdrawn-match state and one-sided posting/linking without duplicate journals.
Wrong account-total/principal-component bindings remain ineligible. Existing
forged-movement cash-scope/date/amount/description tests still refuse them through
source validation; no scope predicate becomes independent admission authority.

Independent integrity review reports no material findings. A separate public
probe also passes income-to-transfer reversal with exact old entry, receipt retry,
zero new transfer money, zero net income, reopen/audit and designation withdrawal;
source evidence remains unchanged. Ledger investigation confirms lower matched
and unmatched accounting paths already support these movements.

`d13b070` verifies both actual statement and profile review: Transfer is available,
asset purposes remain absent, category disabled for Transfer, Initial Review note,
staging, cancel preserving choices, explicit no-money/cash-only consent and save
to waiting state with no journal/allocation. Native informed screenshot review
of all four selected/confirmation captures finds no clipping/material UX issue;
both confirmations disclose whole-HSA/investments outside scope and separate
matching. This bounded eligibility fix reuses existing journeys; this image
recheck is not another fresh discovery attempt or owner acceptance.

Verification, using only public synthetic/disposable profiles:

- Existing pending/ordinary/HSA focused run: 66 passed, raw exit 0.
- Frozen headless HSA/pending/ordinary/resolution/settlement integration:
  **107 passed**, raw exit **0**, 61.85s;
  `scratch/hsa-transfer-core-integration.log`.
- Native HSA both-scope/pending-review/existing-HSA sequence:
  **22 passed**, raw exit **0**, 24.49s; `scratch/hsa-transfer-native` and `.log`.
  Normal GC/assertions remain; explicit GUI-thread deletion completes both new
  views. Native screenshots use usable Windows fonts at 1280x800.
- Changed-file Ruff and commit hooks pass. No full unrelated GUI suite is rerun.

The owner was asked whether counterpart evidence is bank activity or payroll;
eligibility does not depend on that answer and no counterpart is inferred.
The reviewed fix is concrete and committed. A separate close-window request
protects current unsaved work before runtime installation; no owner data has
been used as a test fixture or changed by these checks.

## Preserving runtime preparation

The primary-only scratch tools `prepare_hsa_transfer_runtime.py` and
`verify_hsa_transfer_runtime.py` stage committed public code and activate only a
new manifest pointer, retaining the strict schema-37 controls unchanged. They
recapture the current database hash/file identity after shutdown rather than
trusting a stale prior manifest digest. Existing reviews, tags, layouts/colors,
Originals, catalog/trust and preferences are preserved. No migration, reset,
database copy or app launch exists in this path; backups contain the previous
manifest and preservation metadata only.

A fully public synthetic replay passes **21/21**, raw exit **0**, including
nondefault styles and tags, pre/postactivation interruptions, running-before-read,
sidecar guards, DB edit/same-byte replacement, settings/control/source changes,
inventory tamper, closed-WAL read-only inspection and postverifier tampering.
Evidence: `scratch/hsa-transfer-runtime-replay.log` and
`scratch/hsa-transfer-runtime-public-glbi4q8u/synthetic-report.json`.
Independent source review and mocked no-data probes clear the tools; both refuse
a running app before any profile input. Reviewed SHA256 prepare:
`f6d570b23de9ec0173371780e4c22747ea96115f29eafb1d918d0e10b013d8f5`;
verify:
`fa16e25da67a65d323cb3b5d04838c9d06a3e0c545e96471e93896ff95069e89`.

The primary's process-only check found the owner app running; it did not read
the owner database. Installation remains pending the current app's shutdown,
protecting unsaved review work. The owner has already been asked to save and
close it. No additional implementation, financial-policy approval or database
reset is required before that runtime-only installation.

The owner's subsequent sole-client direction cancels that standalone copied-runtime
installation. Keep the committed HSA fix in the source selected for the cutover;
no owner profile/runtime changes were performed for this packet. The pending
close-window request no longer selects that obsolete installation action.

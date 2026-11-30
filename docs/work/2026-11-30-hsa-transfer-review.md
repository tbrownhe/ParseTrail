# HSA cash-component transfer review

Date: 2026-11-30. Branch: feature/client-financial-insights.
Status: investigating/implementing. Owner acceptance: pending.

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

Pending. The account nickname/description do not participate in eligibility.

# Complete transfer resolution and later evidence

Date: 2026-12-01. Baseline: `875561a`, schema 38 / Alembic baseline 34.
Authorization: owner confirmed the preserving schema migration works and selected
implementation of the approved transfer strategy; disposable profile copies may
be used for testing. Source-running app was checked and is not running.
Implementation: complete and committed; owner-profile activation awaiting explicit authorization.
Automated verification: populated preservation/scale checks, focused financial gates and 109 combined native cases pass; broad results below.
Design verification: native screenshot critique/rechecks clear; fresh independent static comprehension complete. Interactive discovery blocked by tool app policy.
Independent review: complete; financial, selected-authority, rollback, migration and audit-lifetime findings resolved.
Owner acceptance: prior normalization confirmed; this transfer phase pending.
Release authorization: no publication, signing or deployment. Owner profile stays
read-only during development; preserving activation is a separate final action.

## Scope and decisions

Transfers covers the complete profile, including incomplete historical review.
Every current saved transfer designation remains discoverable, even when neither
side has posted or no counterpart exists. Consider eligible pending-to-pending,
pending-to-posted and posted-to-posted pairs without duplicate source use or
invented balances, fees, dates, ownership or untracked investment interpretations.
Unreviewed alternatives remain explicit manual choices, not automatic transfers.

Prepare compatible matches for **one explicit confirmation**, never unattended
posting. Consider the complete competitor graph before producing suggestions.
Keep date-disabled/manual competitors in ambiguity calculations. Use existing
bounded exact date-scoring policy only for supported observed-date components;
ties and resource-limited components retain all rows for explicit review. Never
break a financial tie using row/hash/import order or description similarity.

Later import, review, binding or matching-preference changes may alter a connected
group's proposal. Keep current saved matches and journals effective until an
explicitly confirmed change. Distinguish automatic proposal origin from manual
protection/pinning. Historical links without independently proven automatic
authority default to protected; free-text reasons cannot grant automatic authority.
Keeping current acknowledges the inspected evidence revision; pinning protects
the explicit choice. A new revision may raise a new challenge.

Replacement confirms a complete compatible group: explicitly selected withdrawn
links, added links, retained links, newly posted source sides and sides left
waiting. Omitting a current link is not withdrawal permission. Rematching posted
sides changes relationships without reversing or reposting their money. Any
needed new source-side posting retains its real date and clearing; internal
transfers and card repayments create no expense. Whole-set failure/cancellation
rolls back; intact retries return the saved result and superseded retries cannot
revive old relationships.

Do not add new currency, split/fee, settlement or investment accounting semantics.
Existing finite specialist workflows remain available for their supported shapes.
No database reset, reference-row transplant, old application fallback, source
evidence replay on routine reads or persisted full planning graphs.

## Journey and observable criteria

One Transfers hub shows all accounts/all statement dates and the matching date
window. Preparation saves nothing. Views distinguish **Proposed** pairs, **Needs
attention** connected groups, **Waiting** individual sides and **Confirmed**
matches. Pending means "Transfer saved · not recorded"; posted unmatched means
"Recorded · awaiting counterpart". New-evidence challenges say that current
matches remain saved. Counts identify pairs/groups/sides and avoid double-counted
money totals.

Users include compatible proposals and review one exact manifest, then confirm
once. The manifest explains match existing records / record one side / record
both sides, plus explicit relationship replacements and waiting remainder.
Cancel retains staged selections. Refresh preserves only explicitly selected
unchanged proposal identities and never silently includes new/hidden members.

Attention detail compares current saved matches and all connected alternatives.
Offer keep current, pin current or prepare a replacement; an alternative is an
explicit staged choice, not an immediate financial mutation. Confirmed rows expose
origin/protection and history. Waiting rows explain missing evidence, date or
source-context blockers. Retain source-original navigation, account/date/amount
qualifications and keyboard inclusion without conflating row focus with consent.

Fresh discovery must find an isolated designation, distinguish proposed from
confirmed, understand the accounting effects of two pending sides, inspect either
original, and retain/replace a challenged group without first withdrawing it.
Inspect 900x672 and 1280x800, long labels/lists, numeric sorting, focus/Space,
empty/loading/blocked/incomplete/stale/failure/cancel/reopen states. Native raw
process completion and normal GC remain required; scripted checks are distinct
from fresh discovery and owner acceptance.

## Cohesive implementation and ownership

1. Primary commits this plan and selection before runtime edits, and captures a
   verified read-only schema-38 SQLite baseline into ignored disposable scratch.
   Primary owns documents, integration, private aggregate profiling and shared
   command wiring unless delegated explicitly.
2. Primary owns a reusable bounded weighted bipartite solver and the narrow
   existing raw-planner extraction, preserving its financial validators/tests.
3. Ledger owns resolution graph/read models, atomic change/decision persistence,
   typed selected receipts, schema 39/migration and exact store/posting/audit
   integration. One writer owns the schema and receipt boundary. Freeze concrete
   DTO/service contracts before desktop integration; no recursive delegation.
4. Desktop owns assigned Transfers widgets and focused UI tests after the
   reviewed journey and service contracts. Financial policy remains headless.
5. Independent integrity reviews closure, authority, pin/acknowledgment history,
   selected effects, stale/retry/replacement/rollback and preserving migration.
   UI designer inspects the implementation; a fresh acceptance agent discovers
   the completed journey using screenshots and synthetic data.

All agents are sharing the checkout: no reverting others, switching branches,
independent commits or unassigned shared-file edits. Private profile data is
permitted only in specifically assigned disposable copies; private contents,
credentials and raw reports stay out of Git and routine logs.

## Schema and verification gates

Forward migrate schema 38 to 39; preserve all old records, journals, receipts,
source uses, UUID and financial revisions during backfill. Add typed append-only
decision/protection/acknowledgment and withdrawal-result relationships, using
integer foreign keys and binary commitments. New exact selected authorization
must independently bind removed/added/retained effects, origin/rule and old link
versions. Preserve historical proof bytes and audit without changing their
interpretation; keep stored receipts proportional to selected effects.

Focused cases: pending/pending and isolated designations; posted/link-only and
loan bundles with distinct dates; equal optima and disabled competitors; source
overlap/canonical account/expected destination/currency boundaries; bounded
fallback and cancellation; later evidence with one/multiple challenged matches;
manual/pin protection and explicit unpin; keep-current evidence acknowledgment;
exact group replacement, failure at each phase, uncertain COMMIT acknowledgment,
stale modal/context, and no superseded retry revival. Assert exact signed money,
dated clearing and unchanged journals for pure relinking.

Verify schema-38 fixtures and an authorized populated disposable copy: complete
old logical-row preservation, foreign keys, independent audit, backup/reopen and
existing review/tag/original/report behavior. Measure first and repeated prepare,
preview, confirmation and refresh; distinguish SQL, decode/construct/solve and
GUI costs. Normal paths read zero archive content/evidence objects/cold specialist
proofs. Recompute whole-graph in a verified revision initially; avoid persisted
incremental graph machinery until measurements justify it. Commit logical hunks
only after their focused checks; complete relevant combined/native checks before
any owner-profile activation action.

## Baseline and solver slice

The source-running application was checked across console/Python launchers and
was not running. The schema-38 named profile was opened read-only, fully audited
and backed up through SQLite into ignored disposable scratch. Every table hash
matched, source file signature stayed unchanged, and no profile/configuration
was mutated. The reference has 4,130 journals and 1,494 designation history rows.

Before changes, preparation after full admission took 1.0131 seconds first /
0.9801 seconds repeated, with 74 top-level SELECTs each. It exposed 1,494 pending
IDs but only 56 items, 25 conflict edges, zero ready pairs and zero waiting sides;
three saved links were retained. Admission was 14.943 seconds. These aggregate
measurements describe the missing-inventory bug, not successful resolution.

The exact Hungarian assignment is now a bounded headless shared helper, with no
financial eligibility rules or hidden cardinality tie-break. Existing raw-transfer
validation remains in its caller. An exhaustive oracle covers every small 3x3
graph, differing-cardinality ties, integer precision, cancellation and retained
resource limits. Ten new pure tests pass; the independent reviewer ran them with
all retained raw-planner cases: 27 passed, raw exit 0. Only optimum-forced edges
may be proposed; the chosen internal optimum witness grants no tie authority.

The frozen service contract extends the existing plan with complete connected
groups, origin/protection decisions, proposed pairs and blocked IDs. New preview
and commit operations carry explicit withdrawals/keeps/pins/unpins plus selected
pairs and effects. Origins remain separate from protection; keep-current
acknowledgment binds a stable component evidence footprint, not its own revision.
The new selected-change receipt uses separate typed tables to preserve all old
format-1/2 proof bytes and readers.

## Integrated slices and review in progress

The first populated disposable migration/flow passes old schema-38 row, UUID and
revision preservation, foreign keys and full reopen/audit. It represents all
1,494 pending designations in 1,820 items and 1,014 groups: 376 straightforward
pairs, 386 total date-based proposals and 381 sides with no counterpart. First /
repeated preparation took 1.2831 / 1.2517 seconds and 86 top-level SELECTs; preview
1.4798 seconds, confirmation of 376 pairs 17.3723 seconds, no-write retry 0.5339
seconds and refresh 1.4376 seconds. Existing journal proofs and category money
stay unchanged; all normal operations deny archive content and cold proof reads.
These are **interim** measurements before final acknowledgment review and commit
profiling, not owner activation or final performance acceptance. The owner profile
remains schema 38 and read-only throughout testing.

The real actor tests pass four cases: selected-set confirmation and exact retry;
lost commit acknowledgment with commit/rollback each forces independent audit
although startup audit was disabled; stale UI consent is refused before writes.
The native desktop slice covers both pending sides, exact dated clearing and no
expense, source return, pin/unpin/history and reopening. Initial agent screenshot
critique found clipped current-match rows, stale conflict messages, incorrect
alternative counts, missing waiting reasons, overclaimed date wording and raw
proof metadata in normal notes. The desktop owner is correcting these and
regenerating screenshots; fresh discovery remains separate and pending.

Independent review found an acknowledgment record could disagree with its
selected evidence scope while retaining a locally consistent checksum. The
final design therefore binds a distinct phase-neutral candidate-evidence
commitment in selected authorization, preserving exact source/account/money/date
and authored transfer-purpose changes. Explicit Keep binds the full selected
group evidence; incidental retained choices cannot claim an unselected Keep.
Final completed-code review and deterministic consistency checks remain pending;
interim test passes do not close this finding. Prior separately confirmed unpin
is required before **new hub batch** replacement of a protected choice; existing
explicit individual/manual specialist correction semantics retain their own guards.

## Completed implementation and final verification

Kernel/schema/API commit `2a80a22` provides the complete inventory/graph, typed
origin/protection/decision history and atomic selected changes. Audit optimization
`5c43671` and integrated desktop `2c5a66e` are separate test-gated commits. Plan
commit `f9d1c36` preceded runtime changes. Schema 39's frozen fingerprint is
`39e64a1404f59ec6421b892a7617f42077a26a7a68ed8611faf631c45fb506b9`;
the 34/35/36/37/38 fingerprints and old receipt semantics remain unchanged.
Revision 0038 now inventories only tables created by its own DDL when installing
triggers, so later head tables cannot break earlier forward-chain migration.

Final private disposable validation preserves every original schema-38 logical
row, UUID and revision, and passes foreign keys, full audit and reopen. All
1,494 pending IDs are represented; counts remain 1,820 items / 1,014 groups /
376 straightforward pairs / 386 proposed pairs / 381 missing-counterpart sides.
First/warm preparation measured 1.3123 / 1.2717 seconds with 85 top-level SELECTs;
preview 1.5108 seconds, confirmation of 376 pairs 4.3589 seconds, exact no-write
retry 0.7185 seconds and refresh 1.4198 seconds. Old journals and category money
stay exactly unchanged. Normal operations deny archive content and cold proof
reads. No real transfer was matched or posted; these mutations used copies only.

Profiling isolated 752 per-leg full consumption-map reads as the initial save
cost: approximately 10.1 seconds of 15.9 profiled seconds. Whole-set validation
against one owned snapshot plus the guarded prepared-leg-set writer removes
that repetition; fresh final history/consumption and exact write-count checks
remain. The saved-set regression independently bounds inventory reads at scale.

A new borrowed receipt-audit reader initially lacked its source-operation scope:
1,479 complete transaction inventory rebuilds made a profiled full audit 104.5
seconds. Scoping that reader to the same pinned connection/read snapshot reduces
the profile to 27.347 seconds without omitting any check. Normal unprofiled full
reopen/audit after all 376 saves takes 15.6826 seconds. A many-source regression
bounds actual inventory builds and verifies unchanged bytes and invalidated scope.
Independent success/failure/cancellation probes verify cleanup and connection
usability; all retained source/declaration/evidence audits still run.

Financial verification gates: 209 combined core/schema/receipt/specialist cases;
independent 132-case integration and 63-case prepared-write seam; 17 final kernel
cases including multi-link replacement and scale; four real actor confirmation,
stale-token and uncertain-commit cases; 70 root schema/presentation/solver/actor
checks; 46 independent audit-lifetime/consistency/cancellation checks. All pass
with raw exit 0. Deterministic fixtures verify full-result acknowledgment mismatch
refusal, omitted withdrawal inventory, eleven failed write phases, specialist
shared-support retention, owned-match correction refusal, exact old-row/revision
preservation, precommit rollback and backup/reopen. Partial selected effects do
not infer withdrawal, and rematching leaves existing journals untouched.

The broad selected 83-module run completed with 1,110 passed and one old collected
schema-version assertion (raw exit 1). The assertion was updated during that run;
its complete six-case report module passes against final code. No other failure
was reported. This broad run and the focused correction are separate evidence;
the whole run was not repeated for that one constant or the later scoped-audit
performance-only change. Final native combined tests span workspace, group
review, note rendering, GUI optimization, source adapters and resolution dialogs:
**109 passed in 38.27 seconds, raw exit 0**, with normal GC. Commit hooks pass.

## UI design disposition and discovery limits

All significant screenshot findings were corrected and rechecked: complete current
rows, responsive widths at 900x672/1280x800, cleared corrected-conflict messages,
accurate alternative counts, full waiting reasons, qualified assumed dates, named
pin/unpin/keep effects, clean primary notes with discoverable proof/history, and
context-correct guidance. The fresh reviewer found one inconsistent synthetic
assumed-date fixture; it now correctly lists both new sides and matches the effect
summary. Independent recheck closes that finding. Loan-owned refusals now explain
that correction belongs in Loan setup and retain staged choices. No significant
UX finding remains in inspected states; attention-list density is a minor untested
populated-screen concern. Automated tests verify two separately dated pending
card-payment sides, exact signed source use, interim clearing, zero expense,
explicit pin/unpin history and reopen persistence.

A fresh acceptance agent saw no GUI code/test walkthrough before discovery.
A helper import first selected the offscreen platform; the isolated launcher was
corrected to native Windows. The computer-use inventory then exposed the window,
but explicitly refused control: `product policy blocks this app: python.exe`.
The agent respected this restriction; no renamed executable, alternative control
channel or other policy bypass was used. Owned helper processes were stopped as
resource cleanup, raw exit 1, not successful normal shutdown evidence.

Independent static screenshot comprehension at native sizes identified the
correct proposal/confirmation, waiting/source, group replacement, keep/pin and
separate unpin journeys and their financial meaning. Subsequent history images
clearly show Created/Pin/Unpin and evidence commitments. This is **not observed
interactive task completion or human comprehension**. Fresh hands-on full-window
entry, keyboard traversal, original-document return, large-list behavior, other
scaling/platforms and installed/offline release remain unverified by that reviewer.
Native scripted functional behavior and raw process exits are separate passing
checks. Actual owner acceptance of this transfer phase remains pending.

## Owner data and activation boundary

The named owner profile remained read-only during development; every mutation and
large confirmation described above used a verified disposable SQLite copy.
Private files/amounts/notes/SQL reports remain outside Git and routine logs. Only
synthetic fixtures and aggregate measurements are committed. Owner-profile backup
and preserving schema-39 activation were requested as the final scoped action;
no permission is inferred from elapsed time or these test results. Matching real
transactions always requires the application's explicit selected confirmation.

## Follow-up: Review all latency investigation

Owner feedback: proposed matches look accurate; opening review for all 385 ready
pairs causes a noticeable CPU burst and approximately six seconds of waiting.
This follow-up profiles that action only. The current owner database was opened
read-only for a SQLite backup; all native experiments used disposable copies.
No runtime source, schema, matching policy or owner data was changed, and no
confirmation was accepted.

The populated copy has 1,820 sides, 945 candidate edges, 1,014 connected groups and
exactly 385 ready pairs. Native Windows measurements use Segoe UI 9 at 1280x800;
absolute timings differ from the owner's observation, but the measured hotspot
is consistent across two ordinary runs and two isolated table profiles.

| Stage | First measured click | Repeat click |
| --- | ---: | ---: |
| Rebuild proposed table on GUI thread | 12.113 s | 11.948 s |
| Preview actor execution, including result boundary | 1.375 s | 1.231 s |
| Of actor time: rebuild current matching plan | 1.154 s | 1.005 s |
| Of actor time: construct selected preview | 0.153 s | 0.157 s |
| Construct confirmation dialog | 0.005 s | 0.005 s |
| Show and initially paint dialog | 0.011 s | 0.008 s |
| Total click to visible confirmation | 13.578 s | 13.268 s |

`TransferWorkspace._review_all()` calls `_render_prepared()` although only the
included state changed. That replaces every cell in the existing five-column
table: **1,925 `QTableWidget.setItem` calls**. Isolated cProfile attributes
12.455 of 12.579 seconds, then 11.764 of 11.869 seconds, to these native calls
(over 99% of the table rebuild). The final `resizeRowsToContents()` costs only
0.022–0.023 seconds. Double traversal of the submitted immutable command costs
about 0.06–0.07 seconds in total; it is not the principal delay.

A process-local prototype synchronizes existing check states with signals blocked,
then updates action availability, preserving the same selected pair IDs and the
unchanged authoritative preview path. Isolated assertions verify all 385 boxes
actually change in each direction: excluding takes 0.019 seconds and including
takes 0.010 seconds, including event processing. The complete native journey with
this prototype opens confirmation in **1.470 / 1.314 seconds**, with click handlers
returning in 0.039 / 0.044 seconds. Both runs cancel confirmation, retain the
prepared selection and finish with raw process exit 0; journal counts remain
unchanged. The isolated table profiling process also exits 0 with normal cleanup.

Recommended remediation: update existing inclusion cells in place for Review all
and clearing choices; reserve complete table reconstruction for changed prepared
data or visible membership. Keep stable IDs, sorting, selection, scroll position,
explicit inclusion and the existing preview/confirmation checks. No schema change
is needed. The remaining approximately one-second current-plan recomputation is a
separate, smaller optimization candidate; changing its freshness boundary is not
needed to remove this GUI stall.

Diagnostics remain ignored under `scratch/review-all-profiling/`. An extra combined
GUI/worker cProfile pass timed out before returning a preview and is not counted
as successful evidence; its two preceding unprofiled measurements and the separate
completed table profiles are reported above. A subsequent unprofiled full-journey
prototype completed twice. Read-only source tracing independently confirmed the
call chain and identified other repeated reads/serialization as secondary
hypotheses, without attributing unmeasured costs to them. Deployment of the
prototype is outside this profiling result; the source-running app is unchanged.

### Implemented inclusion update

Owner authorized implementation and confirmed the source-running app was closed.
`TransferWorkspace` now synchronizes existing inclusion cells by stable pair ID,
temporarily suspending sorting and table signals and restoring their previous
states. It preserves the selected row, existing cell objects and scroll position.
Review all and ordinary clearing use this path. Clearing manually staged
alternatives still rebuilds the table because visible membership changes.
Preview submission, current-evidence validation, explicit confirmation and all
financial mutations are unchanged; there is no schema or owner-profile mutation.

The actual implementation, without the process-local prototype, was exercised
twice through the native actor and confirmation journey on another disposable
copy of the same 385-pair baseline. Click-to-dialog is **1.507 / 1.411 seconds**;
the GUI click handler returns in **0.049 / 0.049 seconds**. Preview computation
remains 1.396 / 1.303 seconds. Both confirmations are cancelled, journal counts
remain unchanged and normal process exit is 0. Private diagnostic artifacts stay
ignored under `scratch/review-all-profiling/0e1344caec/`.

Verification: 16 focused offscreen interaction checks pass, followed by **57
combined native workspace, resolution-dialog and GUI-optimization checks in
28.59 seconds, raw exit 0**. New regression cases cover all 385 exact IDs,
Include/Amount descending sorts, stable cell identity, selected row and scroll,
checkbox clearing, explicit read-only preview submission and removal of manual
alternatives. The existing cancellation and changed-evidence checks still pass.
The native 900x672 synthetic screenshot was inspected: selected pale-blue row,
checked inclusion cells, sort indicator, all-385 count and explicit review action
remain readable. Artifacts are under `scratch/review-all-native/`. Ruff and commit
hooks pass. Independent desktop diff review found no concrete issue; additional
mixed/manual checkbox sorting and preblocked/unsorted-state combinations were not
independently exercised. This is a local interaction optimization, with no new
journey or owner-acceptance claim.

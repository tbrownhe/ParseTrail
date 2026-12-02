# Complete transfer resolution and later evidence

Date: 2026-12-01. Baseline: `875561a`, schema 38 / Alembic baseline 34.
Authorization: owner confirmed the preserving schema migration works and selected
implementation of the approved transfer strategy; disposable profile copies may
be used for testing. Source-running app was checked and is not running.
Implementation: planned.
Automated verification: pending.
Design verification: agent journey design reviewed; implemented native inspection
and fresh screenshot discovery pending.
Independent review: financial/provenance/persistence review required.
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

# V2 optimization-rule audit

Date: 2026-11-27. Scope: active V2 desktop runtime and its shared dependencies.
Reviewed baseline: `34c8ca31389dc5dec6b6386fd2f937bd37e48f91`.
Authorization: owner requests a whole-V2 review against the new root optimization
rules. This task identifies findings and recommendations; application fixes,
schema changes, profile resets and runtime activation are outside this audit.
Implementation: audit active; production code unchanged.
Automated verification: targeted synthetic probes planned.
Design verification: code-path review; no new UI implementation selected.
Independent review: specialist review and integrated finding cross-check planned.
Owner acceptance: not requested or attested.
Release authorization: not applicable.

## Scope and method

The controlling criteria are the twelve
[performance and optimization rules](../../AGENTS.md#performance-and-optimization).
Follow the current [single-store](../client-v2-unified-store.md),
[accounting](../client-ledger-contract.md),
[parsing](../client-v2-parsing.md) and
[profile lifecycle](../client-v2-cutover.md) contracts. Required admission, explicit
audits, recovery, selected-evidence inspection and financial mutation checks are
not violations merely because they are expensive.

Inventory V2 entrypoints, named V2 modules and materially used shared modules,
including worker, diagnostic, export and packaging boundaries. Separate active
paths from retained 1.x-only code. Backend/dashboard/website functionality is
outside this client audit unless directly reached by a V2 integration boundary.
Report coverage and dynamic/static limits rather than claiming every path was
benchmarked or that a clean search establishes correctness.

The primary owns scope, lifecycle/command/cache/export review, the integrated
report and all tracked documentation writes. Read-only specialists cover financial
services/read models, ingestion/evidence/workers and desktop interactions. A
scoped inventory explorer establishes the coverage map; specialists do not recurse,
edit production/tests or commit. Independent cross-checking challenges material
findings before final prioritization.

Use public synthetic disposable profiles for operation-count and scaling probes.
Existing frozen-reference authorization remains bounded to the current format-32
baseline; any reference probe is coordinated by the primary, uses a disposable
copy and retains aggregate/redacted output only. Owner profiles, original archives,
credentials, root `.env` and signing material are not discovered or modified.
No GUI input or live-profile performance run is required merely to flag a code
pattern. Classify confirmed reproductions separately from static findings and
unmeasured risks.

Each accepted finding records priority, violated rule(s), active call chain,
precise source locations, user-visible impact, supporting probe or static evidence,
and a concrete correction preserving authority, exact values and provenance.
Group shared root causes while identifying affected consumers. Record benign
exceptions and remaining verification limits. Proposed work is not authorization
to implement or activate it.

## Coverage and findings

Audit in progress.

## Verification and limits

Initial working tree is clean. Review/probes do not modify application source or
the currently pinned development runtime. Final commands, results and coverage
will be recorded here.

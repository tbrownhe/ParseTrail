# Clear coverage, bank links and automatic loan review

Date: 2026-12-03. Component: desktop client. Baseline: `1dd92f0`, schema 41.
Authorization: owner approved the six discussed usability refinements, adding live
unexplained differences in the link editor and a concise older-MOHELA caution.
Implementation: complete; plan committed before runtime edits.
Automated verification: focused/read/financial/native and 117 broader integration
checks pass; populated audit/reopen and owner-file preservation verified below.
Design verification: integrated native review and fresh discovery complete;
identified issues resolved and rechecked with the stated limits.
Independent review: no remaining actionable financial/presentation findings.
Owner acceptance: original feature positively received; these refinements are
ready for owner use, with actual owner acceptance pending.
Release authorization: development and disposable testing only. No daily database
mutation, reset or schema change is planned.

## Scope and controlling decisions

Keep the existing three-step source journey and exact append-only accounting model.
Improve comprehension, candidate discovery, live amount explanation and immediate
review. The normal source-running application was found and the owner confirmed it
closed before runtime editing. Authorized real-data inputs remain read-only;
development writes use synthetic profiles or newly isolated disposable copies.

1. Coverage becomes one account row with selectable search scope, separate
   activity-date and whole-window status, icons plus text, concise count summary
   and expandable intervals/provenance. Statement-period coverage does not imply
   complete capture or reconciliation. Activity-export min/max dates never prove
   statement coverage. Show all eligible accounts so unchecked rows can be restored.
2. Suggested, closest-date and closest-amount orders apply to the entire candidate
   set before paging. Suggested order balances relative magnitude gap and date
   distance, preferring allocatable compatible directions without hiding context
   or penalizing a candidate merely for its existing category. Expose day/amount
   differences; heuristic relevance is not confidence or automatic selection.
3. Replace the 32px candidate textbox with a responsive readable inspector.
   Account, description, source/accounting dates, current classification, full,
   allocated and available amounts and blockers stay understandable at 900x672
   and 1280x800 without hiding the main linking controls.
4. One bank-link editor offers mutually exclusive exact allocation and related-only
   modes, with one presentation per loan/bank pair. Preserve existing notes and
   both persisted dimensions where present. Switching a saved financial relation
   still requires the complete correction preview/confirmation. Separate
   **Record school expense** and secondary **Include another loan activity**.
5. Prefill a clearly labeled suggested amount from the smaller available loan/bank
   capacities. Include every staged relationship, exclude the pair being edited
   and release the replaced review's own amounts in the presentation calculation.
   Show both resulting unexplained remainders live, separately from the difference
   between gross source amounts. Never clamp typed values or infer fees. Invalid,
   excessive and provisional correction-dependent amounts remain explicit;
   authoritative service preflight still owns admissibility.
6. Review immediately displays draft tables and automatically prepares validated
   effects when required reason/consents are complete. Debounce edits, reject stale
   results, preserve drafts and keep confirmation unavailable until current.
   Changing tabs never supplies correction consent or posts money. Put exact
   journals, coverage and supporting provenance in expandable details.

Approved link-editor caution: **Amounts in older MOHELA records may not match your
bank records exactly. Review the supporting evidence; any difference stays
unexplained.** This warns about possible disagreement without asserting a servicer
error or interpreting any difference as a fee, tax or school expense.

No change to the saved review schema, financial algorithms, source consumption,
atomic correction, date permission, original evidence or explicit confirmation.
Current [single-store](../client-unified-store.md#guided-loan-explanations-and-amount-allocations)
and [ledger](../client-ledger-contract.md) boundaries remain controlling.

## Ownership and implementation chunks

- Primary: conversation, integration, new coverage/review display widgets,
  current contracts/this record, populated performance and final verification.
- Ledger specialist: scoped read DTOs, complete-set ranking, typed coverage
  summaries, the snapshot wrapper and focused read/presentation tests.
- Desktop specialist: unified bank-link editor, live cumulative amounts,
  responsive inspector, automatic preview and main widget/test integration.
- UI/UX: interaction criteria and integrated native rechecks, read-only.
- Independent integrity/fresh acceptance: financial/presentation boundaries and
  uncoached discovery, respectively, after integration.

One writer owns each module; specialists do not commit or recurse. Shared DTO/API
contracts are agreed before dependent UI edits. Commit the plan, then gate cohesive
read/display and integrated interaction commits with meaningful focused checks.

## Verification and observable criteria

Use synthetic cases for 17 accounts, overlapping statement periods/gaps, unknown
periods, long labels, global multi-page ranking, opposite-direction/context rows,
and category corrections that remain visible. Verify exact signed dates/money and
no originals/parser decoding or transfer-candidate graph during browsing.

Exercise multiple staged links, larger bank versus lender, editing an existing
pair, unavailable/excessive/invalid amounts, prior full-school/category correction,
related-only versus allocated mode, old combined notes, cancellation and retries.
Review must show drafts before a reason is entered and prepare automatically once
valid; stale preview results cannot authorize confirmation or clear newer drafts.

Inspect actual native windows at both target sizes, full dialogs, status colors
with textual alternatives, focus, saved/unsaved results and ordinary combined
journeys. Record normal GC/lifetime cleanup and raw process exits. Interactive
Windows launches use the existing pythonw interpreter with authorized interactive
execution, explicit isolated settings/catalog/Originals and a disposable profile.
Sandbox-native captures alone do not establish user-visible Computer Use readiness.

Measure populated scope/sort/paging, automatic preflight and save-to-result latency
with bounded data-only work off the GUI thread. Reuse the prior cold/warm baseline
proportionately; fix regressions and verify revision/external-write invalidation.
Fresh acceptance receives only a task goal and permitted data, without code or a
walkthrough. Significant UX findings must be resolved and rechecked.

## Result and remaining work

Read/display gate: 45 focused read/presentation/financial tests pass (18.48 s),
plus three coverage/review view tests. Suggested ordering alone prefers eligible
compatible directions; explicit closest-date/amount modes honor the literal
global metric. Coverage retains unknown source flags and separate selected-scope
saved evidence. Typed hard blockers distinguish protected owners from temporary
date-permission requirements; old embedded-bank owners expose no false capacity.
There is no schema, posting or saved-basis change. Ruff/format checks pass.

Both authorized populated copies expose 17 coverage rows and 296 candidates.
Cold reads are 0.38–0.42 s; warm search-order/page reads are 0.090–0.095 s with
154/155 traced statements, two additional fixed set queries. Original/parser BLOB
reads were denied and none were attempted. No per-candidate query or transfer
candidate graph is introduced. Existing owner files remain untouched.

Independent boundary review identified edited-pair subtraction, protected owner
availability, unused correction consent, overbroad date gating and stale-parent
release issues during UI development. All were fixed and covered by service-backed
regressions; the final independent review has no remaining actionable findings.
It additionally verified correction-key pruning across multiple financial/context
loans, retained related notes, and old income/full-school interpretations unchanged
for evidence-only sets. The date-off loan picker uses typed hard admission and
withdrawal labels correctly distinguish retired associations from historical notes.

The final main/refinement Windows native run passes 26 tests (25.61 s, raw exit 0),
followed by two native sizes for the corrected dirty-scope heading/count (2.86 s,
raw exit 0). Five focused coverage/review-table tests pass (2.02 s). Normal GC and
GUI cleanup assertions remain enabled. The interactive native runs emitted the
previously observed handled Windows COM diagnostic `0x8001010d` while waiting for
initial admission; all tests continued and exited normally. Raw output is retained
under ignored scratch; no suppression or native-lifetime workaround was added.

Independent UI/UX rechecked actual 900x672/1280x800 captures in
`scratch/loan-refinement-native-final/`; the primary inspected the corrected scope
heading/count capture in `scratch/loan-refinement-scope-native/`. Fixed findings include stale live errors,
incomplete inspector metadata, missing bank identity in related-only confirmation,
clipped Current/Proposed text, saved rows labeled as draft, and account checkboxes
locking after one change. Actual images cover live invalid/corrected amounts,
provisional full-school correction, missing-reason draft and automatic preview,
retained notes, saved remainders and 17-account edits. Positive/gapped coverage
semantics have read/view tests; the 17-account native fixture itself shows
missing/unknown states. Broader keyboard/scaling/platform and owner acceptance are
not inferred.

Fresh discovery completed on an isolated exact copy of the owner's current
schema-41 profile, with independent settings/catalog/Originals destinations. The
reviewer received a task goal without source, implementation documents, prior
screenshots or control instructions. It initially tried Loan setup, recovered
independently through Accounts/source review, compared historical activity against
missing coverage and a later activity with covered bank periods, and understood
the capture/reconciliation qualifications. Suggested ordering surfaced a nearby
smaller receipt; date/magnitude hints were understood as relevance, not proof.

The reviewer staged related evidence with an uncertainty note, edited that same
pair into an exact partial allocation while retaining its note, understood both
resulting unexplained amounts and the distinction between full source postings
and a nonposting allocation, then canceled confirmation without losing the draft.
It did not save an unsupported test judgment. It observed existing classifications
but did not exercise their correction consent; direct-school and saved persistence
are covered by the independent/scripted evidence, not this fresh attempt. Window
sizes observed were the normal initial size and a maximized desktop; the separate
native captures cover 900x672/1280x800. Full keyboard/assistive technology and other
platforms remain unverified. This is agent observation/inference, not human
comprehension or actual owner acceptance.

Fresh discovery found moderate scope friction: narrowing all listed accounts to
two required individual exclusions. Added **Select all / Select none**, preserving
explicit draft choices and emitting one scope update per bulk action. Five view
tests pass; two actual service-backed native sizes pass (2.80 s, raw exit 0),
including empty-to-two-account narrowing, search, draft retention and restoring
all accounts. Independent UI/UX reviewed the new captures in
`scratch/loan-refinement-bulk-native/` and closed the finding without crowding
controls. It did not independently interact with those buttons.

The fresh app closed normally through its UI (raw exit 0). Read-only reopen with
full audit verifies every original protected row in the test copy unchanged, no
financial test decisions saved, and the owner's original signature unchanged.
Private evidence resides under `scratch/loan-resolution-usability/`; no raw
financial content is committed. Broader read/service/consumer/source-guidance
integration passes 117 checks (57.72 s). No daily profile writes, schema changes,
migration, runtime copying or production publication occurred.

Logical commits: plan `c7a5d9f`, complete-set reads/display `61c7be1`, integrated
linking/automatic review `ab81a23`; final bulk-scope fix and evidence use their
focused gates above. Commit hooks, changed-file lint/format and local documentation
checks pass. Actual owner acceptance and release remain separate.

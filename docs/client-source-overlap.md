# Cross-source occurrence review

This is the current bounded client occurrence-review contract. It implements the
ledger rule that repeated source evidence must not book one movement twice.
[ROADMAP](../ROADMAP.md#v2-3) owns remaining scope; the
[packet record](work/2026-10-25-v2-source-overlap.md) holds its October 25 plan,
implementation, review and verification.

## Contract and boundaries

The separate [effective-evidence workflow](client-evidence-selection.md) handles
cross-document activity sets and aggregate-to-detail alternatives. It does not
broaden this same-day pair rule or silently change saved repeat aliases. Both
layers must permit a monetary occurrence before new financial consumption.

The current store provides a read-only inventory of activity-row candidates
from different saved sources explicitly bound to the same financial account.
Overlap rule 3 requires the same signed exact amount and the same immutable source
calendar day. Activity/posting date-role differences are permitted
as candidates; source dates and assumed accounting-date candidates stay separate.
Descriptions and source locations remain available for review; matching values
never establish that two occurrences are the same movement. Equal rows within
one source retain separate occurrence identities. Changed amounts/signs, unknown
dates, unbound and otherwise nonmatching rows remain outside this bounded rule.
Period-overlap warnings describe source coverage independently of row review.
The inventory displays up to 2,000 pairs and prioritizes unresolved work so a
refresh exposes later pending candidates. Posting checks inspect the full
candidate index independently of that display limit.
The current desktop baseline is format 34; forward schema evolution uses Alembic.
Pre-baseline development formats are refused before history is decoded. No
earlier-policy relationship validator is introduced. Development uses
fresh synthetic profiles; the structural reset does not read/copy the frozen
reference database or transfer its accounts, preferences or review history.

Normal occurrence checks query relational observations and saved decisions.
Singleton-source account/signed-amount cohorts cannot form cross-source edges
and may be omitted from the normal index; all cross-source cohorts and every
saved decision endpoint remain. Full audit and explicit source detail retain
the complete observation inventory. This pruning changes neither same-day
eligibility nor supporting-member monetary consumption.

Each live repeat group contains at most one occurrence from each source. Two
equal purchases in one source cannot both be folded into one row in another
source. Retained representatives and supporting repeats form one-level groups;
chained aliases and cycles are refused.
Every member must also remain pairwise date-window eligible; proximity cannot
extend through a chain of nearby dates. A root's posting checks include outsider
edges found through every supporting member. Distinct review applies to its
actual row pair only; it never certifies all edges between two groups. Direct
saved repeat edges can be replaced by explicit distinct/pending review. Implicit
within-group pairs cannot clear a different edge. Saved edge navigation uses a
coherent uncapped pair read, even beyond the ordinary inventory display limit.
All current groups and posted-repeat proofs use the same-day predicate. A new
pair cannot silently normalize an existing retained root. Incompatible group
changes require explicit correction of the saved direct relationship first.

An explicit review either establishes distinct occurrences or chooses one
retained row and identifies the other as repeated supporting evidence. Save the
reason and an append-only review history separately from immutable imports and
journals. A stale form must be refused after changes to relevant bindings,
review decisions or allocations. Decisions do not infer categories, accounting
dates, transfers, openings or reconciliation, and do not post any money.
The optimistic form version is separate from durable decision validity: posting
or correcting the retained row must not reactivate a supporting repeat.
Saving any review locks both rows against ordinary reassignment, including after
returning a pair to pending. Assignment dialogs enforce that history lock. An
explicit [reviewed binding correction](work/2026-10-25-v2-binding-corrections.md)
can change or clear assignments after zero active consumption and opening-anchor
checks, retaining prior mappings and invalidating connected repeat decisions
atomically. Transfer suggestion review history is also locked and invalidated
through this workflow; an account change away and back cannot revive it. A fresh
form and reason can append another occurrence decision.

Occurrence review supports explicit multi-pair sets of at most 2,000 decisions.
`preview_source_overlap_batch` binds each pair/decision/retained row, the complete
final graph, common reason, expected revisions, current rule/basis and physical
profile identity. `post_source_overlap_batch` freshly validates under one write
lock before appending any review. Selected direct edges are replaced together in
the shadow graph; shared-row contradictions, chained roots, multiple same-source
members and unsupported implicit-edge edits refuse the whole set. No selection
is silently skipped. A full-set identity in immutable history prevents altered or
superseded requests from being reported as exact saved retries.

Single-pair saves share the same one-operation source verification and atomic
append protocol. Original/evidence/inventory validation still covers all retained
sources, and mutable reviews/groups are checked afresh after the write. Cancellation,
failure or unexpected writes leave no partial decisions. Occurrence decisions
create no journals; posted-repeat monetary repair remains an explicit individual
workflow. Displayed counts distinguish pairs from affected transactions, including
truncated inventories and selected versus all-shown scope.

Unresolved detected candidates block new cash, card and transfer allocations.
Confirmed supporting repeats cannot be allocated independently; the retained
row may be posted after its other candidate conflicts are resolved. Existing
allocations are visible in review. A row with journal history cannot be silently
excluded or reassigned. Two already-posted occurrences remain a visible conflict
until explicit posted-repeat repair retains one supported cash/card category
interpretation and retires the redundant one with an exact dated inverse.
The repair, supporting-repeat decision and immutable proof are saved atomically.
Subsequent pending/distinct/repeat review cannot revive retired money; a new
independent interpretation requires fresh posting review. Historical rows may
support a repeat only with validated complete repair and zero active allocation.
Existing category/date corrections keep their audit trail and remain possible
for already-posted retained rows.

Supported ordinary interpretations can also be explicitly withdrawn with a
reason and optimistic source-review version. Withdrawal retains all evidence and
history, releases active consumption and returns the row to pending. A later
post has a fresh identity. Whole-transfer withdrawal uses its separate event
workflow. Historical binding moves then require the explicit correction workflow
above, with a separate reason, current preview and stale-form protection. See the
[interpretation-repair record](work/2026-10-25-v2-source-interpretation-repair.md).

Conservative allocation and reconciliation reports continue to distinguish
supporting evidence from actual source-row allocations. A duplicate review does
not establish full capture, source arithmetic, complete coverage or a reconciled
balance. No missing movement becomes zero, and no balancing entry is created.

## Implementation packet

The completed [packet record](work/2026-10-25-v2-source-overlap.md) owns file/role
assignments, commands/results, review findings and remaining milestone evidence.
This heading preserves existing links without maintaining a second work log.
The [wider-matching packet](work/2026-10-25-v2-wider-source-matching.md) records
historical rule-2 integration and group/full-index verification. The
[November 25 followup](work/2026-11-24-transaction-review-transfers.md#november-25-owner-followup-usable-bulk-review-and-repeat-decisions)
records the owner-selected same-day policy, atomic multi-pair review and fresh
format-31 reimport. Current reconciliation history uses rule 6 with explicit
matching scopes; earlier development payloads are refused.

## Disposable review scenario

From the repository root, launch a temporary profile with two equal purchases
in one source and a possible supporting copy in another:

```powershell
$env:PYTHONPATH='.;client/src;client'
& .\client\.venv\Scripts\python.exe -m devtools.parser_engine_pilot.review_source_overlap --demo
```

Compare the locations. Retaining the single copy cannot collapse both original
occurrences into one. Different-day routine purchases no longer produce new
default candidates. Equal same-day values still require review rather than establishing
identity or changing accounting dates.
Closing the demo removes its temporary profile. This is an optional reproducible
scenario for the later integrated UX pass, without a per-feature owner gate.

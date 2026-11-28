# Review stability, migration baseline and fresh import workspace

Date: 2026-11-27. Components: V2 desktop, local persistence and native integration.
Authorization: owner adopts current schema 33 as the Alembic baseline, authorizes
fresh-start/recovery verification and ordinary transaction editing at statement
and profile scope, and requests an empty database with installed parsers.
Implementation: complete; empty parser-ready workspace handed off.
Automated verification: focused core/service/native suites and pinned empty launch pass.
Design verification: design review and independent actual screenshot inspection complete;
live uncoached discovery is blocked by the supported automation inventory.
Independent review: R1 and R2 actual implementations and final failure paths pass.
Owner acceptance: not performed; owner will import, configure accounts and categorize.
Release authorization: not granted; no publication, signing or daily-profile replacement.

## Scope and controlling decisions

- Schema 33 becomes the forward Alembic migration baseline. Small schema changes
  preserve existing work through migrations. A difficult restructuring/reset needs
  separate explicit owner authorization; it is never a failure fallback.
- Continue refusing 1.x, pre-33, unknown/newer and malformed profiles. Do not reuse
  the 1.x migration environment or discover a database through settings/environment.
- Existing valid unstamped 33 needs a verified metadata-only baseline adoption;
  read-only access never stamps. Preserve every authored/evidence row, profile ID,
  financial revision, reconciliation input and exact monetary effect.
- Ordinary transaction tasks use coherent selection, staging, preview, confirmation
  and recovery at statement and full-profile scope. Extend bulk review to existing
  ordinary classifications and withdrawal; retain specialized owner routes for
  loan events, linked transfers, splits and other unsupported shapes.
- Custom category renaming remains ID-preserving and becomes easy to discover
  from both review scopes. No speculative category merge, automatic classification,
  automatic checkpoint or persistent-draft feature is selected.
- Use synthetic new profiles for mutations/tests. Owner/reference profiles,
  original archives and existing workspaces remain untouched. The final handoff
  is empty: the owner performs the full reimport and account setup. Copy only the
  verified public parser catalog/trust needed for local import; no reference data,
  accounts, preferences or reviews are transferred.
- Deliver one ordinary usable workspace/launcher. Test isolation stays development
  infrastructure; no disposable-workspace product feature is introduced.

## Cohesive implementation chunks

| Chunk | Outcome / owner | Required verification |
| --- | --- | --- |
| R1 | Ledger: package-local V2 Alembic baseline/runner and strict admission integration, independent of 1.x. | Exact populated-33 adoption; read-only byte stability; malformed/old/newer refusal; transactional stamp/DDL failure; future test revision upgrade/rollback; service/cache readmission; backup/restore. |
| R2 | Ledger: shared atomic ordinary editing kernel and service commands for pending/reviewed classification changes and return-to-review. Existing correction/withdrawal/receipt tables should suffice. | Full-set preflight before DML, exact original/inverse/replacement effects, preserved dates/provenance and source consumption, stale/unsupported whole-set refusal, rollback, exact retries and independent saved-effect validation. |
| R3 | Desktop: shared editing journey at statement/profile scope and discoverable category management, against R2. | Exact selected IDs, mixed pending/reviewed compatibility, keep-each-saved-type category changes, new authored correction reason, dates preserved, hidden staging and cancel/refusal/retry; native sizes/focus and independent visual review. |
| R4 | Desktop: repair outdated first-use integration fixtures and exercise actual startup/catalog/import/recovery. | Real guide consent, installed catalog, first import, cancellation/restart, identical-file retry, review/save/correct, close/reopen and backup/restore, with normal GC, explicit resource disposal and raw process exits. |
| R5 | Integrator: independently reviewed empty import-ready handoff and current contracts. | Zero imported sources/financial accounts/journals/review decisions; required seeded metadata only; correct baseline revision; verified catalog and enabled import controls in actual pinned runtime. No original batch import performed by agents. |

Root owns documentation, scope, integration, commits and the final handoff. Ledger
owns V2 store/schema/migration modules, editing services and core tests. Desktop
owns GUI/adapters and native integration tests. UI design and independent integrity/
acceptance reviews are read-only. Specialists do not recursively delegate or commit.
Serialize shared schema/service contracts; do not revert another writer's work.

## Editing journey and observable criteria

Retain existing statement/profile review entrypoints, filters, grouping and exact
staged set. Add an explicit action: set type/category or return to Needs review.
Reviewed-only category changes can keep each saved type; a selection containing
pending rows requires an explicit compatible type. Incompatible/event-owned rows
block the whole proposed selection with a count and a clear owning-workflow route.

Preserve each saved accounting date by default, including prior card overrides.
Blank bulk input never recomputes an existing date from source evidence. Any
correction/withdrawal needs a newly authored reason; neither Initial Review nor a
saved historical note authorizes it. Type changes are one atomic reviewed action,
not a user-visible intermediate withdrawal/repost chore.

Show saved choice → proposed choice and operation counts in the exact-set preview,
including hidden staged rows, dates, reversals and replacement effects. One
confirmation saves the complete set. Cancel/refusal preserves proposals; confirmed
results identify exactly what saved. Withdrawal reverses only supported owned
ordinary effects, retains history and returns those rows to Needs review.

Category management opens in the relevant context, exposes custom name editing
without an obscure submenu and explains that the stable ID updates the shared
label. Built-in categories retain their fixed-name qualification. Rename/filter/
group/reload must preserve explicit IDs, proposed dates/types/reasons and hidden
staging. Inspect at 900×672 and 1050×700 with keyboard focus and readable fonts.

## Initial diagnosis

The client already depends on Alembic, but `client/migrations/env.py` belongs to
1.x and imports legacy ORM/settings/environment paths. V2 needs an isolated tree.
The current strict V2 table whitelist does not admit a version table.

Existing `JournalCorrections`, retirement/source-interpretation actions and
`PostingRequestReceipts` can represent ordinary bulk edits without a financial
table redesign. The current profile Review accepts only pending proposals, while
statement multi-selection hides saved correction actions. Saved accounting dates
and new correction reasons need explicit handling in the shared kernel.

The older full native journey scripts omit `V2GettingStarted`. Their cancellation
spy also omits the current worker's `service` keyword and fails before reaching
its cancellation event. Repair the fixtures by driving actual consent and passing
the real service; do not suppress guides or replace cancellation with a fake path.
No new application cancellation defect is established by this diagnosis alone.

## Result and verification

The initial policy/design plan is committed as `d2049b4` before implementation.
The independently reviewed R1 migration baseline is committed as `2422aa0`;
R4's verified actual first-use journey coverage is committed as `fe140ec`.
The independently reviewed R2 kernel/adapters are committed as `3fc17e1`.
R3's verified shared journey and lazy statement construction are committed as
`324ca6c` (the source pinned in the final handoff).
Independent migration review requires a frozen baseline fingerprint separate from
future HEAD metadata, exact singleton version-table validation, no financial
revision/digest changes from stamping, transactional SQLAlchemy/Alembic ownership,
mandatory full adoption audit and physical-file/stamp revalidation under lock.
These are implementation gates, not a passing actual-diff review.

R4's first native cancellation/restart/exact-duplicate case passes **1 test** in
3.25 seconds, raw exit 0. It drives actual first-use consent and forwards the real
service to the importer; no production cancellation defect is found in that path.
This is preliminary evidence before integrated migration/editing completion.
Artifacts: `scratch/review-stability-r4/native-cancel-01`.

R4's complete fresh-child native group subsequently passes **5 cases**, all raw
process exits 0, in 21.54 seconds. It drives actual Create/Install formats and
first-import consent, cancel/restart/duplicate, save/correct/report/source recovery,
backup/restore and reopen at 1050/1280 widths. Four import/review journeys assert
normal GC and zero remaining jobs/services; startup records all three native
windows destroyed on the GUI thread. Readable representative captures are
inspected from 52 PNGs. The reopened original viewer is asynchronously Loading
in one frame; original recovery/evidence equality is asserted independently.
An initial new test cleanup double-delete is corrected with explicit ownership;
the full final sequence is clean. Artifacts:
`scratch/review-stability-r4/native-final-01`. This precedes final integrated R1/R2/R3 checks.

R1 implements an isolated package-local baseline/version registry, protected
original-column row digests and explicit SQLAlchemy connection/transaction
ownership. Tests cover true future-head creation and added fields/tables consumed
by the head auditor, source read-only backup restoration into an upgraded new
target, cancellation and replacement-file-safe cleanup. Initial final groups
pass **186 focused checks** before the final creation/lock fixes. Independent
review found that the source read had to close after copying and before waiting
for target migration's global command lock. It also reproduced a creation-error
cleanup deleting a concurrent committed category. Creation now initializes and
verifies a private file before atomic publication at a new path; a published
target is never deleted on a subsequent admission failure. Unexpected changed
private staging data is retained on refusal. The source read closes immediately
after backup, before target upgrade. **50 migration/snapshot checks** pass in
24.28 seconds, including committed-data preservation and a second-connection
exclusive lock proving source release. Independent actual-diff review finds both
issues resolved and independently passes the same **50 checks** in 25.52 seconds,
raw exit 0. No private profiles are accessed by that review.

The new empty-create path performs two full audits, of the private initialized
file and the independently opened published target, with zero original-object
loads. Five tiny synthetic probes measure 434 ms cold and 170 ms warm median;
these are not a populated-profile benchmark. Ordinary stamped admission retains
one optional full audit; baseline adoption always validates its locked source.

R2's shared DTO contract includes explicit headless allowed-purpose capabilities,
preserved saved monetary dates, complete effect/receipt rows and one aggregate
pending/reviewed action. A newly authored reason means explicit fresh input;
identical meaningful historical text is permitted, while the reserved Initial
Review default cannot authorize a saved edit. Turning a category into a pending
transfer reverses on the saved date but retains established source-date/provenance
policy for the new no-money intent; preview must disclose that distinction.

R2 is implemented without a financial schema change. Kernel and affected read/
posting regressions pass **99 checks**; actor/service/read/correction regressions
pass **79 checks**, including seven real actor cases. The actor's source frame
uses identical nondefault admitted preferences in both reads, refuses stale
consent and reconciles committed versus rolled-back lost acknowledgments. A
20-journal unrelated background proves source frames construct only selected
journals. Routine SQLite authorizers deny archive/evidence content and raw
journal payload access.

Independent R2 review passes **44 checks** but finds an obsolete withdrawal retry:
review, withdraw, review again and withdraw again could make the first withdrawal
appear current because both states had empty consumption. The fix compares the
receipt's interpretation-action IDs with selected rows' latest action heads.
The complete-cycle regression verifies refusal without DML/revision changes,
retains historical receipt validity and passes full read-only reopen audit.
The final kernel passes **28 checks**; independent final review passes four
targeted retry/date regressions, raw exit 0, with no remaining material findings.

With 1,200 reviewed rows in the background, selected sets of 1/40/400 produce a
fixed **204 SELECTs** across cold preview, warm preview and save. Only selected
claim/journal objects are constructed: claims 3/120/1,200 and journals 9/360/3,600
across those phases. Final cold previews measure 13/19/55 ms; saves 43/216/1,876 ms.
Restricted blob reads are zero. A separate unchanged public 10,000-row read-only
fixture measures new whole-profile snapshots at 267–295 ms warm (400 ms first
sample), versus 134–156 ms warm for the former pending-only snapshot; its bytes
remain unchanged. Native read-to-paint qualification follows below.

R3's final combined native group passes **57 checks** in 16.84 seconds, raw exit
0: exact ranges, Ctrl/group deselection, projection reuse, hidden staging, both
scope mixed edits/returns, canceled preview, category rename and concurrent
rename refusal/retry. Five real first-use/correction/reopen/backup journeys also
pass in 20.71 seconds, all child exits 0. An old handoff fixture initially hangs
on the legitimate new unapplied-choice Close prompt; the fixture explicitly
clears that choice before asserting silent Close. The production guard remains.
Root actual screenshot inspection finds the profile State misleading while a
new choice is staged; it now says Change staged / not saved or Return to Needs
review. The accepted underlying state/filter authority is unchanged. Refreshed
900/1050 captures: `scratch/review-stability-r3/native-integrated-final-01`.

The existing public native benchmark is adapted to the new shared APIs, retaining
its exact financial assertions and real Qt paint/shutdown checks. A 1,562-row
batch verifies exactly 231,891 minor units: preview through modal paint 526 ms,
confirmation through current-queue paint 1,114 ms. The read/paint and batch
processes exit 0 with normal GC, zero jobs/services and GUI-thread destruction.
Two 10,000-row runs show subsequent single-request reads through paint at
483–525 ms and native group selection at 85–94 ms. Each first forced refresh
takes 2.33–2.37 seconds. A bounded raw-exit-0 diagnostic identifies eager hidden
statement construction: inventory completion calls `_update_controls`, which
opens statement review while the full-profile tab is active. Its compound source
read occupies the shared actor before the requested global refresh. The second
store call belongs to the hidden source frame, not a rejected/canceled global
snapshot. The fix gates construction on the actual statement tab and verifies
that explicit navigation still opens the correct source. **29 focused native
checks** pass in 38.07 seconds, including all five first-use child journeys, raw
exits 0. Final 10,000-row read-to-paint samples are **472/422/463 ms**, each exactly
one snapshot request; filters **53–56 ms**, group selection **82–85 ms**. The
1,562-row batch is rechecked with the exact same financial assertions: **221 ms**
preview and **1,126 ms** confirmation through paint. Both final processes exit 0,
normal GC, zero jobs/services and GUI-thread native destruction. This bounded
three-read/one-batch series is not a new twenty-sample p95 qualification.
The unstamped synthetic template also incurs one-time full baseline adoption
during initial admission. No populated-owner startup measurement is claimed.

A fresh UI reviewer independently inspects actual 900/1050/1280 captures without
reading implementation or control instructions. Scope, selected/staged/hidden
counts, saved versus proposed choices, preserved dates, cancellation, exact-set
confirmation, return-to-review and shared category labels are understandable in
the captures. No material visual blocker is found. Narrow table columns can
truncate state/category text, and the exact-effects preview remains accounting
dense; human comprehension is not established by that inspection.

The public synthetic interactive helper is actually launched and ready at PID
59084. Exactly two supported CUA inventories omit its verified title and report
the installed ParseTrail app as not running; no target/input/live screenshot is
available. The reviewer closes that activity without touching unrelated apps.
Screenshot inspection is not claimed as live uncoached task completion; prior
screenshot knowledge would also qualify any subsequent attempt. The owned helper
then closes gracefully, raw exit 0, native window invalid, normal GC, zero jobs/
services and GUI-thread destruction. Owner acceptance remains separate.

R5 creates `C:\Users\tbrow\Documents\ParseTrail\V2-Review` outside the Git checkout,
with `Open-ParseTrail.cmd`, explicit `profile.db`/catalog/preferences paths and
public source pinned to `324ca6c2f26821db40271527410acfe62b271ab8`. It depends on
the existing locked checkout Python environment; the interpreter/dependencies
are not themselves frozen by the source manifest. No existing launcher or
profile is replaced, no originals are imported, and no DB/accounts/reviews/
preferences are copied. The only runtime override is the declared public
development catalog verification key; no private key is accessed or signature
created. All 23 installed signed definitions match current repository bytes.

Independent read-only handoff review verifies **364 manifest hashes**, **361
exported Git blobs** except that declared public trust asset, the catalog
signature and exact definition bytes, default preferences, schema 33 and the
singleton `v2_0033` marker. Full read-only admission passes without changing DB
bytes. Sources, financial accounts, journals and all review/history tables are
empty. Only normal metadata/institutions and `builtin:loan-interest` exist.
The handoff's initial zero-Accounts assertion is corrected to recognize that
normal catalog-created seed; the same empty DB is retained and completed in place.

The catalog's temporary-directory ACL initially prevents sandbox-principal read
access while owner-principal verification succeeds. Only that new public release
directory receives inherited parent read access; private DB/preferences ACLs are
unchanged. Normal sandbox read now sees both public catalog files. Actual native
launcher smoke uses the authorized owner execution context because the sandbox
cannot write `last-launch.log` outside its workspace; no application failure is
inferred from that sandbox-only write refusal. Native handoff result follows.

The actual pinned `launch.py` opens its real exposed Windows window at 1050×700,
with Segoe UI, 23 verified definitions, both Import buttons enabled and zero
documents. Actual main/window/store module paths all resolve into the pinned
runtime. **364 manifest hashes** match before and after. Sources, financial
accounts, journals, reviews and receipts remain zero; no original is imported.
Raw process exit **0**, normal GC, native window invalid, GUI-thread destruction
and zero jobs/services are verified. Default sandbox catalog verification also
passes after the public ACL adjustment. Artifacts:
`scratch/review-stability-r5/{pinned-empty-smoke.json,pinned-empty-native.png}`.
An initial smoke-wrapper static `QApplication.exec` call is corrected before the
passing run; its raw-exit-1 diagnostic is preserved with the successful launch
log in scratch. The handoff's test-only launch log is then cleared for owner use.

Final handoff: `C:\Users\tbrow\Documents\ParseTrail\V2-Review\Open-ParseTrail.cmd`.
The owner performs the full import, account setup and categorization. Ordinary
Backup remains available; no checkpoint/autosave/disposable-workspace feature is
added. Future small schema changes migrate from baseline 33; difficult resets
still require explicit authorization. Native macOS, a frozen installer build,
live uncoached completion, owner acceptance and release authorization are not
established by these Windows development checks.

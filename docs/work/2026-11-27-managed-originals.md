# Managed originals and recursive importing

Date: 2026-11-27. Components: V2 local import, filesystem handling and desktop.
Final verification completed November 28 on Windows.
Authorization: owner approved the discussed managed-import design after the
review-stability handoff. Implementation: complete on Windows. Automated
verification: core, current synthetic native groups and the authorized exact
external Documents launcher check pass.
Design verification: preimplementation and fresh screenshot reviews complete;
selected recovery/loading/readability findings resolved and rechecked.
Independent integrity review: frozen M2/M3 actual diff passes. Owner acceptance: pending.
Release authorization: none; no signing, publication or daily-profile replacement.

## Scope and controlling decisions

- Keep embedded source bytes authoritative and self-contained. Add no permanent
  managed-file paths, external-file dependency, rename-on-nickname behavior or
  persistent filesystem operation journal to the profile database.
- Commit a new source before filesystem mutation. Publish and verify one managed
  copy before removing the intake file. Only exact original-byte SHA-256 equality
  permits duplicate removal; overlapping statements remain distinct evidence.
- Default managed destination is `Originals` beside the selected profile. Allow
  an explicit workspace preference override. Use institution/year/readable names
  with a hash suffix, honest unknown-period fallbacks, safe bounded filenames and
  one physical copy for multi-account documents. Names remain stable afterward.
- Read the destination filename inventory once per batch, then verify candidate
  bytes before trusting them. No repeated whole-tree scan or archive reparsing.
- All selected folders, including any `Originals`, are eligible inputs. A previous
  tree imported into a different managed root drains successfully handled files.
  Never remove the exact canonical file retained in the managed root. Duplicate
  selections and same-file aliases must not cause self-deletion or false failure.
- Failed, unsupported, skipped and uncommitted canceled inputs remain unchanged.
  A saved import with incomplete filing remains saved, retains intake where
  cleanup is unsafe and reports organization pending separately from import.
  Retrying intake completes filing without reinserting financial data. Startup
  and restored backups never replay external deletion instructions automatically.
- Snapshot supported input files before processing. Import folder includes
  subfolders by default, with an explicit option for immediate children only.
  Do not follow directory links/junctions into cycles or outside the chosen tree.
  Report unreadable scan scope rather than silently claiming completeness.
- Prune only now-empty input subdirectories after processing; keep the selected
  root and managed destination root. Unsupported/failed files prevent pruning.
- Keep two primary actions: Import files… (multiple selection) and Import folder….
  Explain the move/duplicate policy and show destination/scope before processing.
  Watching folders is deferred. No FAIL/DUPLICATE folder, checkpoint, autosave or
  new disposable-workspace product feature is selected.
- Schema 33 remains the Alembic baseline. This feature is expected to need no
  financial schema change; any necessary small change must migrate, not reset.

## Journey and observable criteria

Documents exposes the two import actions and a concise, wrapped explanation of
successful-file movement and untouched failures. Folder setup shows the selected
root, Include subfolders (default on), current destination, and Import/Cancel in
one scope surface. Settings offers Originals folder with current/default state,
Browse and Save/Cancel; changing it affects future operations, not existing files.

Scanning and filesystem I/O stay off the GUI thread. Progress and per-file results
distinguish imported/already saved from moved/duplicate removed/already in place/
organization pending. After commit, filing failure never says no source was saved.
Cancellation stops new files; completed imports remain saved. The final result
identifies actionable failures/pending work and tells users retry is idempotent.
Data locations/help explain embedded-original viewing, separate managed files and
backup scope. Verify empty, mixed failure, recursive, duplicate, same-store, old-tree
drain, cancellation, retry and long-path states at 900×672 and 1050×700, with focus,
normal GC, explicit GUI-thread disposal and raw process completion.

## Cohesive implementation chunks and ownership

| Chunk | Owner / write set | Required verification |
| --- | --- | --- |
| M1 | Root: this plan, roadmap/TODO/index; commit before runtime edits. | Current contracts and owner decisions recorded; no live data mutations. |
| M2 | Ledger: NEW managed-original filesystem/discovery/naming modules and focused tests only. | Exact bytes, verified no-clobber publication, identity-safe removal, aliases, changed input, corrupt destination, collisions, cross-volume strategy, recursive snapshot, permission failure and interruption/retry; batch inventory reuse. |
| M3 | Root: existing core workspace/preferences/commands/import coordinator/result DTO integration and focused core tests. | Filing only after confirmed commit/reconciliation, already-imported shortcut also files, no repeated parsing, saved-versus-pending outcomes, config change/cancel/refusal, no DB path schema. |
| M4 | Desktop: GUI import actions/options/settings/progress/results/help and focused/native tests; UI design read-only reviewer. | Real multi-file/folder journeys, both recursive modes, safe moves and visible pending recovery, native layout/focus/lifetimes; independent screenshot/discovery review. |
| M5 | Root + integrity: integrated checks/contracts and pinned runtime handoff. | Independent actual persistence/filesystem review, real synthetic lifecycle/failure injections, scale probes and source-pinned launcher verification; preserve current profile and all existing originals. |

Root owns shared API decisions, documentation, integration, logical tested commits
and the user conversation. Specialists are not alone, do not revert other writers,
do not recursively delegate or commit. One writer owns each file. Precommit can
stash unstaged files, so all writers/tests pause during commits.

## Permitted data and isolation

Use only public synthetic files/profiles and new test directories within the
workspace for mutating checks. Existing owner profiles, old test originals,
original statement trees and frozen reference remain untouched. No real batch
import, root `.env`, private signing keys, network contribution or service change.
The previously delivered source-pinned workspace may receive a verified public
runtime update only after checking its current state/process; preserve its DB,
catalog and preferences. Never reset or repopulate it.

## Initial review findings

The current duplicate fast path bypasses `import.commit`, and import handlers run
before the actor's actual COMMIT. Therefore filing belongs after the coordinator
receives a confirmed saved result, including duplicate results; it cannot happen
inside the SQL handler. Existing `Sources` has hash/suffix/size/blob only and needs
no external-path fields. Filesystem path/hash checks alone are not sufficient
deletion authority against replacement races; use platform-appropriate handle/
identity exclusion and retain intake if safe cleanup cannot be established.

The files picker already supports multiple selection, but its label is singular.
Folder discovery is currently shallow. Progress/results and help still describe
leaving originals in place; update these together with the new behavior.

## Result, verification and remaining work

Plan committed as `79d2141` before runtime edits. M2/M3 implement the agreed
post-confirmed-commit filing without a database schema change. The duplicate
shortcut also files. Uncertain source COMMIT acknowledgments re-admit and check
the exact saved hash before retry/filing; true commit and rollback injections
both retain one saved source and no premature filesystem action.
The independently reviewed core is committed as `ce2402d`.

Import-only settings live in `profile.import-settings.json`, independently of
financial `V2Preferences`: adding paths to those preferences would serialize them
into posting receipts. An actual receipt regression proves managed folder paths
and import-only fields never enter the financial payload. GUI reads/saves use
data-only FileJobs; paths compute without I/O from an explicit settings snapshot.
Sidecar saves serialize cooperating writers through a per-path Windows named
mutex (POSIX advisory lock for settings only), with version comparison held through
flush/publication. Thread and independent-process races produce one save and one
stale refusal. Reentrant writes refuse, and injected flush failure preserves the
old file, cleans staging and releases the guard.

Independent review reproduces and closes three material findings: directory
substitution during/after discovery, unbounded hashing of an untrusted archive
candidate, and settings lost updates. Discovery captures directory identities;
the entire selected ancestry is pinned BEFORE speculative preparation begins
through worker termination. Native no-delete directory handles require list/read
access, not attribute-only access. Root, queued parents and the selected root's
external parent cannot be renamed while guarded; release restores normal access.
Managed destination ancestry is likewise pinned through staging, publication,
verification and deletion, with component-wise safe directory creation. Wrong-size
candidates refuse before hashing; reads are bounded to expected size plus one.

Start-of-filing is the authority boundary. A changed profile/destination before
filing yields saved/pending with intake retained. A change during an already
confirmed filing does not abandon it halfway: the current file finishes safely
under its captured destination, and the next file rechecks the batch destination.
This matches settings applying to future operations, without relocating old files.

Windows focused core group: **85 passed, 1 skipped** in 14.12 seconds across managed
filesystem/integration/workspace/catalog/optional-control/ordinary-command tests.
Skipped symbolic-link creation needs unavailable privileges; native junction and
hardlink cases pass. Independent final scoped review: **56 passed, 1 skipped**,
plus native cancellation/release and backup restore probes. Restore creates no
archive and triggers no external cleanup; embedded recovery works without catalog.
All changed core files pass Ruff. Mutating profiles/files are public synthetic
inputs under ignored workspace `.tmp`; no owner/reference originals are touched.

Native GUI initial groups pass **13 checks** and **5 isolated first-use journeys**,
raw exits 0, with exact source/financial/recovery assertions retained. Fresh review
of 22 actual images discovers the two import routes and scope choices correctly,
but cannot identify the pending intake path/retry route from Documents; fix and
fresh recheck are required. Minor punctuation/spacing and first-use loading-state
findings are also selected. No live uncoached completion or owner acceptance is
inferred from images.

Platform boundary: strong managed publication/removal is implemented and tested
on Windows. On macOS/Linux, individual sources can save to the DB but filing
reports pending BEFORE copying; guarded folder batches refuse before import.
Advisory POSIX locks cannot authorize race-free pathname deletion. No non-Windows
filing support is claimed; native implementation/verification remains a release
limit. Actual second-volume and power-loss experiments are also unperformed.

M5's public 100-file probes retain one archive filename inventory per batch. An
all-duplicate batch initially constructs 100 speculative parser sessions despite
only one source being saved. A batch-local, lock-protected saved-hash hint reduces
that to the two already-running lookahead sessions. SQL still decides duplicates;
a false hint or rolled-back source cannot grant saved authority, independently
probed. Current integration group passes **16 checks**, and independent focused
hint/retry/rollback review passes **5 checks**. Small-CSV elapsed time remains
about 0.86 seconds for 100 duplicate copies; no speedup is claimed from this tiny
fixture. A 100-unique-source batch completes in 4.5–4.7 seconds (21–22 files/s),
with exact counts, all successful intake removed and one archive inventory. This
does not measure owner PDF throughput. Artifacts: `scratch/managed-import-m5/`.

M4 resolves fresh-review findings with runtime-only copyable pending intake paths
and the named Import files retry route, plus actual failed-row details. Paths are
cleared by exact successful retries/profile switches and never persisted as DB
links. First-use Continue waits for a known destination, with disabled loading/
error states and explicit retry. Settings punctuation/spacing is corrected. The
current native UI group passes **17 checks** in 10.26 seconds, raw exit 0; five
isolated actual first-use/correction/recovery/backup journeys pass again AFTER
the loading guard in 20.62 seconds, every parent/child raw exit 0. Normal GC,
GUI-thread destruction and zero jobs/services are checked.

The real synthetic OCCU PDF case also passes: live native PDF preview, explicit
Import and assign, GUI-thread consumer/document/buffer release BEFORE filing,
then successful intake removal and exact managed bytes. The retained-original
viewer renders after intake disappears; exactly one source/two accounts/zero
journals remain. Raw exit 0, normal GC and all native resources invalidated.
Artifacts: `scratch/managed-originals-m4/{native-recovery-review-01,native-pdf-01,native-first-use-final-01}`.

Fresh independent inspection of 22 initial and 18 corrected actual PNGs finds all
selected recovery/loading/readability issues resolved with no material visual
blocker. The reviewer can identify file/folder scope, recursion option, destination,
saved versus filesystem outcome, cancellation effect and the exact pending input/
retry route. This is uncoached screenshot discovery plus an informed recheck;
it does not establish live task execution, actual copying, screen-reader behavior
or owner acceptance. Earlier stale legacy progress-spy instrumentation is qualified
separately; actual current-boundary cancellation/retry checks replace that evidence.

The existing external handoff is checked stopped, then receives only public
runtime source at `f2c6def89fd465f58f3bd6a9158d78a4a4702b68`. Database, financial
preferences and catalog pointer remain byte-identical; Sources is still zero.
Read-only verification passes all **368 manifest hashes**, schema 33/`v2_0033`,
zero financial/source/review/receipt rows, only the normal loan-interest category,
and no created `Originals` or import-settings sidecar. No owner original is used.

Automatic approval review rejects the final native launch against that external
Documents profile because the launcher would write its log outside the repository
and requires direct user authorization. The launch is NOT executed, no screenshot
is claimed, and no workaround/indirect launch is attempted. The prepared bounded
smoke is `scratch/managed-import-m5/pinned-smoke-01/pinned_empty_smoke.py`; read-only
results are in that directory. Native synthetic UI/PDF evidence above remains
separate from this pending exact external-launch check.

A final failure-injection case finds that a lost source-commit acknowledgment
followed by changed destination can fail before reconciliation. The per-file
uncertainty flag now preserves `import_outcome_unconfirmed`, rather than letting
the UI claim no source was saved. The new regression proves one saved source,
unchanged intake and no archive publication. Final integration group: **17 passed**.

Independent extension of that failure injection finds restart/catalog refusal
could escape the uncertainty handler. Restart failure now remains unconfirmed
and stops remaining inputs as not attempted. Another native review probe corrupts
financial preferences during cancellation on a borrowed actor: an ordinary discard
command could refuse before closing producers. A private admission-independent
actor lifecycle message now disposes ONLY the coordinator's matching batch IDs,
joins producers and acknowledges completion before directory guards release.
IDs are known before begin delivery, so a refused begin response cannot orphan
its preparation. A closing actor is joined; a borrowed live actor stays open.
This lifecycle control performs no SQL or financial handler and cannot be sent
through the public operation registry. Current integration + profile-service
group: **34 passed**; independent re-review repeats **34 passed** and the original
native cancellation probe, plus wrong-ID isolation, with no remaining findings.

Final same-depth native verification exposes a real Windows long-path defect:
staging is 242 characters, managed destination 290, and raw `MoveFileExW` refuses
with WinError 3. The DB save remains intact and intake is retained. Central lexical,
idempotent extended drive/UNC paths now wrap native and Python filesystem I/O;
public discovery/results keep ordinary readable paths. The input reader uses the
same internal boundary. Exact 290-character publication and actual >260-character
source/archive SQL imports pass. Final helper/integration/service group:
**73 passed, 1 symlink-privilege skip**; independent review repeats that group and
successfully imports a 301-character Unicode input into a 329-character archive.
No network UNC or second-volume claim is inferred from pure path normalization.

The native fixture's ordinary Python byte-reader also needs that approved I/O
boundary for long-path verification; exact-byte assertions remain unchanged.
The same deep five-journey group is then green: **5 passed** in 21.15 seconds,
all five child raw exits 0, no timeouts, with destination still 290 characters.
Earlier current-lifecycle **18 managed/PDF native cases** pass. No path shortening,
source-retention fallback or financial/recovery assertion removal is used to pass.
Artifacts: `scratch/managed-originals-m4/native-lifecycle-final-03/verification.json`.

Final source commits include `ce2402d` (verified core), `b20cc7a` (bounded duplicate
preparation reuse), `f2c6def` (native UI/recovery), `c427027` (uncertainty/lifecycle)
and `e3951fd` (long-path protocol). Only public source is repinned in the same
stopped handoff workspace to `e3951fdcac46ea99df40e95ebed4e0d0d9045ea4`; no app is
launched by the update. Final read-only verification passes **368 hashes** and
proves the DB/preferences/catalog pointer/launcher files unchanged. Source,
financial-account, journal, review and receipt counts remain zero at `v2_0033`;
only the normal loan-interest category exists. No Originals directory or import
sidecar is created before the owner imports/configures. Financial preferences
retain exactly their nine original fields. Evidence:
`scratch/managed-import-m5/pinned-smoke-01/read-only-final-verification.json`.

The owner explicitly authorizes the remaining exact-launch check on November 28:
"yes you may run the last check". The prepared smoke then runs successfully
against the final pinned runtime, raw process exit **0**. It opens the actual
exposed 1050×700 Windows app, Settings and Folder dialogs, without saving settings,
scanning or importing. Both import controls are enabled, all 23 signed formats
are installed, the default Originals destination is correct and Include subfolders
is checked. Actual main/window/store modules resolve inside `runtime-e3951fdc`.

All **368 manifest hashes** match before and after; DB, financial preferences,
catalog pointer and launcher hashes remain unchanged. Source/financial-account/
journal/review/receipt counts stay zero, and neither Originals nor the import
settings sidecar is created. The normal launcher log is written as authorized.
Normal GC, all three windows destroyed on the GUI thread, native invalidation,
zero jobs/services and clean process completion pass. Root inspects actual empty
workspace and folder-dialog screenshots. Results/captures:
`scratch/managed-import-m5/pinned-smoke-01/{pinned-empty-smoke.json,pinned-empty-native.png,pinned-settings-native.png,pinned-folder-native.png}`.
The former automatic approval block is resolved for this action by explicit
user authorization. Windows implementation and handoff verification are complete;
owner import/usability acceptance, other-platform implementation/verification and
release authorization remain separate.

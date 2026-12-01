# Sole-client cutover

Date: 2026-11-30. Planning baseline: `c425026` on
`feature/client-financial-insights`. Status: implemented and verified, including
preserving same-profile terminal adoption. This direction supersedes the retained
V1 fallback requirement. Production release/signing/publication remain separate
actions.

## Target state

- ParseTrail has one maintained desktop client: the current ledger/evidence app.
  Remove V1 application code, executable plugins, obsolete screens, persistence,
  build paths and exclusive tests/tools from the tracked tree. Git history is
  the reference for that implementation; do not create a `legacy/` source tree,
  import aliases, forwarding modules or a second launch mode.
- Run the editable installed package directly from the checkout and terminal.
  No staging/copying the client to an external runtime directory, code-bearing
  workspace manifest or private replacement of a tracked trust asset is required.
- Use neutral module, function and class names. Examples:
  `v2_profile_store.V2ProfileStore` -> `profile_store.ProfileStore`,
  `gui.v2_workspace_window.V2WorkspaceWindow` ->
  `gui.workspace_window.WorkspaceWindow`, and
  `run_v2_workspace` -> `run_workspace`.
- Continue using the same existing format-37 profile, accounts, evidence, reviews,
  tags, styles, managed Originals, catalog, preferences and trusted public keys.
  No reset, reimport, copying rows into another database or V1 data migration.
- Keep the HSA transfer fix already committed in the current source. Its pending
  standalone copied-runtime installation is superseded by this cutover.

Proposed ordinary command from the repository root, after implementation:

```powershell
uv run --project client --no-env-file --frozen parsetrail
```

Add `[project.scripts] parsetrail = "parsetrail.main:main"` and a thin
`parsetrail/__main__.py` for `python -m parsetrail`, both calling the same entry.
The package already uses Hatch/editable installation and pins Python 3.13.15.
The ordinary command keeps New/Open/Restore; explicit profile/catalog/preferences
arguments remain available. This command is a target, not an existing entry point.

## Findings that determine the sequence

Read-only static inspection found 382 source Python files, including 235
`v2_*.py` modules and 57 `V2` classes. One runtime function contains the generation
name. The conservative current-entry import closure contains 244 modules;
dynamic workers, migrations and release tools require additional inventory.
Of 417 client `test_*.py` files, 316 have the generation prefix, with no direct
filename collisions when removed.

The two direct source filename collisions are:

| Current module | Desired name | Existing target |
| --- | --- | --- |
| `core/v2_transactions.py` | `core/transactions.py` | V1 transaction service |
| `core/v2_offline_smoke.py` | `core/offline_smoke.py` | V1 diagnostic |

Retire their old consumers and files before assigning the neutral names.
Keep shared current foundations such as `ledger.py`, `source_evidence.py`,
`analysis.py`, `english_stopwords.py`, routing/classification, release trust and
native provenance helpers. `utils.py` supplies a shared resource-path helper;
extract that responsibility before removing its obsolete PDF utility code.
NLTK and scikit-learn remain current clustering dependencies.

Installer signing currently depends on plugin-named release primitives. Separate
the shared signing/manifest responsibilities before deleting executable-plugin
tooling. Similarly, `v2_legacy_citi_*` implements supported historical statement
layouts, not the old application: keep those parsers and all currently supported
statement families.

Source startup already defaults to the current client. Copies originate in
demo/pilot handoff tools such as `devtools/v2_review_demo/pin_runtime.py`, not an
application requirement. The missing pieces are standard package entry points,
supported checkout instructions and preserving explicit configuration selection.

Starting inventory for chunk 1 (confirm consumers before deleting):

- V1 GUI: unprefixed screen/bootstrap modules such as `main_window`, `bootstrap`,
  `importing`, `preferences`, `send` and `gui/ledger_*`.
- V1 persistence/services: `settings`, `initialize`, `config`, legacy logging,
  ORM/query/migrate/backup/recovery, old accounts/budgets/categories/transactions/
  statements/reporting and training/categorization implementations. Remove old
  financial `ledger_*` implementations while keeping `ledger.py`.
- Executable plugins: `plugins/`, `build_plugins.py`, `run_plugins_locally.py`,
  `parse`, plugin manager/store and exclusive consumers. Retire corresponding
  local/server batch-plugin testers, legacy ledger audits and old replay probes;
  transfer useful public expected outputs to current tests without retaining a
  reference copy of the V1 application.
- Shared release consumers needing extraction/disposition include
  `client_manifest`, `plugin_manifest`, `plugin_loader`, `interfaces`, money/
  validation/accounting contracts, fingerprint/diagnostic helpers and
  `scripts/plugin_release.py`. Default GUI reachability alone does not decide
  whether these are dead.
- Non-rooted current modules such as bounded XLSX and external-document support
  need explicit test/tool ownership. Filesystem-discovered migrations remain.
  The currently unconsumed resolution-schema compatibility re-export is a
  deletion candidate, not a reason to preserve versioned import aliases.

### Preserve stored identities while renaming Python

The naming cleanup must not be a global replacement of `v2` bytes. Freeze:

- SQLite application ID, user version 37, format-34 migration baseline, exact
  schema fingerprints, `v2_alembic_version` metadata/constraint and recorded
  `v2_0034` through `v2_0037` revision values. Migration package and Python filenames
  may be renamed independently of those recorded identities.
- Original/definition/catalog bytes and signatures; canonical extraction IDs,
  source-reference grammars, rule salts, journal keys, review/receipt digests and
  canonical JSON fields/default omission. Source-reference version tokens refer
  to provenance formats, not an alternate application runtime.
- Existing backups, tag receipts, account configuration exports and preferences.
  Dataclass serialization currently uses fields rather than Python class names;
  golden characterization must prove that renaming retains identical bytes/IDs.
- Existing data/configuration locations, including `v2-preferences.json`,
  `v2-catalog`, view sidecars and the owner's currently named profile directory.
  These filenames are not Python API names. Explicitly bind the existing paths;
  do not silently switch to a newly empty catalog/default preferences. Storage
  relocation is unnecessary for this cutover.
- OS credential-service names, installation/bundle identities and existing
  associations. These are separate platform/release state, not Python API names;
  do not rotate credentials or change installer upgrade identity during cleanup.

These literals preserve the current format; they do not provide V1 compatibility
or old-module aliases. Genuine application version numbers, API/protocol versions
and historical work evidence also retain their actual meaning.

### Preserve catalog trust during source launch

Current startup has profile/catalog/preferences options but no trust-store option.
It defaults to repository public keys, while the controlled runtime can contain
a separately preserved public-trust configuration for the installed catalog.
Unchanged data can consequently fail signature verification under checkout code.

Add an explicit supported public-trust configuration option, proposed
`--catalog-trust PATH`, passed through both the chooser and explicit-profile path.
Retain default bundled trust for ordinary distributions. During final adoption,
select the existing verified public keys in an external configuration file and
preserve catalog bytes/signers/sequence checks. This file contains public keys
only; do not use production signing keys, fixture trust, catalog-embedded keys,
unsigned acceptance, a tracked asset override or a legacy auth bootstrap.

## Implementation chunks and commit gates

Each chunk ends with passing focused checks and a logical commit. Keep the
application runnable between commits; import callers, runtime strings and build
resources move with their corresponding implementation. No per-chunk owner
approval gate is added.

### 1. Freeze preservation and dependency maps

Create reviewed keep/delete/rename inventories covering runtime, lazy imports,
workers, migration discovery, scripts, assets, tests and CI. Identify V1-only
capabilities being retired rather than quietly claiming they exist in the current
app. Keep existing future-feature deferrals; do not port V1 features as part of
this cleanup.

Capture a public synthetic format-37 golden profile with accounts, corrections,
transfers/loans, receipts, tags and nondefault presentation. Freeze pre-cutover
IDs/digests and expected retry results. Include the actual frozen format-34/35/36
migration fixtures. Prepare same-profile adoption/recovery checks without reading
or mutating the owner database during development.

Gate: every deletion has its consumers accounted for; every rename has a unique
target; baseline snapshots and current HSA regressions pass before modifications.

### 2. Establish the repository/terminal entry and configuration boundary

Add the console/module entry points and preserving external trust selection.
Remove any requirement for `PYTHONPATH`, copied package files, per-update runtime
manifests or frozen-build metadata during source startup. Keep source assets and
real worker children rooted in the same editable checkout. Preserve strict
frozen provenance for installers.

Document one-time locked environment setup and the canonical command. Explicit
paths open the existing profile; omitted paths retain the chooser, and creation
remains deliberate. Reject unknown options before GUI/config imports. Do not read
root `.env` or discover private data/signing material. Keep this working terminal
commit as the code recovery checkpoint for the remaining changes.

Gate: launch/help/invalid-option/cancel from root and an unrelated working
directory, without `PYTHONPATH`; real bounded worker import provenance; existing
catalog verification through explicit trust; bad/untrusted keys still refused.

### 3. Retire V1 and separate shared infrastructure

Extract the small shared resource-path and signing/manifest helpers first, with
unchanged signature-domain behavior. Remove V1 GUI/bootstrap, settings/ORM and
old migrations, legacy financial/training/categorization services, executable
plugins and their loader/build commands. Retire exclusively dependent audits,
parity/pilot tools, tests and release inputs. Preserve shared ledger/evidence and
supported historical-statement extraction.

Remove both collision targets, obsolete generated absolute-path specs when
tracked, and legacy `migrations`/`alembic.ini` build inclusions. Inspect current
release-tool consumers separately from ordinary runtime reachability. Never
delete a module solely because it is unprefixed or contains `legacy`/`plugin`.

Gate: retained client, parser and unsigned signing/verification checks pass; no
supported command imports V1; wheel/build inventory excludes V1 implementation.
Unsupported old-profile refusal tests use minimal data fixtures, not an old app.

### 4. Rename the current core and worker graph

Use the reviewed explicit map to remove application-generation prefixes from
core modules/classes/functions and the migration Python package/files. Update all
imports, qualified type checks, patches and dynamic lookup strings atomically.
In particular, update actor DTO module allowlists without broadening their trust
boundary. Rename `run_v2_workspace`; remove the redundant `--v2` selector rather
than preserving an alias.

Rename fixed worker modules and internal worker/fixture CLI selectors with every
source/frozen dispatcher, worker allowlist, smoke caller and PyInstaller resource
reference in the same commit. Preserve cancellation, limits, no-GUI worker startup
and unknown-worker refusal. Keep genuine stored revision/protocol values intact.

Gate: golden profile opens/audits/restores with unchanged schema/data/digests and
exact retries; 34 -> 37 migration still works under renamed resources; actual
source workers and frozen-dispatch contracts pass; wrong scope/types still fail
closed. No `v2` import shims or serialization rewrites are introduced.

### 5. Rename GUI, maintained tests, scripts and development entry points

Rename current `gui/v2_*`, `V2*` classes, maintained test/helper and developer-tool
names. Update QObject/module-name checks, monkeypatch targets, subprocess strings,
fixture locators, diagnostics and supported parser/catalog tools together. Remove
unused compatibility re-exports after verifying there are no remaining consumers.

Use ParseTrail/Workspace language in ordinary UI/help. The existing package
release number is a separate release decision, not another runtime selector.
Retire copy-based demo/pilot launch machinery and obsolete generated launchers;
public synthetic fixture preparation can remain data-only and launch repository
code directly with explicit disposable paths.

Gate: current functional tests collect and run under their new names; native
chooser/open/review/HSA transfer/tags/original-document/report journeys retain
selection, saved work, consent, accessibility and close/worker lifetime behavior.
Fresh UI discovery checks the final terminal-to-workspace journey without
control-by-control coaching.

### 6. Finish packaging, CI, dependencies and active documentation

Keep packaging resources synchronized with each earlier move; now complete the
full wheel/frozen inventory audit. Add CI checks for the canonical terminal/module
entry, real child-worker provenance, no remaining active generation-named Python
APIs, no V1 imports and no V1 packaged code. Check filenames and AST definitions
with an explicit persisted/protocol-literal allowance, not an indiscriminate grep.

Prune dependencies only after proving their remaining consumers. Move build-only
requirements to the appropriate build/development extra where practical; retain
current clustering, PDF, migration and artifact-trust dependencies. Regenerate
the lock intentionally and verify clean locked setup/offline startup.

Rewrite README/client README/development/AGENTS/workflow references and current
architecture/lifecycle/release guides around one client. Rename active versioned
guide paths and update links together. Historical work records retain their
meaning; do not rewrite past acceptance. Remove current fallback instructions
and old capability claims. Record Git recovery, not a supported V1 runtime.

Gate: clean-checkout/source run, complete retained-client suite, combined native
lifetimes, populated performance comparison and unsigned packaging/resource checks.
Record actual Windows/Intel macOS evidence separately; unavailable platform or
production-release checks are not fabricated or silently made a source-cutover
blocker. No production signing/deployment/publication occurs in this task.

### 7. Adopt the same daily profile through the terminal

After development verification, stop the existing owner app before the final
transition. Capture a verified recovery backup and exact current database,
catalog/trust, configuration and Originals identities. Run the checkout against
those existing explicit paths; verify admission and catalog readiness without
creation/reset/migration. Verify the renamed code preserves all prior financial,
evidence, tag and presentation state.

Switch the supported daily instructions to the terminal command, including the
existing data/configuration/trust paths. Retire the external copied-runtime
launcher/update process. Any physical cleanup inventories exact obsolete
code-only directories first; never delete the profile root, data, Originals,
catalog, preferences or recovery backups as part of code cleanup. Do not touch
private V1 data or published historical artifacts.

Source execution uses that checkout for the process lifetime: stop it before
editing/switching its code or syncing the environment, then restart. Ordinary
developer verification continues using explicitly isolated synthetic data.

Gate: exercise terminal launch/import/review/save/reopen/clean exit and child
cleanup on public synthetic/disposable profiles. Daily-profile adoption verifies
preserving admission, catalog/configuration readiness, the same profile identity,
unchanged prior rows and clean exit; it does not authorize financial test writes.
Live imports/reviews/postings are owner-performed or require separate explicit
authorization. Independent integrity review and actual owner acceptance remain
separate. Recovery restores a known Git code checkpoint using the same data
paths; never automatically restore an older database over subsequent manual work.

## Planning verification and limits

Two read-only explorers supplied launch/build and dependency/collision inventories.
Independent integrity analysis identified the stored-ID, runtime-allowlist,
configuration-path and installed-trust boundaries above. Local `uv run --help`
confirms `--project`, `--frozen` and `--no-env-file`; source inspection confirms the
current Python pin and editable package. No application tests, source renames,
V1 deletions, profile access, runtime activation or production actions were
performed for this plan. Implementation verification remains required per chunk.
Independent plan review found and resolved an ambiguity about the adoption gate:
financial exercise belongs to synthetic profiles, while daily-profile adoption
checks preservation/startup unless live writes are separately authorized.

## Implementation decisions and evidence

The owner approved proceeding after independently preserving old data under
`C:\Users\tbrow\Documents\ParseTrail\V1`. That directory is outside this
implementation's data access and mutation scope. Preserve the existing current
profile through cutover. The committed HSA fix remains included.

Reporting follow-up is recorded in the roadmap: spending-by-category plots,
account/net-worth history plots and the budgeting dashboard. Capture their V1
code references in Git before retirement; implement against current ledger read
models afterward. Missing coverage, partial HSA cash scope and dated asset
valuations require explicit qualifications. Reporting parity does not select
additional implementation within this source cutover.

Current assignments: desktop owns terminal entry and trust selection; ledger
owns the public pre-rename preservation fixture; a worker owns shared resource,
artifact-path and signing extraction. The primary owns inventories, retirement,
all mechanical renames, integration, contracts and adoption. Writers freeze their
sets before bulk changes; independent integrity/native discovery follow.

Pre-rename preservation is frozen in the public format-37 SQL fixture and its
metadata, including exact typed hashes of every table, schema SQL, original
bytes, IDs, canonical receipts and read-model claims. The baseline gate passed
58 tests (identity, 34/35/36 forward migrations and HSA transfer regressions).
A separate same-file probe passed exact retries without changing its database
bytes or inode. Ordinary previews deliberately bind physical file identity:
restored copies refuse the original authority proof rather than rewriting it.

Terminal entry/trust selection passed 43 focused checks; editable locked setup
and canonical command help succeeded without a runtime copy. Shared neutral
resource/artifact/signing extraction passed 48 checks. Client-only release tooling
passed 129 checks with 2 platform skips; public signing protocol/key identifiers
remain unchanged. No production signing, publication or private-data access was
performed. These gates precede retirement and mechanical rename.

### Source implementation and regression findings

Committed checkpoints: terminal entry `205d9dd`, frozen identities `b70698c`,
shared infrastructure `fa9ee7c`, client-only release tooling `622904a`, V1
retirement `b23c841`, neutral module graph `26db492`, and malformed-preference
refusal cleanup `43bea99`. Retirement removed 269 inventoried tracked files;
the neutral graph includes fixed workers, actor allowlists, GUI classes, current
tests/tools and migration resources. No forwarding modules or old CLI selector
remain. The two reused filenames belong to current implementations.

The first complete retained-client/parser/tool run finished with 4,896 passes,
9 platform skips, six failures and one related Qt teardown error. Every finding
was resolved and the affected combined batch passed 76 checks. Findings were
stale migration filename assertions, a test-only module/local binding collision,
an embedded retired-settings subprocess, the moved benchmark fixture, an old
storage assertion missing the legitimate presentation-family text key, and a
real presentation-refusal admission bug. Initial source scanning and collection
are therefore not claimed as a clean complete-suite result.

A delayed column-layout patch with an old generation correctly refused but
unnecessarily revoked current admission, making a valid confirmed financial
change appear stale. Capture the rejection proof after pinned file/data-version
validation and before checking the stale expected token. Existing rollback,
token, tag, file, preferences and outside-change checks still govern admission;
financial expected-token and uncertain-commit guards are unchanged. A concurrent
malformed-preferences check now fails closed without masking the original refusal.
The deterministic real-preview/post regressions, 67 actor checks, and the
previously failing bulk-review/card-review order pass. Independent integrity
review and its 18-check recheck found no remaining scoped issue.

Independent lexical analysis covered 730 retained Python modules and found only
the two resolved binding collisions (GUI drilldown DTO/class and a test's
workspace module/instance). Canonical/SQL literal comparison covered 230 renamed
modules. The frozen profile and same-file retry probe pass unchanged after rename;
the original 34/35/36 and new 37 fixture bytes/expectations remain unchanged.
The JSON metadata file received repository-required line-ending normalization
at its initial commit, without changing its captured values.

### Packaging, platform and usability evidence

The fresh locked editable test environment passed 81 startup, worker, migration,
layout, clustering/freezer and frozen-identity checks. It contains no pandas,
matplotlib, seaborn, psycopg or MKL. PyInstaller is a build/development extra;
pydantic-settings remains development-only for isolated service-tool tests.
The console and module commands both work without PYTHONPATH or a copied runtime.
The unsigned wheel contains 267 entries, current Alembic resources and the console
entry, with no retired application or generation-named modules. Production signing
and installer publication were not performed. Native Windows/Intel installer and
Intel execution acceptance remain separate.

Five native Windows journeys passed with raw process exit 0 and normal GC;
artifacts: `scratch/cutover-native`. A fresh UI-focused reviewer inspected ten
stages at 1050x700 and 1280x800, finding readable review selection/required fields,
clear atomic confirmation and qualified report/recovery scope. The computer-use
tool refused interactive control with "product policy blocks this app: python.exe".
Uncoached discovery, chooser screenshots and transfer contents therefore remain
unverified; scripted screenshot inspection is not owner acceptance. Shutdown
records show no remaining jobs/services and GUI-thread ownership checks pass.

### Populated comparison

Both public synthetic runs use 946 sources, 19,169 observations, 1,755 existing
entries, a genuine 1,562-entry confirmation and 200 transfer pairs. The baseline
uses an isolated `b23c841` worktree; both use the same clean interpreter/dependency
set. One repeat with three read samples is a regression comparison, not a
statistically established speed improvement. Native paint is measured separately.

| Headless journey | Before | After |
| --- | ---: | ---: |
| Full initial audit/admission | 10.85s | 10.91s |
| Review read, median | 0.517s | 0.534s |
| Transfers read, median | 0.848s | 0.702s |
| Review preview, median | 0.394s | 0.356s |
| 1,562-entry post plus refresh | 2.131s | 1.992s |
| 200-pair post plus refresh | 1.676s | 1.788s |

Read SQL call counts remain 42/63/44 respectively; warm operations perform zero
evidence decodes, extraction reconstructions or original-archive authorizations.
Full admission retains its intentional 946 SQL reconstructions. Peak working
sets through recovery remain approximately 535MiB on both runs. Machine evidence:
`scratch/cutover-performance-before.json` and `scratch/cutover-performance-after.json`.
Small timing differences are ordinary run variation; no material regression was
observed. Exact money, retries, recovery and unchanged schema were asserted.

The final complete-suite run is executing in the fresh dependency environment.
The owner profile has not yet been mutated. Read-only catalog verification already
confirms the existing signed release with the exact previously selected public
trust. Same-profile adoption must recheck process absence and preserve current
database/configuration/Originals identities; it never reuses old manifest counts
as a substitute for the owner's latest saved work.

### December 1 integration hold and preserving preparation

The owner confirmed the normal app closed and explicitly authorized a verified
private-profile backup plus external trust/instructions/control retirement.
Automatic approval review initially required that concrete authorization; the
authorized rerun succeeded. Recovery snapshot and original launch/configuration
controls are preserved under
`C:\Users\tbrow\Documents\ParseTrail\V2-Review\offline-backups\sole-client-before-20261201T083809Z-de5fd21b`.
Current format-37 admission and backup verification pass; database bytes/file
identity, catalog, preferences, sidecars and Originals match their before-state.
No financial write, reset, migration or current-work replacement occurred.

The clean combined full-suite process subsequently failed with Windows heap
exception `0xc0000374` / raw exit `-1073740940` during GUI-thread garbage
collection around review-height checks. It is not treated as a passing run;
isolated successes do not waive it. The source cutover remains held for ownership/
cleanup investigation before ordinary launch controls or the daily interpreter
change. A fresh native 20-check journey/HSA run passes, but that evidence is
separate from combined lifetime safety.

One-shot control-update verification uses only a public synthetic golden profile:
19 checks pass, one native symlink case is skipped because the Windows token
lacks link-creation privilege; deterministic linked-file refusal passes. Stale
inputs refuse before mutation, partial control moves roll back, later authored
data survives failure, and a post-README rollback requires fresh preparation
because atomic replacement changes that control file's identity. No recovery
path copies a backup over current data. Independent review identified and fixed
nonregular-file checks and owned-empty-directory cleanup. The owner apply has
not yet run.

The ownership investigation found seven parentless review-wrapper collections
on actor threads after their test owners ended: five HSA views and two ordinary
review views. The original destruction probe used automatic connections, so
native destruction on the actor thread was inferred from unparented ownership,
not separately attested before the fix. The diagnostic GUI prefix passed 988
checks and one skip, but that instrumented result does not waive the flat crash.
Commit `609a5a5` gives those test roots explicit strong ownership through accepted
close, GUI-thread `deleteLater` and deferred deletion. Related direct test owners
use the same contract. Forty-two combined checks pass with direct destruction
signals asserting exactly one GUI-thread native deletion. No GC thresholds,
collection policy, financial assertions or refused-close protection were relaxed.
Independent review and a process exercising two refused closes before accepted
disposal found no remaining scoped issue. Retained Python/runtime and all 882
common native DLL/PYD hashes match the earlier environment exactly; removed
dependencies do not introduce replacement native binaries. The original flat
full suite is rerunning without diagnostic instrumentation.


### Completed integration and same-profile adoption

The original complete flat suite, with normal GC and no diagnostic instrumentation,
passes **4,910 checks, 9 platform skips, raw exit 0** in 1,750.29s. No native heap
exception recurred in that sequence. Its 11 warnings are the existing deprecated
`QApplication.setActiveWindow` calls in test input helpers. Evidence:
`scratch/cutover-owned-full-suite.log`. The ownership-adjusted native HSA/date
sequence additionally passes 18 checks/raw0; earlier native complete journeys and
fresh screenshot evidence retain their stated limits. This resolves the observed
combined-order gate, not a guarantee against every future native failure.

The final unsigned wheel is rebuilt and checked: 267 entries, current migration
resources/console entry, no V1 executable-plugin code, generation-named Python
APIs or bytecode caches. Locked editable setup removes the unused old dependency
stack while preserving retained native binary versions. Current documentation
links/anchors and changed-file hooks pass. The new source CI allows 60 minutes
for the observed 29-minute complete local suite plus runner/setup overhead.

After the owner's explicit authorization and a fresh process-absence check, the
normal repository `client/.venv` was synchronized with the locked development
extra. Same-profile adoption and a separate read-only verifier both exit 0.
Database bytes, size, device/inode, profile identity, financial revision and exact
schema remain unchanged. Catalog signatures/sequence and aggregate bytes, global
preferences, presentation sidecars and managed Originals remain exact. No reset,
migration, reimport, row transfer or automated financial test write occurred.

The exact previously selected public trust is now external configuration at
`C:\Users\tbrow\Documents\ParseTrail\V2-Review\catalog-public-trust.json`.
The ordinary copied-runtime `launch.py`, `Open-ParseTrail.cmd` and
`runtime-manifest.json` are moved into the verified backup's `retired-controls`
directory. No forwarding launcher or old-module shim is installed. Inactive old
code directories remain recovery material; current startup does not read them.
The complete direct terminal command is in that profile directory's `README.txt`.
The owner app was not launched; checkout origin, admitted current data and ready
signed catalog were verified through the real terminal environment without
PYTHONPATH. Private V1 data was neither read nor changed.

Private recovery/adoption evidence remains with the verified offline backup:
`cutover-preservation.json`, `cutover-adopted.json`, `cutover-postverified.json`.
The before snapshot is a recovery choice, never an automatic replacement for
subsequent owner work. Machine-only one-shot scripts/evidence remain ignored in
repository scratch and are not an end-user feature. All source changes were
committed in focused-test-gated hunks. Production release, Intel/native installed
acceptance and current owner UX acceptance are separate; uncoached discovery
remains unavailable because the computer-use tool blocked the Python app.
Reporting plots/net-worth history and the budgeting dashboard remain follow-up.

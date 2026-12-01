# Named profiles and scoped application defaults

Date: 2026-12-01. Baseline: `4f5631d`. Components: client configuration/startup.
Authorization: owner approved named-profile folders, app/local settings separation
and verified one-time adoption of current configuration. No reset or reimport.
Implementation: complete; preserving configuration adoption verified.
Automated verification: 1,221 regression passes and 299 combined native passes / 1 permission skip.
Design verification: native screens and fresh screenshot discovery/recheck complete.
Independent review: scoped configuration/adoption findings resolved and rechecked.
Owner acceptance: not performed.
Release authorization: not applicable; editable checkout development.

## Scope and decisions

Default profile layout: OS Documents / ParseTrail / name / profile.db,
profile-settings.json and Originals. Keep financial metadata, journals, embedded
originals and presentation already in SQLite authoritative and unchanged.
Resolve default Originals relative to the profile folder. Preserve existing
profile identity when moving folders; introduction state must not depend on
the path or file inode.

Small application preferences and explicitly installed public trust belong in
the OS app configuration folder (Windows Roaming AppData / ParseTrail). Local
machine preferences, recent-profile/window state, persistent installed catalog,
logs and disposable caches belong in Local AppData / ParseTrail. Machine
preferences and recent/window state use separate files with separate writers.
Installed parsers are persistent data, not disposable cache contents.

Use immutable, data-only PreferencesPaths to compose effective preferences from
the three scopes. Version and validate JSON, preserve atomic single-scope writes,
explicit confirmation and stale-command guards. No automatic lookup of old
filenames, root .env, former runtimes or another profile's trust configuration.
Retain deliberate explicit path overrides for isolated development.

Bare launch shows New/Open/Restore and recent profiles; selection alone never
opens a profile. Successful admission records recents. Cancellation/failed opens
must not create profiles or silently reset configuration. New profiles preview a
named destination and refuse overwrite. Display the containing profile name for
profile.db. Settings distinguish This profile, Application and This computer;
Data locations exposes copyable effective paths. These are the native review
criteria, including long paths, keyboard access, failure and profile switching.

## Ownership and implementation chunks

1. Primary: central OS paths, local recent/window state, verified explicit
   configuration adoption, docs/contracts and integration. Commit this plan first.
2. Core: scoped settings I/O, preferences, managed import options, Workspace,
   ProfileService/commands and focused core tests. No database schema change.
3. Desktop: main entry, GUI transport, named-profile chooser, scoped Settings,
   presentation paths and focused native journeys. Design review is complete.
4. Dedicated test writer: broad existing test/fixture callsite conversion to
   explicit scoped bundles, excluding specialists' assigned focused files.
5. Independent integrity and fresh native acceptance after integration, focused
   test-gated logical commits and preserving owner configuration adoption.

One writer per file; specialists do not recurse or commit. All automated work
uses isolated synthetic data and explicit scoped configuration. Inspect current
owner folder/configuration only for the approved adoption; no owner financial
rows or original documents are needed. The current application is stopped.

## Verification and adoption

Verify OS paths, strict/malformed settings, defaults, relocation, scope isolation,
CAS/atomic failure, stable introduction identity, catalog signatures/sequence,
chooser cancellation/recents, new-profile names, switching and native lifetime.
Run relevant combined GUI/service checks with normal GC and raw process exits;
record actual native screenshots, scale effects and platform limits here.

Adoption must first inventory/fingerprint the selected database/configuration,
retain recoverable original configuration, refuse conflicting destinations,
install the exact selected catalog/public keys, partition preferences and preserve
remaining presentation sidecars. Verify database bytes/identity and Originals
unchanged. Update the owner launch instructions only after defaults verify. No
permanent compatibility layer or fallback to the old profile directory remains.

## Implemented result

Logical commits: `efa178d` plan before runtime changes; `3b30ded` integrated
scoped settings/named-profile client and test callers; `aac1f8e` separately tested
explicit adoption tool/regressions. All focused gates and commit hooks pass;
hook-only line-ending normalization was checked to have no semantic diff.

The central headless OS path resolver creates no directories on reads. Windows
Documents uses the OS known-folder API; Roaming/Local AppData and XDG overrides
are honored without loading .env. macOS machine settings have a separate Local
subdirectory to avoid colliding with its app settings. `PreferencesPaths` makes
the three owners explicit throughout Workspace, actors, GUI and current tools.
Runtime accepts only the new versioned scope documents. Scoped CLI options are
`--profile-settings`, `--app-settings` and `--machine-settings`; ambiguous
`--preferences` is removed, without an alias.

Profile settings contain matching/date/automation preferences and managed filing
options in independent groups. Application settings own preview/original-view
preferences and startup audit; machine settings own the worker cap. Recent paths
and window geometry use a separate local state writer. Filing and preference
writes share the appropriate profile-file guard. Preference commands hold all
three scope guards in globally sorted path order through exact raw-byte basis
validation and single-target publication, including profiles sharing global files.
Cross-scope patches are refused rather than claiming multi-file atomicity.

Named creation, explicit recent opening, profile switching, scope headings and
copyable Data locations are implemented. A fresh reviewer understood creation,
reopening and scope ownership from actual screenshots without implementation
instructions. Their path-clipping finding was resolved with visible filename
suffixes, full text/tooltips and explicit Copy path buttons; native tests verify
every full clipboard value and keyboard copying. The informed screenshot recheck
is clear. Discovery was screenshot-based; main-window navigation, high DPI and
human acceptance remain distinct from scripted native verification.

## Findings resolved

- Concurrent different-scope writes could change the confirmed aggregate basis.
  All three cooperating guards now serialize writes across shared app/machine
  files; independent same-thread and real-thread reproductions pass.
- Adoption originally allowed overlapping catalog/Originals/configuration paths.
  Planning and mutation validate DB/default/custom Originals, catalog, publication
  and archive ownership, including current canonical parents. Actual Windows
  junction reproductions now refuse before any mutation.
- Partial archival interruption now restores only unchanged inputs already moved,
  without overwriting outside changes; explicit retry is tested for file/catalog
  interruptions. Source backups remain recoverable. The metadata-only SQLite
  read connection closes deterministically. Only a provable selected-profile
  old introduction acknowledgment maps to the durable UUID; unrelated markers
  never grant acknowledgment.
- Browser presentation must change with the selected profile. Switch now saves
  the prior view and loads the destination's sidecar. Settings headings use real
  visible actions because native Windows hides QMenu section labels.
- When corrupted settings prevent final import-folder pruning, completed outcomes
  remain visible and cleanup reports an explicit unavailable-settings issue.

## Verification

Windows AMD64, Python 3.13.15, Qt/PySide 6.11.2; normal GC retained.

- Final combined **299 passed, 1 skipped in 59.11s**, raw exit **0**, native Windows.
  Seventeen modules combine scoped files/actors/jobs, startup/CLI/UI, original
  rendering/navigation/lifetimes, workspace/HSA/ordinary review orders. Skip is
  unavailable Windows file-symlink creation; actual directory-junction refusals
  are exercised and pass.
- Core initial seven-module **106 passes**; final concurrency/actor gate **69
  passes / 1 permission skip**, raw **0**. Independent scoped recheck **29
  passes / 1 skip**, raw **0**.
- Primary paths/state/adoption **34 passes**, raw **0**. Independent adoption
  **21 passes** plus the exact ancestor-redirection probe, raw **0**.
- Desktop initial native integration **117 passes**, final location/UI/window
  **25 passes**, startup/main **41 passes**; raw exits **0**. Offline diagnostic
  New/Open/Restore adapts to named creation and scoped files: **10 passes**, raw **0**.
- Synthetic native screenshots: `scratch/profile-config-native-final/` and
  `scratch/profile-config-locations-copy/`; Segoe UI, DPR 1 / 96 DPI. Desktop,
  primary and fresh UI reviewer inspected the actual output with qualified roles.

The broad callsite-conversion gate completed: **1,221 passed in 578.93 seconds**,
raw process exit **0**, in the same complete 121-file order, Windows offscreen,
normal GC. All previous failure points and the review/transfer/lifetime tail pass.
Intermediate runs
with stale fixture expectations and an encoding mistake in test conversion
triggered native exceptions; only their verified disposable processes were
terminated, and those runs are failures. Corrected fixtures retain original
Unicode/financial assertions and actual native-destruction checks. The identical
combined order passed with normal GC, without suppressing or waiving the earlier
failures. All 200 changed/new Python files pass Ruff and formatting; all diffs pass
whitespace checks. Runtime store/schema files remain unchanged.

## Preserving configuration adoption

The explicit maintenance tool is outside the runtime:
`devtools/local_profiles/adopt_configuration.py`. A read-only preflight passed,
then authorized application published eight exact configuration/presentation
files and copied the three-file signed installed catalog to OS defaults. All
supported preference values and both selected public keys verify unchanged;
the unprovable earlier path-based introduction markers remain unset. The new
default catalog verifies and admits 23 formats.

The operation verifies the database's exact bytes, physical identity, size and
modification time and all Originals file names/sizes/hashes before and after.
No profile copy, schema change, migration or reimport occurred. Original settings,
catalog and launch instructions are retained in the selected profile's
configuration backup. Old active config inputs were archived, not left as a
runtime fallback. Existing unrelated earlier backup directories are untouched.

The moved launch README now uses a literal-path `--profile`-only command.
Post-adoption configuration validation confirms preserved choices/public keys,
valid new default catalog and correct scope paths without opening the SQLite
database. A Windows PowerShell README update failed without replacing its target;
a checked Python atomic replacement completed and verified it, removing the
temporary file. No owner application was launched or human acceptance inferred.

## Remaining limits

Native verification covers Windows at DPR 1 / 96 DPI. macOS/Linux path mappings
have unit coverage; native/platform release gates, higher scaling and actual owner
acceptance were not performed. The screenshot-based fresh review does not claim
uncoached live navigation. The next ordinary profile open records its recent entry;
there is no implicit opening or pretense that the owner has opened the new layout.

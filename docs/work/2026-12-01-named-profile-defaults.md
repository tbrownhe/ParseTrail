# Named profiles and scoped application defaults

Date: 2026-12-01. Baseline: `4f5631d`. Components: client configuration/startup.
Authorization: owner approved named-profile folders, app/local settings separation
and verified one-time adoption of current configuration. No reset or reimport.
Implementation: planned.
Automated verification: pending.
Design verification: preimplementation agent review complete; native review pending.
Independent review: pending.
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

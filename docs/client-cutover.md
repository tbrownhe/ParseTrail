# Client profile lifecycle and source cutover

This document owns the current profile, startup and release-boundary contract.
[ROADMAP.md](../ROADMAP.md) owns the ordered plan and release gates;
[TODO.md](../TODO.md) identifies selected work. Dated implementation and
verification belong in [work records](work/README.md). The
[sole-client work record](work/2026-11-30-sole-client-cutover.md) records the
owner-selected checkout cutover. Earlier fresh-profile decisions remain in the
[archived plan](work/archive/2026-10-25-client-v2-cutover.md).

## One maintained client and the same current profile

The maintained application is the current ledger/evidence desktop client. Its
Python modules, classes and functions use neutral names, including
`core/profile_store.py`, `ProfileStore`, `gui/workspace_window.py`,
`WorkspaceWindow` and `main.run_workspace`. The retired 1.x implementation is
available in Git history at `b23c841^`; it is not an importable fallback, alternate
launch mode or compatibility layer in this checkout. Private earlier profiles,
archives and released artifacts remain outside this source cleanup.

Continue the existing format-37 profile in place. The source cutover does not
reset, reimport, migrate or copy its rows into another database. Preserve its
physical file, profile identity, accounts, evidence, interpretations, corrections,
journals, receipts, tags, column settings and colors. Preserve the selected
managed Originals, catalog, preferences and public trust configuration. Restoring
a verified backup remains an explicit recovery operation, not a cutover step.

Naming changes must preserve stored identities: SQLite application ID and user
version; exact schema fingerprints; `v2_alembic_version`; recorded revisions
`v2_0034` through `v2_0037`; original/definition/catalog bytes and signatures;
source-reference grammars; rule salts; journal and review keys; receipt payloads,
canonical JSON defaults and digests. Existing configuration names such as
`v2-preferences.json` and `v2-catalog` belonged to the earlier checkout adoption;
the owner-approved [named-profile defaults](work/2026-12-01-named-profile-defaults.md)
supersede those configuration locations through explicit one-time adoption.
Persisted SQLite/protocol identities above remain unchanged.

## Checkout and terminal startup

Run the editable package from the checkout using the locked client environment:

```powershell
uv run --project client --no-env-file --frozen parsetrail
```

The console command and `python -m parsetrail` call the same entry point. Ordinary
startup opens New/Open/Restore and recent profiles when no profile path is
supplied. Selecting a recent row never activates it without explicit Open.
`--profile` normally resolves all other settings by default. Explicit
`--profile-settings`, `--app-settings`, `--machine-settings`, `--catalog-cache`
and `--catalog-trust` override their own scopes; `--preferences` is removed.
`--create-profile` requires an explicit `--profile` and
remains a deliberate creation action. A chooser never implicitly activates the
last profile; cancellation writes nothing. Unknown options, including the retired
`--v2` selector, fail before configuration and GUI imports.

The runtime executes from the checkout. There is no code-bearing workspace
manifest, external runtime copy or per-update launcher preparation. Source assets
and fixed decoder workers resolve from the same editable installation. Frozen
installer provenance checks remain separate from source startup.

Catalog verification uses explicitly provisioned application public trust when
present, otherwise bundled public trust. An invalid provisioned file refuses;
it does not fall back. `--catalog-trust` explicitly overrides this selection for
both chooser and direct-profile startup. Never discover trust from a profile
folder automatically. Do not replace a tracked public asset, trust catalog-embedded keys or
introduce unsigned acceptance. Signing keys are not startup configuration.
Preserve catalog bytes, signers and release-sequence checks.

Separate configuration is checked before creating/restoring. Invalid selections
preserve the current workspace, and a failed staged refresh restores its prior
selection. Source startup does not initialize retired settings, authentication or
a legacy window, and does not discover a root `.env` file. Detailed setup belongs
in [development.md](../development.md); ordinary use is in
[Getting started](client-getting-started.md).

## Named profiles and settings ownership

New profiles default to OS Documents / ParseTrail / name / profile.db, with a
name/location/destination preview and no overwrite. `profile-settings.json`
contains validated, versioned profile preferences and filing options. Default
Originals and relative custom paths resolve from the profile folder. Arbitrary
database names use their own stem for profile settings and presentation sidecars.
Moving a profile folder preserves its durable UUID; import introduction state
uses that identity rather than a path/inode hash. Database schema stays at 37.

Application preferences use OS app configuration; on Windows this is
Roaming AppData / ParseTrail / settings.json. Machine preferences use Local
AppData / ParseTrail / settings.json; recent-profile/window state uses a separate
state.json, and installed signed catalog/releases use catalog/. Installed parsers
are persistent offline data, not a disposable cache. Scope-owned single-file
atomic publications retain the combined raw-byte configuration fingerprint;
changes across multiple scopes are not claimed as one atomic settings write.
Malformed files preserve existing bytes and refuse. Ordinary absent files use
current defaults, without scanning earlier directories or loading root .env.

Settings label This profile, Application and This computer. Data locations lists
copyable effective paths and explains that embedded originals remain authoritative.
Only successful admission records recent profiles; cancelled/failed chooser work
does not create profiles or change configuration. Machine-state persistence errors
cannot turn a confirmed financial save into a failure. Existing configurations
are adopted explicitly with verified source/destination bytes and recoverable
original settings; application runtime contains no flat-format compatibility path.

## Profile format and lifecycle

The current schema is revision 39. Format 34 is the owner-adopted Alembic baseline;
small forward changes migrate existing work through the registered 34 -> 35 -> 36 ->
37 -> 38 -> 39 chain. Exact unstamped format 34 receives verified migration metadata only
through writable adoption. Read-only access never stamps or upgrades an older
revision. Pre-baseline, 1.x, unknown, damaged and newer formats are refused before
writable initialization; this cutover adds no migration or alias for them.

Revision 39 adds selected transfer-change receipts and explicit decision/protection
history while preserving every pre-existing logical row and financial revision.
No transfer is matched or posted by migration. Profile activation remains separate
from testing on disposable copies.

Revision 38 replaces redundant journal and transfer-movement JSON with complete
typed immutable records and compact selected-command receipts. It preserves
existing identity, revision, financial decisions and historical proofs through an
atomic migration with exact logical-row reconstruction. See the
[single-store contract](client-unified-store.md#profile-format-and-lifecycle).

Revision 35 adds portable matching identities, typed acquisitions, budget targets
and value acknowledgments. Revision 36 adds contextual tags and independent tag
metadata/receipts. Revision 37 adds independent review-column and kind-style
presentation settings. Prior schema fingerprints and authored rows remain
unchanged by those additive migrations. A failed migration preserves the profile
for recovery; it never authorizes an automatic reset. Difficult restructuring or
a reset requires explicit owner authorization. The
[single-store contract](client-unified-store.md) defines the transaction, backup
and restoration guarantees.

One cancellable service admission passes from chooser to window; ordinary views
and financial preflight read admitted SQL facts. The default-on full startup audit
verifies original/evidence parity. Disabling it selects pinned structure,
integrity and metadata checks and explicitly trusts saved relational facts on the
next initial open. Outside-change readmission, explicit audit and recovery remain
full. Inspection, audit and decoder diagnostics retain their separate verification
boundaries; a fast open is not a complete capture or historical-coverage claim.

Worker, fixture-verification, offline and native dependency diagnostics dispatch
before ordinary GUI startup. Offline sessions use synthetic disposable data and
deny networking. The earlier [runtime packet](work/2026-10-26-v2-runtime-cutover.md)
records dated checks; it does not prescribe a current copied-runtime handoff.

## Development review policy

Follow the project-wide [design and human-review policy](../AGENTS.md#design-and-human-review)
and [workflow](../.agents/skills/parsetrail-workflow/SKILL.md). Desktop development
includes agent design and inspection of the implemented UI. Consolidated human
review remains at V2-UX without per-feature owner approval. Keep agent
verification, actual owner acceptance and release authorization distinct.

Use public synthetic/disposable profiles for development. Same-file cutover
characterization preserves exact schema/data/IDs/digests and successful durable
receipt retries; restored copies retain their different physical authority and
must not accept a preview bound to another path or inode. Golden expectations are
frozen before renaming and are not regenerated to accommodate changed behavior.
No development fixture authorizes access to private owner data.

## Evidence and accounting rules

- Retain original bytes/digests, exact parser declarations/revisions, engine and
  extractor versions, raw fields, signed minor units, typed dates and locations.
  Parser output and account matching do not authorize journal entries.
- Distinguish statement periods from activity spans and observed, derived,
  assumed and unknown values. Missing history is not zero activity.
- Post reviewed supported interpretations with balanced entries and unique active
  evidence consumption. Expense/refund, income, transfer/card payment, loan
  components and openings retain their distinct rules. No balancing plugs.
- Preserve immutable imports and append-only original/reversal/replacement
  history. Exact-source retries reuse saved facts; reparse comparison cannot
  overwrite authored history.
- Retain revised/overlapping sources for explicit
  [occurrence review](client-source-overlap.md). Detection and supported atomic
  posted-repeat repair do not claim complete deduplication.
- Reports and exports share ledger date/account/currency scope and show pending,
  uncovered and qualified work. Internal transfers and card repayments create no
  second expense. Capture, arithmetic, allocations, reconciliation, calendar
  coverage and freshness are separate claims.

The [ledger contract](client-ledger-contract.md) defines accounting meaning.
Unsupported interpretations remain visible and unposted; unexplained history
must not become invented income, spending, interest or equity.

## Parser and decoder direction

The shipped finite engine consumes signed versioned JSON definitions and uses
fixed client-owned bounded workers. All current parser families, including recent
Citi, remain in first-release scope. CSV/PDF use the authenticated import pipeline;
XLSX decoding remains an isolated synthetic-tested capability, not an admitted
workspace format. The [parser contract](client-parsing.md) and
[family inventory](client-parser-inventory.md) own those qualifications.

Native limits, packaged pipes, source parity, full-page capture and installed
trust remain separate claims. Record only platforms actually checked. DEC-2
permits local signed-catalog installation for the first release and defers the
catalog service to separately scoped later work.

## Implementation chunks

[ROADMAP.md](../ROADMAP.md#initial-20-milestones) owns milestones and dependencies.
This heading preserves earlier links rather than a second work queue. The
[archived plan](work/archive/2026-10-25-client-v2-cutover.md#implementation-chunks)
retains earlier implementation and owner-acceptance history.

## Cross-source occurrence safeguard ? October 25, 2026

The current [occurrence contract](client-source-overlap.md) owns the rules. Its
[work record](work/2026-10-25-v2-source-overlap.md) records dated verification.

<a id="release-boundary"></a>
<a id="current-stopgo-decision"></a>
## Release boundary and current stop/go decision

Source cutover and agent verification do not establish a shipped release or owner
acceptance. Production signing, publication, deployment and daily-profile
activation require their selected scope and authorization. The
[release checklist](../ROADMAP.md#release-checklist) owns remaining integrated UX,
supported-platform, production-catalog and installed/offline gates.

Forecasting, new ML insights and complete historical loan reconstruction remain
later work. The [historical action comparison](client-menu-inventory.md) keeps
approved initial-release deferrals visible without retaining the old application.

<a id="client-20-clean-profile-cutover-plan"></a>
Earlier heading links refer to the historical snapshot linked above.

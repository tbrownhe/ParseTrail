# ParseTrail Client

ParseTrail's maintained desktop client is a local ledger/evidence workspace for
Windows x64 and Intel macOS. Supported statement imports retain original bytes
and provenance; account assignment, review, corrections, transfers, tags and
reports operate on one local SQLite profile. The
[Getting started guide](../docs/client-getting-started.md) describes the current
user journey. [ROADMAP](../ROADMAP.md) owns remaining product and release scope.

The [sole-client cutover](../docs/work/2026-11-30-sole-client-cutover.md) retires
the former application to Git history and adopts editable checkout execution.
Terminal entry and preserving same-profile adoption are implemented and verified.
Production signing, publication, owner acceptance and installed-candidate
platform checks remain separate actions.

## Requirements

- Python 3.13.15, provisioned by uv from `.python-version`.
- [uv](https://docs.astral.sh/uv/) 0.12.5 or newer.
- Locked PySide6 Essentials/Addons 6.11.2 and Qt 6.11.2.
- Windows 10 1809 or newer, or macOS 13 or newer for the packaged Qt runtime.

Native release targets are `windows-x86_64` and `macos-x86_64`. The lock also
resolves arm64 dependencies, but native Apple Silicon development/acceptance
remains deferred until hardware is available. Linux source execution is
experimental. NSIS and create-dmg are needed for native packaging, not ordinary
source execution.

Packages include the PySide/Qt third-party notice and LGPLv3 text. Keep Qt
libraries dynamically replaceable when changing the packaging layout.

## Run and test

Run the following from the repository root for one-time locked setup:

```bash
uv python install 3.13.15
uv sync --project client --extra dev --frozen --python 3.13.15
```

The package is installed editable. The ordinary command is:

```bash
uv run --project client --no-env-file --frozen parsetrail
```

The same entry is available through Python:

```bash
uv run --project client --no-env-file --frozen python -m parsetrail
```

New/Open/Restore and recent profiles appear when `--profile` is omitted. Opening
a recent profile requires an explicit action; selection alone never opens it.
Cancellation leaves profile/catalog/preferences unchanged. New previews
`Documents/ParseTrail/<name>/profile.db`; creation is deliberate through New or
`--profile NEW_PATH --create-profile`.
Unknown options and incomplete arguments are rejected before GUI/configuration
imports. `parsetrail --help` lists the supported options.

An ordinary existing-profile launch needs only its database path:

```powershell
uv run --project client --no-env-file --frozen parsetrail --profile "C:\ParseTrailData\Personal\profile.db"
```

Settings have explicit owners:

| Scope | Windows default | Contents |
| --- | --- | --- |
| This profile | Beside `profile.db`: `profile-settings.json`, `Originals/` and view sidecars | Matching/date permissions, import automation, filing and profile presentation |
| Application | `%APPDATA%/ParseTrail/settings.json` | Import preview/original-view preferences and default-on full startup audit |
| This computer | `%LOCALAPPDATA%/ParseTrail/settings.json` and `state.json` | Worker cap and separate recent-profile/window state |
| Installed parsers | `%LOCALAPPDATA%/ParseTrail/catalog/` | Persistent signed catalog/releases; outside disposable `cache/` |

Defaults resolve through OS locations, without creating directories or looking
for previous workspace names. macOS uses Application Support (machine state in
its `ParseTrail/Local` subfolder), Caches and Logs; Linux uses XDG config/data/
state/cache roots. For nondefault database filenames, settings/view sidecars use
the database stem, so adjacent separate databases do not share profile settings.
The database retains accounts, categories, tags, budgets, reviews, journals,
embedded originals and database-backed presentation metadata.

Use `--profile-settings`, `--app-settings`, `--machine-settings`, `--catalog-cache`
and `--catalog-trust` for explicit isolated overrides. The ambiguous
`--preferences` flag is removed. Missing scope files use current defaults;
malformed files refuse rather than resetting choices. Changes publish one scope
atomically and retain exact combined-file stale-consent checks. Settings and
Profile → Data locations and privacy expose scope and copyable effective paths.

Existing flat configuration is adopted once with the explicit developer tool
`devtools/local_profiles/adopt_configuration.py`; it preserves source settings
and the exact selected catalog/public keys in a configuration backup, verifies
profile/Originals preservation, then archives the obsolete configuration inputs.
The application has no automatic earlier-file lookup or permanent fallback.

If substituting a PowerShell variable such as `$profileRoot` in these paths,
assign it in the same terminal session before running the command. An unset
variable turns `"$profileRoot\catalog-public-keys.json"` into a path beginning
with `\`, omitting the intended directory. Literal absolute paths avoid that
dependency.

`--catalog-trust PATH` reads the existing release-public-key JSON format through
`load_trusted_catalog_keys`. Missing, malformed, empty, duplicate or mismatched
keys fail closed. Both the chooser and explicit-profile startup use the selected
keys. Without an override, an explicitly provisioned
`%APPDATA%/ParseTrail/catalog-public-trust.json` is used if present, otherwise
bundled public trust. Invalid provisioned trust refuses; it never falls back.
Trust is never selected from a profile folder automatically. Keep private signing
keys out of this file; catalog signatures, hashes and sequence checks remain mandatory.

From an unrelated working directory, point uv at the checkout's client project:

```bash
uv run --project /path/to/ParseTrail/client --no-env-file --frozen parsetrail --help
```

No per-run runtime copy, `PYTHONPATH`, root `.env` or build metadata is required.
The running client and its decoder children use the installed checkout. Close it
before editing/switching code or syncing its environment, then restart it.
Daily-profile adoption is a distinct preservation check in the cutover record;
development uses explicitly isolated synthetic/disposable data.

Run the retained client suite from the repository root:

```bash
uv run --project client --no-env-file --frozen python -m pytest client/tests -q
```

Focused startup and source-worker checks:

```bash
uv run --project client --no-env-file --frozen python -m pytest client/tests/test_main.py client/tests/test_terminal_entry.py client/tests/test_worker_entry.py -q -p no:cacheprovider
```

For the import-to-reviewed-spending journey:

```bash
uv run --project client --no-env-file --frozen python -m pytest client/tests/test_qt_journey.py client/tests/test_qt_category_navigation.py -q -p no:cacheprovider
```

The default journey mode renders offscreen. To retain native screenshots and
runtime metadata on the current platform:

```bash
uv run --project client --no-env-file --frozen python -m pytest client/tests/test_qt_journey.py client/tests/test_qt_category_navigation.py --journey-native --journey-artifacts scratch/qt-journey-review -q -p no:cacheprovider
```

Each case uses synthetic data and an isolated process, with raw failures,
crashes and timeouts propagated to its parent. Screenshots/runtime metadata
record the actual Qt platform and font; inspect readability, clipping, scope,
confirmation meaning and keyboard focus. These checks do not attest owner
acceptance, assistive-technology behavior or another platform's native behavior.
The owner-retained [Qt crash diagnostic archive](../devtools/qt_heap_crash/README.md)
is preserved separately with historical names/bytes and is outside normal test
discovery.

## Local profile and exact financial values

One authoritative SQLite profile contains embedded original bytes, immutable
source facts, durable unposted transaction candidates, saved decisions, tags and
posted journals. Current format 37 evolves from the format-34 Alembic baseline.
Forward migrations preserve existing work; earlier/unknown/damaged/newer formats
are refused according to the [profile lifecycle](../docs/client-cutover.md).
Migration failure does not authorize a reset, reimport or row copying.

Money is represented in integer minor units with exact conversion at input
boundaries. USD is the admitted currency. Calendar dates retain source meaning;
source, accounting and estimated dates remain distinguishable. Missing balances,
incomplete coverage and unavailable checks stay unknown. Transfers and card
repayments move value between accounts without creating a second expense.
Imported source evidence, reviewed interpretations, allocations, reconciliation
and calendar coverage remain distinct.

The [single-store contract](../docs/client-unified-store.md) and
[transaction architecture](../docs/client-transaction-architecture.md) define
admission, materialized facts, consistency and revision invalidation. One
profile service owns its database connection and mutation queue. Routine views
read admitted SQL facts; explicit audit, recovery and evidence inspection retain
deeper checks. Saved presentation cannot grant financial write authority.

## Imports and recovery

Imports use a verified finite parser catalog. Recognition, extraction, account
assignment and financial review are separate steps. New or ambiguous source
accounts require confirmation. Supported routine matched imports can proceed
without a preview under the saved attention policy; concrete financial defects
still require review. Before the first import, Getting started exposes eligible
loan-payment posting and statement-value recording settings. New preferences
enable both; saved choices are preserved. Estimated posting dates and abbreviated
account matching have separate permission controls.

Import workers prepare data away from the GUI thread with bounded CPU/memory
budgets and cooperative cancellation. Prepared bytes and captured source/catalog
identities are checked when confirmed; changed inputs require a fresh decision.
Successful import retains original bytes and exact source locations in the
profile, making recovery independent of the original intake path. An import
alone does not establish reviewed spending or reconciliation.

Managed Originals is a separate local filesystem collection. On Windows,
successful imports publish and verify a managed copy before intake cleanup;
exact duplicates are removed only after verification. Failed/skipped inputs stay
in place. A filesystem failure after persistence is shown as a pending filing
outcome with copyable recovery information; retry does not duplicate financial
rows. Safe filing on other platforms remains a separate gate and retains intake
when safe cleanup is unavailable. Recursive import scope is explicit; no folder
watcher or cleanup journal is implied.

**Open original** uses retained bytes in a built-in read-only PDF/text viewer.
OFX/QFX and supported structured CSV exports provide literal Original text and
Parsed records with located fields. Installed signed declarations determine
supported formats. The [evidence choices contract](../docs/client-evidence-selection.md)
explains how overlapping documents remain retained while only selected evidence
contributes financial capacity.
**See in original document** resolves selected SQL provenance to original
locations. These paths avoid reparsing every source and reject stale reads on
selection/profile changes. PDFs use memory-backed devices with explicit
GUI-thread disposal; passwords remain session-only. Saving an original recovery
copy is an explicit filesystem action.

Profile backup/restore uses verified local copies. Restore writes a new
selection rather than overwriting the active profile. Embedded originals are
included; the separate catalog, preferences, view/import sidecars and filesystem
Originals collection need their own preservation. Backups and exports are local
plaintext. See the [privacy inventory](../docs/privacy-and-data-flow.md) and
lifecycle contract before handling real data.

## Application service boundaries

The main workspace provides Documents, Accounts, Review, Transfers, Budget and
Reports. Documents and Accounts expose source/account labels, periods and
retained originals. Global pending review and statement review share financial
services and explicit staged confirmation. Corrections and withdrawals keep
source evidence and saved history. Transfer resolution and loan/asset-specific
review retain their separate eligibility and confirmation requirements.

MOHELA history/detailed exports use **Loan activity** from the selected transaction's
**Review loan activity…** action or statement review. Payments preserve printed
principal and interest and can match the paying bank later. Disbursements require
an evidenced destination: explicitly classified school-direct expense with a
supporting reference, or a selected receiving bank account whose actual receipt
is matched separately. Unknown destinations and unsupported capitalization remain
unreviewed. Activity dates are not reported posting dates; their assumed use keeps
the explicit date permission and qualifiers. Saved history, source inspection and
whole-event withdrawal remain available. Existing profiles use the preserving
schema-40 migration; there is no reimport or database reset.

The Loan activity page shows source-row completion counts and filters for
payments, disbursements and evidence-limited activity. **Next unreviewed** moves
through the visible activity in table order without saving anything. Reviewing
a selected MOHELA or Capital One payment carries that payment into its own draft;
Wells Fargo keeps its multi-component selection. Saved payments retain their
whole-event history and correction scope. Transfers keeps the selected activity
visible while preparing profile-wide matches, with an activity bar, a return to
the loan page and a clear explanation when bank evidence is still needed.
If a payment save has an unconfirmed outcome, reload saved history before another
financial action; the app does not replay the save automatically.

Transaction search in both profile and statement review defaults to Description.
Use **Search in** to choose another column or **All fields** explicitly. When
Description has no results, profile review offers explicit account-name or
all-field search recovery; other filters and the pending tab continue to apply.
The **Saved type** and **Saved category** filters are separate from the
New choice editor: these follow confirmed classifications, including saved
transfer designations, and never staged replacements. Expense/refund and
income/adjustment families keep related directions discoverable; categories
retain their identity when renamed. **Reviewed** and **All transactions** show
one combined list across directions; **Needs review** retains the compatible
queues and its remembered draft. Filtering preserves hidden staged choices but
never selects newly visible rows implicitly. **Reset filters** clears the profile
search, account, classification, date, kind and tag restrictions while retaining
the current review mode, pending tab and staged choices. Long-running profile
requests show an indeterminate activity bar, without an estimated completion
percentage.

Description grouping is local presentation: exact matches or optional offline
TF-IDF/DBSCAN similarity suggest wording groups. Grouping does not establish a
payee, category, duplicate or future-import rule. Search and sorting project
existing results; scope changes can recalculate groups. Explicit selected IDs
and staged choices survive relevant refreshes, cancellation and qualified
fallbacks. Resource limits remain visible beside affected results.

Categories, monthly budget rates and transaction tags are local authored data.
Tags organize/filter reviewed activity without changing its financial meaning.
Budget and Reports include existing reviewed spending/income and account-position
tables, with pending activity, coverage and dated/unknown values qualified.
Accounts provides selected-account Overview, Activity and Documents. Reconstructed
daily balances carry an eligible dated reference through reviewed activity and gaps,
with explicit basis/coverage qualifications. Missing references have a nonposting
entry workflow; reviewed books and source observations stay distinct. Tangible charts
separate observations, annual-rate estimates and ownership history. Exact tables
and existing original/review/correction workflows remain available. Initial
overview/chart reads share one verified snapshot; range-only changes read history
alone. See [the Accounts guide](../docs/client-getting-started.md).
Cross-account spending/net-worth plots and a budgeting
dashboard are the next reporting phase. Model training, recurring-charge
detection and desktop server login/contribution remain deferred in
[ROADMAP](../ROADMAP.md); retained release tooling and credentials primitives
do not imply those desktop features are available.

Core services own financial validation and transactions. GUI adapters own
prompts, progress, cancellation, original presentation and external launching.
Workers receive data/paths/IDs rather than widgets; database connections are
created and closed by their service owner. Confirmed writes survive view
closure and are reconciled before the UI claims success. Follow
[AGENTS.md](../AGENTS.md#pyside6-engineering-rules) for QObject affinity,
completion/cleanup and GUI-thread destruction.

Queued PDF status/password handlers keep UI work outside the native load stack
and reject stale callbacks. Task windows own their focus filters. Do not restore
application-wide widget discovery or rely on Python collection to choose a
widget's destruction thread. Bounded source/native checks and historical fixes
are evidence, not a claim of universal long-session heap safety.

## Offline parsing and catalog trust

With a verified local catalog, ordinary imports and financial analysis require
no service connection. There is no automatic desktop catalog/update/login flow
in the maintained workspace. Install signed catalog releases explicitly; preserve
the catalog and matching public trust when adopting an existing profile.

Finite declarations select supported engine operations for admitted statement
families. Original bytes, admitted definitions, exact money/date values,
locations and provenance remain inspectable. Zero/ambiguous recognition and
unsupported operations fail explicitly. Description matching uses bundled
English stop words and corpus-free tokenization; heavy NLP dependencies load
only when requested. Freezer hooks exclude ambient user corpora. See
[the parsing contract](../docs/client-parsing.md),
[parser inventory](../docs/client-parser-inventory.md) and
[local audit tools](../devtools/local_statements/README.md).

Catalog preparation/signing tooling is separate from source startup:
`scripts.catalog_prepare` prepares unsigned bytes and review facts;
`scripts.catalog_release` signs reviewed catalog bytes with an explicitly
selected offline key. Unsigned preparation cannot activate a catalog. Production
signing requires its own authorized release scope. Public synthetic tests use
fresh in-memory keys scoped to disposable profiles, never a tracked trust override.

The real-entry offline diagnostic uses temporary synthetic profiles, scoped
fixture trust and denied networking. Its `fresh`, `cached` and `network-failure`
modes exercise chooser create/open/restore, painting, import/retry, reviewed
expenses and backup/recovery. An existing report path is refused:

```bash
uv run --project client --no-env-file --frozen parsetrail --offline-session-smoke-test fresh --offline-smoke-report /path/to/new-report.json
```

The native-library/provenance diagnostic is separate:

```bash
uv run --project client --no-env-file --frozen parsetrail --runtime-smoke-test
```

Both are engineering diagnostics. Source execution uses checkout assets and
ordinary development provenance; frozen installers retain strict embedded
build-metadata checks. Neither diagnostic supplies owner acceptance or release
authorization. See [offline acceptance](../docs/client-offline-acceptance.md).

## Build and release the desktop installer

The [desktop release guide](../docs/client-releases.md) owns normal release
operations: GitHub Actions builds both native targets; `scripts.desktop_release`
retrieves, verifies, signs and promotes the same installer bytes through a saved
paired release record. Signing stays on the trusted local computer. Accepted
historical installers can be adopted unchanged under that guide; the current
source cutover does not publish or replace them.

Native builders require a clean matching version/tag, exact locked interpreter,
nonempty public trust and target architecture. Windows requires PE32+ AMD64;
Intel macOS requires a thin x86_64 Mach-O. Before packaging, frozen smoke verifies
embedded build metadata, native dependency operations and real-entry offline
sessions. Build-only modes require no private key and produce installer/build
records; they preserve architecture and smoke gates.

Local builder diagnosis, from `client/`, uses:

```powershell
uv run --no-env-file --script scripts/release_bootstrap.py `
  --config release-config.json client --platform windows-x86_64
```

```bash
uv run --no-env-file --script scripts/release_bootstrap.py \
  --config release-config.json client --platform macos-x86_64
```

Windows requires NSIS installed normally, with `makensis.exe` discoverable on
`PATH` or at its standard location. No `MAKENSIS_PATH` override is used. Local
builders stop at a dry run; publication of saved verified output is a separate
explicit action. A failed or uncertain activation must reconcile the remote
pointer before retry. See [publication](../docs/artifact-publication.md) and
[rollback](../docs/artifact-rollback.md).

### Intel Mac release gates

Install Apple command-line tools and the native prerequisites:

```bash
brew install openssl@3 rust pkg-config create-dmg
```

Inspect the toolchain without a signing key or project sync:

```bash
uv run --no-env-file --script scripts/macos_release.py preflight
```

The preflight records the Intel target, running macOS, compiler/SDK, OpenSSL
static inputs, Rust/Cargo, pkg-config and create-dmg. Source dependency builds
use explicit static OpenSSL inputs. The final builder reinstalls cryptography
without reusing a cached locally built dynamic wheel; subsequent project
commands use `--no-sync` to preserve the inspected environment.

Before DMG creation, the Mach-O library audit rejects absolute workstation
library paths, unresolved/escaping bundle references and dynamic OpenSSL linkage.
The frozen native smoke has a 30-second deadline and sanitized environment/PATH;
three real-entry offline sessions have 75-second deadlines each. Inventory
records preserve the actual toolchain, architecture and smoke results.

Apple signing/notarization is separate from ParseTrail's artifact signature and
is not yet enabled. Native installed/offline testing and the environment
without build tools require their actual platform evidence. Source checks,
static inspection and sanitized PATH alone do not attest those outcomes.
Preserve existing OS credential-service, bundle and installer upgrade identities
through source renaming. The [release contract](../docs/client-release-contract.md),
[roadmap checklist](../ROADMAP.md#release-checklist) and
[acceptance record](../docs/engineering-acceptance.md) own candidate-specific gates.

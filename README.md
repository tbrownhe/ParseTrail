# ParseTrail

ParseTrail is a local-first personal-finance desktop application. It imports
supported PDF, CSV, OFX and QFX statement formats into a local SQLite profile,
retains original evidence, and supports explicit account assignment, transaction
review, corrections, transfers, tags, budgets and scoped ledger reports.
Ordinary financial data and analysis stay on the user's device.

There is one maintained desktop client. Run its editable package directly from
the checkout; the former application is available in Git history. The
[sole-client cutover](docs/work/2026-11-30-sole-client-cutover.md) is implemented
and verified, including preserving adoption of the same existing format-37
profile, catalog, public trust and configuration. Native/platform owner acceptance
and production release remain separate gates.

## Run from the checkout

From the repository root, perform the one-time locked setup:

```bash
uv python install 3.13.15
uv sync --project client --extra dev --frozen --python 3.13.15
```

Start ParseTrail:

```bash
uv run --project client --no-env-file --frozen parsetrail
```

The equivalent module entry is:

```bash
uv run --project client --no-env-file --frozen python -m parsetrail
```

Startup offers New, Open, Restore and explicitly selected recent profiles; it
does not reopen the last profile implicitly. New profiles default to
`Documents/ParseTrail/<name>/profile.db`, with portable profile settings and
Originals alongside. App preferences use the OS configuration folder; machine
settings, recent/window state and the installed signed catalog use local app
data. Existing profiles can normally be selected with `--profile` alone.
Use disposable profiles and explicit isolated settings for development.
See [the client guide](client/README.md#run-and-test) for complete examples,
public-key trust selection, and startup from another working directory.

Source execution uses this checkout for the process lifetime. Close the client
before editing or switching its code or synchronizing its environment, then
restart it. No copied runtime, `PYTHONPATH`, root `.env`, or frozen-build metadata
is required for ordinary source startup.

## Current workflow and remaining scope

Documents and Accounts provide source discovery and retained-original viewing.
Review supports staged bulk transaction decisions and explicit confirmation,
with corrections and saved history. Transfers and loan-specific tasks retain
separate accounting meaning. Tags and remembered table layouts support local
organization. Budget and Reports provide existing monthly tables, reviewed
spending/income, account positions and supporting detail, with pending activity,
coverage and unknown values qualified beside the results.

Asset history records gifts received/given, retirement, sales and losses with optional
insurance claims and bank/lender payouts where applicable. Estimated net worth uses
owned tangible estimates separately
from qualified journal positions; missing values stay explicit and assets count once.

The [Accounts workspace](docs/work/2026-12-06-accounts-workspace.md) provides
selected-account Overview, Activity and Documents, with reconstructed daily balances,
distinct observed/reviewed facts and tangible valuation/ownership charts. Exact
details and existing
review/correction actions remain available from the account context.
Select multiple accounts to compare balances in overlaid or stacked charts with
locked date axes, per-account measures and retained source navigation.
Evidence-assisted account closure links final activity, records a qualified
zero/unknown terminal balance and retains correction/reopening history.
Accounts with an existing supported zero skip payoff searching and can retain an
unknown actual closure date without inventing a new balance observation.
Profile-local account continuity can join specific compatible statement identities
across institutions after explicit review, retaining original owners and narrowly
scoped future matching. Institutions themselves remain separate.
The [effective-evidence contract](docs/client-evidence-selection.md) separates
retained documents from financial use when overlapping exports supply better
detail. Supporting evidence adds no money; saved reviews retain their financial
basis. Structured investment records remain distinct from ordinary cash activity.
Vanguard transaction exports use QFX; its experimental CSV importer is retired.
Accounts exposes QFX investment evidence and supported dated portfolio totals.
An observed QFX zero can support account closure with an unknown actual closure
date, without creating a historical zero or posting money.
Cross-account spending/net-worth plots and a budgeting dashboard follow in
[ROADMAP](ROADMAP.md). Payoff estimates are deferred. Model training,
a recurring-charge detector and desktop server login/contribution are deferred
product work. Their former implementation does not establish current capability.
The [Getting started guide](docs/client-getting-started.md) describes the
implemented import-to-review journey; [TODO](TODO.md) identifies selected work.

Windows x64 and Intel macOS are the desktop development/release targets. Native
Apple Silicon work is deferred until test hardware is available. Linux source
execution remains experimental. Source tests and development artifacts do not
establish installed-candidate acceptance on another platform.

## The three data boundaries

```text
ordinary statement -> desktop parser -> local SQLite profile
                                      + managed Originals

explicit confirmed contribution -> encrypted submission -> API

public website/dashboard -> account/artifact/submission API
                            -> PostgreSQL + ciphertext files
```

- **Local finance:** original bytes, extracted facts, account identities, reviewed
  decisions, journals, tags and presentation remain local. Profiles, managed
  Originals, exports and backups are ordinary unencrypted local files. Device
  encryption, filesystem permissions and backup protection govern that storage.
- **Explicit contributions:** the service accepts statements only through a
  separate confirmed, encrypted contribution flow. Decrypted contributed bytes
  stay in process memory. Contribution metadata remains server-visible. The
  maintained desktop's contribution interface is deferred.
- **Account and artifact service:** FastAPI/PostgreSQL supports the React
  account/admin dashboard, public artifact hosting and explicit contributions.
  It does not receive ordinary profile data or local analysis.

See [Privacy and data flow](docs/privacy-and-data-flow.md) and the
[threat model](docs/threat-model.md) for the detailed boundaries and limits.

## Parser and artifact trust

The client uses a finite declaration/evidence pipeline and a signed parser
catalog. Definitions select supported engine operations; downloaded definitions
are data rather than executable Python plugins. Exact catalog bytes, signatures,
trusted public keys, definition hashes and release sequence are checked before
activation. The original and the admitted definition remain available for audit.
See [the parsing contract](docs/client-parsing.md).

Desktop installers also have signed immutable release manifests. Signing
credentials remain offline and separate from public hosting and CI. An external
`--catalog-trust PATH` selects an existing public-key file through the same
strict loader; it does not authorize unsigned catalogs or signing-key discovery.

## Performance and preservation

Development follows the [performance rules](AGENTS.md#performance-and-optimization):
queryable source facts, saved review decisions and atomic journals are distinct
phase outputs. Set-based SQL and revision-bound snapshots support routine reads;
imports, audits, recovery and evidence inspection keep their own verification.
Expensive operations use cancellable workers and reject stale completions.

Money uses exact minor units, dates retain their meaning, and unknown stays
unknown. Transfers and card repayments create no second expense. The profile
has forward Alembic evolution from baseline 34; current format 51 carries forward
without reset or reimport. See the [transaction architecture](docs/client-transaction-architecture.md),
[single-store contract](docs/client-unified-store.md) and
[profile lifecycle](docs/client-cutover.md).

## Repository map and development

- `client/`: PySide6 desktop client, ledger/evidence services and release tooling.
- `backend/`: FastAPI account, artifact and encrypted-contribution service.
- `frontend/`: React account and administrative dashboard.
- `website/`: static public website and download listings.
- `devtools/`: local parser diagnostics and synthetic development tools.
- `scripts/deployment/`: server build, deployment, smoke and rollback tooling.
- `docs/`: component contracts, operator guides and dated work evidence.

Start with [contributor setup](development.md), [agent guidance](AGENTS.md),
[desktop architecture and checks](client/README.md),
[backend operations](backend/README.md), and [server deployment](deployment.md).
[Roadmap and release gates](ROADMAP.md), [work records](docs/work/README.md),
[desktop releases](docs/client-releases.md) and
[historical acceptance](docs/engineering-acceptance.md) distinguish implemented
behavior, agent verification, owner acceptance and release authorization.
Published artifacts and historical acceptance are separate from this checkout
cutover; source changes do not update installed applications automatically.

## Contributing

Bug reports, public synthetic parser fixtures and pull requests are welcome.
Keep real statements, client databases, credentials, signing keys, decrypted
server submissions and browser authentication state out of Git. Work with
synthetic/disposable profiles or specifically authorized isolated fixtures.
See [SECURITY.md](SECURITY.md) for vulnerability reporting.

## License and origins

ParseTrail is MIT-licensed. The server/dashboard began from the
[Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template),
and the public site's visual design began from an [HTML5 UP](https://html5up.net/)
template. Both have since been substantially modified.

# ParseTrail development guide

This guide starts from a clean checkout. Windows x64 and Intel macOS (x86_64) are
the active desktop development platforms. The owner has an Intel Mac; native
Apple Silicon (arm64) work is deferred until test hardware is available and does
not block Windows/Intel releases. Linux source execution is useful for development,
but its packaging, desktop integration, and credential-store behavior are still
experimental.

## Engineering contracts

These constraints apply when changing any component:

- Decrypted contributed statements exist only in process memory, including in
  developer tools. Never write those bytes to temporary files, logs, reports, or
  the workstation. Ordinary user-selected local statements and managed archives
  have the separate storage policy in [Privacy and data flow](docs/privacy-and-data-flow.md).
- Authenticate parser catalogs and installer artifacts with the offline public
  trust configuration before activation. The public server and CI never receive
  private signing keys. Ordinary financial data and analysis remain local.
- A failed import must not move the only source and then roll back its database
  transaction. Preserve the [client import/recovery contract](client/README.md#imports-and-recovery).
- Automated tests must not discover or connect to production through the root
  `.env`. Backend teardown removes only records created by the test run; the
  isolation suite checks that a pre-existing sentinel survives. Client tests use
  a temporary profile and null keyring.
- Preserve exact money values and typed dates. Do not introduce binary floating
  point into financial storage or calculations; chart presentation is an explicit
  conversion boundary.
- Keep database connections and mutations in headless application services, with
  explicit transaction ownership. The client profile service owns its SQLite
  connection; backend services own SQLAlchemy sessions. GUI adapters own prompts,
  progress, cancellation and external launching.
- Breaking API, schema, parser-contract and client changes are permitted. Provide a clear
  migration, restore path, or compatibility error instead of silently admitting
  incompatible data.

Existing confidential local-test fixture authorizations remain valid for
task-relevant inputs explicitly identified by the request or prior owner decision.
Do not load or enumerate root `.env` to discover inputs or widen that scope.
Fixture authorization does not let automated suites load production database
settings. Use disposable copies for authorized mutating fixture checks, keep live
sources/profiles read-only, and commit only synthetic fixtures or redacted evidence.

For agent scope, coordination and review, follow [AGENTS.md](AGENTS.md) and
[parsetrail-workflow](.agents/skills/parsetrail-workflow/SKILL.md). The same team
supports client, API, dashboard, website, tooling and documentation work. Start
from the current request and relevant component contracts; consult [ROADMAP](ROADMAP.md)
and [TODO](TODO.md) for affected planned work and release gates. An empty board
does not block explicitly requested maintenance or investigation.

Check the actual branch and applicable component handoff/release contracts.
Keep concurrent writers coordinated; do not switch branches under other work.
A client-only task does not select service changes, while an explicitly scoped
full-stack task can coordinate multiple components. Historical branch names,
completed programs and old handovers do not select or forbid new requested work.

Substantial UI work includes agent design review and inspection of the actual
Qt/browser result, with proportionate usability and accessibility criteria.
Follow the [design and human-review policy](AGENTS.md#design-and-human-review);
new features and UI changes do not require per-feature owner approval. Preserve
specific native, installed/offline and release gates; record actual tested
platforms and actual owner feedback separately from agent checks.

For Windows Computer Use against the source client, use the existing locked
`client/.venv/Scripts/pythonw.exe` GUI interpreter with an explicitly isolated
profile and settings. Evaluate its returned window through normal app policy;
do not rename binaries or change policy to evade a denial. The console
`python.exe` and GUI `pythonw.exe` received different app decisions in the
[MOHELA populated discovery attempt](docs/work/2026-12-02-mohela-loan-activity.md).
That result does not require a copied runtime or change the normal terminal
startup command. Record the actual executable, interactive outcome and shutdown
evidence separately from scripted Qt checks and static screenshot reviews.

When launching through Codex shell tools on Windows, the workspace sandbox can
place GUI processes outside the interactive desktop: Qt reports a visible window
while both the user and Computer Use cannot find it. The guided-loan retry
confirmed that the same existing `pythonw.exe -m parsetrail` command, isolated
profile and settings become visible with authorized `require_escalated` execution.
Use that interactive execution context for these GUI launches and continue to
respect the normal Computer Use app policy. Sandbox-native widget captures alone
do not establish that the user can see or interact with the window.

Use one [work record](docs/work/README.md#packet-template) for substantial scope,
decisions and verification. Update affected contracts and roadmap/TODO entries
when applicable; keep validation details in the record and historical archives
unchanged. Small edits can use a concise existing entry.

Optimization work follows the [performance design rules](AGENTS.md#performance-and-optimization).
Establish a representative isolated baseline and a budget for the complete user
journey before changing implementation. Separate cold startup, warm repeated work
and populated-data scaling; identify query, decoding, construction, computation
and UI costs. Verify invalidation, exact effects, stale-result rejection,
cancellation, resource bounds and recovery alongside the measured gain. Record
relevant latency, memory and query/decode counts with actual platform limits in
the same work record. The client uses schema 34 as its forward Alembic baseline. Small
schema changes migrate existing work; a difficult restructuring/reset requires
explicit owner authorization under the [profile lifecycle](docs/client-cutover.md).

## Prerequisites

- Git
- [uv](https://docs.astral.sh/uv/) 0.12.5 or newer
- Docker Desktop on Windows/macOS, or Docker Engine with Compose on Linux, for
  backend/full-stack development
- Node.js 22.22.0 and npm for dashboard work (`frontend/.nvmrc` records it)

Release-only tools are documented under [Native release prerequisites](#native-release-prerequisites).
They are not needed to run tests or the application from source.

Clone the repository and confirm that it starts clean:

```bash
git clone https://github.com/tbrownhe/ParseTrail.git
cd ParseTrail
git status --short
```

Do not put real statements, SQLite databases, credentials, signing keys, or
Playwright authentication state in the checkout.

## Desktop client

From the repository root, provision the exact Python patch release and install
the editable package using the cross-platform lock:

```bash
uv python install 3.13.15
uv sync --project client --extra dev --frozen --python 3.13.15
uv run --project client --no-env-file --frozen parsetrail
```

The equivalent module command is:

```bash
uv run --project client --no-env-file --frozen python -m parsetrail
```

Startup opens the New/Open/Restore chooser. Choose a disposable profile for
development; its catalog, public trust and preferences are separate from its
database. `--profile PATH` opens the selected existing profile;
`--profile NEW_PATH --create-profile` deliberately creates one. Select existing
configuration with `--catalog-cache DIR --profile-settings FILE
--app-settings FILE --machine-settings FILE --catalog-trust FILE`.
The trust option accepts public release keys through the strict existing loader.
Development must explicitly isolate all settings scopes, local UI state and
catalog. Current defaults use named profile folders, OS app configuration and
local persistent installed data; earlier flat files are adopted once by the
explicit configuration tool, never discovered through runtime fallbacks.
See [the full startup examples](client/README.md#run-and-test).

From another working directory, use an absolute `--project` path to the checkout's
`client` directory. No `PYTHONPATH`, copied runtime or root `.env` is needed.
Source execution and worker children use the editable checkout for their process
lifetime. Close the app before editing/switching code or syncing dependencies,
then restart it. Ordinary `uv sync` provisions the environment; `--no-env-file`
on runtime commands prevents uv from loading an ambient `.env`.

The [sole-client cutover](docs/work/2026-11-30-sole-client-cutover.md) is in
implementation/integrated verification. Existing format-37 work carries forward
without reset, reimport or row copying; daily-profile adoption and release remain
separate recorded steps. The former application is in Git history. The
[lifecycle contract](docs/client-cutover.md) and [roadmap](ROADMAP.md) own remaining
platform and product gates. Category-spending/account/net-worth plots and a
budgeting dashboard are the next reporting phase; existing Budget/Reports tables
remain available.

Run the retained suite and a focused terminal/worker check:

```bash
uv run --project client --no-env-file --frozen python -m pytest client/tests -q
uv run --project client --no-env-file --frozen python -m pytest client/tests/test_main.py client/tests/test_terminal_entry.py client/tests/test_worker_entry.py -q -p no:cacheprovider
```

For native/synthetic journey checks and screenshots, use the commands in
[the client guide](client/README.md#run-and-test). Client tests isolate profile
paths and credentials; native Windows evidence does not establish Intel macOS
acceptance. No automated test should launch the owner's daily profile.

To audit recognition and import-review warnings without opening a profile, use
the [read-only directory audit](devtools/local_statements/README.md). It uses
the current recognition and warning policies with an explicitly supplied catalog
or clearly labelled development definitions. Reports are local diagnostics, not
account assignment, capture certification or journal posting. Select only authorized
inputs; filenames and detailed reports are explicit options.

See [the client guide](client/README.md) for architecture, parser tests, database
migrations, release signing, and packaging.

## Full local web stack

Copy `.env.example.local` to `.env` and replace every required placeholder.
At minimum, choose unique values for the three passwords/secrets and absolute
host paths for `CLIENTS_DIR`, `PLUGINS_DIR`, and `STATEMENTS_DIR`. Docker Desktop
must be allowed to share those paths.

Generate suitable random values with the standard library:

```bash
uv run --project backend python -c "import secrets; print(secrets.token_urlsafe(32))"
uv run --project backend python -c "import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Use the first form for `SECRET_KEY` and passwords and the second for
`MASTER_KEY`. Leave `STATEMENTS_FILE_OWNER` and `STATEMENTS_FILE_GROUP` empty on
Windows/macOS; numeric Unix IDs are optional for a Linux bind mount.

The database and submission-key volumes are external by design. Create them once:

```bash
docker volume create parsetrail_app-db-data
docker volume create parsetrail_app-keys-data
```

The production Compose file expects the external `traefik-public` network even
when local overrides remove proxy labels:

```bash
docker network create traefik-public
```

Run Alembic explicitly, then start the stack:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm prestart bash scripts/migrate.sh
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait
```

Local endpoints are:

- API: <http://localhost:8000> (`/docs` and `/redoc`)
- dashboard: <http://localhost:8080>
- public website: <http://localhost>
- Adminer: <http://localhost:8090>
- PostgreSQL: `127.0.0.1:5432`

The development override publishes ports but does not mount source or enable
reload. Rebuild after containerized code changes:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build --wait
```

Useful lifecycle commands:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml logs -f backend
docker compose -f docker-compose.yml -f docker-compose.dev.yml down
```

Do not add `-v` to the normal shutdown command: that option removes Compose-owned
volumes. The two application volumes above are external, but preserving data by
habit is safer.

## Fast edit loops

To run the dashboard with Vite while the API stack is running:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml stop frontend
cd frontend
npm ci
cp .env.example .env
npm run dev -- --host
```

`frontend/.env.example` points at `http://localhost:8000/api/v1`. Production and
container deployments instead generate a validated, no-cache
`runtime-config.js` when the container starts.

To run FastAPI directly, keep the local PostgreSQL container running and export
the same settings from the root `.env`, with `POSTGRES_SERVER=localhost`. Then:

```bash
cd backend
uv python install 3.13.15
uv sync --extra dev --frozen --python 3.13.15
uv run --frozen --python 3.13.15 python -m app.core.submission_keys provision
uv run --frozen --python 3.13.15 fastapi dev app/main.py
```

The key command uses `backend/keys` for a direct host run. Keep that directory
private and out of Git.

## Automated checks

### Backend

Backend tests refuse remote hosts and production-looking database names and do
not load the repository `.env`. From the repository root:

```bash
docker compose -p parsetrail-tests -f docker-compose.test.yml up -d --wait
cd backend
uv sync --extra dev --frozen --python 3.13.15
uv run --frozen --python 3.13.15 python app/tests_pre_start.py
uv run --frozen --python 3.13.15 python -m app.tests.migrate_test_db
uv run --frozen --python 3.13.15 pytest -q
cd ..
docker compose -p parsetrail-tests -f docker-compose.test.yml down -v
```

Static checks:

```bash
cd backend
uv run --frozen --python 3.13.15 ruff check app
uv run --frozen --python 3.13.15 ruff format --check app
uv run --frozen --python 3.13.15 mypy app
```

### Dashboard and website

```bash
cd frontend
npm ci
npm run lint
npm run test:website
npm run build
```

For browser tests, use the disposable PostgreSQL 17 integration stack, never a
developer or production database:

```bash
docker compose -f docker-compose.ci.yml up -d --build --wait
cd frontend
npx playwright install chromium
npx playwright test
cd ..
docker compose -f docker-compose.ci.yml down -v --remove-orphans
```

### Generated API client

After changing an API schema, run from the repository root:

```bash
./scripts/generate-client.sh
```

On Windows without a Bash shell, run `npm run generate-client` from `frontend`.
Commit the generated changes with the backend schema change; do not hand-edit
`frontend/src/client/generated`.

### Pre-commit

```bash
uvx pre-commit install
uvx pre-commit run --all-files
```

## Native release prerequisites

Normal feature work does not require these tools. Releases must start from the
tagged clean commit and follow [the desktop release guide](docs/client-releases.md)
and [native builder details](client/README.md#build-and-release-the-desktop-installer).
Source cutover verification does not authorize production signing or publication.

### Windows x64

- Install NSIS separately and ensure `makensis.exe` is on `PATH`.
- Do not set `MAKENSIS_PATH`; the build deliberately uses the standard tool
  discovery path.
- PowerShell 7 is recommended.

### Intel macOS

- The client lock includes Intel and arm64 dependency resolution, but this is
  not native application or installer acceptance. Develop and rehearse releases
  on the owner's Intel Mac. Apple Silicon builds, CI acceptance, and usability
  testing are deferred until suitable hardware is available.
- Install `create-dmg` and OpenSSL 3 with Homebrew. Intel dependency source builds
  may also require Rust and `pkg-config`:

```bash
brew install create-dmg openssl@3 pkg-config rust
export OPENSSL_DIR="$(brew --prefix openssl@3)"
```

The OpenSSL setting is a build input only; a released application must not require
Homebrew at runtime. Native preflight and the packaged-library audit record actual
inputs. Installed/offline and no-build-toolchain acceptance remain distinct gates
in [the roadmap](ROADMAP.md#release-checklist).

## Private fixtures and server submissions

Private fixture directories may be supplied to authorized local tools, but their
files must remain outside Git. Use synthetic/disposable profiles for ordinary
development. Existing live profiles, statements and archives stay read-only
unless the selected task explicitly authorizes otherwise.

Server-contribution handling decrypts selected ciphertext only in process memory.
The [backend guide](backend/README.md) and
[privacy boundary](docs/privacy-and-data-flow.md) govern isolated service setup,
contribution metadata and encrypted storage. The maintained desktop's server
login/contribution interface is deferred; client source startup needs no backend
environment or credentials.

See [Privacy and data flow](docs/privacy-and-data-flow.md) before handling real
financial documents, and [deployment.md](deployment.md) before changing a server.

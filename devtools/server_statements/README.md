# Server-hosted statement utilities

This directory retains supporting modules for explicitly authorized ciphertext
and backend-configuration work. The former statement-browser GUI and batch
executable-plugin tester are retired. There is no maintained command here that
opens a parser dialog, compiles plugins, changes submission status or imports
statements into the desktop profile.

These utilities are local operator/development code and are excluded from desktop
packages. The maintained client needs no service environment to start. See the
[backend guide](../../backend/README.md) for isolated service setup and the
[privacy contract](../../docs/privacy-and-data-flow.md) for contribution boundaries.

## Retained modules

| Module | Responsibility |
| --- | --- |
| `environment_cli.py` | Select an explicit `--env-file` before settings-dependent imports. |
| `settings.py` | Read explicit configuration, validate required runtime fields and summarize the selected target. |
| `db.py` | Lazily create the SQLAlchemy engine/session factory; optionally own an SSH forward to PostgreSQL. |
| `orm.py` | Map the existing `statement_uploads` row and its metadata, IV/tag and status fields. |
| `ssh.py` | Retrieve ciphertext and the AES master key from the selected local/SSH target. |
| `aes.py` | Authenticate/decrypt one selected row in memory and return plaintext bytes plus parsed metadata. |

Importing the database module does not open a connection. Calling its engine or
session factory can connect and start the configured SSH tunnel. The ORM exposes
a mutable backend table; retaining a model does not authorize status changes.
There is no automatic selection of a statement or target.

## Environment and dependencies

Use a separately prepared backend environment with SQLAlchemy, psycopg,
cryptography, pydantic-settings and typing-extensions. The backend lock supplies
these directly or through its dependencies; PySide6 and the client package are
not required by the retained helpers. From the repository root:

```bash
uv sync --project backend --extra dev --frozen --python 3.13.15
```

The normal [backend isolation rules](../../development.md#backend) still apply.
No connection, decryption or credential access is performed by setup itself.
Keep private configuration and keys outside Git.

## Explicit configuration

Select a private external configuration before importing `settings`, `ssh`, `db`
or `aes`. `preselect_environment_file(['--env-file', PATH])` resolves an existing
file and sets `PARSETRAIL_ENV_FILE`. An explicit environment-variable value also
selects that file; an empty value disables dotenv loading for isolated tests.
Without either selection, the retained settings helper can fall back to the
repository `.env`. Operator code should always select its intended external
file first, and development must not discover production through that fallback.

The following configuration-only example prints the target summary. Run from
the repository root with an actual selected external file; it opens no database
or ciphertext and prints no key:

```bash
uv run --project backend --no-env-file --frozen python -c "import sys; sys.path.insert(0, 'devtools/server_statements'); from environment_cli import preselect_environment_file; preselect_environment_file(sys.argv[1:]); from settings import target_summary; print(target_summary())" --env-file /absolute/path/to/staging-devtool.env
```

`--no-env-file` controls uv. The Python selector then loads only the explicit
helper configuration. Review the environment, host/container, database and
configuration path in the summary before any separately authorized operation.
`require_runtime_settings()` validates required fields when a caller begins
runtime work; a summary alone does not establish complete or safe configuration.

For local ciphertext/DB access, configure:

```dotenv
ENVIRONMENT=staging
SSH_TUNNEL_ENABLE=false
MASTER_KEY=BASE64_ENCODED_EXISTING_32_BYTE_KEY
STATEMENTS_DIR=/absolute/path/to/disposable-ciphertext
POSTGRES_SERVER=127.0.0.1
POSTGRES_PORT=5432
POSTGRES_USER=isolated_operator
POSTGRES_PASSWORD=REPLACE_WITH_PRIVATE_TEST_PASSWORD
POSTGRES_DB=isolated_statements
```

For an explicitly authorized SSH target, configure:

```dotenv
ENVIRONMENT=staging
SSH_TUNNEL_ENABLE=true
SSH_TUNNEL_LOCAL_PORT=55433
REMOTE_HOST=staging.example.invalid
REMOTE_USER=operator
SSH_KEY_PATH=/absolute/path/to/selected-ssh-key
REMOTE_ENV_PATH=/srv/selected-staging/.env
REMOTE_STATEMENTS_DIR=/srv/selected-staging/resources/statements
DB_CONTAINER_NAME=selected-staging-db
DB_CONTAINER_PORT=5432
```

SSH mode reads database settings and `MASTER_KEY` from `REMOTE_ENV_PATH`, fetches
ciphertext over SSH and forwards to the selected container. Local mode uses the
explicit PostgreSQL fields, `MASTER_KEY` and `STATEMENTS_DIR`. Staging/production
runtime validation requires an explicit environment-file selection. The
[staging example](.env.example.staging) is a template, not authority to connect
to a live target.

## Plaintext and cleanup boundary

`decrypt_statement(row)` fetches encrypted bytes, authenticates AES-GCM with the
row's IV/tag and selected master key, and returns plaintext only in memory.
No retained helper writes that plaintext to a file. Caller code must preserve
that boundary: no temporary compatibility file, plaintext report, extracted-text
log or unredacted exception dump. Ordinary OS swap, hibernation, debuggers and
crash dumps remain outside the application-level guarantee.

The selected master key is cached for the process lifetime. Database/tunnel
resources are also process-owned and initialized on demand. Keep operations
bounded, close owned sessions and finish the isolated process after use.
Ciphertext retrieval, decryption and access to operational metadata remain
separate from permission to alter backend data or publish an artifact.

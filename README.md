# ParseTrail

ParseTrail is a local-first personal-finance desktop application for Windows and
macOS. It parses PDF, CSV, and XLSX statements into a local SQLite database,
supports overlapping exports and multi-account statements, categorizes
transactions with a local model, and provides account, budget, recurring-charge,
and reporting workflows.

The active client-development branch starts the current ledger workspace by
default. The owner has selected a [sole-client cutover](docs/work/2026-11-30-sole-client-cutover.md):
retire the 1.x application to Git history, remove generation names from Python
APIs, and run directly from the checkout through the terminal while preserving
the existing profile. That source cleanup is planned, not yet implemented.
The finite signed catalog, reviewed ledger and remaining product/platform/release
gates follow [ROADMAP](ROADMAP.md) and the [lifecycle contract](docs/client-v2-cutover.md).
The published 1.x descriptions below remain historical context until the planned
documentation cleanup; they are not promises about current-client capabilities.

The public service at [parsetrail.com](https://parsetrail.com/) distributes the
desktop installers and signed parser catalog. An account is needed for plugin
downloads and for the optional statement-contribution workflow. Normal statement
imports and financial analysis do not require the server.

## The three data boundaries

ParseTrail is easiest to understand as three systems with deliberately different
data:

```text
ordinary statement ──> desktop parser ──> local SQLite database
        │                                      + local statement archive
        │
        └─ only after explicit confirmation ─> encrypted contribution ─> API

public website/dashboard ─> account, artifact, and submission API ─> PostgreSQL
                                                              └──> ciphertext files
```

1. **Local finance data.** Transactions, balances, account identifiers,
   categories, models, imported source statements, and database backups remain on
   the user's device. ParseTrail does not encrypt the SQLite database, managed
   statement archive, backups, or application logs. Use device encryption and an
   appropriate backup system.
2. **Explicit statement contributions.** A statement is uploaded only after the
   user selects **Statements > Send for Plugin Development**, completes the
   metadata form, and confirms. The client encrypts the selected bytes in memory.
   The server decrypts them in memory and immediately re-encrypts them for storage;
   no plaintext compatibility file is created. The original filename,
   institution, frequency, comments, account association, IP address, user agent,
   and timing remain visible to the service as plaintext metadata.
3. **Public account and artifact service.** The FastAPI/PostgreSQL service stores
   dashboard accounts, password hashes, session/version state, artifact-download
   audit data, contribution metadata, and encrypted contribution files. It does
   not receive the desktop SQLite database or ordinary imports.

The detailed inventory and the limits of the encryption design are in
[Privacy and data flow](docs/privacy-and-data-flow.md). The security assumptions
and response priorities are in the [threat model](docs/threat-model.md).

## Artifact trust

Parser plugins and desktop installers are described by immutable manifests whose
exact bytes are signed with an offline Ed25519 key. Distributed clients contain
only public keys. Before activation, the client verifies the manifest signature,
release sequence, compatibility metadata, filenames, sizes, and SHA-256 digests.
The public server is therefore an artifact host, not a signing authority.

The entire plugin catalog is installed as one authenticated release. Python
bytecode is neither encryption nor obfuscation; signatures detect modification
but do not prevent inspection or decompilation.

## Parser architecture

V2 uses the [finite declaration/evidence pipeline](docs/client-v2-parsing.md).
The executable-plugin interface below describes the retained published 1.x path.

Source parsers live in `client/src/parsetrail/plugins` and implement the stable
`IParser` interface. Routing is deterministic: suffix, optional PDF metadata,
optional page-header markers, then a normalized body-text expression. Parsing
fails safely if zero or multiple plugins remain.

Routing expressions support `&&`, `||`, parentheses, and quoted literals. A
plugin can add a classification rule when statement generations share the same
body marker:

```python
ROUTING_RULE = {
    "pdf_metadata_keys": ["Creator", "Producer"],
    "pdf_metadata": {"Creator": '"statement engine"'},
    "header": '"Sale Post Description Amount"',
}
```

Extracted statement text and PDF metadata values stay in memory and are excluded
from routing diagnostics.

## Performance design

New development follows the [optimization rules in AGENTS.md](AGENTS.md#performance-and-optimization):

- Distill data through explicit import, review and posting phases: queryable
  source facts, reviewed interpretations and atomic journals, with provenance to
  the originals.
- Use set-based SQL and reusable snapshots with explicit revision invalidation.
  Routine downstream reads consume admitted facts; audit and evidence inspection
  keep their separate verification responsibilities.
- Recompute when dependencies change, keep expensive work in cancellable bounded
  workers, and reconcile exact confirmed changes without stale refreshes.
- Preserve exact money, unknowns, confirmation and truthful recovery states.
  Measure complete user journeys on realistic isolated data, then verify the
  actual interface and recovery behavior.
- Preserve V2 user work through forward Alembic migrations from schema 34.
  A difficult restructuring/reset requires explicit owner authorization; earlier
  experimental and 1.x databases remain outside that baseline.

The [transaction architecture](docs/client-v2-transaction-architecture.md) and
[single-store contract](docs/client-v2-unified-store.md) describe the current V2
application of these principles. [Contributor setup](development.md) covers
isolation and verification; component contracts govern implementation details.

## Repository map

- `client/` — PySide6 desktop application, SQLite schema, parsers, artifact release tooling
- `backend/` — FastAPI account, artifact, and encrypted-contribution service
- `frontend/` — React dashboard for account and administrative workflows
- `website/` — static public site and download/plugin listings
- `devtools/` — local-only parser and acceptance tools; not distributed
- `scripts/deployment/` — immutable server build, deploy, smoke, and rollback tooling
- `docs/` — privacy, security, migration, rollback, and operator runbooks

## Start here

- [Roadmap and release gates](ROADMAP.md), [current work](TODO.md), and
  [packet plans and verification](docs/work/README.md)
- [Contributor setup and local development](development.md)
- [Agent scope and coordination](AGENTS.md) for client, backend, dashboard and public-site work
- [Desktop architecture, tests, and releases](client/README.md)
- [Backend operations and tests](backend/README.md)
- [Server deployment runbook](deployment.md)
- [Security policy](SECURITY.md)
- [Engineering contracts](development.md#engineering-contracts) and
  [historical acceptance index](docs/engineering-acceptance.md)

The active desktop release targets are Windows x64 and Intel macOS (x86_64).
Native Apple Silicon (arm64) development and release acceptance are deferred
until suitable test hardware is available. Linux source execution is
experimental: there is no tested Linux installer yet.

The current published desktop release is **1.4.2**, available from the
[download page](https://parsetrail.com/download.html). Users on 1.3 need one
manual installer upgrade; its old updater cannot deliver the new signed target
contract. See [the upgrade contract](docs/client-release-contract.md) and the
[short release guide](docs/client-releases.md).

## Contributing

Bug reports, parser fixtures, and pull requests are welcome. Do not commit real
statements, client databases, credentials, signing keys, decrypted server
submissions, or generated Playwright authentication state. Parser pull requests
should include synthetic or sanitized tests whenever possible.

To request a parser for a real statement without publishing it, use the explicit
encrypted contribution workflow in the desktop app. The project is maintained as
a public personal project; response times and institution coverage are not a
commercial service commitment.

## License and origins

ParseTrail is released under the MIT License. The server/dashboard began from
the [Full Stack FastAPI Template](https://github.com/fastapi/full-stack-fastapi-template),
and the public site's visual design began from an
[HTML5 UP](https://html5up.net/) template. The application architecture and both
templates have since been substantially modified.

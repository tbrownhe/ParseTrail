# Finite parser development and synthetic checks

This directory contains current finite declarations, schemas, public synthetic
sources, parser tests and explicit local diagnostics. Runtime implementations
live in `client/src/parsetrail/core`. The maintained workspace admits CSV/PDF
through its verified catalog. XLSX has a bounded decoder and synthetic tests;
it is not admitted to ordinary workspace import.

The [parser contract](../../docs/client-parsing.md),
[family inventory](../../docs/client-parser-inventory.md) and
[roadmap](../../ROADMAP.md#parser-and-catalog-track) own current scope and gates.
Dated pilot comparisons and private-source results belong to their
[archived record](../../docs/work/archive/2026-10-25-client-v2-parsing.md) and
[work records](../../docs/work/README.md). Retired executable-parser comparison
tools are not part of this checkout's supported workflow.

## Environment and synthetic suite

Use the locked editable client environment from
[development setup](../../development.md#desktop-client). Commands below run
from the repository root without a root `.env`, copied runtime or `PYTHONPATH`.

```bash
uv run --project client --no-env-file --frozen python -m pytest devtools/parser_engine_pilot -q -p no:cacheprovider
```

Focused evidence/admission and actual bounded-decoder checks:

```bash
uv run --project client --no-env-file --frozen python -m pytest devtools/parser_engine_pilot/test_engine.py devtools/parser_engine_pilot/test_catalog_admission.py devtools/parser_engine_pilot/test_family_source_admission.py -q -p no:cacheprovider
uv run --project client --no-env-file --frozen python -m pytest devtools/parser_engine_pilot/test_bounded_pdf_text.py devtools/parser_engine_pilot/test_bounded_pdf_annotations.py devtools/parser_engine_pilot/test_bounded_anchored_table.py devtools/parser_engine_pilot/test_bounded_citi.py devtools/parser_engine_pilot/test_bounded_wells.py devtools/parser_engine_pilot/test_bounded_xlsx.py -q -p no:cacheprovider
```

`synthetic_family_sources.py` generates small real PDF/CSV fixtures for the fixed
families. Catalog tests admit all 23 checked-in definitions (21 PDF and two CSV)
under a fresh in-memory test key. Those keys are scoped to disposable fixtures;
they do not establish production signing, installed trust, complete source
capture, accounting review or another platform's native limits. Many current
client tests import these shared source builders and test fixtures directly.

The general cash fixture is preserved byte-for-byte in
[`source_fixtures`](../source_fixtures/synthetic-posted-cash-definition.json).
Historical schema/definition names and parser/provenance identifiers are stored
contracts, independent of neutral Python module names.

## Finite declarations and schema versions

Definitions contain bounded data selecting implemented operations: exact header
mapping, fixed date/money formats, account grouping, printed fields, table anchors,
continuations and source equations. They contain no executable module reference,
SQL, user code or general expression language. Strict admission rejects unknown
fields/capabilities and unsupported schema or operation versions before persistence.
New engine operations require implementation and verification in the client.

| Schema | Version | Current role |
| --- | --- | --- |
| [anchored-table-declaration-schema-v1.json](anchored-table-declaration-schema-v1.json) | 1 | Shared declared column anchors, bounds and table extraction. |
| [card-declaration-schema-v1.json](card-declaration-schema-v1.json) | 1 | Chase line activity and qualified posting-date proxies. |
| [declaration-schema-v1.json](declaration-schema-v1.json) | 1 | Exact table headers/columns, date/money formats and components. |
| [dual-text-card-declaration-schema-v1.json](dual-text-card-declaration-schema-v1.json) | 1 | US Bank REI fixed/simple text channels and explicit signs. |
| [hsa-cash-declaration-schema-v1.json](hsa-cash-declaration-schema-v1.json) | 1 | HealthEquity bounded cash-component rows and running chain. |
| [investment-summary-declaration-schema-v1.json](investment-summary-declaration-schema-v1.json) | 1 | Fidelity HSA period-value components, separate from activity. |
| [legacy-citi-declaration-schema-v2.json](legacy-citi-declaration-schema-v2.json) | 2 | Older Citi layouts, continuations and located dispositions. |
| [loan-history-declaration-schema-v1.json](loan-history-declaration-schema-v1.json) | 1 | Capital One printed principal/interest/fees/history components. |
| [occu-bank-declaration-schema-v1.json](occu-bank-declaration-schema-v1.json) | 1 | OCCU account sections, products and running bank rows. |
| [occu-card-declaration-schema-v1.json](occu-card-declaration-schema-v1.json) | 1 | OCCU card fields, charges and balances. |
| [plan-label-summary-declaration-schema-v1.json](plan-label-summary-declaration-schema-v1.json) | 1 | Fidelity retirement labels and period-value summaries. |
| [savings-declaration-schema-v1.json](savings-declaration-schema-v1.json) | 1 | Happen dated savings activity and printed running balances. |
| [single-column-summary-declaration-schema-v1.json](single-column-summary-declaration-schema-v1.json) | 1 | Vanguard bounded value-summary columns. |
| [summary-savings-declaration-schema-v1.json](summary-savings-declaration-schema-v1.json) | 1 | LendingClub inherited-date savings summary operation. |
| [transamerica-summary-declaration-schema-v1.json](transamerica-summary-declaration-schema-v1.json) | 1 | Transamerica single-column retirement summaries. |
| [two-date-card-declaration-schema-v1.json](two-date-card-declaration-schema-v1.json) | 1 | Yamaha transaction/post dates and declared sign syntax. |
| [wells-loan-declaration-schema-v1.json](wells-loan-declaration-schema-v1.json) | 1 | Wells printed principal allocations and closing principal. |
| [wells-table-declaration-schema-v1.json](wells-table-declaration-schema-v1.json) | 1 | Wells business table evidence and located boundaries. |

Recent Citi additionally uses schema version 1 through the strict model in
[`citi_layout.py`](../../client/src/parsetrail/core/citi_layout.py), with
`citi_authoring.py` exposing the checked-in declaration to synthetic tests.
The shared anchored-table schema serves middle Citi, LendingClub table,
Synchrony and Wells personal-table definitions. The `legacy-citi` name denotes
supported older statement layouts; it does not load the retired application.

MOHELA detailed and account-history CSV definitions share the table engine.
Detailed exports retain observed loan identities, component values and duplicate
occurrences; life-of-loan exports with no identity or printed balance keep them
unknown. A header-download prefix and empty trailing column are admitted only
when explicitly declared. Public expected rows replace comparisons to a retired
reader.

## Source evidence and financial meaning

[`source_pipeline.py`](../../client/src/parsetrail/core/source_pipeline.py)
binds exact source and definition hashes to strict source evidence. The input is
bounded to 16 MiB, definitions to 64 KiB and serialized evidence to 32 MiB.
Outputs retain engine/extractor versions, raw strings, exact normalized money,
typed dates and their roles, page/line/table or row/column locations, duplicate
occurrences, component values, nullable balances and source dispositions.
Changed source/definition/engine identities cannot silently reuse earlier row IDs.

Printed equations, source capture, account assignment, reviewed interpretation,
ledger posting, reconciliation and calendar coverage are separate claims.
Summary components are not automatically cash transactions. Investment changes,
HealthEquity cash-only scope, activity/posting-date distinctions, derived dates,
unprinted loan openings and unclassified page text retain their qualifications.
The current [family inventory](../../docs/client-parser-inventory.md) gives the
specific boundaries. Source capture remains unverified where the engine cannot
establish it; unclassified content remains visible rather than being invented
as financial activity.

Recognized statement facts do not authorize a bank counterpart, principal/interest
posting, balance adjustment or duplicate decision. Those use the reviewed
[ledger contract](../../docs/client-ledger-contract.md) and current profile
services. Source-only diagnostics open no owner's profile and post nothing.

## Bounded workers

[`worker_limits.py`](../../client/src/parsetrail/core/worker_limits.py) owns
fixed decoder commands, bounded input/output, deadlines and cooperative
cancellation. Windows uses a Job Object memory limit; supported POSIX workers set
`RLIMIT_AS` before decoder imports. Cancellation and deadline failure terminate
and join the child. Platform-specific evidence must record the actual OS.

Source children use installed neutral modules such as
`parsetrail.core.pdf_text_worker`. Frozen entry dispatches `--parser-worker`
operations before ordinary Qt/profile/configuration startup: simple/fixed/default
PDF text, `annotation-period`, `xlsx-evidence`, `anchored-table`, `wells-table`,
`citi-table` and `citi-benefits`. These are internal fixed worker operations,
not alternate application launch modes. All have source dispatch coverage;
exact-candidate frozen/native acceptance remains a separate release check.

The shared anchored-table, Citi and Wells adapters preserve word/table channel
locations. Occurrence matching retains one-to-one copies and unresolved extra or
conflicting occurrences; conservative resource refusal preserves the source
rather than returning partial accepted evidence. Optional operation-local decode
reuse ends on success, refusal or cancellation.

The XLSX adapter checks ZIP/member/expanded-byte and sheet/dimension bounds before
`openpyxl` decoding. It accepts string/blank cells and refuses formulas and typed
numeric/date cells until their exact semantics are supported. Its synthetic
success/refusal/timeout tests do not establish workspace admission or private
statement parity.

## Read-only archive and line audits

For explicitly authorized local originals, the preferred import-warning and
recognition audit is documented in
[`local_statements`](../local_statements/README.md). It can select an existing
signed release or clearly labelled development definitions, keeps console output
aggregate-only and writes an optional new private report.

`audit_full_archive.py` routes selected PDF/CSV originals through a temporary
catalog signed with a fresh test key. It opens no profile and writes no source.
It checks routing and source/definition hash binding; it does not establish
production trust, complete page capture or financial acceptance:

```bash
uv run --project client --no-env-file --frozen python -m devtools.parser_engine_pilot.audit_full_archive --archive /absolute/path/to/authorized-originals
```

Repeat `--archive` for additional explicitly selected directories. `--definitions`
selects the development declaration directory; `--suffix .csv` selects CSVs
instead of the default PDFs. An empty source set fails. `--private-report` creates
a new source-level failure report outside the repository; its paths and reason
codes remain private diagnostic metadata. Stdout contains aggregate counts.

Two narrower current audits retain their explicit input boundaries:

```bash
uv run --project client --no-env-file --frozen python -m devtools.parser_engine_pilot.audit_recent_citi_capture --source /absolute/path/to/authorized-recent-citi.pdf
uv run --project client --no-env-file --frozen python -m devtools.parser_engine_pilot.audit_legacy_citi_money --archive /absolute/path/to/authorized-originals
```

The recent-Citi audit accepts repeated `--source` options, checks locations
against bounded simple-text lines and rereads the source digest. The older-layout
Citi audit inventories located monetary lines and explicit unclassified
monetary dispositions. Their success is scoped to the audited channels and
patterns; neither certifies every PDF page region or authorizes posting.

`audit_citi_channels.py` now contains pure occurrence/overlap helpers for supplied
current candidates. It has no archive/decryption/CLI runner. Its tests remain
current, alongside `test_channel_occurrences.py`, `test_citi_channels.py`,
`test_citi_source_dispositions.py` and related evidence tests.

## Disposable native previews

The source preview opens a synthetic example in a temporary profile:

```bash
uv run --project client --no-env-file --frozen python -m devtools.parser_engine_pilot.preview_source --demo
```

For an authorized source, replace `--demo` with the source path and matching
checked-in definition path. The launcher parses through the bounded pipeline,
opens a temporary profile and removes it after the dialog closes. It offers
read-only evidence, not posting or editing controls.

The other synthetic tools exercise their named UI flows using disposable data:

```bash
uv run --project client --no-env-file --frozen python -m devtools.parser_engine_pilot.review_accountless_export --demo
uv run --project client --no-env-file --frozen python -m devtools.parser_engine_pilot.review_source_overlap --demo
uv run --project client --no-env-file --frozen python -m devtools.parser_engine_pilot.open_workspace --demo
```

`open_workspace --demo --comparison` also prepares a synthetic statement-journal
comparison. These are development fixtures rooted in the installed checkout,
not copied runtime handoffs or owner acceptance. Ordinary startup remains
`uv run --project client --no-env-file --frozen parsetrail` with explicit existing
profile/catalog/preferences/public-trust selection as needed. No preview selects
the owner's daily profile, reads private archives implicitly or publishes a catalog.

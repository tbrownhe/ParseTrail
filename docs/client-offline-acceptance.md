# Offline client acceptance

## Source diagnostic

Ordinary startup offers New/Open/Restore. From the repository root, run the
real entry point with a new report path in an existing directory:

```bash
uv run --project client --no-env-file --frozen parsetrail --offline-session-smoke-test fresh --offline-smoke-report /path/to/new-report.json
```

`python -m parsetrail` is the equivalent entry inside the same locked editable
environment. Repeat with `cached` and `network-failure`, selecting a new report
path each time. A windowed frozen executable requires a report path because it
may have no stderr/stdout stream. Startup and child workers use the installed
checkout; no copied runtime, `PYTHONPATH` or root `.env` is required.

All three modes own temporary synthetic data, generate an in-memory signing
key, scope its public trust to that fixture catalog, deny networking and require
zero network attempts. They exercise these actual chooser paths:

| Mode | Chooser path | Common verified work |
| --- | --- | --- |
| `fresh` | Create a new temporary profile. | Signed local fixture catalog, retained source import/retry, exact reviewed expense, painted workspace/review/reports, backup/restore/reopen and original recovery. |
| `cached` | Open a prepared temporary profile/catalog. | The same local operations after normal admission. |
| `network-failure` | Restore a prepared temporary backup to a new path. | The same local operations while every network attempt remains denied. |

The third mode retains its diagnostic name; the maintained workspace has no
automatic remote catalog/update workflow to fail. These modes do not load a
trained model, execute downloaded plugins or initialize the retired application.
Fixture public trust is an explicit diagnostic injection, never an ordinary
startup override or a production signing path.

The self-contained fixture uses no private statements, owner profile or
production key. A fresh process is required: an existing QApplication and a
contaminating legacy-settings module marker are refused before window inspection.
Only the diagnostic drives its own synthetic chooser, review and confirmation
controls. It suppresses display on its owned windows and records the actual Qt
platform. It does not force an offscreen platform; select that backend explicitly
when an offscreen run is intended.

## Reports and failure diagnosis

Reports retain schema version 2 and the existing `runtime: "v2"` identity. Those
are diagnostic protocol values, independent of neutral Python module names.
They include mode, `frozen`, chooser action, Qt platform, heartbeat/paint timings,
network-attempt count and local-operation results. Timings cover the observed
GUI loop after fixture setup, not cold-process startup.

Requested reports and adjacent `<report>.log` files use exclusive creation.
Existing files are preserved, including collisions arising during a run. Progress
and failure stacks go to the log when a report path is supplied, otherwise stderr.
An independent stack dump starts at 60 seconds even if Qt is blocked. Successful
runs remove their diagnostic log; failed/timed-out runs retain it. A startup-modal
failure unwinds later dialogs and prevents a second main event loop.

Source regression tests and native builders give each session a 75-second outer
deadline. A timeout alone does not identify the defect: inspect the last stage,
thread stacks and raw process exit. Rerun the first failing mode after a fix,
then the other affected modes.

```bash
uv run --project client --no-env-file --frozen python -m pytest client/tests/test_offline_session.py -q -x -p no:cacheprovider
```

The package's icon, public trust and current migration resources are used through
the source or frozen resource layout. Source reports development provenance;
`frozen: true` applies only inside the packaged executable. Windows builder gates
validate the report fields; Intel Mac inventory retains each mode under
`native_build.frozen_smoke.offline_session`.

## Native dependency and worker checks

The separate native-library/provenance diagnostic owns an isolated environment
and denies networking:

```bash
uv run --project client --no-env-file --frozen parsetrail --runtime-smoke-test
```

It exercises cryptographic operations, SQLite, XLSX, PDF text/rendering, Qt image
handling and scientific dependencies. Native OS credential-backend availability
is checked on Windows/macOS. Frozen execution additionally requires valid embedded
build metadata. The native smoke has a 30-second builder deadline and is separate
from financial acceptance and the three GUI sessions.

Source decoder children use fixed installed modules. A frozen executable dispatches
its fixed `--parser-worker` operations before ordinary Qt/configuration startup.
The bounded parent enforces input/output, wall-clock, cancellation and native
memory limits. Verify actual child completion and cleanup, not only a constructed
command:

```bash
uv run --project client --no-env-file --frozen python -m pytest client/tests/test_worker_entry.py client/tests/test_terminal_entry.py -q -p no:cacheprovider
```

<a id="intel-140-candidate-installation-and-first-offline-launch"></a>
<a id="owner-installed-app-walkthrough"></a>

## Native and owner acceptance

The original 1.4.0 procedures referenced by historical Intel handovers are
available with `git show b23c841:docs/client-offline-acceptance.md`. They do not
select current acceptance work or establish acceptance of this checkout.

Automated diagnostics establish bounded engineering behavior on the recorded
platform. They do not establish owner discovery, assistive-technology support,
native file-picker behavior, installed/no-build-toolchain operation or another
platform's acceptance. Offscreen screenshots and display-suppressed native
windows are distinct from visible native interaction.

Use a disposable synthetic profile with explicitly selected catalog, public
trust and preferences for integrated native checks. Exercise import, account
assignment, staged review/confirmation, correction, transfers, original access,
reports, backup/restore, reopen and clean shutdown as relevant to the change.
Inspect readable fonts, relevant sizes/scaling, keyboard focus, long labels,
empty/pending/refused/saved states, cancellation and recovery. Record raw process
exits and worker cleanup alongside the financial/evidence assertions.

For installed candidates, retain the exact installer/manifest/inventory identity
and verify its native installation, offline launch/restart and affected journeys.
Windows x64 and Intel macOS need their own evidence; Apple Silicon remains
deferred. The [release checklist](../ROADMAP.md#release-checklist),
[release guide](client-releases.md) and [profile lifecycle](client-cutover.md) own
those gates. Same-profile daily adoption through the terminal is a separate
preservation step in the [cutover record](work/2026-11-30-sole-client-cutover.md).
No diagnostic authorizes production signing, deployment or publication.

Earlier installed-client walkthroughs and model/plugin/update acceptance remain
dated evidence in [engineering acceptance](engineering-acceptance.md) and
[work records](work/README.md). Their commands are not maintained-client operations.

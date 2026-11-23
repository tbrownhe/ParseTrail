# Import scale, account setup and first-run guidance

Date: 2026-11-23. Baseline: `2e99ff3`.
Implementation: complete in `022e3b8`, `f06c459` and `3893187`.
Verification/design/integrity: integrated results and corrected findings below.
Owner acceptance and release authorization: separate, not claimed.

## Outcome and scope

Keep the original visible whenever account assignment is shown and its preference
is enabled. Preserve account controls during narrow resizing, add maximize and
remembered geometry/splitter state. Retain section-local OCCU product/name proof.
Repair the two named Citi dated-context/layout refusals without waiving ambiguity.
Make Capital origination and Wells funding setup discoverable after batch import,
including blocked explanations. Enable the two supported financial automation
defaults for new users and present editable choices before first import through
a concise replayable Getting started guide. Existing preferences remain intact;
estimated posting-date permission and origination decisions remain separate.

Profile the reported archive slowdown with public disposable data and optimize
measured repeated work while retaining exact source, transaction freshness,
integrity, cancellation and bounded worker ownership. Increasing concurrency or
weakening checks is not a substitute for identifying the serial bottleneck.

## Ownership and boundaries

- Primary: workspace/preferences/onboarding, batch loan-task navigation, contracts,
  integration, work record and fresh disposable delivery.
- Evidence: finite Citi date/layout and OCCU section proof; creation/context,
  recognition/import-account adapters and focused tests.
- Ledger: loan-task read model and measured profile-scale improvements; store,
  loan setup, scoped helper/profiling modules and financial regressions.
- Design: interaction/state contract before desktop implementation, then actual
  integrated UI critique. Desktop owns assignment geometry/layout/original behavior
  after the design handoff. Independent integrity review follows material changes.

One writer per shared file; no recursive delegation or independent commits.
Owner profiles and previously delivered populated test folders remain untouched.
Private source authorization is read-only/in-memory for the two named Citi PDFs
and task-relevant OCCU originals under the authorized SUCCESS directory. No raw
text, images, full identities or money from those sources enter Git/routine logs.
All profiling, posting and UI verification use public synthetic disposable data.

## Usability criteria

At 1280×800/maximized the form and original are usable together; at 1050×700 use
a compact stacked/scrollable center rather than silently removing the account
form. Footer actions remain available. Existing/new-account selection, group
switches and async PDF load preserve focus, drafts and user splitter choices.
Remember normal geometry/maximized state and restore within current screen bounds.
Switching files must clear old source/search state and release native resources.

First import in a new empty workspace offers current editable automation choices
before starting workers. Cancel changes neither preferences nor source/account
data. Confirmation applies to future imports only; replay shows current settings
and does not post old documents. Explain transfer clearing and nonposting values.
Loan setup remains an explicit decision, surfaced in a linked batch-completion
task list and available later from Review; blocked tasks remain understandable.

## Verification

### Evidence and source audit

Both named Citi PDFs pass the ordinary bounded pipeline with 47 and 4 rows and
exact printed balance arithmetic; unknown date/column shapes remain refusals.
Engine role version is seven, financial observation namespace remains four.
All 113 authorized OCCU originals preserve exact prior/new financial payloads,
including IDs, dates, amounts/signs, endpoints, provenance, extractor and capture
flags; only engine/dispositions differ. All 226 sections retain their own product
proof. Source hashes are unchanged. Evidence specialist passed 156 focused checks
and four native OCCU cases. No private bytes/text/images entered artifacts or Git.

Final read-only directory audits cover all 946 files: 945 PDFs and one CSV,
all recognized with zero failures, ambiguous routes or source-review requirements.
Reports are ignored/private `scratch/import-audit-20261123-{scale,csv}-604eb1.json`.
Compared with the prior 945-PDF report, all source hashes match; the two failures
are recovered. All previously recognized candidate fields except engine version
are unchanged (244 engine changes: OCCU and Citi). No review-policy relaxation.

### Measured import scaling

The generated-public profiler records inclusive/nested phase times, not additive
CPU totals. The first 24-file trial identified 168 repeated overlap builds and
unnecessary lender-only bank inventories. Source-filtered components and one index
per read reduce that trial from 13.70s to 8.77s; automation from 5.88s to 1.23s.
That early comparison has independently verified identical financial facts, but
concurrent OCCU evidence-role updates change engine/dispositions, so it is not
claimed as full serialized-evidence parity.

The stable-engine 120-file/24-row/512-KiB-padding, one-worker comparison includes
62.9MB of generated originals and uses the production import path. After the
batch-scoped connection and unchanged-transaction overlap reuse:

| Measure | Before | After |
| --- | ---: | ---: |
| Complete import | 103.89s | 68.41s |
| Full format checks | 1,082 | 5 |
| Format-check time | 23.18s | 0.029s |
| Profile-open time | 23.67s | 0.260s |
| Overlap validation | 25.46s | 13.45s |
| Decode | 25.23s | 25.42s |
| First/middle/last 40 imports | 20.34 / 35.04 / 48.52s | 15.36 / 22.60 / 30.44s |

All 120 serialized saved evidence snapshots and source/definition hashes are
byte-identical. Journal payloads, manifests, bindings, allocations and consumption
also match exactly (60 loan events/journals). Audit timestamps remain independent.
This is a 34.15% total improvement after the earlier loan-loop fix. Necessary
financial/source validation still grows with archive size; no constant-time or
owner-archive timing claim. Public reports:
`scratch/serial-import-{before,after}-session-20261123-b/profile.json` and
`scratch/serial-import-comparison-20261123-b.json`.

### Financial and lifecycle review

Root integrated suite passes 493 tests, one Windows symlink-permission skip, raw
exit 0. It covers profile/startup/backup, session lifetime, import ordering/cancel,
loan tasks/automation, openings, corrections, transfers, consolidation, exports,
reconciliation, matching and parser boundaries. Root session/batch subset passed
61 checks. Default changes are explicit in tests; legacy saved false and older
partial preference files retain their previous behavior.

Independent integrity review passed 47 focused checks and 12 session/cache checks.
Session review found and closed read-only SQL bypass through query_only, escaped
dump iterators, a version-stamp admission race, and initial/cleanup connection
retention. Independent original reproductions now refuse and release file handles.
Initial/re-admission stamps are stable, leases are thread/identity bound, and
ordinary non-batch admission is unchanged. A minor inventory handoff race now
waits for current inventory, reveals the source or explains failure, with regression.

### UI review and integration

Design preceded layout work. Native checks cover 1050×700 stacked form/PDF,
1280×800 side-by-side, maximize/restore, independent splitter ratios, focus/drafts,
new/existing-account choice and repeated password/error/cancel/GC behavior.
First layout pass had 40 focused and 82 combined native passes, raw exit 0; one
external Windows clipboard assertion was excluded and is covered offscreen.
Root guide/task/batch/shell sequence passes 40 native cases, raw exit 0.

Fresh acceptance used a new public workspace: guide before workers, two independent
OCCU accounts with locked products, edited nickname retained through resize and
1920×1009 maximize/return, cancellation after one committed file, zero journals,
and reopened preferences without repeated onboarding. Twelve focused checks passed.
This is scripted Qt behavior with inherited context and a bypassed file picker,
not uncoached human discovery or owner acceptance.

Review found contradictory Step 2 no-posting copy and original-pane disappearance;
both are corrected with conditional automation wording and an always-available
original through both account/review steps. Wrapped OCCU account context now has
explicit layout constraints and a nonzero-height regression. Dynamic loan action
width is updated to avoid clipped labels. Final combined native sequence passes
158 tests with raw process exit 0; one external Windows clipboard case is excluded
and passes separately offscreen. Two obsolete expectations in one prior OCCU
account-context test were updated for its now-identified product/name. Final
design reinspection finds no blocking issues. Back/Next preserves PDF object,
search and reading page; native FitToWidth may shift the visible page when resizing
between stacked/horizontal layouts, an accepted nonblocking limit.

Public artifacts: `scratch/import-layout-nov23-*`,
`scratch/import-nov23-guide-tasks-native`,
`scratch/import-nov23-combined-handoff-native`, and
`scratch/acceptance-nov23-native-task`. Windows Qt 6.11.2/software events only;
Intel macOS, high-DPI/screen-reader and owner/release acceptance remain separate.

## Fresh disposable handoff

Prepared `scratch/v2-owner-fresh-20261123-import-scale-7d83c2/` from exact code
`3893187`, profile 30, 336 hash-verified read-only public runtime files and 23
development definitions. The local fixture signing key was discarded. All source,
financial-account, budget, journal, transfer, origination, value and consolidation
counts are zero; only the protected Loan interest category exists. Both automation
defaults, original pane and Auto workers are enabled; estimated-date permission is
off and first-import introduction remains pending.

The actual pinned Windows startup passed with raw process/Qt exit 0, empty
Documents, import enabled and all six navigation destinations. An additional
pinned first-import probe showed both automation choices before any worker,
cancelled the guide, and verified byte-identical profile/preferences plus the
still-pending introduction. Public empty-workspace/guide captures are retained.
No earlier populated trial or owner profile was accessed or changed.

Launcher: `Open-workflow-test.cmd` in that folder. Reusing it preserves the owner's
future test imports; the folder becomes private after handoff. This is development
trust/source execution, not production signing, installation or daily activation.

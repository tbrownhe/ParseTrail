# Startup paths and PDF switching warnings

Date: 2026-12-01. Component: client maintenance. Baseline: `8008fe4`.
Authorization: investigate and fix reported terminal startup/PDF warnings;
owner confirmed the checkout-running application is closed before edits.
Implementation: complete.
Automated verification: 40 startup/catalog and 156 combined native checks pass.
Design verification: actual native PDF rendering/navigation/search inspected.
Independent review: no findings; native targeted-deletion probe passed.
Owner acceptance: not performed.
Release authorization: not applicable; editable checkout maintenance only.

## Scope and decisions

The failed startup received a trust path without its intended directory prefix.
The selected public trust file exists. Keep strict trust validation and improve
the launch instructions to use literal absolute paths without a shell-variable
dependency. Use neutral public-trust diagnostic wording. Do not change keys,
catalogs, preferences, profile data, schema or managed Originals.

Reproduce the three Qt PDF connection warnings with public synthetic originals,
then fix consumer/document/device teardown in dependency order. Do not hide Qt
messages or weaken GUI-thread ownership. Preserve queued PDF status/password
handling and existing transaction-page navigation/highlighting.

Primary owns trust diagnostics, launch documentation and this record. Desktop
owns `document_viewer.py` and focused viewer/lifetime tests; no overlapping
writers. Primary also updates the adjacent navigation test's closed-consumer
assertion to require native destruction. Tests use isolated synthetic profiles
and public PDFs. The owner
profile remains untouched; its launch README may be updated under the existing
terminal-cutover authorization.

## Verification

The original PowerShell expression reproduces both supplied paths: assigning the
directory yields the intended absolute trust path; a null variable yields the
reported root-only path. The selected trust file validates with its existing two
public keys. The external launch README now contains literal paths, verified
after writing; no other owner files were changed.

`test_terminal_entry.py`, `test_main.py` and `test_data_catalog.py`: **40 passed**,
raw process exit **0**, on Windows / Python 3.13.15. Missing/invalid trust still
refuses before Qt; chooser and explicit-profile paths retain selected keys.
Changed trust-code Ruff checks and formatting pass.

Desktop reproduced exactly three null-connection warnings when closing a public
synthetic PDF under Qt 6.11.2. Both search-model null setters and the PDF view's
internal link-model null setter produce them. Consumer disposal while the
document/device remain valid removes the warnings without filtering messages.

Final combined native integration: **156 passed in 47.53 seconds**, raw process
exit **0**, normal GC, Windows / Python 3.13.15 / Qt 6.11.2. The 11-module batch
includes document viewer, PDF load callbacks, original lifetime/navigation,
document/account browsers, import originals, GUI/workspace lifetime and HSA/
ordinary async review. Command: the client Python executable with `-B -m pytest
-p no:cacheprovider --journey-native`, the corresponding test files and `-q`.
No new financial, persistence or UX policy was introduced.

Focused PDF/viewer/lifetime checks: **44 passed** offscreen and **44 passed** on
native Windows, both raw exit **0**, normal GC. Cover repeated replacement,
active search, encrypted/broken PDFs, pre-load close and all host-exit paths.
Tests check actual native consumer destruction on the GUI thread before document
close, with backing bytes still available at close. Ruff passes.

Independent review found no issue. Its native probe verified that consumer-scoped
DeferredDelete delivery does not dispatch an unrelated queued parent deletion or
zero-delay timer; ordinary later cleanup safely destroys the remaining objects.
Queued status/password/search callbacks retain closed-state guards. Public-trust
changes affect diagnostics only.

Native screenshots under `scratch/native_cutover_pdf_consumer_ui/` show readable
PDF pages and a highlighted page-2 search result with navigation/search controls
intact. Desktop and primary inspected the actual images. No substantial journey
change or owner acceptance is claimed.

An initial 11-module offscreen integration run passed **155** and failed **1**:
the navigation regression test dereferenced a search model after close. Updated
that assertion to require the retained model's native invalidation and cleared
view pointer, preserving the document-close and timer-warning assertions. This
matches disposal semantics rather than restoring the noisy null setter.

## Remaining limits

The next ordinary launch uses the edited checkout directly; no runtime copying,
environment update, profile migration or reimport is required. Other operating
systems and owner acceptance were not exercised in this Windows maintenance task.

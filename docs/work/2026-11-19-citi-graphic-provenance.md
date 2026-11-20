# Citi benefit provenance and remaining shared statement roles

Date: 2026-11-19. Roadmap IDs: V2-3/P2-4. Branch: `feature/client-financial-insights`.
Authorization: continue family-wide warning improvements after the 275 to 254
review-file reduction; no per-document exemptions.
Implementation: complete.
Automated verification: focused, integrated/native and same-source audit pass within named limits.
Design verification: native public proof details inspected; no substantial journey change.
Independent review: complete, no outstanding actionable findings.
Owner acceptance: pending integrated milestone.
Release authorization: not authorized.

## Scope and controlling decisions

Baseline `ac4a135`; implementation commits `020175d` (Wells) and `087aa99`
(Citi/provenance). Recognize repeated Citi savings artwork only through bounded
source-bound image identity, geometry and independently labelled printed money.
Keep period savings separate from lifetime savings. Contextually resolve dated
source variants only with complete source proof. Continue remaining Wells role
patterns where their entire numeric/date content can be accounted for. Unknown
content remains reviewable; no financial rows, signs, identities or dates may be
changed merely to suppress a warning.

Root owns evidence model/versioning, fixed worker dispatch, pipeline integration,
warning policy, common evidence presentation, lifecycle and records. Evidence
specialists own Citi and Wells modules/tests separately. Independent integrity
review is read-only; specialists do not recursively delegate or commit.

Only the owner-authorized audit-selected originals and minimal same-family clean
comparisons may be read, in memory, with no source copies or private text/images in
Git or routine logs. The same directory's bounded full audit is authorized for
comparison. Live and populated trial profiles remain untouched. Tests use public
synthetic sources and disposable profiles; unsigned development definitions are
not an installed signed release.

Graphic proof has explicit image/region locations and bounded supporting
locations, rather than pretending image text was extracted. Evidence envelope
version 3 admits these locations; version 2 remains readable with its original
shape and cannot carry new graphic proof. Profile revision 29 prevents an older
binary from accepting incompatible new evidence; earlier disposable pilots must
be recreated, with no migration or live-profile activation.

## Result and review

Wells source-role engine 3 and business statement-v4 add complete print-footer
caption/control frames, complete savings-limit/business-transfer timing notes,
conditional linked-product waiver notes and exact adjacent short-fragment packets.
No fuzzy matching, bare-number inference or broad legal-policy waiver. Financial
namespaces remain personal 1 and business table 2.

Exact replay of the 161 remaining Wells sources against `ac4a135` reduces personal
reviews 140 to 129 and business 21 to 19, clearing 13 additional files. Unknown tail
occurrences fall 2,097 to 1,896. All complete financial account payloads, identities,
raw fragments, dates, periods, endpoints, capture/arithmetic flags and original
hashes match baseline. The remaining rows include prose/labels, decorations,
money/date shapes and other numeric context; they are not waived. Independent
review reports no actionable Wells findings after 91 focused tests and 43 direct
public boundary probes.

Citi source-role engine 6 retains the original definition/revision and financial
namespace 4. Of 80 plausible graphic-caption sources, 51 produce bounded matched
lifetime proof. Components additionally require the unique located billing-period
header and their finite header-to-footer frame; period components are never summed
to establish lifetime savings. Unknown artwork, malformed decoder packets, source
or line drift, unsupported geometry, extra currency and mismatched totals remain
unresolved or refuse the operation safely.

Final replay of all 131 recognized older-Citi sources preserves complete financial
account JSON and original hashes for all 131, with arithmetic verified and capture
unverified unchanged. Review files fall 93 to 75 (18 clear); unclassified monetary
lines fall 384 to 299. None of the 38 previously clean Citi sources gains review.
The five no-activity cases and two hard full-year-date refusals remain unchanged.
No newly extracted financial facts are claimed for those failures. Earlier
provisional counts were superseded by the stricter period-header verification.

## Verification

Shared Windows checks: 65 model/profile/presentation/dispatch/product-default
tests passed, including native Qt rendering and software-test selection of graphic
support, raw exit 0. Selected source-line proof is readable and copyable in the
existing Evidence details panel; location tooltips retain full support. Saved
version-2 snapshots retain exact bytes through reopen/backup, and old profile-28
markers are refused before writable use. No owner acceptance follows.

Prepared graphic handoff and actual fixed worker-entry integration: 9 tests passed;
confirmation and saved reads do not decode again. The handoff fixture injects a
strictly validated public child packet; it does not certify image recognition.
Unsupported artwork and malformed/cancelled child operations remain separate
worker tests. Pydantic's required lower bound matches the already locked 2.13.4;
offline lock check passes with no resolved version or package/hash changes.

Independent integrated review: 221 tests passed, raw exit 0; 43 Wells, 18 image
descriptor, 10 source-binding and seven malformed-protocol probes passed. Real
worker/app entry and in-flight joined cancellation passed on Windows. Review found
and resolved strict JSON tuple decoding, malformed/duplicate support, unknown art,
geometry exclusion, synthetic stream reopening and component-period proof gaps.
No outstanding actionable finding. The reviewer used public synthetic data/code,
not originals or owner profiles; archive parity/reduction is implementer evidence.

Additional integration: 188 tests passed, one skip for this Windows account's
inability to create symlinks, raw exit 0. Catalog admission, prepared authority,
ordered parallel imports/native dialogs, warnings, summary routing, source recovery
and read-only audit safeguards passed. Changed Python files pass Ruff/format,
whitespace and offline lock validation. No actual frozen binary or other platform
was built or accepted in this pass.

Final same-directory audit completed all 945 files with three workers while the
Citi replay used one. It recognized the same 943 sources and retained the same two
failures. Required-review files fall **254 to 223**, or **275 to 223** across both
implementation passes. No new review cases or failures. Remaining reviews are
129 personal Wells, 19 business Wells and 75 older Citi. All 945 source hashes and
all 943 recognized declaration/revision/digest, typed periods, row counts and
source-group counts are unchanged. All 637 unrelated/failed metadata records are
identical. The private ignored report contains explicitly requested filenames and
bounded metadata; no source rows/amounts or account identifiers were added.

Commands used the locked Windows Python 3.13.15 with isolated application data and
null keyring, `PYTHONPATH=.;client/src;client`. Main checks:

```text
python -m pytest -q -p no:cacheprovider client/tests/test_source_evidence.py client/tests/test_v2_profile_store.py client/tests/test_v2_evidence_preview.py client/tests/test_main.py client/tests/test_v2_wells_account_defaults.py --journey-native --journey-artifacts scratch/citi-graphic-native-final
python -m pytest -q -p no:cacheprovider client/tests/test_v2_catalog_import.py client/tests/test_v2_prepared_import.py client/tests/test_v2_prepared_import_integration.py client/tests/test_v2_parallel_import.py client/tests/test_v2_parallel_import_desktop.py client/tests/test_v2_import_warnings.py client/tests/test_v2_summary_family_routing.py client/tests/test_v2_source_recovery.py client/tests/test_v2_citi_benefit_preparation.py devtools/local_statements/test_audit_v2_imports.py --journey-native --journey-artifacts scratch/citi-graphic-integration
python devtools/local_statements/audit_v2_imports.py <authorized-directory> --development-definitions devtools/parser_engine_pilot --pattern '*.pdf' --workers 3 --report <new-private-report> --show-filenames
python -m ruff check <changed-python-files>
python -m ruff format --check <changed-python-files>
uv lock --project client --check --offline --cache-dir <isolated-cache> --python <locked-python>
```

Fresh disposable test: `scratch/v2-owner-fresh-20261119-citi-proof-d87122dd/`
with `Open-workflow-test.cmd`, pinned to implementation `087aa99`. It contains 325
verified public runtime/resource files, 23 development definitions, profile schema
29 and only the protected Loan interest category; sources, financial accounts,
budgets, journals, transfer/origination/value and consolidation history are empty.
Fixture signing private key was discarded. Native Windows startup was ready,
import enabled, Documents empty, all six navigation entries present, profile digest
unchanged and raw Qt/process exit 0. Public empty-window screenshot inspected.
Existing populated trials remain untouched.

The first copied smoke helper mistakenly read a DocumentsTable model from the
window rather than its child table. That smoke was interrupted; the helper was
corrected against actual code and its timer cleanup made fail-safe. A separate
fresh bundle passed the final startup check. This helper issue did not change the
application, audit or source parity results.

## Remaining work

The remaining unknown Citi/Wells content, two dated-start failures and five empty
Citi statements need further complete source proofs. The next Wells opportunity
is assessing a source-bound nonfinancial exterior-text policy, rather than adding
individual notice exemptions; no such broader policy was implemented here.
Native Windows source execution and command-shaped frozen dispatch do not attest
an actual packaged executable, Intel/macOS behavior, owner acceptance or release.

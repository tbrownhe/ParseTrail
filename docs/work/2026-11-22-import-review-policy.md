# Import review for concrete defects

Date: 2026-11-22. Roadmap IDs: V2-3/UX/P2-4. Branch: `feature/client-financial-insights`.
Authorization: owner approved explicit defect-triggered preview, informational
unfamiliar content/missing verification/zero activity, separate automation checks
and a new when-needed default. Adjacent-statement inference is deferred.
Implementation: complete in `601463b`.
Automated verification: focused, integrated/native and same-source audit pass within named limits.
Design verification: native public information/defect panels inspected by specialist and integrator.
Independent review: complete, no actionable findings; private archive verification is implementer evidence.
Owner acceptance: pending integrated milestone.
Release authorization: not authorized.

## Scope and controlling decisions

Baseline `2ec2cb0`. Unclassified money, prose, summary/footer/date context, zero
rows and absent balance verification do not force import preview. Explicit
arithmetic/transaction defects and required unknown financial fields still do;
parser/admission failures remain failures. Account creation and ambiguous format or
account decisions remain separate user decisions. Explicit saved Always preview
remains honored. New/missing preview preferences use Only when attention is needed;
matching, assumed-date and financial automation opt-ins stay independent and off.

Root owns shared finding extraction, explicit preview projection, independent
automation guard wiring, policy/guard regressions, integration, contracts and
records. Desktop specialist owns preference/default fallbacks and focused native
tests. Integrity review is independent/read-only. No schema, parser, decoder,
source evidence or financial posting rule changes are selected.

Only the previously authorized same-directory audit sources may be read for the
bounded read-only audit. Owner originals and populated trials stay read-only and
uninspected beyond that scope. No source copies, private text/images, account
identifiers or amounts go to Git/routine logs. Tests use public synthetic sources,
disposable profiles and null credentials; root `.env` and live profiles are not used.

## Result and review

The old source-quality computation is extracted unchanged into `v2_source_quality`.
Its restrictive classifications feed `automation_source_blockers`, not preview
severity. Both financial automation services use that independent guard. New
preview projection uses explicit defect codes and distinguishes optional unknown
running balances from required unknown transaction/component amounts or dates.
No severity follows merely from words such as unresolved, failed or mismatch in
an unfamiliar code. Future retained financial defect codes must update both
policies together; current parsers refuse those cases before admission.

Original guard regressions remain under a separate test module, and parser role
tests explicitly protect conservative source qualifications. New preview tests
cover informational content, bounded locations/counts, real mismatch, empty rows,
unknown required/optional fields and unchanged evidence. No balancing or inferred
source values are introduced.

## Verification

Windows locked Python 3.13.15 with isolated application data and null keyring:
174 focused policy/guard/actual automation/default tests pass, raw exit 0.
Independent review confirms all eight shared functions/classes match baseline AST;
42 runtime cases retain exact old blocker codes/messages/locations/counts, and
157 focused plus five preference tests pass independently. Desktop reports 27
tests pass including four native public panel cases at 1050x700/1280x800; preview
does not write profile bytes or journals. Both kinds of panel retain original
document access, full warning details and explicit not-saved/nonposting wording.
Qt tests use software events; this does not establish owner acceptance.

Final integrated selection: **339 passed, one Windows symlink-permission skip**,
raw exit 0, in 28.17 seconds. It covers account/format decisions, prepared import,
ordered parallel/native import, actual automation integration, summary routing,
original source roles and read-only audit safeguards. Initial run had one obsolete
expectation that malformed exterior closure metadata forced preview; updated test
keeps it informational and independently asserts the unchanged automation blocker
and no authored lifecycle mutation. Targeted final policy/family integration:
45 passed, raw exit 0, including a new 32-fragment first-warning location bound.
The full source fragments remain intact while displayed locations are capped at 16.
Changed Python files pass Ruff/format and Git whitespace checks; commit hooks pass.

Final read-only audit completed **945 sources**, recognizing the same **943** with
the same **two extraction failures**. Source-review requirements fall **223 to 0**.
All 945 source hashes and 943 candidate declaration/engine/extractor, typed period,
row and source-group metadata are identical. Every warning code, occurrence count
and location is retained; only classification changes. No account assignment or
financial posting is performed by the audit. All archive warnings already used
bounded locations; no archive case exercises the new optional-field fallback.
No parser, source envelope or profile schema changed, and this result does not
claim complete financial capture or automatic-account availability.

Main commands use `PYTHONPATH=.;client/src;client`, isolated APPDATA/LOCALAPPDATA,
null keyring and the locked client interpreter:

```text
python -m pytest -q -p no:cacheprovider client/tests/test_v2_import_warnings.py client/tests/test_v2_automation_source_checks.py client/tests/test_v2_loan_automation.py client/tests/test_v2_statement_value_automation.py client/tests/test_v2_import_review_defaults.py client/tests/test_v2_import_automation.py
python -m pytest -q -p no:cacheprovider client/tests/test_v2_import_accounts.py client/tests/test_v2_workspace_account_import.py client/tests/test_v2_workspace_recognition.py client/tests/test_v2_prepared_import.py client/tests/test_v2_prepared_import_integration.py client/tests/test_v2_parallel_import.py client/tests/test_v2_parallel_import_desktop.py client/tests/test_v2_loan_automation_integration.py client/tests/test_v2_statement_value_automation_integration.py client/tests/test_v2_family_warning_import_integration.py client/tests/test_v2_summary_family_routing.py devtools/local_statements/test_audit_v2_imports.py devtools/parser_engine_pilot/test_summary_followup_shapes.py devtools/parser_engine_pilot/test_summary_context_roles.py devtools/parser_engine_pilot/test_legacy_citi_lines.py devtools/parser_engine_pilot/test_wells_loan_lines.py devtools/parser_engine_pilot/test_hsa_cash_source_output.py --journey-native --journey-artifacts scratch/import-policy-integration-final
python devtools/local_statements/audit_v2_imports.py <authorized-directory> --development-definitions devtools/parser_engine_pilot --pattern '*.pdf' --workers 4 --report <new-private-report> --show-filenames
```

Fresh pinned test: `scratch/v2-owner-fresh-20261122-review-policy-12e627e9/`
contains `Open-workflow-test.cmd`, 327 verified public runtime/resource files and
23 development definitions at implementation `601463b`. It starts with profile
schema 29, when-needed preview, all other opt-ins off and only the protected Loan
interest category. Sources, observations, financial accounts, budgets, journals,
transfer/loan/value and consolidation history are empty. Fixture private signing
key was discarded. Native Windows startup passed: ready, Documents empty, import
enabled, when-needed preference, six navigation entries, profile digest unchanged
and raw Qt/process exit 0. Existing populated trial folders remain untouched.

## Remaining work

Adjacent-period continuity/derived anchors and a focused integrity/remediation
workflow are deferred on the roadmap. The two existing dated-start parser failures
remain extraction work. Other platforms, actual frozen installation, owner
acceptance and release remain separately pending.

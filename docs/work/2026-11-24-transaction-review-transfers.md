# Transaction review and transfer resolution

Date: 2026-11-24, America/Los_Angeles.
Handover baseline: `f5a9902`, branch `feature/client-financial-insights`.
Owner selected the next phase's focus; discovery/design/implementation not started.
Continue this single record through the next phase rather than creating a second
plan, acceptance log or handover. No release authorization is implied.

## Start here

Read repository `AGENTS.md`, the ParseTrail workflow skill and relevant current
contracts, especially `docs/client-v2-unified-store.md`. The import pass is closed:
[import closeout and reference](2026-11-23-import-closeout.md). Consult its linked
earlier records only for a specific question; do not restart completed import work.

Owner reports fast historical imports, a strong Accounts browser and improved
red/green account setup feedback. This is feedback on those journeys, not an
accounting audit or full release acceptance. The next pass should focus on what
a user does after importing: transaction review, accounts/nickname revisions as
needed for comprehension, and independent transfer resolution.

## Reference and current runtime

The closeout record identifies the owner-designated, verified read-only historical
snapshot and its local manifest. It contains 946 sources, 30 accounts including
the protected Loan interest category, 25 journal entries, 176 dated values,
zero borrowing events and zero transfer-resolution links at capture. This is
not an empty or evidence-only database: automatic/manual decisions present at
capture are part of the reference.

The ignored `scratch/current-post-import-reference.txt` points to the frozen
reference directory. Preserve its digest/read-only attribute. For any rename,
posting, transfer resolution, correction or other mutation, create a NEW disposable
SQLite backup copy, with isolated preferences/catalog/application home. Never
remove the reference's read-only attribute, mutate the working owner workspace,
copy private content into Git or put financial rows in routine logs/screenshots.
Read-only relevant investigation and disposable-copy tests are authorized by the
owner's reference designation; service contributions/publication remain separate.

The ignored `scratch/current-import-closeout-runtime.txt` points to the latest
pinned runtime bundle. Its `Open-current-workspace.cmd` opens the owner's existing
browsing workspace; do not use it for automated mutation tests. Runtime code is
`a3d6972`, schema 30, 339 verified public runtime files. Later documentation
commits do not change its code. Old launchers remain pinned to older code; do not
silently replace them or request a new historical import. Use the existing runtime
pinning helper for a separate new test launcher when appropriate.

## Existing behavior to preserve

- Sidebar: Documents, Accounts, Review, Transfers, Budget, Reports. Documents and
  Accounts have independent sortable/filterable statement/original browsers.
- Review purpose, category and posting are authored interpretations of immutable
  evidence. Initial reason defaults to `Initial Review`; corrections need fresh
  reasons. Already staged, unchanged selections must not offer another stage.
- Supported transfers can have either amount sign. Transfer purpose is currently
  required for automatic matching eligibility. Marking a transfer must not force
  navigation to matching; a second statement may not exist yet.
- Loan payments can post principal/interest with an unresolved counterpart;
  matching belongs to Transfers. Internal transfers/card repayments are not
  another expense. Summary contributions/market changes remain period evidence,
  while recorded closing values are separate from transactions/budget spending.
- Exact money, supported dates, source locations, source/account identity and
  correction history remain authoritative. Unknown dates/coverage stay unknown.
- Financial account nickname edits retain account identity/history. Imported
  institution/product metadata is protected. Consolidation is an explicit
  irreversible combination of bookkeeping records for the same actual obligation,
  not a nickname change or permission to combine unrelated obligations.
- Preserve draft and return context across Accounts/Reports/Transfers/Review.
  Blue indicates a useful next action; completed history actions stay neutral.

## Recommended first work

Create an isolated disposable copy of the reference and inspect the actual native
Review/Transfers journeys before prescribing screen changes. Use a small UI/UX
review plus disjoint desktop/ledger work when justified by the findings, and
independent integrity review for material financial/persistence changes. Establish
observable discovery/completion/correction criteria and record screenshots with
private content kept local; use synthetic reproductions for committed regressions.

Entry points: `gui/v2_workspace_window.py`, `v2_cash_activity_review.py`,
`v2_card_purchase_review.py`, `v2_ordinary_review.py`, `v2_review_navigation.py`,
`v2_transfer_workspace.py`, and their headless review/resolution services.
Do not infer matching rules or change accounting policy in widgets.

Known profiling lead: general `account_anchor_snapshot` reads measured around
21 seconds on the reference. That older path was outside import closeout scope.
Measure relevant review/transfer reads before optimizing; retain full corruption,
binding, stale-preview, rollback, consent and history validation. Existing reuse
is bounded to the owning read transaction's initial unchanged write epoch and
clears on mutation/failure/exit; avoid process-wide evidence/history caches.

## Verification carried forward

Import closeout: 65 combined native UI checks and 86 final core checks passed;
independent evidence/financial/UI reviews passed. Root inspected full-row tail
navigation with the original visible at 1050×700 and 1280×800. New pinned startup
passed on a synthetic fixture with unchanged profile and raw app/process exit 0.
The reference hash/read-only attribute were rechecked after read-only profiling.

Use locked `client/.venv/Scripts/python.exe`, disposable APPDATA/LOCALAPPDATA,
null keyring and `PYTHONPATH=.;client/src;client`. Native screenshot checks use
`--journey-native --journey-artifacts scratch/<new>` and normal GC. Completed
test sequences must exit cleanly. Windows Qt software checks are not uncoached
human, other-platform, screen-reader or release acceptance. Details and known
fixture/platform limits are in the closeout record.

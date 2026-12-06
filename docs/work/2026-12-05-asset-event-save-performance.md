# Asset event confirmation performance

Date: 2026-12-05. Branch: `feature/client-financial-insights`. Desktop client only.
Authorization: owner reports theft/insurance Confirm and save exceeded a minute
after correcting a valuation. Existing permission allows disposable profile copies;
normal app closure confirmed before runtime edits.
Implementation: complete; exact selected pending-history read.
Verification: populated before/after, worker-service and native checks pass.
Independent integrity: selected proof, ownership, stale refusal and rollback pass.
Owner acceptance/release: not performed or inferred.

## Scope and plan

Measure the complete save journey: queued/read admission, fresh preview validation,
atomic mutation, post-write validation, completion delivery, saved-state refresh,
dated value reload and painting. Separate instrumentation overhead, cold admission
and warm operations. Use a SQLite read-only backup of the named current profile
into an ephemeral system-temp directory; mutate only that disposable copy. Reproduce
a real saved loss/claim correction, not merely an already-saved request retry.
Only aggregate timings, row/query counts and code-function stacks may enter routine
logs or this record; private rows, names, amounts, IDs and SQL parameters stay local
to the disposable process. Synthetic regression fixtures are the only committed data.

1. Profile and identify dominant costs, including post-confirmation refresh and
   worker/service serialization. Prefer set-based SQL and verified-revision reuse
   over repeated graph construction, per-row lookups or evidence reconstruction.
2. Fix the measured structural waste with exact dependency invalidation and bounded
   scope. Preserve original receipts/provenance, active ownership/valuation semantics,
   source/capacity proof, stale refusal, exact correction inverses, atomicity and
   uncertain-outcome recovery. No live mutation, reset, weakened audit or schema
   change unless measurements justify and the existing migration contract permits it.
3. Verify focused correctness and populated cold/warm journey latency/query/decode
   counts; independently review material financial/persistence changes. Native-check
   actual completion, refresh and cleanup. A new interaction model is not selected.

Root owns conversation, GUI/service investigation, integration and docs. Ledger
specialist owns the measured core fix and headless tests after root selects it.
Independent integrity reviews the actual diff. One writer per file; no recursive
delegation or specialist commits. Commit the plan before runtime edits and logical
fix hunks only after passing focused checks.

## Findings and verification

The existing editor submits a confirmed preview to the profile-owned service, then
reloads event/acquisition snapshots and dated values on completion. Service checks
tokens and the durable receipt without an ordinary post-save full audit. GUI table
construction contains only the event's selected assets/receipts; the measured
financial confirmation itself reproduces the long delay.

On the disposable populated backup: 9,851 journals, 19,735 postings, 9,777 source
allocations and 19,169 source observations. Metadata-only correction reuses saved
journals and confirms in roughly 17 ms; it does not reproduce the user's financial
posting path. Withdrawing the existing event then creating a fresh insured loss
with the same selected asset/receipt forces real monetary posting.

Instrumented fresh confirmation took 105.8975 s, with 2,047 SELECTs/5 WITHs. Dominant
cost: `_release_ordinary_receipts → pending_transfers.read_history` 103.0797 s,
1,928 source validations and 619 source inventory reconstructions. The helper asked
for all pending history even though it only needed current actions for the selected
bank receipts. The existing `read_history(row_ids=frozenset(...))` already verifies
each selected row's complete revision chain. The fix passes the exact receipt IDs
to that reader; subsequent ordinary preview/post already uses selected source scope.
No new SQL, cache, schema or weakened validation is required. Uninstrumented before/
after timing and final focused checks follow below; profiled and plain timings
are separated so instrumentation overhead is not presented as an improvement.

Equivalent monetary saves on independent disposable backups, without cProfile:

| Confirmation | Elapsed | SELECTs | WITHs |
| --- | ---: | ---: | ---: |
| Original complete pending-history read | 100.5776 s | 2,047 | 5 |
| Exact selected pending-history read | 2.6139 s | 223 | 6 |

Approximately 38.5× faster, 97.4% less elapsed time in this reproduction. Fixed fresh
preview was 2.5351 s; metadata-only corrections remain about 15 ms. These operations
follow profile opening/admission, not cold-disk startup. Same assets, receipts and
financial shape; no original database mutation. The write's remaining selected
source/capacity validation still runs. Full worker-service and refresh measurement
is separate below.

Native Windows synthetic asset/history/claim regression command:

```powershell
$env:PYTHONPATH='.;client'
$env:QT_QPA_PLATFORM='windows'
& client/.venv/Scripts/python.exe -m pytest client/tests/test_asset_history_desktop.py client/tests/test_asset_claim_refinements_ui.py --journey-native --journey-artifacts scratch/asset-save-performance-native -q -p no:cacheprovider
```

22 passed in 21.37 s, raw exit 0, including financial saves, saved-state reload, correction,
source ownership, claim choice, value inspection and pending-work cleanup. The known
Windows COM `0x8001010d` diagnostic appeared during native input; the process continued
through all checks and exited normally. Actual captures are retained under the
ignored artifact directory; no new navigation/interaction model was introduced.
The primary inspected the actual saved sale/receipt native view with readable fonts,
saved-history status, receipt amount and disabled duplicate confirmation.

Independent integrity review reports no actionable finding. Synthetic probes verify
pending → withdrawn → pending latest action, withdrawn-only and unrelated histories,
exact reviewed-income replacement, one active source allocation, corruption of an
older selected revision with intact latest row, stale refusal and failure after
ordinary release with full rollback. Full audit continues detecting unrelated
corrupted pending history. The final focused scope regressions passed 8, exit 0.

### Full service and final regression results

Another independent disposable backup exercised the actual ProfileService command
path with isolated preferences. Full audited startup/admission was measured
separately at 17.0435 s; it is not included in the button's already-admitted save.

| Worker-service stage | Elapsed |
| --- | ---: |
| Fresh financial preview | 2.3754 s |
| Confirm, durable receipt and committed/current outcome | 2.3126 s |
| GUI-equivalent event/acquisition read-set refresh | 0.0162 s |
| Dated asset value refresh | 0.0035 s |
| Exact confirmed-request retry, already saved | 0.0023 s |

Save plus those refresh reads took 2.3323 s; preview plus save/refresh took 4.7077 s.
The initial save reported committed/current and not already saved, so this is an
actual monetary confirmation rather than a retry shortcut. Service closure completed.
These timings exclude painting; the separate native suite verifies the rendered
save/refresh/close behavior on synthetic profiles.

Final headless regression command:

```powershell
$env:PYTHONPATH='.;client'
& client/.venv/Scripts/python.exe -m pytest client/tests/test_asset_event_save_scope.py -q -p no:cacheprovider
```

8 scope cases passed in 5.06 s after final test formatting. The broader focused
asset/claim/receipt/pending-transfer/ordinary-change selection passed 104 in 55.21 s.
The new tests cover four receipt states, mixed rollback/retry, stale intent,
corrupted older selected revisions and bounded movement/query/source-inventory
work with 1 versus 40 unrelated pending histories. Ruff check/format pass for both
changed Python files. No UI, schema, caching or accounting policy change.

All temporary real database copies were cleaned up. Only aggregate timings/counts
and code-function stacks were logged; private financial rows, source parameters and
database copies were not placed in Git. The original profile and originals remain
unchanged. The code change is three lines in `asset_dispositions.py`, reusing the
existing selected reader; plan commit `edb3c54` preceded implementation. Native
Windows was tested; owner acceptance, other platforms, full cold-storage behavior
and peak memory are not attested. Fresh discovery was not repeated because the
already-reviewed interaction model is unchanged.

# Loan funding wording and loading feedback

Date: 2026-11-23. Baseline: `29c3fb0`.
Implementation, focused verification and independent integrity review: complete.
Owner acceptance of this revision is not claimed.

Owner reports roughly ten seconds before loan setup appears, another ten before
funding candidates, and reversed confirmation wording. The loan supplies the
deposit; the deposit does not fund the loan. Use “This deposit came from this
loan” and explain selection in that direction. Put visible indeterminate progress
beside the loading message in loan landing, setup queue and funding review.
Keep selection/assertion/preview/final confirmation explicit and cancellation safe.

Root owns three GUI files and focused loading tests. Ledger owns a narrow combined
funding read in `v2_profile_store.py` plus headless tests; integrity independently
reviews its transaction, evidence/history and refusal behavior. No schema, financial
policy, posting-date inference or user-data changes. All investigation and mutation
use newly generated public fixtures/disposable profiles; prior populated tests and
owner originals are untouched.

Static tracing finds the funding screen requests a setup snapshot and then a full
origination snapshot only to use its history. The latter unnecessarily builds
Capital source candidates and outgoing bank rows. Read setup plus complete validated
origination history in one committed snapshot, preserving write-time revalidation.
This removes duplicate work; synthetic measurements do not establish elimination
of the owner's reported ten-second waits. Broader loan-landing performance remains
separate from truthful loading feedback.

## Result and verification

The checkbox, initial guidance and selection prompt now describe the deposit as
money from the loan. Loan landing, setup queue and funding review show an
indeterminate progress bar while their worker is pending. The landing/queue status
is above the table; a pending landing read no longer displays the premature
“No supported loan activity” selection message. Preview validation also reports
that it is checking the chosen deposit. No confirmation is preselected.

`loan_setup_funding_snapshot()` returns setup and complete validated origination
history in one owned BEGIN/ROLLBACK. It refuses nested transactions, releases reads
on failure and creates no writes. The GUI no longer constructs unused Capital
origination rows/outgoing bank candidates for that history. Independent integrity
review found no actionable issue. A WAL test committed real synthetic funding
between the two internal reads: the current frame remained pre-commit, and the
next read saw the reviewed event.

New public synthetic benchmark: 102 sources, 2,001 cash rows, one loan. Three-run
median previous → combined: pending 0.2853 → 0.1136 seconds; reviewed 0.3352 →
0.1476; withdrawn 0.3312 → 0.1521. All DTOs match exactly, reader total_changes
is zero and no transaction remains open. Evidence verifications fall from
307 → 103 pending. This does not reproduce or establish elimination of the
owner's ten-second delay. The landing's four broader service reads are unchanged;
do not describe progress feedback as a speed improvement.

Final combined sequence: 49 native/financial tests pass, raw process exit 0.
Three controlled slow-worker checks verify GUI events continue, progress remains
visible then disappears, and funding confirmation remains unselected/disabled.
Root inspected actual loading captures at 1050×700 in `scratch/loan-feedback-native`.
Final artifacts: `scratch/loan-feedback-final`. Existing funded post/withdraw/reopen,
pending setup and source-landing cases pass in the same process. Independent
headless checks cover parity, nested reads, corrupt source/history, failure cleanup,
rollback, no writes and concurrent snapshot consistency.

Only public generated/disposable data used. Windows AMD64, Python 3.13.15,
Qt 6.11.2/native windows plugin, Qt software events and normal GC. Other platforms,
scaling/accessibility and owner archive latency remain unverified. Previous pinned
test runtimes and their imported data remain unchanged.

## Same-workspace runtime handoff

At the owner's request, prepared a new public runtime bundle at
`scratch/v2-owner-runtime-20261123-loan-feedback-c7177c/`, code `a6ff143`, schema
30, 338 hash-verified runtime files. `Open-current-workspace.cmd` targets the
previously delivered `scratch/v2-owner-fresh-20261123-browsing-2ba6cf/` directly;
no profile, catalog, preferences or original is copied or migrated. Preparation
reads only the existing profile's schema through SQLite `mode=ro`; it does not
launch or modify the owner's populated workspace. The older launcher/runtime
remains intact. Close its old window before opening the new launcher.

The pinned helper validates the new bundle's manifest independently of the
selected workspace's catalog/trust. Verified actual pinned native startup against
a newly created synthetic validation workspace in the bundle: ready, six
destinations, new funding API present, profile byte-identical, raw app/process
exit 0. That validation fixture intentionally has no signed catalog and therefore
import is disabled; the launch target retains the owner's existing catalog and
preferences. This startup check does not inspect owner data or establish owner
archive performance/acceptance.

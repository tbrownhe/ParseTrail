# Client 2.0 parsing engine and declarative catalog

This is the current parser/evidence contract for the maintained client workspace.
The owner included engine simplification and a finite declarative catalog in
2.0, including every current parser family and the recent Citi PDF layout.
The [roadmap](../ROADMAP.md) owns P2 priorities, remaining gates and scope
selection; the [work records](work/README.md) own dated verification.
The [archived design and pilot history](work/archive/2026-10-25-client-v2-parsing.md)
retains the earlier proposal, comparisons and acceptance chronology.

The [profile cutover contract](client-cutover.md) preserves the existing schema-37
profile through direct checkout startup. It adds no 1.x database replay or category
carry-forward. Historical archive comparisons are read-only parser evidence.
Ordinary financial documents and analysis stay local.

The [structured-import and effective-evidence contract](client-evidence-selection.md)
adds bounded OFX/QFX and a fixed Fidelity activity CSV handler. Vanguard activity
uses QFX; its experimental CSV handler is retired. Structured
schema-4 facts coexist with unchanged schema-3 extractions; investment activity,
positions and account-value movements remain distinct from eligible cash rows.
Support depends on admitted signed declarations, not a filename extension alone.
QIF implementation and online banking are deferred.

## Target and distribution

Parent-side channel occurrence matching shares immutable coarse peer inventories
and indexes exact descriptions, preserving one-to-one copies and ambiguous/additional
occurrences. It checks cooperative cancellation and a conservative 64 MiB matcher
allocation reservation before constructing matching indexes/results. This is not
an OS limit or a whole-process RSS guarantee; fixed decoder limits remain separate.
Exhaustion reports the safe `occurrence_work_limit` refusal and imports no partial
source. Complete source strings, locations and output evidence remain unchanged.
Citi output builds one bounded immutable page-line index per adapter operation,
sharing it with exterior-text inventory. Byte/page/line bounds and cancellation
precede large allocations; Python line-break semantics, raw strings and locations
remain exact. Headless preparation/import and archive audit use a fresh PDF decode
scope per operation/file, sharing only identical source/mode/limit decodes. Success,
refusal and cancellation clear the scope; no batch-wide or persistent decoded cache
is introduced. Catalog/signature and complete evidence equality checks remain.

The client ships a finite engine and accepts versioned parser definitions as
signed data. Normal client parsing does not load the 1.x downloaded `.pyc` catalog.
Routine layout changes can use admitted definition revisions; new operations or
client-built extraction handlers require a client release.

The [catalog verifier/cache](../client/src/parsetrail/core/data_catalog.py)
verifies exact snapshot bytes, embedded definition hashes, release sequence,
engine/schema compatibility and strict declaration admission before activation.
It switches the complete offline release through an atomic pointer write;
unsupported declarations, tampering, mixed releases and silent downgrade are
refused. Explicit rollback and key rotation retain their separate trust rules.
A failed or cancelled activation preserves the last good catalog.

The [admission registry](../client/src/parsetrail/core/catalog_admission.py)
selects fixed finite operations. Definitions carry their supplied revision and
hash through parsing rather than requiring a new hard-coded hash allowlist for
each admitted revision. A financial-rule change still requires fixture review.
The [source pipeline](../client/src/parsetrail/core/source_pipeline.py) admits
only verified definitions. PDF requires one matching signed route; ambiguous or
missing routes and explicitly mismatched selection refuse before a source write.
CSV recognition fully parses installed CSV definitions, retains at most five
typed preview rows per valid candidate, and discards full candidate outputs.
Recognition also retains every distinct source-account group, including empty PDF
sections and unidentified CSV rows; more than 100 groups refuses explicitly.
CSV headers must match the declared ordered fields exactly, subject only to the
declaration's admitted explicit header normalization. Renamed, reordered or extra
columns are not fuzzy-matched. Header matching alone never authorizes admission;
complete file parsing and validation remain required. Interactive import first
asks which compatible account each group belongs to, always offering creation.
Institution/product choices narrow valid formats through signed associations.
The final Review import is read-only: users never assign amount, balance, date or
account columns. Exactly one compatible declaration is required. Conflicting
source-account group structures refuse before assignment; other unresolved overlaps
block final import until account metadata or the supported catalog/export resolves
them. The client does not guess or offer a parser-choice bypass. No valid candidate
has no forced-import override. Noninteractive import still requires a unique
valid CSV match unless an explicit validated selection is supplied.

Recognition opens no profile connection and writes no evidence. A selection binds
source SHA-256, catalog snapshot SHA-256, parser ID, revision and definition digest.
Both interactive workspace paths prepare the complete valid candidate set before
the GUI decision. A private operation owns canonical evidence bytes and authentic
recognition/catalog/review snapshots. The GUI receives detached bounded summaries
and an opaque operation ID; choices cannot replace evidence or prune routing proof.
The selected full evidence is reconstructed from those canonical bytes without
another source parse. Source/catalog are reread after review and immediately
before writing; physical profile, account basis, automatic preferences and all
candidate/assignment constraints are rechecked before atomic persistence.
Submitted choices/catalog are compared again after freshness callbacks. Writes
use private authorized snapshots; public-object mutations cannot redirect them.
Detected drift rebuilds the preview and requires another explicit confirmation.
Preview summaries are never treated as authoritative stored evidence. Exact
source retries reuse already verified saved evidence without another choice.
Batch Skip, cancellation and per-file refusal preserve completed imports and
original files. The interactive plan atomically retains evidence, creates only
referenced account drafts and assigns complete source groups; ledger posting
remains a separate explicit review. Headless source-only import remains available.

The workspace presents one compact progress window while preparing, saving or
advancing an import. The reusable account/review surface is visible only for a
current undecided request; both surfaces share workspace ownership and guarded
queued handoffs. Filename, phase, completed counts and cancellation consequence
stay current. Filename/path length, phase changes and result details do not resize
the progress surface; full paths and longer results remain selectable/copyable
with bounded scrolling. Neutral waiting state clears prior evidence synchronously before the
worker is released. Completion waits for the worker's actual outcome, preserves
confirmed writes and disposes resources on the GUI thread. A final report gives
per-file outcomes; cancellation never reports an already committed file as cancelled.

Batch preparation uses an initial CPU/available-memory budget capped at eight
coordinator threads, with an explicit 1–8 override in Settings/audit, for independent sources and
their existing isolated decoder processes. The ordered queue includes the current
consumer in its worker-sized slot bound; it does not enqueue or retain the full
archive. Raw decode caches are operation-local and released before handoff. Account
review, preferences, physical-profile validation, automatic policies and persistence
remain on the ordered consumer, so earlier account creation is visible to later
prepared files. Source/catalog freshness is checked before using speculative
successes or failures and again at the existing confirmation/commit boundaries.
Cancellation joins all producers and decoder children and disposes unused proof;
confirmed writes remain saved. One-worker mode retains the same admission rules.

Wells account suggestions use finite first-page account-product headings retained
as located `wells_account_product` evidence. The business and personal adapters
normalize known trademark/spacing variants for Initiate Business Checking,
Business Market Rate Savings, Everyday Checking and Way2Save Savings. Missing,
conflicting or promotional-only text does not supply a product. Recognition carries
bounded account-creation drafts from that same evidence into the form; it does not
decode again. Editable names include the recognized product. Wells loan names use
`Wells Fargo Loan` plus a distinguishing printed segment when the full 14-digit
number ends in the shared `0001`; the full unchanged identity alone remains the
matching key. This family never falls back to abbreviated-number automatic matching,
even when the global preference is enabled.

Institution identity comes only from reliable signed parser context or separately
authored account metadata. Generic column compatibility does not identify a bank.

OCCU section headings retain located `occu_account_product` proof for each exact
account identity. The source-account group carries its own product hint; a combined
savings/checking document never supplies one global product. Section-local hints
drive editable nicknames and product locking through retained creation drafts.
Unknown/conflicting headings remain choices. The engine role version advances
without changing financial observation namespaces.

The Citi legacy engine admits finite full-year dated context only with its exact
promotional/disclosure anchors and supporting locations. A known annual-purchases
sidebar may be separated only beyond the printed Amount column and transaction
amount, with located header proof. Unknown dated starts or parallel money still
refuse; row IDs, financial signs/dates and printed balance arithmetic are preserved.
Institution names/IDs are managed separately from the set of supported formats;
neither choosing an institution nor accepting a candidate establishes complete
capture, period coverage, reconciliation or accounting correctness.

The shared `verified_source_account_context` policy leaves generic CSV institution
and account class unidentified even if a signed format carries a bank label or
the user selected that format. It preserves exact verified PDF context and the
reviewed MOHELA CSV families only when their semantic declaration and located
observed-component shape qualify. Merely renaming a generic parser does not
qualify. Those same rules govern preview, account creation, automatic matching
and cross-document proposals, so later account setup cannot upgrade a format
choice into institution proof.

Catalog entries may contain bounded signed `account_profiles` associations with
managed institution (or wildcard), product and tracking scope. One format can
support several products and a product can have several formats. These associations
are compatibility, not source identification. Identifying `account_context` may
add a product only when established; reviewed single-product family defaults are
finite client policy. Generic CSV compatibility never upgrades those provenance
fields. Existing asset-cash/component/card/loan scope safeguards still govern the
supported interpretations; metadata cannot manufacture a new accounting path.
The catalog builder accepts `account-profiles.json` alongside declarations; signed
catalog admission validates products, scopes and managed institution identities.

The saved source snapshot keeps its chosen definition. Exact retries do not
replace that interpretation, and comparison reparsing remains read-only. The CSV
preview discloses before Import that changing the retained format afterward is
not yet supported. Post-import format correction remains an incomplete recovery
capability; this does not restrict existing reviewed category/date corrections.

The [workspace](../client/src/parsetrail/core/workspace.py) currently accepts
CSV and PDF sources. The bounded XLSX decoder has synthetic evidence only and
is not admitted to workspace imports. Catalog format support for a suffix or a
successful decoder test does not itself authorize runtime support.

The [catalog artifact builder](../client/scripts/catalog_release.py) produces
and verifies a deterministic signed snapshot in a new directory. Its encrypted
private key remains outside the repository; the selected public key must be in
the shipped trust store. The builder does not publish or activate artifacts.
Test-signing with an ephemeral fixture key does not establish production trust.

Production starter-catalog packaging and installed/offline acceptance remain
[P2-5](../ROADMAP.md#p2-5) work. Server storage, transport and publication belong
to separately scoped [P2-S](../ROADMAP.md#p2-s) work after the client handoff.
[DEC-2](../ROADMAP.md#dec-2), resolved October 25, permits local signed-catalog
installation for the first release and defers the service to separate later work.
No server table design, publishing UI or deployment is authorized here. The retired
1.4 executable-plugin catalog is historical evidence, not a current fallback or
an admitted source of executable parsers. Existing signed data catalog/public-trust
selection remains explicit during checkout startup.

## Initial code findings

The [parser inventory](client-parser-inventory.md) maps source families,
fixture coverage and finite-operation needs. Earlier findings about 1.x readers,
computed endpoints and candidate extraction are preserved in the
[archived review](work/archive/2026-10-25-client-v2-parsing.md#initial-code-findings).
Use current code and reviewed work records when assessing runtime behavior;
old pilot language does not establish a missing feature or a new admission gate.

## Definition and engine boundary

| Definition group | Contents |
| --- | --- |
| Identity | Stable parser ID, revision, institution/document label, suffix, schema version and required capabilities. |
| Recognition | Required headers, bounded text/metadata predicates, layout variants and explicit ambiguity refusal. |
| Extraction | Page/section/table selectors, account groups, column maps/named captures, bounded continuation and section boundaries. |
| Normalization | Exact money formats and signs, date formats/year resolution, bounded inherited dates and text normalization. |
| Evidence | Statement/export/observation kind, original fields and locations, value provenance and component roles. |
| Validation | Required/unique fields, component equations, independent checks where available, allowed absences and diagnostics. |
| Help | Download instructions and known source limitations. |

Declarations use strict schemas and a finite set of named operations. They cannot
execute Python, SQL, shell, `eval`, arbitrary module references, filesystem/network
actions or general expressions. Bound document size, nesting, row iteration,
normalization, pattern work and extraction output; regex length alone does not
bound matching time. Malformed, truncated, ambiguous and cancelled inputs must
have bounded refusal paths.

Prefer shared finite operations for common layout behavior. A remaining exception
uses a small named handler shipped with the client and selected from a fixed
registry; declarations cannot load downloaded code. Keep the exception visible in
the family inventory and assess complexity across engine, definitions, tests and
authoring/release tooling. Do not disguise a general programming language as JSON.

PDF library decoding, text/metadata extraction, annotations and word/table finding
run behind [fixed decoder workers](../client/src/parsetrail/core/worker_limits.py).
The boundary enforces source/output, page/row, wall-clock and OS memory limits,
terminates cancelled or overdue work, and refuses when required resource controls
are unavailable. XLSX ZIP/XML decoding uses the same boundary in its isolated
pilot. Worker dispatch happens before profile/GUI bootstrap through fixed
arguments; a declaration cannot choose a worker module or launch command.

Native Windows and Intel macOS decoder, termination and packaged-pipe evidence
remain distinct. Record the platform actually exercised. A Windows/offscreen
result cannot establish Intel or installed/offline acceptance. Remaining native
checks live in the roadmap rather than being inferred from a synthetic decode.

## Evidence and validation

Emit immutable observations, not journals. Retain exact source signs, values,
components, occurrence IDs and locations: PDF page/line/region, CSV row/column or
XLSX sheet/cell. Retain original source bytes and digest, exact definition bytes,
revision/digest, engine/extractor versions, normalization settings, output schema
and diagnostics in the client evidence/profile boundary.

Observed, derived, assumed and unknown values remain distinguishable. Calculated
balances never overwrite printed endpoints; unknown is not zero. Multi-account
and multi-loan identity survives without counting both summaries and components
as separate activity. Source rows with equal values remain separate occurrences
unless a reviewed interpretation establishes a supporting relationship; parsing
or account matching alone never authorizes postings. A separate standing
loan-payment preference, shown in the first-import guide and enabled by default
only for new unconfigured preferences, can post its narrowly supported future-import case under
the [single-store contract](client-unified-store.md), retaining the exact saved
evidence and distinguishing automatic authorization from manual review.

For dates, `derived` means deterministic resolution from printed source facts,
such as a Post month/day within the statement period. `assumed` identifies a
posting-date guess where only an activity/transaction date is printed. Preserve
the printed date separately. A global assumed-date preference defaults off and
can permit a reviewed entry to use the guess; toggling it never changes source
evidence. A later accounting-date correction reverses and replaces the journal.

Keep field validity, internal arithmetic, independent printed-source checks,
full-page capture, family parity, accounting review, reconciliation and period
coverage separate. A balanced equation or successful archive replay proves only
its named check. Activity spans, requested export ranges and capture times cannot
certify coverage. The owner-approved incomplete-capture presentation keeps
`capture_verified` false where complete capture is unverified; it does not add a
blanket balance-reconciliation blocker.

The import-preview decision uses explicit financial defects, not unfamiliar source
content. Printed arithmetic/total mismatches, identified transaction-row defects,
conflicting financial interpretations and unknown required transaction amounts or
dates require review. Existing parser/admission failures still refuse before
preview. No severity is inferred from substrings in an unfamiliar disposition code.
Unclassified money, prose, footer/date context, additional summary columns,
estimated dates, optional unknown running balances, zero captured rows and
unavailable/unverified balances are Informational by themselves. These remain
qualifications, not proof of complete capture, zero activity or correct accounting.
Account creation, ambiguous format/account assignment and recovery remain separate
required decisions. CSV is not a blanket review trigger.

New preferences default to Only when attention is needed; explicit saved Always
and when-needed choices are preserved. Automatic matching and financial posting
preferences remain independent. Warnings retain bounded locations/counts and full
codes, while complete dispositions remain immutable in source evidence. Preview
cannot repair source values or change accounting-date permission.

Shared source findings retain the former conservative classifications separately
from preview policy. Loan-payment and statement-value automation consult
`automation_source_blockers`, preserving their previous source eligibility. A
quieter preview cannot enable another automatic financial action. The finite Capital
payment/origination missing-opening and HSA/loan empty-frame qualifications remain
part of this conservative guard; missing source facts stay unknown. Check equations
use account/cash/principal scope, never gross loan payments as principal. New retained
financial defect codes must be considered in both policies; current row/ambiguity
failures are refused upstream.

The finite source-role examples below govern interpretation, retained provenance
and conservative automation qualification. Unclassified exterior content does not
force preview solely because its role has not been established.

Interactive preparation scopes bounded PDF decode reuse to recognition, ending
before user review. Exact source bytes, worker mode and resource limits identify
validated immutable pages/metadata. Each valid source interpretation is parsed
once during preparation; confirmation performs no source parsing or decoding.
Candidate canonical JSON shares a 32 MiB aggregate evidence budget, and only the
selected full model is reconstructed. Exceeding the budget refuses the entire
operation before review; candidates are never silently dropped. No private
temporary files, compression or persistent decoded-text cache is introduced.
Preparation resources are cleared on success, skip, failure, retry and cancellation;
public DTOs never own the session or full evidence. Cancellation is checked around
decoding, selection, freshness callbacks and atomic application. Guarded developer
APIs without an authentic session still rebuild recognition and require complete
selected-payload equality, including rows beyond the preview. Worker limits and
persisted source evidence validation are unchanged.

Account for candidate rows in declared activity sections as parsed, explicitly
ignored with a reason, or unresolved. Preserve unexpected dated/amount rows,
continuations, non-activity detail and unclassified page text visibly. Recent
Citi retains source dispositions and unclassified located text without promoting
summary/disclosure/detail lines to financial movements. A source-check failure
refuses admission with bounded diagnostics; never fabricate a balancing row or
endpoint to make the source agree.

The legacy Citi line engine separately recognizes finite anchored account/payment
summary, credit-term, bounded repayment-example, interest-detail and APR-table
shapes as informational source dispositions. It preserves values and locations
and creates no additional activity.
Extra monetary tokens (including truncated dollar amounts) on otherwise recognized
closing/total lines remain unresolved. Unlabelled coupon/disclosure amounts do not acquire a semantic role merely
through proximity or an equal amount. Engine identity records
the policy revision; declarations and retained snapshots remain unchanged. Exact
source retry still reuses its original evidence. No complete-capture or missing
transfer claim follows from reclassifying known non-activity text.

Vanguard summaries distinguish a complete, adjacent chart-axis frame from summary
amounts: the exact paired chart header and five decreasing, equally spaced
whole-dollar ticks are required. A standalone dollar line without that frame, an
incomplete frame or unexplained money/date text retains its conservative source qualification. Fidelity HSA
summary tails retain a finite accrued-interest/inclusive-value pair separately from
the statement closing value; their exact equation must agree. Recognized footnotes
and contact headings do not become activity. Unknown monetary/date tails remain
unresolved. Recent Citi percentage-only page text is informational only within its
existing bounded non-activity role; currency and unexplained monetary content
retain their conservative automation qualification. These source roles never certify complete capture or invent a
transaction, counterpart, date or balancing amount.

Additional audited variants retain explicitly labelled Vanguard current-period/YTD
columns separately, the finite merged Fidelity HSA contact/footnote line, Citi
benefit-savings sidebars with matching components/total and exact legal clauses,
and Wells business footer summaries. Wells closing/totals must match admitted
activity; fee tables need their complete labelled frame. Unlabelled Citi amounts
remain unresolved. A malformed optional sidebar amount remains uninterpreted source evidence and
may block automation without interrupting otherwise valid activity import.

Older Citi source-role engine revision 5 also handles complete repayment examples
with known parallel revolving-credit limits/availability, labelled month-duration
illustrations and finite parallel late-fee/purchase-threshold prose. Detached totals
require their complete printed context and exact illustration arithmetic; an unknown
amount or extra monetary/date suffix stays unresolved. This changes dispositions,
not activity extraction. The financial observation identity namespace remains at
revision 4 so unchanged rows retain their IDs; a later financial extraction change
must reconsider that namespace independently of the source-role output version.

Older Citi source-role engine revision 6 retains graphic benefit-caption proof in
evidence envelope version 3. A fixed bounded worker recognizes only reviewed
static public caption artwork under a versioned image fingerprint recipe, valid
page/image geometry and the caption's indicated continuation page. The exact
printed lifetime amount must agree with that page's independently labelled total;
period benefit components require their unique printed billing-period header and
retain that separate period meaning. Exact text-line
identity and its raw digest bind the disposition to the ordinary text inventory.
The caption is image evidence, not text observed by the line decoder or generic
OCR. Unknown artwork, incomplete labels, ambiguous placement, extra money and
mismatched totals remain unresolved. Complete financial account evidence and the
revision-4 occurrence namespace stay unchanged.
This is a finite client-owned supplementary source-role check for the existing
admitted Citi operation; declarations cannot choose image templates, workers,
paths or executable code. Declaration bytes and revision remain unchanged.

Envelope version 3 adds explicit PDF image/region locations and bounded supporting
locations on source dispositions. Regions use `(x0, top, x1, bottom)` in PDF points.
The image fingerprint includes its declared
recipe, and the saved original remains authoritative. Earlier development
envelopes are refused; fresh import produces version 3. Source-line details show
the supporting locations/fingerprint beside their primary line; selecting a line
also exposes the full proof in the copyable Evidence details area. Current fresh
profile admission checks the complete version-3 facts and provenance. Exact-source
retries still return their immutable saved snapshot without another decode.

The graphic amount check retains actual glyph boxes and requires full horizontal
extent plus every supported glyph baseline inside the known field. Some embedded
fonts have an oversized nominal vertical box; this is a baseline/field proof,
not an assertion about the visible ink bounds. Unsupported and malformed currency
stays in the exclusion inventory, rather than disappearing because it cannot
receive a source role.

The HealthEquity cash engine has a finite empty-table source qualification: an exact
printed table header, adjacent beginning/ending balances with no intervening rows,
equal observed cash endpoints, and an observed ordered period. The empty source's
exterior monetary/date content is audited separately; rate/fee totals need their
complete finite frame and unexplained money/dates retain their source qualification. Prefixed
header whitespace is normalized for recognition while exact raw text is retained.
The conservative automation guard qualifies an empty table only for the audited
engine and complete proof; it never certifies page capture, calendar coverage or
an arbitrary empty statement. Import preview treats zero captured rows alone as
information for every family, without asserting that its table is empty.

Wells personal source-role engine v3 and the business statement-v4 wrapper share
a bounded tail/section auditor. Exact ending/totals comparisons, complete public
balance explanations and typed labelled fee/waiver/eligibility fields remain
separate from activity. Auxiliary fee cycles retain their own validated dates;
they need not end on the financial statement date. Full source-line correspondence
must preserve numeric/currency/date/sign content and semantic labels; incomplete
sections, unknown extra tokens and activity-like post-stop rows remain unresolved.
Finite raw legacy annotations stay uninterpreted context, never observed eligibility
or fee-correctness facts. Personal financial row IDs keep namespace v1; business
rows retain their original table identities. Only explicitly reviewed business
wrapper versions can supply printed-product defaults.

Complete print-production footer captions and scoped control identifiers remain
uninterpreted metadata; their sheet counts do not certify decoded page coverage.
Finite complete savings-limit, business-transfer timing and linked-product waiver
notes remain auxiliary context. Missing frames, unknown extra numeric/date content
and incomplete or changed paragraphs retain their unresolved source qualification.

The HSA cash source-role engine v3 retains financial-ID namespace v2 and extends
the complete empty-cash rate/fee frame for its interleaved heading variant. A
validated wrapped closure date is printed status metadata; it cannot close an
authored account. Empty-table qualification remains available for admitted v2/v3
proofs; missing frames, invalid dates and unexplained/nonzero current fees stay
reviewable. Wells personal-loan source-role engine v2 retains financial namespace
v1 and may record explicit no-transactions proof only with a complete bounded
register and exterior audit. That proof can qualify the conservative guard without
inventing the unprinted period start. Equal endpoints alone are insufficient.

The evidence envelope excludes categories, verification flags, journals and
postings. Endpoint scopes are explicit: `account_total`, `cash_component` or
`principal_component`. Row roles are `activity`, `period_summary` or
`header_charge`; period summaries carry a derived `statement_period_end` date,
and header charges retain their non-activity period-end role and date provenance.
Neither becomes an invented activity date. Preserve generic
loan activity dates and unknown openings independently of printed closing
principal; principal-component scope does not establish the total obligation.

Yamaha's account-total register retains its transaction and posting columns
separately, including year derivation from printed statement context. The register
review workflow uses that posting fact without adding a guess or principal/interest
breakdown. A whole liability repayment is distinct from the principal-component
loan workflow. See the [register packet](work/2026-10-26-v2-liability-register.md).

Bounded reviewed loan payments retain the complete raw row/component/location
proof separately from canonical derived principal observations. Capital/MOHELA
gross amounts are not principal allocations; Wells interest-only rows create no
financial principal observation. The accounting layer may explicitly review an
assumed activity-based date under the global default-off preference without
changing an original activity date or adding a parser posting guess. Unsupported
components and unknown endpoints remain unresolved. See the
[loan-payment packet](work/2026-10-26-v2-loan-payments.md).

The reviewed HealthEquity cash workflow admits only its finite cash activity
family bound to an asset with cash-component tracking. Printed posting dates and
unknown descriptions remain unchanged. The accounting layer may supply a generic
entry label, explicitly separate from source text; it cannot relabel blank text
as interest. Summary-only HSA/retirement values remain separate nonposting facts.
See the [HSA cash packet](work/2026-10-25-v2-hsa-cash.md).

Catalog updates do not overwrite saved evidence or authored decisions. Exact-source
retry reuses its saved snapshot without parsing; reparse produces a comparison.
Changed output needs explicit review before replacing affected interpretations.
Hashes alone do not guarantee replay parity across engine/library versions;
restoring retained evidence remains distinct from reproducing the original parse.

The [read-only directory audit](../devtools/local_statements/README.md) runs current
recognition and import-warning policy against explicitly selected local files.
It opens no financial profile and makes no account assignment or journal entries.
An explicitly supplied signed release follows catalog verification; development
definitions are labelled as development inputs, not an installed release. Default
console output is aggregate; optional local reports contain bounded format/engine,
period/count and warning-location metadata without raw source text or activity rows.
Account choices, saved evidence, complete capture, reconciliation and posting
eligibility remain separate from this source-level diagnostic result.

The audit shares the bounded queue and supports Auto or `--workers 1..8`; metadata is
consumed in selection order regardless of preparation completion order. Each
preparation has its own decode-operation cache. Concurrency does not broaden
catalog trust, warning policy, report fields or account/posting claims.

## Small implementation chunks

The sole ordered P2/client plan is [ROADMAP.md](../ROADMAP.md). P2-1/P2-2 cover the
inventory and contract foundation; P2-3/P2-4 track family evidence, decoder limits
and diagnostics; P2-5/P2-S track offline catalog and separate service work.
Their completed pilots, commands and acceptance limits belong in
[work records](work/README.md) and the
[archived implementation history](work/archive/2026-10-25-client-v2-parsing.md#small-implementation-chunks).
This section retains its existing link anchor without maintaining another queue.

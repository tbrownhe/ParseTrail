# Effective evidence and structured imports

This contract separates retained source facts from the evidence selected for
financial use. The [implementation record](work/2026-12-08-evidence-selection-structured-imports.md)
owns verification and current limits. The
[same-day occurrence review](client-source-overlap.md) remains a distinct workflow.

## Evidence is retained; capacity is selected

Import retains original bytes and immutable extraction facts. Evidence choices
do not rewrite those facts, erase a document, or post a journal. Typed authority
sets, requests, revisions and members record which facts are effective and which
are supporting. A small current projection serves ordinary SQL reads; immutable
history remains the authority for audit and repair.

An ordinary observation's existing draft is its financial root. A supporting fact
adds no financial capacity. A structured cash record linked to an ordinary
observation is another description of that observation, not another transaction.
Security activity, positions, account-value movements and unsupported records do
not become cash merely because they contain a dollar amount.

Choices are scoped to an assigned account, activity window and fact purpose.
Neither a preferred file extension nor equal aggregate totals establishes that
two sources represent the same activity. Positive and negative subtotals must
remain visible separately. Unique activity outside an overlap remains usable;
PDF period controls are not discarded when another source supplies better detail.
Different dated values, securities and balance components remain distinct.

Unambiguous provider/account-scoped transaction identifiers can support an
explained automatic choice where the complete signature agrees. Content-only
matches remain proposals; two identical purchases can be genuine transactions.
Provider corrections are retained as claims, not executed as destructive edits.

## Saved work and confirmation

Saved decisions, categories, tags, journals and pinned references protect their
financial roots. Preferred supporting detail can enrich a root without moving
its amount, date or consumption. Evidence selection cannot silently copy an
aggregate category or tag onto newly detailed component rows.

An unreviewed aggregate-to-detail set may be explicitly replaced after preview.
A protected aggregate can retain its financial root while detail is kept as
support. Changes that require a financial split or regrid are refused where the
existing correction machinery cannot express them safely; retaining a document
does not authorize such a correction. The preview identifies blockers and leaves
saved work intact. Unsaved UI staging is an additional protection, not write
authority granted by a cached presentation.

Preview and confirmation bind the exact selection, current account bindings,
dependencies, profile identity and revisions. Application is atomic, stale-guarded
and idempotent. Cancellation or failure cannot leave a partial set. History and
permitted restoration remain available, but dependent work may block restoration.
This is not a promise that an import can always be undone.

Normal review, pending-transfer and source-balance consumers use effective SQL
projections. Posting rechecks current eligibility. Supporting or unresolved new
alternatives cannot acquire a second capacity. Raw source facts remain available
to original inspection, admission and audit; globally filtering them would hide
necessary provenance and balance controls. Posted journals retain their existing
accounting authority.

## Structured source contract

Finite signed declarations select fixed local handlers for OFX/QFX statement
files and the supported Fidelity CSV layout. Vanguard transaction intake uses
QFX; its experimental CSV importer is retired because QFX provides clearer
transaction semantics. Previously admitted CSV facts and originals remain
inspectable without the retired parser. OFX 1.x SGML and 2.x XML
share bounded parsing; file contents cannot perform network, payment or external
file actions. DTDs, external entities, ambiguous encodings and malformed supported
structure are refused. Unknown financial records within usable account documents
are retained with an explicit noncandidate reason. A message with no usable
financial account is refused without moving the selected original.

The schema-4 structured envelope adds typed records and fields while preserving
schema-3 extraction fingerprints and reconstruction. Exact decimal values, units,
prices, fees, date roles, source account claims, external IDs and raw byte spans
remain queryable. Missing values stay missing. USD cash projections require
explicit supported semantics and exact cents; no rounding or currency conversion
creates financial eligibility. Signon credentials and cookies are excluded from
ordinary normalized facts and logs.

Requested export windows, observed transaction date ranges and verified complete
statement coverage are different facts. Structured activity exports do not claim
complete coverage solely from their earliest/latest transaction dates. Generic
provider names and account strings are source claims, not signed managed-bank
identity. Association requires the applicable explicit account-binding workflow;
remembered matches retain exact provider/account/product/currency scope.

Original text and parsed records are read-only local views with bounded source
navigation. Selected-file previews can show text alone, explicitly identifying
unloaded parsed detail and hiding an empty records tab. XML is shown literally,
never as active web content. Typed account claims support explicit setup without
becoming managed bank-number authority. QIF, online
connections, securities/lot accounting and grouped rollover posting are outside
this contract's initial implementation.

## QFX account presentation and closure

Accounts Activity exposes OFX/QFX investment evidence separately from postings.
Source totals, transferred units, unit prices, security identifiers and date roles
remain discoverable. A purchase or reinvestment total is not an account-value
increase; a security transfer's units times price is not observed cash.

For a compatible account-total investment account, an unambiguous exact-USD
`INV401KBAL/TOTAL` with its response-level `DTASOF` and retained field locations
can supply an observed portfolio value. Invalid, ambiguous, unsupported-currency
or supporting controls cannot establish that value. Same-day competing values
remain conflicts. The point supplies no market-value changes or verified period
coverage, and its original action targets the precise retained balance field.

The existing observed-zero closure path may retain this structured proof with
Unknown actual closure date. The zero stays on its observed date; closed status
is recorded separately. Closure adds no journal, cash observation or inferred
historical zero. Typed immutable references preserve the proof, and active proof
facts are protected during evidence selection. Supersession or rebinding can
invalidate current use and prompt review while leaving history auditable. See
[the implementation record](work/2026-12-08-qfx-account-closure.md).

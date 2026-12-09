# Getting started with ParseTrail

Run the maintained client from the checkout with
`uv run --project client --no-env-file --frozen parsetrail`. Choose **Open** to
continue an existing current profile, or select it in Recent profiles and choose
**Open selected**. Use **New** only when deliberately creating a separate profile:
enter a name and parent folder, check the displayed destination, then Create.
The default is `Documents/ParseTrail/<name>/profile.db` with Originals and profile
settings alongside. App settings and installed parsers are shared through their
OS application directories. The source cutover preserves existing format-37 data,
reviews, tags and display settings. Existing catalog/preferences/public trust
require verified one-time adoption when relocating configuration; see the
[startup contract](client-cutover.md#checkout-and-terminal-startup) for explicit
paths and public catalog trust. No runtime copy or profile reset is required.

Settings separates **This profile**, **Application** and **This computer**.
Matching/date permissions and import automation belong to the selected profile;
preview and startup-audit preferences apply across profiles; the import worker
limit belongs to this computer. **Data locations** exposes copyable actual paths.

Start in **Documents**, import a supported statement or activity export, then
check the document, account and dates shown. Statement periods and the span of an
activity export can differ. Keep the original available when checking evidence.

Before your first import into a new empty workspace, Getting started offers two
editable automation choices: supported loan payments and statement closing values.
Both start enabled for new preferences; previous choices remain in effect.
Save choices continues the import; Cancel starts no workers and changes nothing.
Estimated posting-date permission is separate in Settings. Replay the guide from
Help → Getting started. Changes apply to future imports, not previously saved files.

The Documents table shows accounts, institution, period, document type and review
status. Click a column heading to sort; use Find or **Filters** to narrow the table
by account, institution, type, review status or overlapping dates. **Clear filters**
restores the full inventory. A document containing multiple accounts matches either
account's filter. Select a document and use its review action, or press Enter.

Import asks **which account the document came from**. Choose a compatible existing
account, or **Create a new account…**, even if another account uses the same export
format. For a new account, enter a nickname and only the institution/product details
the document has not established. Product supplies asset/liability class and the
supported amount represented. Header compatibility alone never identifies an account.
Documents containing several accounts show each group, including groups beyond
the preview rows; choose an account for every group.

Next, **Review import** shows the automatically recognized activity, dates and
account assignments. CSV headers must match a declared format; your institution
and product choices narrow compatible formats without assigning columns. If more
than one format still matches, import is blocked. Check account details, use a
supported original export or install an updated signed catalog. Conflicting account
group structures are also refused. PDF format routing stays automatic.
**Back to accounts** keeps applicable choices. **Import
and assign** saves the original, unreviewed evidence, displayed new accounts and
assignments together. Enabled automation can then post eligible loan payments or
record statement values; ordinary transactions still need Review. Skip or cancel discards unsaved drafts;
completed batch files stay saved. Changed inputs require a refreshed confirmation.
Check the interpretation before saving: changing the format of an already
imported document is not supported yet. Selecting the exact file again reuses its
saved interpretation; you can cancel before importing if the preview is wrong.

During imports, a compact progress window shows the current file, phase, completed
count and outcomes. Account setup and review open only when input is needed, then
return to compact progress. The previous file's rows are never shown while the next
file is read. Cancel preserves completed imports and waits for the actual outcome;
the final report lists each file's result.

Installed formats can also support local OFX/QFX and Fidelity investment CSV
exports. Use QFX for Vanguard transaction exports; Vanguard CSV intake is not
supported. Choose the account explicitly when the export does not establish a
trusted association. Trades, positions and account-value movements are retained
as evidence; their dollar values do not automatically become cash transactions.
Open a structured original to inspect literal text and its parsed records.

In Accounts, Activity includes investment evidence with its original details.
Those records do not automatically change the balance. An explicit supported
QFX portfolio total appears at its stated as-of date. If it reports zero, Close
account can reuse that observation without searching for a payoff. Confirm closed
status separately and choose Unknown actual closure date when appropriate; the
zero observation is never moved back to the last transfer date.

When documents overlap, use **Review evidence choices…** in Documents or Profile;
the Accounts menu offers the selected account's scope. Compare current and
suggested records and inspect their originals. Stage the intended choice, enter
a reason, preview all selected changes, then confirm. Supporting evidence adds
no money, and choosing evidence does not post transactions. Saved categories,
tags and journals protect their original financial rows. Blocked changes explain
the work that must be resolved first; all originals remain available.

History retains earlier choices, including when a later import changes the set.
A narrower historical choice cannot be restored while omitting newly relevant
evidence: stage a current choice and compare the complete set instead. The
separate same-day repeated-transactions workflow remains available.

Large batches automatically budget up to eight background preparations. Change
**Settings → Import workers** to select a smaller explicit limit. Account questions
and saved imports still follow your file order; a newly created account is available
to later statements. The progress count shows completed imports, not background
preparation. Cancel waits for background work to stop and keeps completed files.

Account setup and recognized review keep stable primary-action positions;
**Skip this file** stays separate beside Cancel. Alt+N continues to
review, Alt+I imports, Alt+B returns to accounts, Alt+S skips, and Alt+O opens the
original. Ordinary letters stay in text editors. Repeated Enter while waiting does
nothing; Tab reaches Cancel.

Account assignment automatically shows its original before choosing an account.
Hide it for more form space, or open it separately. **Show original during import**
in Settings controls future files. Narrow windows stack the scrolling form above
the PDF; maximize for side-by-side viewing. Window/splitter sizes are remembered.
PDF pages scroll continuously; page navigation,
fit width and search remain available.

If a warning appears, compare the original with the displayed dates and amounts.
Import retains the evidence and warnings; it does not approve complete capture or
post transactions. Back can repair account choices. If the extraction is wrong,
skip that file and retry a supported original export or an updated statement format.
Extracted cells are read-only; editing a number would not repair missing source
content. Replacing the interpretation of a saved source is still a separate gap.

Supported statements explicitly showing no transactions can skip import preview
when their complete source checks qualify. Printed account-status dates remain
statement evidence; they do not close your account or create financial entries.
Loan origination still needs its separate posting review even when import preview
can be skipped.

A first Wells loan statement may show only principal already owed. **Find loan
funding** stays pending until you import its checking receipt. Select that receipt
and confirm it represents the borrowing; its evidenced date supplies the accounting
date. The printed balance date does not establish when the loan began. Equal dated
funding posts once and reuses an existing unmatched transfer when available.

Batch results link to outstanding loan setup, grouped by account. Waiting and
blocked decisions remain visible with their next step; closing the result leaves
all completed imports saved. Use Review → Loan setup to return later.

Open **Review** to decide what pending transactions mean across all documents.
Search descriptions, filter accounts/dates, and optionally group equal descriptions.
Choose **Similar descriptions** to gather wording variants. **Matching options…**
has three controls: seven-step **Match breadth**, **Ignore recognized
booking/reference codes**, and **Match merchant wording variants**. Recognized
booking references are ignored by default; merchant wording variants are opt-in.
For example, supported Airbnb booking codes and contact formats can group while
the original descriptions remain available through expansion and **Group details…**.
Broader matching suggests more variants; it never verifies a payee or category.

Right-click a transaction and choose **Copy description** to copy its full original
text. A description group can **Copy description variants** as separate lines.
The keyboard context menu (Menu or Shift+F10) offers the same action. Copying does
not change your selected transactions.

The animated operation strip shows when Review is loading, grouping, checking or
saving. **Saved. Updating remaining transactions…** means the confirmed write has
finished and the remaining list is being refreshed. Reads and grouping can be
canceled; a confirmed save waits for its actual outcome.
**Outlays & reductions** and **Receipts & credits** keep batch choices compatible;
both share one staged set. **Needs attention** shows blockers and recovery actions.
Select compatible rows, choose Type/Category, **Stage selected**, then **Review set**
for one exact posting confirmation. Green staged rows remain unsaved until then.
Original document and **Statement review** preserve the global set when inspecting
evidence or using an individual correction/specialist workflow.

**Review possible repeats** compares same-day candidates. Select several or all
shown pairs, supply one decision and reason, inspect the exact preview and confirm
once. This saves occurrence review without posting money. Equal purchases on
different days do not trigger the default repeat rule.

Accounts created separately on the Accounts page still need explicit document/row
assignment. Creating or assigning an account adds no spending.

Use **Accounts** to inspect an account. Find it in the list or compact selector,
then choose **Overview**, **Activity** or **Documents**. Overview
leads with **Reconstructed daily balance**, using parsed statement balances and
activity independently of categorization. Days without new evidence carry forward, including gaps
in statement coverage. Reference dates and qualifications remain visible; a flat
segment does not certify complete history. Observed balances and reviewed book
positions remain separate. An unknown book position can mean the opening still needs
review, even when reconstruction is available. Pending counts include all saved dates.

If the reference is missing, choose **Record balance reference…**. Enter the balance
at the **end of the selected date**, an independent reference and a review reason,
then inspect the confirmation. For a principal-only loan such as MOHELA, enter the
positive remaining principal owed, excluding accrued interest/payoff fees. That date's
activity is already included. This records a dated fact without posting money or
creating/replacing an opening. **Show balance reference details** retains the basis
and comparisons. New dated references can update the curve; amber diamonds and
broken segments identify unexplained differences. These comparisons never adjust
journals. Conflicting evidence leaves an unknown interval until a later resolved
reference.

**Inspect as of** sets the inclusive cutoff. **Past year** starts on the same calendar
date one year before that cutoff; other relative ranges use calendar offsets too,
with leap dates clamped to a valid day. Custom dates remain independent. Inspection
covers history through today at the latest; saved future inspection dates reset
to today. **Today** restores the current cutoff. Scrolling over the inspection or
chart-start date leaves it unchanged; use typing, arrow keys or the calendar to edit.
Chart ranges only change inspected history. Balances and source shading stop at the
selected cutoff. **Fit chart** includes a black zero reference and a green **Today**
line. For a historical cutoff, the extra display through Today is labelled **Not
evaluated**, without extending balances. Manual zoom can focus on another part of
the history; Fit restores the references. Teal steps show reconstruction; observations
are points and the optional reviewed-book series is separate. Right-click an
observation to open its supporting statement in **Accounts → Documents**, with the
original preview visible. Overlapping points offer separate choices. Saved manual
values open their value history instead. The table/details remain available for
exact values and keyboard access to supporting evidence. Scope/attention notices
explain missing evidence, gaps and conflicts.

Grey bands mark dates where source coverage is not established, including before
the first imported period and after the last. CSV spans are inferred from the
earliest and latest captured transaction dates; they do not prove complete
statement coverage. A carried-forward balance can continue through a grey band.
Light patterned regions show recorded statement history whose period boundaries
are unknown, such as Wells loan statements that print only a closing date. Their
bounds come from captured activity/statement dates; monthly starts and complete
coverage are not assumed. Exact EOD steps omit repeated unchanged daily values,
while retaining every balance change and break in known history.

**Activity** pages through this account's source activity, saved journal entries and
applicable value or ownership history. Select a row to inspect its original or use
the existing review/correction workflow. Its **Back to account workspace** action
returns to your account context. Activity does not introduce a second staging area.

Ctrl/Shift-click accounts in the list, or use **Select accounts…** at any window
size, to enter **Compare accounts**. A compact table identifies each balance,
measure and evidence/status qualification. **Overlaid charts** use distinct account
colors and a legend; **Stacked charts** give each account its own Y scale. Date
axes remain locked: pan or zoom any stacked plot to move all dates together.
Changing chart mode retains the visible date window without rereading evidence.
Use **Fit charts** to restore the common range. There is no combined total.

Account filtering preserves selected IDs. **Open account** drills into one account;
**Back to comparison** restores the prior selection, layout and date context. Source
dots retain right-click evidence access, and **View evidence** supports the selected
summary row. Overlay gray marks shared coverage gaps; diagonal hatching marks
recorded statement history with uncertain period boundaries when no selected
account supplies established coverage. Stacked panels retain each account's gray
gaps and hatched history. Comparisons are limited to 12 canonical accounts
and 40,000 total points, at most 10,000 per account; material limits stay visible.
No account is merged or financially reclassified by comparison.

Use **Accounts → Close account…** (also in the selected account's **More…** menu)
when an old financial account is closed but its final statement is missing. The
guided search starts near its last evidence date and ranks other-account activity
by amount and timing. Add one or more supporting rows, or explicitly continue
without a match. Changing search filters does not change your chosen evidence.
Choose the closure date and whether it is known, approximate or inferred from
linked activity, then explicitly choose **Zero (inferred)** or **Unknown** for the
remaining tracked balance. Principal-only accounts make that choice for principal,
not untracked interest or fees. Review the proposal and confirm once.

If the service finds an existing supported zero, **Close account** skips searching.
Inspect the zero's actual date/source and scope, confirm the account is closed,
and choose a known, approximate or unknown actual closure date with a reason.
Unknown hides the date editor; the review separately shows when closed status is
known by. It keeps the existing zero on its original date and adds no inferred
balance or journal. A zero balance alone does not establish account closure.

Dotted ending markers have vertical labels on account charts. A closure with an
unknown actual date is labelled **Closed by** its status-report date, with the
actual date explicitly unknown; that marker is not an inferred closure date.

Closure does not create or reclassify transactions. Its inferred terminal reference
is separate from immutable statement observations and residual reviewed books.
The saved date/basis and **Review closure…** remain visible in Overview. Correct a
mistaken closure or record an actual reopening with retained history; later
contradictory source evidence is flagged for review rather than silently changing
your decision.
Use this guided review to correct its date or evidence; the older tracking-only
editor cannot replace a guided closure.

**Documents** retains the statement table and original viewer, including for financial
accounts that have no statements yet.

Tangible assets show recorded acquisition evidence, carrying cost, entered valuation
observations and annual-rate estimates separately. Dashed estimates use the saved
rate until the next observation; a missing rate leaves later estimates unknown.
Ownership endings stop the holding estimate without inventing a zero market value.
Grey bands also show dates before ownership evidence and after ownership ended.
For a valuation-only asset, the first value marks recorded asset evidence while
the actual ownership start remains unknown. Retained valuation and audit points
remain available outside those boundaries.
Use **Value / annual change** for valuation history and corrections, or the account's
**More** menu for existing ownership-event and account-management actions. Tangible
assets use purchase evidence from Activity and have no Documents tab. Payoff forecasts
are not part of this workspace.

If you created separate records for replacement card numbers of the **same actual
account or obligation**, use **Accounts → Consolidate accounts**. Choose the record
to keep and the duplicate to combine, check the affected documents and identifiers,
then confirm they represent the same account. The original evidence and posted
history remain intact; future matching can use the retained numbers. The combined
account's review contains **Combined account records** with the decision history.
This adds no financial transaction and cannot be undone in the application; keep a
backup first. The preview explains conflicts, such as duplicate openings, to correct
before trying again. Use Transfers for payments or transfers between separate accounts.

For the same underlying account appearing under different institution/statement
identities, use **Accounts → Same account, different statement identity…** (also
in **More**). Choose the record to use in account lists and its other record,
inspect both originals and exact masked identity contexts, and supply a reason and
supporting reference. Confirm explicitly that these are one underlying account
and no funds moved between them. Matching balances or suffixes are supporting
evidence, not proof. Existing opening/transfer/duplicate conflicts must be resolved
first; known cash/card account-total products are supported in this phase.

The continuing record includes both source histories; the other record leaves
ordinary choices but remains retained. Reopen **Approved identities** to inspect
the saved scope. Only those exact reviewed contexts gain future matching authority,
with normal parser validation and abbreviated-number preferences still applied.
Institutions themselves are not combined. There is no one-click undo; retain a
verified backup. Rollovers between different accounts belong in Transfers.

Account setup exports preserve these decisions in version-2 metadata JSON.
Importing them displays the configured joins and requires a separate same-account
confirmation. Select a join to inspect its context; **Show full account numbers
and matching identities** reveals exact values for review. Configuration claims
do not copy original documents or their source-backed proof.

Supported Fidelity 401(k), Vanguard and Fidelity HSA period summaries use **Review
statement value**. Their component totals remain evidence; recording the printed
closing value adds no transactions, transfers or budget spending. The separate
**Automatically record supported statement values** setting can record qualifying
future imports. Missing or conflicting values and material source warnings still
require review. This does not apply to HSA statements containing dated cash activity.

Choose an institution by its name when creating an account, or deliberately choose
**Institution not identified**. Selecting an existing account uses its saved
institution. A compatible generic CSV does not necessarily identify its bank, and
an institution being listed does not mean every format from it is supported.

In individual **Statement review**, select a transaction and choose its type and category. In **Review set**, enter a
**shared reason** for all the rows you plan to post. It persists as you change
rows and stays separate from saved-entry correction reasons.
Use **Add category…** beside the category choice to create a category in context.
Use **Stage selected**, then **Review staged** and inspect the exact confirmation
before posting. One transaction and several use the same flow. Staging is an
unsaved proposal; it adds no spending. Transfers, card repayments and loan
principal have their own review routes because they are not additional expenses.

To categorize several unreviewed transactions together, use **Ctrl-click** for
separate rows or **Shift** for a range. The selected count and heading show the
scope. Choose their shared purpose, category and note, then **Stage N selected**
and **Review staged**. Nothing posts until the exact confirmation. Each row
keeps its own date; stage date overrides individually. Successful staging captures
the batch note; later unstaged or refused proposals do not change it. The captured
note applies to all staged rows, including any staged before changing a filter;
staging with a different note replaces that shared note. Already-reviewed entries
use individual correction.

The table identifies **Not staged**, **Staged · not saved**, and reviewed rows.
The separate review status still explains blockers. Editing a staged row shows
**Changes not staged**: stage it again to replace its proposal, or keep the earlier
proposal for confirmation. **Remove selected from review set** removes only those proposals;
**Clear review set**, under **Review set options**, empties the staged set. The staged count includes rows hidden by
filters. Canceling confirmation keeps the proposals. Staging is temporary and
closing a review asks before discarding it.

If a transaction may repeat one in another document, use **Review possible
repeated transactions…** beside the blocked choices. Compare both sources, then
explicitly decide whether they are separate transactions or the same transaction.
This decision posts no money. A supporting occurrence cannot post separately;
the retained occurrence can proceed once all required comparisons are resolved.
Closing the comparison returns to the selected row and keeps earlier staged work.
This review is separate from recognizing the file format at import.

The input colors describe your current choices:

| Appearance | Meaning |
| --- | --- |
| Pale red | A required choice is missing or needs correction. The nearby message explains what is needed. |
| Pale green | This choice is valid but has not been saved. Other fields or prerequisites can still need attention. |
| Light-blue action | An available next action. Its label and confirmation explain whether it prepares, saves or posts choices. |
| Neutral | A saved or retained choice, read-only source fact, or empty optional field. |
| Amber message | A prerequisite needs attention before the action can proceed. |

Green does not establish that an interpretation is correct, that the source is
complete, or that the account reconciles. Read the confirmation to see what will
be saved. Cancelling a confirmation retains the draft for further editing.

Use **View spending** to see reviewed spending for the document dates
across **all accounts in the profile**. Pending activity and incomplete source
coverage can limit the result. An empty reviewed report does not establish zero
spending. The qualifications beside the totals explain these limits.

To correct an entry, inspect the report's entries and open its source row.
**Saved review note** shows the reason retained with the active saved review;
it is read-only context. **Reason for correction** starts empty. Change the
category (or a supported card accounting date), then enter why you are changing
it. Opening the row alone does not create an unsaved correction. Cancelling the
confirmation keeps your changes and reason; saving refreshes the saved note and
clears the editable reason. Withdrawal also needs an explicitly entered reason
and its own confirmation. The original evidence and prior history remain
available. **Back to report** returns to the report context. Source details and
**Open original** provide supporting evidence when needed.

For zero-dollar MOHELA **CAPITALIZED INTEREST**, choose **Acknowledge zero
activity…**. The editor shows explicit zero components and lets you select all
unreviewed eligible notices in that source. Review the note, then acknowledge the
selected set once. This clears pending review without posting money or asserting
that earlier servicer capitalization was zero. Acknowledged rows remain in All
activity; open their acknowledgment to inspect history or **Reopen for review**
with a reason. Missing or nonzero components remain unsupported by this action.

For MOHELA activity with incomplete counterpart evidence, use **Resolve loan
activity** from its statement review. First check that the relevant bank accounts
and dates have adequate imported coverage; an activity export alone cannot
establish complete coverage. The account table distinguishes the activity date
from coverage across the search window. Select relevant accounts directly in it;
**Select none** lets you start with just the accounts you need, and **Select all**
restores every listed account without discarding draft transactions. Then
search nearby bank activity, including transactions you categorized
differently. Choose Suggested order, Closest date or Closest amount to browse
the full result set; ordering never selects a match.

Use **Link bank transaction** for either an exact allocation or a related-evidence
note without allocating money. The editor shows source differences and the
remaining amount on each side as you type. Its suggested amount is editable;
differences stay unexplained. Existing-category corrections require explicit
consent. **Record school expense** separately records a supported category, exact
amount, reference and note. Its amount starts at the available loan amount after
other draft allocations; edit it to the amount your records support. Use **Manage
categories…** in that editor to create or rename an expense category without losing
your draft. A missing bank result does not establish that the school received the
funds. Actions sit below the available bank-activity table, above your draft choices.

Open **Review changes** to see the draft immediately. Complete the reason and
any required correction consent; the validated preview prepares automatically.
Existing-category corrections and any new postings appear together in tables;
unexplained amounts remain visible. An empty draft returns you to Evidence with
guidance; a related-evidence-only link is a valid explanation. Confirm only when
the complete set is ready. After saving and checking current state, **Next
unresolved loan activity** is highlighted when another activity is available in
the current filter. It never selects or saves the next transaction's evidence.
Later evidence can flag a saved explanation for reconsideration;
inspect it and keep or change the explanation explicitly. Saving an explanation
does not certify that the account reconciles.

Open **Budget** to see monthly budget, reviewed spending and remaining across all
profile accounts. Select a category and choose **Edit selected budget…**, or use
**Set up budgets / categories…**. The editor opens in the same month and category;
use **Add category…** for a new category. Existing-category editing shows no
unrelated new-name validation. **View spending** from a document also selects its
first month for Budget; a multi-month document labels which month is shown.
Ordinary Budget/Reports navigation preserves your chosen month and report dates.

Use **Accounts → Value / annual change...** and **Valuation history...** to manage
independent asset observations. **Add observation** records another dated estimate;
**Correct selected...** replaces that observation, including a mistaken date moved
backward. **Withdraw selected...** excludes it without a replacement. Review shows
the selected old/new details and the resulting estimate before confirmation. Earlier
revisions remain visible with their notes and corrected/withdrawn status. History
also includes future-dated observations and disposed assets; their visibility does
not restore ownership or include them in net worth. Open history even if the
manager's current estimate is Unknown. Purchase cost stays separate.
**Compare observations (optional)...** shows historical annualized change between
two explicitly chosen active observations. **Use in draft** only fills the annual
change field; review and save remain separate. The comparison does not establish
future growth, and unsupported values are explained rather than clamped.

Use **Accounts → Asset history... → Record event...** for tangible gifts received or
given, sales, theft, total loss and **Discarded / retired**. **Tangible assets...**
also provides **Record gift received...** and **Record ownership end...**.
A gift received needs its ownership date and note, with an optional independent
value/annual change; it needs no bank payment. A sale or loss ends ownership and
removes the supported recorded balance. It does not automatically repay a loan.
For an inherited asset, choose Gift received and explain “Inherited” in Review note.
For a donation, choose Gift given and note the recipient or purpose. Gift given and
Discarded / retired need selected assets, end dates and a review note; they have no
payment or insurance step and create no extra budget spending. Loans remain owed.
Check each selected row's **End ownership** date: it controls that asset's holding
and accounting. The event date groups the event and supplies defaults; individual
assets can have different end dates, shown in saved details.
Existing linked receipts/claim details must be explicitly cleared before switching
to a no-payment kind; cancelling the switch retains the original draft.
The displayed independent value is projected to each selected sale/loss date; it
does not replace recorded cost. Open its details for the original point/rate. Missing
values/rates remain Unknown, including when inspecting an already saved loss.

For theft or total loss, choose **Yes** or **No** under **Is there an insurance
claim?** before Review changes. No completes an uninsured loss; insurance can be
added later. An older saved loss may ask for this answer because an old empty field
did not record an explicit No. Choosing No never silently removes linked payments
or entered claim details: resolve the highlighted conflict first.

In transaction review, select one incoming row and use **Sale proceeds...** or
**Insurance recovery...** to choose/create the relevant event. You can also link a
receipt later from Asset history. Review the proposed changes before confirming.
Insurance paid directly to a lender reuses the reviewed loan payment; it must not
reduce principal a second time. Conflicting existing matches need correction first.
Optional allocations to particular assets do not have to use all compensation.
Claim status stays separate from accounting completion and unknown amounts.

**Link bank receipt...** starts around the event date, with a visible editable date
window and amount to compare. Agreed or remaining compensation supplies the initial
comparison amount; edit/clear it to search without changing the agreement or bank
transaction. **Suggested** puts exact amounts first, including payments several
weeks later. **Closest date** and **Closest amount** provide other explicit orders.
Amount difference and days before/after the reference date explain each result.
Expand the date window or narrow account/description as needed. Already assigned
matches show their reason and cannot be linked until their existing review is
resolved. Changing scope/order clears selection; explicitly select the intended
receipt again before linking. Counts and any search limit describe the actual scope.

**Reports → Estimated net worth...** shows owned tangible estimates separately from
reviewed books. Each asset counts once. A gift with no usable value is unknown,
not worth zero; a sold/lost holding is excluded from its disposition date. Missing
values or incomplete ordinary-account positions make the displayed known subtotal
incomplete. **Export estimate...** saves the currently displayed snapshot, including
its date, scope and qualifications. It does not certify complete net worth.

In **Categories and budgets**, use **Save monthly budget** to save an optional USD
budget from an effective month. It
continues until the next saved change. **Remove budget from month** ends it from
that month; it keeps earlier history. Budgets do not post transactions. Reports
compare them with reviewed spending, so pending activity still limits the result.

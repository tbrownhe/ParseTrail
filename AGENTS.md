# ParseTrail repository guidance

ParseTrail includes a local-first personal-finance desktop client, a FastAPI
account/artifact/explicit-contribution service, a React dashboard and a static
public website. Ordinary financial data and analysis stay local.

## Scope and context

Use the current user request and existing session decisions to establish scope.
Read `README.md` for unfamiliar project context and `development.md` for setup
and isolation, then the relevant component guides/contracts and actual code.
Consult [ROADMAP.md](ROADMAP.md) and [TODO.md](TODO.md) when work affects planned
product scope, dependencies or release gates. They do not restrict ordinary
maintenance, investigation or explicitly requested work to the current milestone.
Historical plans and queue recommendations do not select additional work.

Use [parsetrail-workflow](.agents/skills/parsetrail-workflow/SKILL.md) for substantive
implementation, integration or repository review. It owns role routing, design
review and verification; handle simple edits directly. Read references selectively.
Keep current runtime and component contracts separate from dated work evidence.

For substantial work, use one [work record](docs/work/README.md) for scope,
decisions and verification. Update affected contracts and planning status when
applicable; clear only the TODO entry belonging to that task. Do not create
parallel plan/acceptance/handover logs or append new work to historical archives.

## Team and ownership

Subagent use is authorized within the user's task when it adds value and the
session permits it. Use the smallest useful team from [.codex/agents](.codex/agents/):
`ui_ux`, `desktop`, `evidence`, `ledger`, `backend`, `web`, `integrity`, `acceptance`.

- One primary integrator owns the user conversation, scope, cross-component
  contracts and integrated result. Specialists do not recursively delegate.
- Give specialists a compact brief: outcome, relevant decisions/contracts,
  explicit write set, allowed data, verification and expected return. They need
  not repeat broad repository orientation for a narrow assignment.
- Assign one writer per shared file/schema/generated output. Parallelize disjoint
  implementation and read-only investigation; serialize dependencies. Never
  revert others' edits or switch a shared checkout's branch under ongoing work.
- Use independent review for material financial, evidence, persistence, security
  or privacy changes. If delegation is unavailable, make a separate review pass
  and disclose that limitation. Routine small work does not need a full team.
- Delegation inherits existing permissions; it does not authorize private-data
  access, production mutations, publication or release.

## Design and human review

Desktop, dashboard and website work includes usability and visual quality.
Treat feature requests as desired user outcomes; agents are responsible for
integrating them into coherent journeys without requiring the user to prescribe
navigation, layout or recovery. Establish the journey and observable usability
criteria before dividing substantial UI implementation work. Existing screen and
navigation boundaries are design choices to examine, not fixed requirements.
Substantial interaction changes receive agent design review before implementation
and inspection of the actual integrated UI afterward. Small fixes need only
proportionate checks. Follow the workflow's [design criteria](.agents/skills/parsetrail-workflow/SKILL.md#design-and-ui-verification).

The primary integrator owns resolution of integrated UX findings. Within scope,
`ui_ux` owns the interaction model and may propose restructuring existing screens;
`acceptance` independently checks task discovery and comprehension as well as
functional behavior. Passing tests or completing design review does not close
significant usability findings. Resolve them or report the affected outcome as
incomplete with its impact and remaining work.

Agents make ordinary implementation and design decisions within scope. No new
feature or substantial UI change creates a per-feature owner approval gate.
Consolidate human review at the applicable integrated milestone or an explicitly
requested review. Ask only for unresolved product/accounting choices or specific
human, platform, live-profile or release actions that need owner input. Continue
independent authorized work. Record agent verification, actual owner acceptance
and release authorization separately.

<a id="v2-development-and-human-review"></a>
This policy supersedes earlier first-functional-UI and per-feature human-review
wording for ongoing development; historical acceptance remains evidence.

## Performance and optimization

Apply these rules when designing or optimizing data access, computation and UI
journeys. The [transaction architecture](docs/client-transaction-architecture.md)
and [single-store contract](docs/client-unified-store.md) give concrete desktop
examples; component contracts still govern verification and ownership boundaries.

1. **Measure the complete journey.** Separate query, decoding, object construction,
   computation, refresh and painting costs. Establish a representative populated
   baseline and optimize the largest measured cost; report cold and warm behavior.
2. **Let SQL perform relational work.** Prefer set-based queries, appropriate
   indexes and explicit projections. Fetch related records together; inspect query
   counts/plans before adding per-row reads or repeated Python joins.
3. **Distill data at phase boundaries.** Import produces queryable source facts,
   review produces saved interpretations, and posting produces atomic journals.
   Materialize commonly needed facts and provenance so downstream consumers can
   read them directly while retaining links to originals for audit and inspection.
4. **Reuse work within a verified revision.** Retain intentionally owned
   connections, immutable snapshots and scoped indexes. Define invalidation for
   writes, preferences, profile changes and external mutations. Respect thread,
   transaction and resource lifetimes; cached presentation grants no write authority.
5. **Separate admission, audit and routine access.** Routine reads use admitted
   facts and scoped revision/consistency guards. Import, recovery, explicit audits
   and selected evidence inspection retain their required deeper verification.
   Rebuild invalidated caches from authoritative facts; re-admit when the
   component contract requires it.
6. **Recompute only when dependencies change.** Search and sorting should project
   existing results; changed scope/configuration may refit. Preserve explicit
   selected IDs and staged choices; a new result cannot implicitly select hidden
   or newly grouped members.
7. **Apply confirmed changes precisely.** Batch compatible mutations into explicit
   atomic operations. Update exact committed rows immediately, then reconcile in
   the background. Coalesce refreshes and reject stale completions; uncertain
   outcomes require reconciliation before presenting a confirmed result.
8. **Keep expensive work off the GUI thread.** Use data-only worker snapshots,
   cooperative cancellation, bounded resources and explicit completion/cleanup.
   Lazy-load optional heavy dependencies at the operation that needs them.
9. **Preserve financial and security guarantees.** Exact money, typed dates,
   unknowns, provenance, explicit confirmation and atomicity remain required.
   Keep imported evidence, reviewed decisions and derived presentation distinct;
   performance changes must preserve the project boundaries below.
10. **Make degraded behavior explicit.** Resource limits and unavailable work must
    preserve rows and explain the fallback. Keep saved, unsaved, refused and
    unconfirmed outcomes accurate through filtering, cancellation, removal and
    refresh; show material limits beside affected results.
11. **Verify scale and interaction together.** Use synthetic profiles or authorized
    disposable reference copies, meaningful correctness assertions and relevant
    integration checks. For UI changes, inspect the integrated native/browser
    result and use fresh discovery for substantial journey changes. Record latency,
    memory, query/decode counts and tested limits proportionately; protect live
    profiles and private data.
12. **Fix structural waste at its source while preserving current work.** Profile schema
    34 is the Alembic migration baseline; small forward changes migrate existing
    profiles. Difficult restructuring or a reset requires explicit owner
    authorization. Earlier formats and 1.x remain outside this migration boundary.
    Preserve live-data and activation authorization boundaries.

## PySide6 engineering rules

Apply these rules to desktop UI development. They are engineering conventions
supported by observed failures and regression checks, not a guarantee against
every future native failure.

1. **Keep GUI creation, mutation and destruction on the GUI thread.** Arrange
   explicit disposal rather than relying on Python collection to choose the
   destruction thread.
2. **Give every QObject an intentional owner and thread affinity.** Use Qt
   parenting where appropriate. Document ownership for top-level windows,
   parentless workers and active resources; parent objects only within
   compatible threads.
3. **Distinguish reusable views from disposable dialogs.** Hiding a reusable
   view preserves its state. A completed one-shot dialog should schedule
   GUI-thread `deleteLater()`, after its result has been consumed.
   Test owners also retain views until pending work finishes and close is
   accepted, then explicitly dispose them on the GUI thread; requesting close
   is not proof that native cleanup completed.
4. **Keep worker operations outside GUI object graphs.** Pass data, paths,
   identifiers and snapshots. Avoid widget references, GUI-bound methods and
   closures that capture GUI owners. Create and close worker-owned database
   connections within the worker.
5. **Make completion and cleanup an explicit protocol.** Confirm worker
   termination, deliver the outcome on the GUI thread, then release handoff
   references and schedule deletion. Cleanup must survive receiver destruction
   and reentrant shutdown. Preserve confirmed-write completion.
6. **Minimize strong reference cycles and retained callbacks.** Prefer weak
   back-references and named slots where appropriate. Release completed callbacks
   and exception tracebacks; disconnect connections whose purpose has ended.
   Bound methods alone do not guarantee cycle-free ownership.
7. **Defer UI work across sensitive native-operation boundaries.** Keep
   synchronous callbacks minimal when the initiating native call is still
   active. Queue PDF status/password UI handling and similar operations that
   could disturb native state, reenter loading or trigger disposal. This is not
   a blanket requirement to queue every signal.
8. **Scope filters and deferred actions to their owner.** Prefer window-local
   event filters. Use parent-owned timers or QObject-context callbacks, and
   revalidate current state or generation when queued work arrives.
9. **Release resources in dependency order.** Stop producers and detach
   consumers before closing their resources. For PDFs: detach view/search
   consumers, close the document, then release its device and backing bytes.
10. **Verify native lifetime and process completion alongside behavior.** Check
    actual destruction threads, native-object invalidation, cancellation,
    repeated workflows and significant combined orders. Record raw process
    exits through shutdown. Preserve normal GC and existing assertions;
    isolated passes do not replace a failing combined sequence.

## Project boundaries

- Preserve exact money, typed dates, source locations and provenance. Keep
  imported evidence, reviewed interpretations and derived reports distinct.
  Unknown stays unknown; never invent balancing entries or count internal
  transfers/card repayments as another expense. Keep material qualifications
  beside affected values and full supporting detail discoverable.
- Use synthetic/disposable profiles and isolated test services for development.
  Live profiles, statements and archives remain read-only unless the task
  explicitly authorizes otherwise. Keep private content, credentials and signing
  material out of Git and routine logs; do not load root `.env` to discover data.
  Resolve client defaults through `core/application_paths.py`: named profiles own
  portable profile settings and Originals; OS app configuration and local app
  data own app/machine settings and installed parsers. Development must isolate
  all `PreferencesPaths` scopes, UI state and catalog explicitly. Never discover
  previous workspaces or trust files from profile folders as a runtime fallback.
- Preserve the current authoritative profile and Alembic baseline at format 34.
  The owner-selected [sole-client cutover](docs/work/2026-11-30-sole-client-cutover.md)
  retires the 1.x application to Git history and adopts checkout/terminal startup;
  implementation follows that plan, with no legacy aliases or runtime-copy workflow.
  Follow the profile lifecycle contract;
  do not introduce pre-baseline migrations or aliases by interpreting historical
  experiments as current requirements. Never automatically reset current work.
- The service receives ordinary finance data only through the explicit statement
  contribution flow. Preserve its confirmation and encryption boundaries;
  decrypted contributed statements stay in process memory. Artifact signing
  authority remains separate from public hosting.
- Follow applicable branch/API/release contracts. A client-only assignment does
  not authorize service changes; an explicitly scoped full-stack task may cover
  multiple components with coordinated ownership. Deployment, production signing,
  publication and daily-profile activation require their authorized scope.
- Run meaningful focused checks and relevant integration checks. Verify isolation
  before running tools; record actual platforms and untested limits. Offscreen
  or browser automation does not establish owner acceptance or another platform's
  native behavior.

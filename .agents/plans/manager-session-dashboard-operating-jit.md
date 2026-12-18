# Manager, session and dashboard operating model implementation JIT

## Goal and current base

Deliver the manager/session/dashboard operating model and implement it as bounded, reviewable slices. This plan was refreshed against `origin/main@c97b9f7b4f03af090468e7e6de7a46a4702b57fd` in the isolated Session 1 worktree. Recheck exact current main and all coordination consumers before implementation and before publication.

The durable design is [manager-session-dashboard-operating-model.md](../docs/collaboration/manager-session-dashboard-operating-model.md). The current dashboard contract is documented in [shared-records-and-dashboard.md](../docs/collaboration/shared-records-and-dashboard.md), with implementation in `tools/roadmap_dashboard.py`, `world/dashboard_views.py`, and `frontend/src/dashboard/`.

## Audited source and preservation findings

- The goal tool is authoritative. Cards are owner-maintained; the manager reconciles `work-slices.md`; `manager-queue.md` is manager-owned; roadmap is tracked durable scope; GitHub owns live PR/check state. The dashboard endpoint cannot query goals, threads or GitHub and must not become another source of truth.
- `tools/roadmap_dashboard.py` parses fetched `origin/main` stage rows, the 11-cell work-slice register, the seven-cell manager queue (plus legacy six-cell queue), current session roster, session-card files, and open design questions. It currently derives each session's status/focus from the work-slice register and matching card filename. `session_cards()` reads card bodies, but the structured JSON endpoint does not serialize or parse them for owner status.
- Stage rows currently expose stage, mixed scope/dependency prose, and a status/evidence cell. The React Stages page renders every stage expanded, displays work-slice register statuses and has no explicit completed-stage collapse or dedicated concise upcoming summary.
- Sessions currently renders derived session state plus the manager queue and open questions. Queue rows already carry work item, why, next action, clearing condition and status; done rows are collapsed history. They are the sole dashboard source for manager follow-through, but are not linked to live PR state.
- Dashboard view consumers are `ManagerDashboard.tsx`, `StageDashboard.tsx`, `SessionDashboard.tsx`, `dashboardTypes.ts`, `dashboardApi.ts`, and their `managerDashboard.test.tsx`, `stageDashboard.test.tsx`, `dashboardApi.test.ts`. Backend consumers/tests are `tools/test_roadmap_dashboard.py` and `world/test_dashboard_api.py`. `App.tsx` owns dashboard routing and simulation playback and must remain mounted.
- Other `work-slices` consumers are `.agents/coordination/README.md`, `.agents/docs/collaboration/shared-records-and-dashboard.md`, `.agents/skills/manager-loop/SKILL.md`, `.agents/roadmaps/version-two/roadmap.md`, and the dashboard parser/tests above. No current consumer authorizes deleting or replacing the register.
- Completed Artifact Custody: `.agents/plans/react-manager-dashboard.md` has delivered the structured snapshot, endpoint, React views and renderer retirement, but its visible-browser console-flash reproduction and final exact review/check handoff remain unchecked. It is mixed/incomplete, remains linked/current planning history, and must not be retired in this change. This successor explicitly supersedes that plan's earlier rule against using owner cards for current progress; its completed snapshot/endpoint/UI work and unfinished console-flash gate remain preserved.
- Preserve every work-slice column and current row as manager-owned reconciliation evidence: slice identity, stage/sub-slice, lifecycle, current goal, goal state, owner, owner-card reference, evidence, blocker/clearing condition and verified UTC. Retain validation, warnings, status counts as advisory register summaries, duplicate-ID handling, cross-stage identification and exact current schema. Keep this read-only detail available in a collapsed Sessions register. Do not migrate or rewrite shared live records in this repository change.
- Preserve manager queue's seven-column schema, legacy six-column read compatibility, queue order, allowed states, completed history, open questions, source warnings and endpoint's DEBUG+loopback+GET+no-store boundary. Do not read `resources.md`, live goals, thread state, or GitHub from the endpoint.

## Scope

Implement the agreed operating model across canonical collaboration documentation, the dashboard snapshot, and the two dashboard views. Add one explicit, parseable owner-card current-status block. Keep arbitrary card history private and unparsed. Source Stages work from explicit owner-card state and manager-queue PR items; preserve the work-slice register as a separately labeled reconciliation source and use it only to flag explicit conflicts or report its own freshness/validation. Keep unknown for absent or malformed owner status. Show source names and owner verification time. Do not infer live PR state from card prose; treat card/queue PR references as reported information and verify GitHub live for consequential actions.

The stage purpose/status and upcoming summaries must come only from explicit roadmap fields. Add a dedicated concise `Purpose` cell to each row of the current-sequence table and keep detailed scope/dependencies intact in its own cell. The Stages page shows Purpose verbatim for upcoming roadmap rows. Do not abbreviate a long cell in a way that changes its meaning or infer summaries from active work.

## Non-goals and boundaries

- No goal-tool, thread-list, GitHub, resource-ledger, database, simulation API, provider, Run, or model access from the dashboard endpoint.
- No automatic manager assignment, prioritization, goal transition, PR integration, stale-card expiry, or work-slice mutation.
- No replacement/deletion/renaming of `work-slices.md`, no loss of its schema or rows, and no conversion of manager-owned fields into worker-owned values.
- No App shell/playback, simulation, schema, database, or provider behavior change.
- No arbitrary card body serialization, credential exposure, local absolute paths, or client-side file/Markdown parsing.
- No cross-session owner-card or manager-board edits. The owner card for this active goal may be maintained only in the shared coordination directory under the session-card procedure.

## Owner-card block

Add one exact `## Current checkpoint (dashboard)` section with the fixed fields and enumerated values in the operating model. Parse that section with standard-library code and no third-party YAML/Markdown dependency. Values are single-line text; `none` is explicit, not a missing value. `Session status` and `Goal status` are independent; an owner can report idle with a complete goal and an open PR queue item. Missing, duplicate, invalid or malformed required fields produce unknown status and safe warnings. Keep card history outside this block and never serialize raw card bodies.

## Bounded implementation slices

### Slice 1 - canonical card and operating contracts

- Update the canonical collaboration documents and manager-loop route with the agreed priorities, owner-card checkpoint contract, source ownership, handoff/idle semantics, judgment-driven queue, and dashboard display boundaries.
- Define the exact current-status block. Update only the Session 1 card as an example. Provide a migration instruction for legacy cards: no inference; until each owner supplies the block, dashboard says unknown.
- Add a dedicated one-sentence `Purpose` column to every current-sequence roadmap row while preserving detailed scope/dependencies and existing status/evidence text.
- Keep the work-slice and manager-queue schemas intact. Add a column-by-column custody note and verify all consumers remain mapped.
- Acceptance: docs agree on one source of truth per field; schemas and statuses match existing parser; each roadmap row has an explicit concise purpose; links validate; no contradictory old dashboard contract remains.

### Slice 2 - owner card parsing and snapshot provenance

- Parse the structured card block server-side for each rostered owner, validate the full block and timestamp, and include only allowlisted fields in the snapshot.
- Make owner-card status/focus/current work/next action the source for Sessions and active-work summaries. Missing or malformed data stays unknown and emits a safe warning.
- Compare available work-slice roster/owner/status fields and card identity to flag explicit mismatches. Do not let register rows overwrite card status. Preserve register rows, counts, warnings and freshness as a separate manager-reconciliation view in JSON.
- Keep queue and questions unchanged; no goal/GitHub queries. Extend endpoint allowlist tests against raw card, path, token and resource sentinels.
- Acceptance: positive and negative behavior tests prove valid owner state is read from the card; a register-only assignment cannot make a missing card look active/idle; malformed or conflicting sources remain unknown/flagged; existing DEBUG/loopback/GET/no-store and privacy tests pass.

### Slice 3 - Stages overview and Sessions detail

- Stages lists roadmap rows in roadmap order with explicit purpose/status; upcoming summaries come from the dedicated Purpose field. Collapse completed stages by default while preserving their accessible details.
- Populate active work from owner-card summaries, grouped by roadmap stage only when the structured card explicitly names a valid stage/slice reference. Keep cross-stage assignment explicit; do not infer a stage from prose or branch names.
- Show manager-queue PR/integration work on Stages and retain detailed queue/actions/questions on Sessions. A manager-queue PR may coexist with an idle owner.
- Sessions lists every roster entry, including idle and unknown; shows current goal/work, next action, branch/worktree identity/PR reference, blocker/clearing condition, notes and verification time. Distinguish owner-reported PR information from live GitHub state, which is not queried by the dashboard. Keep the full work-slice reconciliation data available in a collapsed section.
- Acceptance: route/query cadence and read-only behavior remain; tests cover roadmap ordering, completed disclosure, active work/card source, queue sourced PRs, idle-with-open-PR, unknown/malformed status, source-labeled conflict warnings, and direct-route rendering.

### Slice 4 - reconcile docs, validation and handoff

- Refresh this JIT and operating model to exact main; resolve all review findings in the same goal.
- Validate all work-slices consumers, preservation mapping, OpenAPI/API privacy/security constraints, dashboard tests, applicable docs/link checks, lint/typecheck/build, and `git diff --check`.
- Obtain fresh-context exact-head review and fixes. Freeze PR title/body before hosted CI, publish a draft, and own required hosted checks through green handoff for serialized integration. Do not merge.
- Update only the Session 1 owner card and report exact worktree/base/head, docs/source scope, review/check evidence and next manager action.

## Stop conditions

Stop and return to the user only if current source requires an unresolved product decision, such as a new queue-state taxonomy, automatic stale cutoff, competing authority for goal/PR state, or a new permission boundary. A missing/malformed card is not a design blocker: report unknown and warning. A missing roadmap summary can be addressed by adding explicit source text under review. A file conflict or ordinary CI failure is resolved in this goal; neither is grounds to abandon the slice.

## Review focus

- Source ownership: card owns current owner report; manager work-slice retains lifecycle/evidence; queue owns manager follow-through; goal tool/GitHub remain authoritative for their states.
- Conflict handling: report the conflicting sources and show unknown where a required current value cannot be verified; never silently choose or combine status.
- Data custody: only allowlisted structured fields leave the server; no raw card text, credentials, resource record or unapproved local path.
- Stage content: roadmap order and explicit purpose/status/summary; active work from cards; PRs from queue; completed stages collapsed.
- Handoff semantics: owner can be idle with an open PR queue item; work-slice remains handed off until integration is verified.
- Regression boundary: endpoint remains read-only/loopback/debug; simulation App/playback and simulation behavior remain unchanged.

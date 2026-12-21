# Manager, session and dashboard operating model implementation JIT

## Goal and current base

This plan records the delivered manager/session/dashboard operating model and remains a reference for its behavior contracts. Its implementation refresh at `origin/main@c97b9f7b4f03af090468e7e6de7a46a4702b57fd` is historical. Current source is under `tools/roadmap_dashboard.py`, `world/management/views.py`, `world/management/tests/test_dashboard_api.py`, `frontend/src/dashboard/`, and `frontend/src/appShell.test.tsx`; the active test-capability JIT inventories those current test seams against `main@34a9dd7282e5a32aabe26caffafafbc172b18ed0`. Retain the dashboard's read-only/loopback/privacy, card-source, queue visibility and Stages/Sessions contracts; do not treat the older implementation sequence as current work.

The durable design is [manager-session-dashboard-operating-model.md](../docs/collaboration/manager-session-dashboard-operating-model.md). The current dashboard contract is documented in [shared-records-and-dashboard.md](../docs/collaboration/shared-records-and-dashboard.md); implementation is in `tools/roadmap_dashboard.py`, `world/management/views.py`, and `frontend/src/dashboard/`.

### Current implementation/test disposition at `main@34a9dd7282e5a32aabe26caffafafbc172b18ed0`

The parser/snapshot, loopback-only Django endpoint, OpenAPI response contract, and routed React Stages/Sessions views are present. Current behavior coverage is in `tools/test_roadmap_dashboard.py`, `world/management/tests/test_dashboard_api.py`, `world/test_openapi_contract.py`, `frontend/src/dashboard/dashboardApi.test.ts`, `frontend/src/dashboard/managerDashboard.test.tsx`, `sessionDashboard.test.tsx`, `stageDashboard.test.tsx`, and `frontend/src/appShell.test.tsx`. The dashboard remains GET-only and must preserve allowlisted privacy fields, source warnings/unknown states, explicit queue associations, and the simulation shell/playback owner. The structured current-session card contract and current CI suite commands are audited in the active API/frontend/tooling test JIT. Detailed source ranges and test receipts in the historical audit below are not current-base evidence.

## Audited source and preservation findings

The following findings describe the historical implementation audit and design constraints; they are not a claim that the old source paths or work-slice schemas are still current.

- The goal tool is authoritative. Cards are owner-maintained; the manager reconciles `work-slices.md`; `manager-queue.md` is manager-owned; roadmap is tracked durable scope; GitHub owns live PR/check state. The dashboard endpoint cannot query goals, threads or GitHub and must not become another source of truth.
- `tools/roadmap_dashboard.py` parses fetched `origin/main` stage rows, the 11-cell work-slice register, the seven-cell manager queue (plus legacy six-cell queue), current session roster, session-card files, and open design questions. It currently derives each session's status/focus from the work-slice register and matching card filename. `session_cards()` reads card bodies, but the structured JSON endpoint does not serialize or parse them for owner status.
- The current roadmap sequence is a three-cell table (`Stage | Scope and dependencies | Status`); the parser currently treats malformed status as `pending`. The implementation contract expands it to five cells, so parser behavior, JSON snapshot, OpenAPI, frontend validation/types, and fixtures must change together. The React Stages page renders every stage expanded, displays work-slice register statuses and has no explicit completed-stage collapse or dedicated concise upcoming outcome.
- Sessions currently renders derived session state plus the manager queue and open questions. Queue rows already carry work item, why, next action, clearing condition and status; done rows are collapsed history. They are the sole dashboard source for manager follow-through, but are not linked to live PR state.
- Historical dashboard view/API consumers were `frontend/src/dashboard/ManagerDashboard.tsx`, `StageDashboard.tsx`, `SessionDashboard.tsx`, `dashboardTypes.ts`, and `dashboardApi.ts`. Current backend/schema consumers are `tools/roadmap_dashboard.py`, `tools/test_roadmap_dashboard.py`, `world/management/views.py`, `world/management/tests/test_dashboard_api.py`, `docs/api/openapi.yaml`, and `world/test_openapi_contract.py`. Current route/playback ownership is in `frontend/src/App.tsx` and its app-shell test.
- Other `work-slices` consumers are `.agents/coordination/README.md`, `.agents/docs/collaboration/shared-records-and-dashboard.md`, `.agents/docs/collaboration/session-goals-and-ownership.md`, `.agents/skills/manager-loop/SKILL.md`, `.agents/skills/collaboration-goal-loop/SKILL.md`, `.agents/playbooks/collaboration/assign-and-unblock-session.md`, `.agents/roadmaps/version-two/roadmap.md`, and the backend parser/tests above. The docs are updated to stop routine owner-status mirroring; the playbook and skills retain manager verification but route current status to owner cards. Frontend/API/OpenAPI fixtures are contract consumers and must be updated together. No consumer requires deleting the register.
- Completed Artifact Custody: the earlier dashboard JIT delivered the structured snapshot, endpoint, React views and renderer retirement. Its former schemas, status-source rules and view contract are superseded by this operating model. The earlier visible-browser acceptance check for manual and scheduled refresh remains unresolved: current source or absence of a report is not evidence of success or abandonment. Preserve this check until an observed walkthrough verifies both refresh paths without opening a terminal window, or the user explicitly abandons the requirement. Do not close the dashboard acceptance item by inference.
- Replace the current work-slice schema with a seven-cell manager lifecycle register: Slice ID, Stage, Sub-slice, Slice status, Dependency / clears when, Evidence, Verified at (UTC). Preserve its identity, stage, sub-slice, lifecycle, persistent dependency, evidence and lifecycle verification data. Drop routine duplicated current goal/status/assigned session/owner-card fields from the new form; owners report current status on cards and goal tool remains authoritative. Preserve all existing 11-cell rows verbatim in a read-only `Legacy work slice history` section; map only durable facts into new rows and retain ambiguous blocker text in history until the manager reconciles it. Do not update live shared rows in this owner PR. Provide a precise manager-owned one-time migration procedure and stop routine mirror edits.
- The parser supports the new seven-cell form and old eleven-cell form during rollout. Old duplicate status fields are retained as historical values, never used for live owner status. Do not let a legacy register row make a missing card look active or idle. Once the manager moves rows to the new schema, keep the history section unchanged.
- Exact conflict rules: a structured card `Slice` ID must match the current register row ID, and its explicit `Stage` must match that row's Stage; otherwise show both source values and a warning without choosing a stage. When a card's PR number also appears in queue metadata, disagreement between their explicit non-`cross-stage` Stage associations is a warning. No conflict is inferred from prose, file names, goal text, branch names or status similarity.
- Preserve manager queue's existing seven fields and allowed statuses, while adding an optional eighth `Roadmap / PR association` field. Parse the grammar `stage=<stage-id|cross-stage|none>; pr=<positive-number[,positive-number...]|none>`; examples: `stage=6; pr=318`, `stage=cross-stage; pr=318`, `stage=6; pr=none`, and `stage=none; pr=318`. Stage IDs are the numeric prefix of a roadmap Stage cell (for example, `6` from `6. Staff capacity`) and must exist there; all listed PRs share the stage association. If a queue item spans stages, use `cross-stage`. If the same PR has conflicting explicit stage associations in current queue rows, flag each affected row and place those rows in unassigned work until the manager reconciles the metadata. `stage=none` and absent metadata both remain unassigned, while explicit metadata provides an auditable manager-owned association. The `|` character is not part of a cell value. Continue to accept legacy six-cell and existing seven-cell rows. Missing metadata means unassociated; invalid nonempty metadata remains visible but ungrouped with a safe warning. Preserve queue ordering and completed history, open questions, source warnings, and endpoint's DEBUG+loopback+GET+no-store boundary. Do not read `resources.md`, live goals, thread state, or GitHub from the endpoint.

## Scope

Implement the agreed operating model across canonical collaboration documentation, the dashboard snapshot, and the two dashboard views. Add one explicit, parseable owner-card current-status block. Keep arbitrary card history private and unparsed. Source Stages work from explicit owner-card state and group manager-queue PR items only using the optional explicit association field. Preserve the work-slice register as a lifecycle/dependency/evidence source, not a status mirror. Keep unknown for absent or malformed owner status. Show source names and owner verification time. Do not infer live PR state from card prose; treat queue PR references as manager-reported information and verify GitHub live for consequential actions.

The stage purpose/status and next outcomes must come only from explicit roadmap fields. Change the current-sequence table to `Stage | Purpose | Next outcome | Scope and dependencies | Status`. Maintain `Purpose` and `Next outcome` as separate concise explicit fields; update Next outcome when the next milestone or sequence changes, and use literal `none` where no next result is committed. The Stage page displays both without deriving one from the other.

## Non-goals and boundaries

- No goal-tool, thread-list, GitHub, resource-ledger, database, simulation API, provider, Run, or model access from the dashboard endpoint.
- No automatic manager assignment, prioritization, goal transition, PR integration, stale-card expiry, or work-slice mutation.
- No direct mutation of shared `work-slices.md` or `manager-queue.md` from this owner worktree. Preserve the legacy 11-cell work-slice rows verbatim and provide the manager the exact one-time migration to new seven-cell rows. Do not lose or rewrite manager-owned lifecycle/evidence fields.
- No App shell/playback, simulation, schema, database, or provider behavior change.
- No arbitrary card body serialization, credential exposure, local absolute paths, or client-side file/Markdown parsing.
- No cross-session owner-card or manager-board edits. The owner card for this active goal may be maintained only in the shared coordination directory under the session-card procedure.

## Owner-card block

Add one exact `## Current checkpoint (dashboard)` section with the fixed fields and enumerated values in the operating model. Parse that section with standard-library code and no third-party YAML/Markdown dependency. Values are single-line text; `none` is explicit, not a missing value. `Session status` and `Goal status` are independent; an owner can report idle with a complete goal and an open PR queue item. A missing block on a currently rostered legacy card displays `unknown` plus neutral `Legacy card - status not reported` text, never a parser warning/failure. At rollout, the manager checks live roster/goal state once, asks each currently active legacy-card owner to add the block in their own card by the next meaningful checkpoint, and tracks only these requests in one manager-queue rollout item. The manager closes that item when each contacted owner has a valid block or is verified no longer active/rostered. Do not edit another owner's card. A remaining rostered legacy card stays unknown with neutral text and no persistent warning or migration failure. Malformed/duplicate fields in a present block produce unknown plus safe warning. Keep card history outside this block and never serialize raw card bodies.

## Work-slice migration and custody

The existing 11 cells and their meaning are preserved as follows:

| Legacy field | Destination/disposition |
| --- | --- |
| Slice ID | New seven-cell current register; stable key |
| Stage | New register; explicit roadmap association |
| Sub-slice | New register |
| Slice status | New register; retain `handed off` until manager verifies integration |
| Current goal | Owner card; original value remains in verbatim legacy history |
| Goal status | Goal tool is authoritative, owner card reports verified state; original value remains in verbatim history |
| Assigned session | Owner card plus current roster; original value remains in verbatim history |
| Owner card | Roster mapping; original value remains in verbatim history |
| Evidence | New register; preserve immutable SHA/PR evidence |
| Blocker / clears when | Persistent slice dependency goes to new `Dependency / clears when`; owner-specific active blocker goes in that owner's card, manager follow-through in queue; ambiguous old text stays verbatim in history pending manager reconciliation |
| Verified at (UTC) | New register timestamp applies only when lifecycle/dependency/evidence is changed; old timestamp remains historical and is not owner freshness |

After code is ready, coordinate the shared-record migration timing with the manager so concurrent updates are preserved. This coordination is operational sequencing, not an approval gate. The manager copies current slice identity/stage/sub-slice/lifecycle/evidence rows into the new seven-cell `Work slice register`, copies only clearly slice-level blockers into `Dependency / clears when`, and moves the complete existing 11-cell table unchanged under `## Legacy work slice history`. Compare row counts and every ID before and after; preserve duplicate or ambiguous rows in history and surface them for manager resolution. Do not edit owner cards. At dashboard rollout, the manager verifies live roster/goal state once, asks each currently active legacy-card owner to add the checkpoint block in their own card by their next meaningful checkpoint, and tracks only these one-time requests in one manager-queue rollout item. Close it when each contacted owner has a valid block or live verification shows they are no longer active/rostered. Other rostered legacy cards stay `unknown` with a neutral `Legacy card - status not reported` label and no warning/failure; they are not migration errors. Until migrated, 11-cell rows are read-only compatibility input and cannot set session status. This is the explicit retirement decision: retire routine duplicate goal/current-status/owner fields, retain the lifecycle/dependency/evidence register and preserve all old rows as read-only history.

## Bounded implementation slices

### Slice 1 - canonical card and operating contracts

- Update the canonical collaboration documents, manager-loop and worker/assignment routes. Remove routine manager status mirroring while retaining slice lifecycle/dependency/evidence tracking.
- Define the exact current-status block and legacy-card rollout. Update only Session 1's card as an example after the manager reviews the plan. Until an owner migrates their own card, show unknown with non-failing legacy-format text and no recurring warning.
- Add explicit `Purpose` and `Next outcome` columns to every current-sequence roadmap row, keeping detailed scope/dependencies and status text intact. Use `none` when no next outcome is recorded.
- Define the manager-owned one-time work-slice migration with full old-row history retention, and add optional eighth `Roadmap / PR association` to manager queue while preserving 6/7-cell readers.
- Acceptance: docs agree on one source of truth per field; migration mapping preserves all unique values; every stage has explicit purpose and next outcome or `none`; old queue/card/register formats remain readable; links validate; no contradictory old dashboard contract remains.

### Slice 2 - owner card parsing and snapshot provenance

- Parse the structured card block server-side for each rostered owner, validate the full block and timestamp, and include only allowlisted fields in the snapshot. Missing legacy blocks remain unknown and informational; malformed present blocks warn.
- Make owner-card status/focus/current work/next action the source for Sessions and active-work summaries. Missing legacy blocks stay unknown with an informational format label; malformed present blocks stay unknown and emit a safe warning.
- Parse new seven-cell and legacy eleven-cell work-slice schemas. Only lifecycle/dependency/evidence fields affect the current register; old duplicate goal/owner state stays historical. Preserve current row counts/IDs/history through manager migration, retain duplicate-ID behavior and do not make an old row the source of owner status.
- Parse explicit eight-cell manager queue associations; continue supporting six/seven-cell rows. Validate stage IDs against the roadmap and PR numbers as positive integers. Missing association means unassigned; malformed metadata warns and is unassigned.
- Update roadmap parsing for the five-cell current-sequence table `Stage | Purpose | Next outcome | Scope and dependencies | Status`, add purpose/outcome to the snapshot/types, and return unknown plus safe warning when required roadmap cells are absent/malformed (never default malformed status to pending).
- Keep questions and read-only endpoint boundaries unchanged; no goal/GitHub queries. Update `docs/api/openapi.yaml` and its contract tests with the exact snapshot fields; update the frontend response validator/types and synthetic fixtures. Extend allowlist tests against raw card, path, token and resource sentinels.
- Acceptance: behavior tests are written before their implementation and shown to fail under a targeted reversible behavior mutation, then pass after restoration. Valid owner-card behavior wins over old register fields; register-only assignment cannot make missing card look active/idle; legacy cards show unknown without persistent error warnings; malformed current blocks stay unknown/flagged; legacy manager queue remains visible unassigned; valid queue association appears only in its explicit stage; malformed roadmap cells show unknown/warnings; existing DEBUG/loopback/GET/no-store and privacy tests pass.

### Slice 3 - Stages overview and Sessions detail

- Stages lists roadmap rows in roadmap order with explicit purpose/status and a separate next outcome. `none` is rendered as “No upcoming outcome recorded”. Collapse completed stages by default while preserving accessible details.
- Populate active work from owner-card summaries, grouped only when the block explicitly names a valid stage/slice. Place `cross-stage`/`none` work in an explicit cross-stage/unassigned group.
- Show manager-queue PR/integration work under a stage only from a valid explicit queue association. Keep all unassociated legacy/current items visible in an unassigned section. Do not query GitHub or claim live PR state.
- Sessions lists every roster entry, including idle and unknown; shows current goal/work, next action, branch/worktree identity/PR reference, blocker/clearing condition, notes and verification time. Show the seven-cell current lifecycle register in a collapsed section; the verbatim 11-cell history remains preserved in the shared file and is not serialized. A manager-queue PR may coexist with an idle owner.
- Acceptance: route/query cadence and read-only behavior remain; behavior tests cover roadmap order/purpose/outcome/none/malformed status, completed disclosure, card-sourced active work, explicit versus missing/malformed queue association, legacy-card unknown migration label without warning, idle-with-open-PR, source-labeled conflicts and direct-route rendering.

### Slice 4 - reconcile docs, validation and handoff

- Refresh this JIT and operating model to exact main; resolve all review findings in the same goal.
- Validate all work-slices consumers, preservation mapping, OpenAPI/API privacy/security constraints, dashboard tests, applicable docs/link checks, lint/typecheck/build, and `git diff --check`.
- Obtain fresh-context exact-head review and fixes. Publish an accurate draft PR and own required hosted checks through green handoff for serialized integration. Title/body-only edits skip test jobs in the current workflow. Do not merge.
- Update only the Session 1 owner card and report exact worktree/base/head, docs/source scope, review/check evidence and next manager action.

## Stop conditions

Stop and return to the user only if current source requires an unresolved product decision, such as a new queue-state taxonomy, automatic stale cutoff, competing authority for goal/PR state, or a new permission boundary. A missing legacy block is not a failure: report unknown with neutral legacy-format text and no warning. A malformed present block reports unknown with a source-labeled warning until corrected. A missing roadmap summary can be addressed by adding explicit source text under review. A file conflict or ordinary CI failure is resolved in this goal; neither is grounds to abandon the slice.

## Review focus

- Source ownership: card owns current owner report; manager work-slice retains lifecycle/evidence; queue owns manager follow-through; goal tool/GitHub remain authoritative for their states.
- Conflict handling: report the conflicting sources and show unknown where a required current value cannot be verified; never silently choose or combine status.
- Data custody: only allowlisted structured fields leave the server; no raw card text, credentials, resource record or unapproved local path.
- Stage content: roadmap order and explicit purpose/status/summary; active work from cards; PRs from queue; completed stages collapsed.
- Handoff semantics: owner can be idle with an open PR queue item; work-slice remains handed off until integration is verified.
- Regression boundary: endpoint remains read-only/loopback/debug; simulation App/playback and simulation behavior remain unchanged.

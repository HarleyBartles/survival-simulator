# V3 Unanswered Housekeeping Key Entry Implementation Plan

> **For agentic workers:** Use the `executing-plans` skill to implement this plan task by task.

**Goal:** Stop repeated v3 housekeeping knocks after total silence while preserving private guest permission before cleaning.

**Architecture:** Implement the accepted contract in [ADR-0077](../../docs/decisions/0077-v3-no-response-housekeeping-entry.md) through existing Run-locked visit, choice, timer and recovery paths. New first-hotel Runs pin definition 7 and `v3.declared_hotel.v5`; older definitions and historical Runs retain their behavior. A fully unanswered knock may lead to work-key entry, which opens a distinct durable guest-permission phase. Cleaning begins only after all current occupants allow it. A refusal, DND, or second unanswered response window leaves cleaning unstarted and routes the housekeeper out durably.

**Tech Stack:** Django ORM/MySQL migration, typed D1 packets, Run-owned SimPy timers, the existing worker and person projections, and existing v3 scenario ruleset pinning.

**Execution Strategy:** `executing-plans` - visit state, per-person permission, event ordering, frozen choices and SQL reconstruction share one Run-locked lifecycle.

## Scope and constraints

- Keep ADR-0010 work-key semantics and ADR-0023 private per-occupant responses aligned through ADR-0077.
- Use the existing 60-second room-visit interval for the post-entry permission window.
- Preserve the current immediate path when every initial occupant allows, and the current explicit-refusal behavior.
- Only fully unanswered initial requests qualify for work-key entry. A mixture of allow and unanswered responses remains blocked. Any explicit refusal blocks entry.
- Recheck DND at the deadline. DND blocks entry and preserves the existing `not_done_dnd` outcome.
- Recheck DND at each post-entry permission resolution and deadline. If sleep turns DND on while the housekeeper waits for permission, route the housekeeper out before cleaning starts.
- Never start cleaning while a current occupant has not allowed it. A post-entry request to leave or an unanswered response window schedules the existing durable exit and releases the unfinished obligation after exit.
- For definition-7 Runs, do not reselect an obligation after initial refusal, partial initial permission or post-entry refusal/timeout. Reconsider it through the next daily housekeeping obligation. DND-blocked work, including DND after entry, remains reconsiderable when DND clears.
- Keep choices and response rows person-scoped. Do not append dedicated per-occupant access/response/observation `WorldEvent` rows; the generic `handle_room_visit` intention lifecycle remains owner-scoped and is filtered from shared event history, counts, cursors and run-wide intention previews. Shared exit history coalesces permission and DND causes, and shared visit status coarsens the DND exit phase. Aggregate events must omit response reasons, values, guest identifiers and per-occupant correlation.
- Keep v1/v2 and first-hotel definitions 3-6 behavior unchanged. Do not change or delete Run 16 or other retained Runs.
- Do not add a generic access framework or unrelated housekeeper cooldown/reassignment policy.

## Acceptance criteria

- Definition-7 Runs create the new v3 ruleset; definitions 3-6 keep their current pinned rulesets and capability behavior.
- A single-occupant silent timeout creates exactly one work-key entry and one private post-entry decision; it does not start a cleaning timer.
- In a shared room, each current occupant receives only their own post-entry decision. One explicit refusal at the initial knock blocks entry. Initial partial consent plus silence does not use the key. All initial silence may use the key.
- All current occupants must allow cleaning. One allow does not start cleaning while another occupant's choice is outstanding.
- A guest who asks the housekeeper to leave causes a durable exit without starting cleaning. At the post-entry deadline, unanswered permission likewise causes exit, unless the room is empty.
- A refusal, partial initial permission or post-entry refusal/timeout suppresses another attempt for that same daily obligation. A new daily room obligation can be reconsidered normally. DND-blocked work is reconsidered when DND clears.
- DND at arrival and DND enabled during either response interval prevent cleaning. Initial-window DND blocks entry; post-entry DND sends the housekeeper out without starting cleaning.
- The initial response deadline, work-key entry, post-entry deadline, aggregate cleaning start/exit and completion have causal events committed with their state changes. Private decisions and response rows commit durably with the Run transition. Retrying or reconstructing the worker does not duplicate transitions or reset deadlines.
- API/person projections show an occupant only their own initial or post-entry response and visible visit state. Run-wide history, event counts, packets and housekeeper history do not identify occupants or expose individual response values or counts.
- Historical v1/v2 and definition-6 behavior remains unchanged.

## Implementation tasks

### 1. Promote the accepted contract and version new Runs

**Files:** `docs/decisions/0077-v3-no-response-housekeeping-entry.md`, `docs/decisions/README.md`, `docs/v3/first-hotel-invariants.md`, `world/scenarios/catalog.py`, `world/scenarios/manifest.py`, `world/v3/persistence.py`, `world/v3/choices.py`, scenario manifest tests, and relevant scenario setup tests.

- [x] Index ADR-0077 and update the v3 invariants to describe both response phases and the DND/refusal/privacy rules.
- [x] Make first-hotel definition 7 the current setup preset and pin `v3.declared_hotel.v5` for it.
- [x] Carry forward the already accepted definition-6 reception, meal-window, timed-eating and cook-volunteer capabilities without widening older definitions.
- [x] Add ruleset tests proving definition 6 stays at v4 and retains old access behavior while definition 7 uses v5.

### 2. Persist the post-entry permission phase

**Files:** `world/models.py`, new migration after 0111, and model tests.

- [x] Add a visit status and persisted response deadline for key entry awaiting guest permission.
- [x] Add one durable post-entry response per visit and occupant with exactly these outcomes: `pending`, `allowed`, `asked_to_leave`, `expired` (deadline passed while still present), `departed` (left before answering), or `cancelled` (the visit ended through another guest's refusal or DND). Save response time only for explicit guest decisions.
- [x] Add constraints for response identity and status/deadline consistency; response creation and application verify that visit and occupant belong to the same Run.
- [x] Keep all visit and response state reconstructable from SQL and leave historical rows unchanged.

### 3. Implement the two-phase access and exit lifecycle

**Files:** `world/v3/housekeeping.py`, `world/v3/worker.py`, `world/v3/sleep.py`, and `world/v3/tests.py`.

- [x] Replace the definition-7 all-silent timeout release path with a DND recheck and work-key entry when occupants remain; record the key event without occupancy or per-person response detail.
- [x] At key entry, create private post-entry responses for current occupants, persist the second 60-second deadline and keep the housekeeper in the room without starting cleaning.
- [x] Start cleaning atomically only after every current occupant allows, causally linked to the public work-key event while each private choice remains in its owner-scoped decision and response row.
- [x] Route any request to leave, an unanswered second deadline while occupants remain, or DND activated after entry through a durable exit without a cleaning start. Release the work obligation after exit. If no occupant remains at the second deadline, allow cleaning to start.
- [x] Suppress the same definition-7 daily obligation after refusal, partial initial permission or post-entry refusal/timeout. Keep DND-blocked work at either phase reconsiderable when DND clears; a new daily obligation remains eligible.
- [x] Trigger the post-entry DND exit when guest sleep enables DND, including at sleep arrival after a travel-to-room phase; do not wait for the permission timeout.
- [x] Keep definition-6 and earlier timeout behavior unchanged, plus immediate cleaning when initial consent is complete or no occupant is present.
- [x] Cover exact-time response/timeout order, initial refusal, all-silent and mixed shared-room cases, DND after entry, duplicate calls, SQL deadline reconstruction, and same-obligation retry suppression.

### 4. Freeze owner-scoped permission choices and project visit state

**Files:** `world/codex.py`, `world/v3/choices.py`, `world/v3/projections.py`, `world/v3/worker.py`, `world/v3/housekeeping.py`, and `world/v3/tests.py`.

- [x] Add a typed owner-choice packet for each guest present after key entry with `allow cleaning` and `ask the housekeeper to leave`; do not send other occupants' identities or answers.
- [x] Keep the active-cleaning stop/continue packet distinct from pre-cleaning permission, and require a permission choice before creating the cleaning timer.
- [x] Wire choices through the existing fenced command and Run-locked apply path. Do not permit a direct API/MCP action to bypass a frozen person choice.
- [x] Project only the owner's own current response and visible visit phase. Audit history, D1 context and other person projections for leakage.
- [x] Remove occupant identities from housekeeper-scoped request and timeout events; record any guest prompt or visible key entry in separate owner-scoped events.
- [x] Test choice reachability, shared-room isolation, refusal/allow application, stale choice rejection and exit recovery.

### 5. Validate and close the capability

**Files:** this plan, `.agents/roadmaps/version-three/roadmap.md`, ADR-0077 companion alignment, and focused source tests.

- [x] Run the focused housekeeping, worker recovery, history privacy/playback, MCP projection, scenario manifest and typed-packet suites.
- [ ] Pass the repository-required validation through PR checks.
- [x] Apply migrations in the isolated worktree and verify the API reports `schema: current`.
- [x] Create and advance a fresh definition-7 Run; confirm Run 16 remains unchanged as historical evidence.
- [x] Verify a scripted Run through unanswered knock, work-key entry, owner-owned allowed response and cleaning start. Confirm persisted choice/response state directly; the response projection is not used as proof of consent. Shared-room, refusal, DND and recovery branches are covered by deterministic tests.
- [x] Update the roadmap with delivered behavior and evidence limits. The branch is current with `origin/main`; retain this active plan through its completing PR.
- [x] Obtain a fresh independent review of the exact final diff and fix all actionable findings.
- [x] Pass all four required exact-head hosted checks, mark the PR ready, merge it, and verify the main checkout fast-forward.

### 6. Settle the post-entry timeout through the durable worker boundary

**Files:** `world/v3/persistence.py` and `world/v3/tests.py`.

- [x] Add an integration test that advances a definition-7 silent knock through work-key entry, reconstructs the runtime from SQL, and advances through the permission deadline after the guest has left. Assert the private response becomes departed, cleaning starts once because the room is empty, and the command receipt completes.
- [x] Make the committed simulation time visible to boundary settlement helpers before invoking them, within the existing atomic Run transaction. Keep every due phase and its event/state changes atomic with the clock update.
- [x] Prove the new worker-boundary test fails on the current implementation, then passes after the minimal fix. Re-run the relevant housekeeping, restaurant and worker-boundary coverage.
- [x] Run 25 preserved its provider-driven first-hotel path through post-entry guest departure. After the boundary fix merged, the worker resumed the same Run and settled the original permission deadline, marking the response departed and starting empty-room cleaning. This live recovery observation complements deterministic boundary coverage; it does not establish provider quality or cook volunteering.

## Stop conditions

- Stop and revisit the contract if all-silent entry cannot be distinguished from a shared-room partial response without disclosing individual responses.
- Stop on any DND path that creates a new key-entry or permission state, or fails to exit after DND starts during post-entry permission.
- Stop if a refused or unanswered definition-7 obligation can be selected again before the next daily obligation is generated, or if DND-blocked work does not become eligible after DND clears.
- Stop if cleaning can start before all current occupants allow or if a timeout/rebuild can replay key entry or exit.
- Stop if definition-6 or historical v1/v2 behavior changes.

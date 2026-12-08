# Shared Work and Housekeeping Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace housekeeping's repeated room-selection behavior with scheduled, owned cleaning tasks that progress through travel, a door response, timed work, interruption and completion.

**Architecture:** Fork the merged v12 rules into v13 and make v13 the only current snapshot. Add a persisted task aggregate and deterministic schedule boundary. The engine exposes feasible task choices from the shared housekeeping work list; Jev chooses whether to claim, continue, defer, pause or release work. Travel, room entry, waiting, cleaning progress and outcomes remain mechanical and source-linked. Reuse v12 activity, need, room-access and perception behavior where possible.

**Tech Stack:** Django, Python, MySQL, React, Phaser, Jev Choice, pytest.

**Spec:** `.agents/specs/staff-duties-and-tasks.md` sections `Shared task model`, `Housekeeping`, and `Inspection and acceptance`; `.agents/plans/people-routines-history/roadmap.md` stage 6c; ADR-0002, ADR-0006, ADR-0009 and ADR-0010.

**Execution Strategy:** `executing-plans` inline. Task state, decision choices, room-access flow, timed activity and replay versioning are tightly coupled at one simulation boundary; a single implementation context minimizes contract drift. Request a fresh exact-head subagent review before merge.

## Global Constraints

- Version 13 is the sole current snapshot and context contract. No backward compatibility is required; clear incompatible disposable runs when required.
- Tasks and room occupancy are different facts. Staff learn task details from the reliable department work list, but learn occupancy only through a response or observation. Silence never proves vacancy.
- A worker's accepted claim has one owner. Simultaneous claims resolve deterministically; losing workers receive a source-linked result and can choose again.
- Each worker can hold one task at a time, either active or paused; they must resume, defer or release a paused task before claiming another.
- Duty, needs and perceived danger remain competing considerations for Jev. The engine performs only deterministic travel, waiting, progress, completion and physical access checks.
- Door refusals, physical locks and barricades block work entry. A silent door may be entered only by a worker with current housekeeping authority under ADR-0010; entry may reveal occupants and danger, but never before arrival.
- Build from the v12 activity and relationship state; do not implement reception, manager delegation, other staff roles, staff hierarchy, communication failures, infection progression or the future social-coordination roadmap.
- Preserve participant, personal observation, trigger, task and outcome links as events occur. Do not infer task progress from animation or location.
- When another same-boundary decision has already started a family member travelling independently, preserve that trip and record that the person did not join a new group journey. If the guardian chooses group travel while already travelling, record the interruption before starting the chosen journey. Follow ADR-0006.
- Add no long population test to the regular test path. If a useful-duration calm hotel run is expensive, mark it `integration` and keep a small falsifiable scenario in the default suite.
- For each behavior test, first demonstrate the expected failure against the old or deliberately broken path, restore it, then rerun the focused test. Avoid tautological and code-shape-only tests.

## Review Focus

1. Housekeeping choices come from due, available tasks rather than the nearest known room; completed/deferred rooms do not immediately recur.
2. A task has at most one owner. Claim collisions at a shared decision boundary have a stable winner and an explicit outcome for every claimant.
3. Travel arrival starts a knock and bounded wait. The housekeeper cannot act on true occupancy before a response or entry observation; silence is not vacancy.
4. Admit, refuse, request-later, silence, key entry, danger and physical barriers lead to distinct recorded outcomes. A refusal is not overridden by the silent-room authority.
5. Cleaning consumes time, records progress and completes once; interruption preserves the agreed progress and does not award completion effects.
6. Staff can choose personal needs or respond to perceived danger instead of being mechanically forced to continue duty.
7. Same-boundary family and individual travel cannot start two trips for one person; the existing trip or the guardian's selected group trip resolves deterministically with an event.
8. The task's trigger, owner, progress, participants, individual observations and outcomes replay deterministically and can be inspected in the selected-person panel.

## Current Seams at Execution

Merged main is snapshot v12. `backend/simulation/domain/v12/intentions.py` offers `room_access_work` by choosing the shortest known room for housekeeping or managers with a duty intention. `v12/simulation.py` turns that choice into authorized room travel; `_complete_room_access_arrivals` converts arrival at the corridor into the existing room request and knock flow; `_resolve_room_access` handles resident responses, grants and work authority. V12 already has serialized activities, elapsed-time advancement, interruption rules, known locations and event observation. `backend/simulation/domain/versions.py` registers only v12. Confirm all seams, current task/room-access event shapes, decision-boundary ordering and frontend replay projections before changing them.

## Task 1: Add version 13 and shared task state

**Files:**

- Create: `backend/simulation/domain/v13/__init__.py`
- Create: `backend/simulation/domain/v13/scenario.py`
- Create: `backend/simulation/domain/v13/tasks.py`
- Modify: `backend/simulation/domain/versions.py`
- Create: `backend/tests/test_6c_staff_tasks.py`
- Modify: current-version contract tests under `backend/tests/`

**Consumes:** v12 generated scenario, staff roles, guest-room assignments, configuration, RNG and version registry. **Produces:** v13 scenario with `work_tasks`, task sequence/configuration and deterministic housekeeping task generation.

- [x] Add a falsifiable registry test proving new runs use v13 scenario, options, context and evolution, and incompatible v12 snapshots are rejected by the active path.
- [x] Add a deterministic housekeeping schedule: create one cleaning task per guest room, first due at 09:00 on Day 2 (elapsed 15 hours from the 18:00 start), then at 09:00 each subsequent day after completion. Give stable IDs, source, department, purpose, room, priority, due/review times, status, owner, progress, duration and attributed updates.
- [x] Keep future scheduled occurrences unavailable until due. Deferral retains the same task and makes it eligible at its review time; completion schedules exactly one later occurrence. An overdue task never produces duplicates.
- [x] Define the Stage 6c lifecycle and legal transitions: scheduled, available, claimed, in_progress, paused, deferred and completed. Record claim acceptance as an attributed transition; owner_id enforces one owner per task, and a worker must resume, defer or release a paused task before claiming another. Defer task cancellation until a later stage introduces invalidation conditions.
- [x] Resolve simultaneous claims deterministically by recorded decision-boundary order then person ID. Release losing claims with a task event and a decision reason; never silently assign the task to the first iterated dictionary item.
- [x] Fork the v12 scenario/context modules into v13 and register only v13. Refresh version assertions and prove removing v13 registration fails the registry test for the expected reason.
- [x] Run focused scenario, task-transition and version tests from `backend`; demonstrate the new scheduling and collision tests fail against the pre-v13 implementation.

## Task 2: Generate choices and execute task claims

**Files:**

- Create: `backend/simulation/domain/v13/intentions.py`
- Create: `backend/simulation/domain/v13/perception.py`
- Create: `backend/simulation/domain/v13/scheduler.py`
- Create: `backend/simulation/domain/v13/relationships.py`
- Create: `backend/simulation/domain/v13/simulation.py`
- Modify: `backend/simulation/domain/versions.py`
- Test: `backend/tests/test_6c_staff_tasks.py`

**Consumes:** due department tasks, worker role, current intention, knowledge, routes, needs and perceived observations. **Produces:** person-specific typed claim/continue/defer/release choices, task events and v13 decisions without exposing hidden room occupancy or global danger.

- [x] Preserve all v12 choices and family, relationship, Jev weight and offering behavior while replacing the `room_access_work` nearest-room menu with choices for due available tasks known through the housekeeping work list.
- [x] Offer only tasks feasible for an available housekeeper with a known route. Keep task purpose, room, due time, expected duration, priority, source and ownership status in the person's decision context; include duty as information, not a command.
- [x] On a claim choice, atomically establish the owner and accepted task, create a durable work intention, emit causal task events and begin travel to the task's room corridor. Do not allow two owners or claim execution without a valid option at resolution.
- [x] Add decisions to continue, defer with reason and review time, pause, or release/abandon an owned task at meaningful boundaries. Need changes alone do not create extra calls; urgent needs, perceived danger, meaningful task events and task review/completion do.
- [x] Return declined or abandoned tasks to the shared available pool with the recorded transition. Preserve progress on pause/release for a subsequent worker; never imply reassignment without an event.
- [x] Add falsifiable tests for task-derived choices, absence of arbitrary nearest-room work, privacy of occupancy/danger, legal ownership transitions, invalid stale claim, and deterministic concurrent claims.
- [x] Run focused v13 task and v12 offering/family/replay tests; demonstrate the tests fail when ownership validation or the task-known projection is removed.

## Task 3: Connect tasks to room access, cleaning and interruption

**Files:**

- Modify: `backend/simulation/domain/v13/simulation.py`
- Modify: `backend/simulation/domain/v13/tasks.py`
- Modify: `backend/simulation/domain/v13/intentions.py`
- Modify: `backend/simulation/domain/v13/scheduler.py`
- Test: `backend/tests/test_6c_staff_tasks.py`
- Test: existing room-access and timed-activity tests where shared contracts change

**Consumes:** an owned housekeeping task, existing room travel and request/response flow, door state and timed activity clock. **Produces:** knock, response or bounded silence, authorized entry, timed cleaning progress, task completion/deferral/interruption and recorded observations.

- [x] Carry task ID and owner through corridor travel. On arrival, issue a knock and wait for a bounded response period using existing patience/review mechanics; create no observation of room contents merely from the assignment or route.
- [x] Route occupant responses through existing age/guardian eligibility: select exactly one available adult responder by stable person ID for a shared room, or a capable teen when alone. Admit opens a one-visit work grant, refusal blocks and defers the task, and request-later defers it to the requested bounded review time.
- [x] On silence expiry, let the worker choose among other feasible choices and use the existing ADR-0010 silent-room key authority only if they choose to enter. Verify actual physical lock/barricade and known refusal still block entry. Do not query or expose hidden residents before the worker enters.
- [x] When an occupant is discovered, record the housekeeper's observation and each eligible visible occupant's own observation with causal links. Offer no response to people who could not observe the entry.
- [x] Start a bounded cleaning activity only after valid entry. Advance task progress from elapsed simulation time, complete only at required duration, and record start/progress/completion exactly once. A room visit or arrival never completes the task.
- [x] Make immediate perceived danger an interruption of incompatible cleaning before Jev chooses an available response; pause and retain task ownership/progress, or release only when the person chooses to abandon. Apply existing movement and access constraints.
- [x] Test calm empty-room cleaning, admitted occupied room, refused request, request-later, silent occupied room with no prior occupancy knowledge, known refusal, physical barrier, danger interruption, completion/no-repeat, retained progress and replay determinism. Prove each behavior test fails against the prior path or a targeted break.
- [x] Cover same-boundary independent and family movement: preserve an independently travelling member's route, record that they did not join, and complete the group journey without failing the run. Demonstrate the test fails when the guard is removed.
- [x] Run focused room-access, task, interruption, timed-travel and replay tests; run the regular backend focused suite required by repository guidance.

## Task 4: Expose task state and complete the calm-hotel checkpoint

**Files:**

- Modify: playback API serializers/selectors under `backend/simulation/`
- Modify: `frontend/src/components/HotelPlayback.tsx` and the relevant Phaser person/task view
- Test: focused backend replay/API and frontend playback tests
- Modify: `.agents/plans/people-routines-history/roadmap.md`

**Consumes:** persisted task and causal event state from v13. **Produces:** selected-moment task ownership/progress/outcome inspection and a completed stage checkpoint.

**Calm-hotel run recipe:** confirm API and worker both report v13, create a seeded run in the local UI, start it with the normal provider, and let the hotel run for 48-72 simulation hours. Stop after the current decision boundary. Inspect several guest and staff timelines plus the Phaser board for meals, rest, a scheduled room task, room responses, cleaning completion, interruptions and choices between duty and personal needs. This is a manual checkpoint, not a regular test. The existing `integration` marker is excluded by default in `backend/pytest.ini`; keep any future long population test behind that marker. After the checkpoint, inspect activity requirements, duration, completion/failure/interruption, meaningful wake conditions and whether the recorded participant observations and outcomes explain each interaction. Do not plan 6d until this evidence is reviewed.

**Checkpoint feasibility finding:** a bounded normal-provider trial on seed `61308` advanced to 105 simulated seconds across 15 recorded moments and 312 individual decisions. Its last boundary contained 55 decisions and 29 activity interruptions. It confirmed that time advances and stop completes cleanly, but ended well before the first housekeeping task is due at 15 simulated hours. Inspection traced a major source of fanout to routine room arrivals being delivered to all co-present people as decision-triggering observations. The [arrival-attention follow-up](06c-arrival-wakeups-and-checkpoint.md) addresses that before another run. Keep the checkpoint and stage 6d gated until the post-fix bounded run is inspected; if the full live-provider checkpoint remains impractical, use a bounded, explicitly marked integration run or address remaining run pacing.

- [x] Expose selected-moment active or paused task, owner, room/destination, progress, status, waiting reason and last outcome in the person panel. Distinguish the selected replay moment from latest checkpoint state.
- [x] Preserve existing staff-vs-guest dot colors and status rings. Show task target/progress in tooltips or the person details without implying movement through walls or inferring progress from map position.
- [x] Test historical task details at a prior moment separately from the latest checkpoint, including an unfinished/interrupted task; ensure omitted task data does not masquerade as completion.
- [ ] Create one bounded calm-hotel `integration` test/run recipe for 48-72 simulated hours, outside the normal test path. Use it to inspect multiple guests and staff for meals/rest, scheduled cleaning, task completion, refusals/deferrals, interruption and sensible changes between duty and personal needs. Record behavioral findings in the plan/PR discussion, not as a committed test receipt.
- [x] Update the plan and roadmap with PR #27 merge metadata while keeping the behavioral checkpoint open. Keep 6d delegation as the next JIT plan after the calm-hotel evidence is inspected.
- [x] Run focused frontend playback tests and production build, backend replay/API tests and `git diff --check`; confirm long-duration tests remain excluded from the normal suite. The documented integration checkpoint remains separate and open.

## Closeout

- [x] Review the complete diff against `.agents/specs/staff-duties-and-tasks.md`, ADR-0010 and `REVIEW.md`; no additional durable decision was introduced.
- [x] Commit, push the feature branch and create the iteration PR with validation and known limits.
- [x] Obtain a fresh exact-head subagent review, address findings and repeat review on the final changed head. PR #27 merged after clean review and focused validation; this checkout is fast-forwarded to merged `main`.

## Merge and checkpoint status

PR #27 merged on 2026-12-08 as `a846f9a`. The focused tests, frontend build and independent exact-head review passed. The normal-provider calm-hotel run reached only 105 simulated seconds in the observed window, so the 48-72 hour checkpoint remains incomplete. Stage 6c is still `in_progress`, and stage 6d remains gated. The next work is to find a bounded, trustworthy way to inspect the intended calm-hotel behavior without putting a long test in the regular suite; preserve actual Jev-selected behavior where it is the subject of the checkpoint.

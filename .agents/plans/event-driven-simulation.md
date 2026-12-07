# Event-driven simulation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make new hotel runs advance through meaningful game time, ask Jev only when people need decisions, and make their activities and progress observable.

**Architecture:** Introduce event-driven rules for new runs, retiring obsolete versions where appropriate. A serializable event schedule advances to the next boundary, records observations and decision reasons, and uses the existing durable frozen decision barrier. Recorded activity intervals and events drive React and Phaser playback.

**Tech Stack:** Django, MySQL, Python, Jev adapter, React, TypeScript, Phaser, pytest and Vitest.

**Spec:** `.agents/specs/event-driven-simulation.md`, alongside `.agents/specs/intentions-activities-and-travel.md` and ADRs 0002 and 0003.

**Execution Strategy:** `executing-plans` - inline execution keeps the tightly coupled state, scheduling, persistence and replay contracts in one context; obtain a fresh whole-branch review before publication.

## Global constraints

- New runs use event-driven rules. The user authorizes clearing incompatible old runs; do not reinterpret their snapshots. Preserve unrelated data and the running local checkout.
- Jev selects from person-specific choices; engine rules resolve physical outcomes. Never silently substitute a decision.
- Game time is integer seconds; no global tick and no Jev call merely for time passing or traversing a doorway.
- Preserve the existing decision barrier, bounded provider retries, recorded answers, checkpoints and seeded randomness. Intervention redesign is excluded.
- The user requires meaningful, non-tautological tests. For each new behavioral test, break the behavior it covers, observe the intended failure, and restore it. Do not add duplicate regression tests without a genuine coverage gap.
- Before editing, start from current remote main. The design commit and this plan belong in the implementation branch. Do not overwrite the uncommitted readiness work in `Z:\survival-simulator`.

## Review focus

- A cancelled event fires after restart: activity ownership and recovery coverage in Tasks 1 and 4.
- Multiple events or decisions at the same time leak knowledge or favor a fixed person: ordering and competition coverage in Task 3.
- An interrupted journey or activity resumes with incorrect progress: behavior and playback coverage in Tasks 2 and 5.
- A failing Jev batch or unavailable worker looks like a running simulation: lifecycle and UI coverage in Tasks 4 and 5.
- An incompatible old run is accidentally interpreted under new rules: clear or explicitly reject it as covered in Task 4.

## Task 1: Version 3 clock and durable schedule

**Files:** Create `backend/simulation/domain/v3/{__init__,scenario,schedule}.py`; modify `backend/simulation/domain/versions.py`, `backend/simulation/services.py`; add focused coverage to `backend/tests/test_v3_schedule.py`.

**Interfaces:** `scenario_for_version(3, seed)` creates a version 3 snapshot; `schedule_event(state, time, kind, subject, payload)` adds serializable events with a monotonic stable ID; `next_boundary(state)` returns the earliest valid scheduled time or scenario end. Persist schedule, activity ownership and RNG in the snapshot. A stale event whose owner/activity ID no longer matches has no effect.

- [x] Start from the design branch on latest main. Inspect existing version dispatch, scenario generation and replay paths; add v3 and remove obsolete dispatch and implementations where no longer needed. Do not reinterpret incompatible snapshots. Version 3 is the default for new runs. Keep version 2 mechanics that version 3 still reuses for scenario generation, map data and travel, plus explicit historical-unit coverage; incompatible database runs were retired.
- [x] Add behavioral cases for a long quiet interval, equal-time stable ordering, a cancelled activity whose old arrival is skipped, and a need threshold crossed during a long interval. Prove each new case can fail for its intended reason before restoring the implementation.
- [x] Add schedule initialization and serializable event records; compute elapsed needs and the exact next urgent threshold, activity completion, infection event and scenario end. End-time events resolve before the completion status. If no earlier event exists, advance to the end. Do not introduce a recurring all-person decision sweep.
- [x] Run focused and full pytest coverage using the repository venv and MySQL test database. Include the version registry and the dynamic dispatch paths in the final review.

## Task 2: Activities, decisions and interruptions

**Files:** Create `backend/simulation/domain/v3/{scheduler,rules,interruptions,perception}.py`; adapt version 2 intention, approach and travel logic through version 3 modules; implement timed approaches in `approaches.py`; modify `backend/simulation/domain/versions.py` and `backend/simulation/services.py`; cover with `backend/tests/test_v3_activities.py`.

**Interfaces:** `prepare_decisions_v3(state)` returns person-specific requests with deduplicated reasons; `evolve_moment_v3(snapshot, decisions)` returns `(state, events)` and advances until the next decision boundary or end. Activities carry ID, start, end, progress, target, status and owned scheduled event. Choice options remain validated against the frozen snapshot.

- [x] Specify concrete initial configuration: 15-minute retry from the prior attempt, one-hour rest, 20-minute eating, 10-minute ordinary downtime, and a 30-second local interaction; retain existing configured travel and attack durations. Record values in the scenario so replay does not depend on later defaults. Accrue eating and rest benefit proportionally to completed time, capped at the full activity benefit.
- [x] Add cases for multiple travel legs without extra decisions, arriving and eating, interruption during travel and rest with partial progress, an unattended reception followed by immediate reconsideration, repeated identical failure deferred to its deadline, and a relevant observation allowing earlier reconsideration. Apply the same retry deadline to companionship attempts.
- [x] Implement explicit decision reasons for initial approach, unfinished intention, failure, meaningful perceived event, urgent threshold, downtime expiry and retry. Mechanical steps continue without Jev. On interruption preserve progress, offer feasible continuation/change/response, and cancel or reschedule the old event. Preserve one paused intention and let Jev decide whether to resume.
- [x] Define perception for awake people in the same modeled space, direct participants, audible announcements in speaker locations, and sleeping people awakened by direct attack or a loud local attack/turning; ordinary passage does not interrupt. Do not leak hidden facts. Record what was perceived and why a decision is due.
- [x] Bound same-time decision cycles at 100 consecutive boundaries without time advancing; fail visibly with a scheduling error including the boundary and reasons, retaining the checkpoint. Do not advance the clock artificially or choose a fallback.

## Task 3: Same-time ordering and conflicts

**Files:** Modify `backend/simulation/domain/v3/schedule.py`, `rules.py`, `activities.py`, `interruptions.py`; cover with `backend/tests/test_v3_ordering.py`.

**Interfaces:** Resolve all due activity arrivals/completions, then world events, then perception, then freeze a single decision batch. Stable event IDs order independent same-stage events; seeded random tie-breaking applies only to genuine simultaneous competition for a limited resource and records winner and loser.

- [x] Cover arrival at the same time as turning, an attack after its configured delay, two people competing for one meal, a later arrival losing to an earlier completion, and multiple reasons producing one request. Demonstrate failures by breaking the relevant ordering and restoring it.
- [x] Recheck availability when an attempt takes effect; record success or failure for each participant. Ensure each decision sees the same post-event snapshot, and outcomes do not depend on provider response order. Persist random state and event order.
- [x] Run focused ordering tests and the full backend suite; all pass. The implementation is included in the final iteration commit.

## Task 4: Durable worker, readiness and run reset

**Files:** Modify `backend/simulation/{services,worker,replay,api,models}.py`, `backend/config/views.py`, `backend/simulation/management/commands/simulation_worker.py`; add migration if required; cover using `backend/tests/test_worker.py`, `test_replay.py`, `test_health.py`, `test_api.py` and `test_v3_worker_replay.py`.

**Interfaces:** Existing `prepare_moment`, `record_answer` and `commit_moment` retain transactional barrier semantics; v3 persists schedule and event state at committed boundaries. Health reports API/database and fresh worker heartbeat independently; start, resume and retry reject an unavailable worker with an actionable error.

- [x] Review the uncommitted readiness changes in `Z:\survival-simulator`: heartbeat model/migration and status helper, health and control endpoints, worker error handling, and frontend status changes. Port them deliberately into this branch, preserving the original checkout until their final disposition. Fix lease ownership and error classification rather than catching broad exceptions as invalid answers. Extend heartbeat capabilities from the shared version registry so an older live worker is identified before starting a new incompatible run; include this fix in the iteration PR and tidy the original checkout only after safe custody is established.
- [x] Cover worker offline versus online, heartbeat expiry, start rejection, worker restart with an open batch containing a saved answer, failed-answer retry, stop while decisions are pending, and a stale event across restart. Prove each new test fails for its reason and restore.
- [x] Identify incompatible existing runs and clear them as needed, including dependent recorded data using the application model relationships; record the count and ensure no run is active before clearing. Keep v2 mechanics that remain dependencies of v3. Replay and fork a new run without provider calls, including seeded conflict outcomes and schedule state. Fail explicitly if incompatible or inconsistent history remains.
- [x] Run focused and full backend validation. Confirm the reset was scoped to four inactive simulator runs and their dependent records (129 moments, 669 decisions, 1,771 world events and 129 checkpoints); the database and unrelated records were not reset. Keep v2 mechanics where v3 reuses them, and verify replay/fork and conflict outcomes through behavior coverage.

## Task 5: Observability and playback

**Files:** Modify `backend/simulation/api.py`, `frontend/src/types.ts`, `frontend/src/api.ts`, `frontend/src/App.tsx`, `frontend/src/components/{RunControls,PersonDetail,Timeline,HotelPlayback,HotelView}.tsx`, `frontend/src/style.css`; cover with `frontend/src/App.test.tsx` and `HotelPlayback.test.tsx` and backend API tests where needed.

**Interfaces:** Run detail exposes committed game time, worker readiness, run/decision phase, pending decision counts and reasons; playback exposes recorded event times and activity intervals including route and interruption. The UI labels pending versus committed data and never presents a predicted event as a guaranteed outcome.

- [x] Add behavioral coverage for offline worker and pending batch messages, person intention/activity/destination, and a recorded travel interval interrupted before arrival with seek, pause and floor changes. Show each added test can fail for the intended behavior, then restore.
- [x] Render the current state and a game-time timeline; animate recorded movement through doors, corridors and stairs based on timestamps. Preserve accurate occupancy and avoid fabricated movement on seeks or pauses. Display decision reasons and progress independently of game time.
- [x] Run frontend and backend validation and the production build. Verify the local UI/API/worker stack and a recorded v3 run; the browser bridge is unavailable for a separate visual inspection.

## Task 6: End-to-end evaluation and PR

**Files:** Update `README.md` for version 3, operation, readiness and playback. Update this plan as tasks complete; no committed test-result receipts.

- [x] Exercise event-driven behavior with scripted providers and bounded scenarios. Validate backend and frontend behavior, production build, Django system checks and migration consistency.
- [x] With the user's provider configuration, verify that a fresh v3 run advances through committed boundaries and pauses cleanly when requested. Treat this as a startup and progression check, not evidence of typical outcomes. Earlier exploratory runs were cleared at the user's request.
- [x] Review the whole branch against the spec and staged changes, including readiness edits and the scoped run reset. Resolve findings and commit. Ignore generated `.playwright-mcp/` outputs and exclude local artifacts or credentials.
- [ ] Push the branch and raise one PR containing the design, plan, readiness fixes and implementation. Attach the PR to this chat; describe actual validation and remaining limitations.

# Purposeful waiting and personal pressure Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Replace purposeless waits with grounded activities, show the 18:00 scenario clock, and give Jev relevant personal pressure and history without causing decisions for numeric changes.

**Architecture:** Build on the event-driven hotel engine: persist purposeful activities, person-specific concerns, deterministic pressure and historical records in the snapshot; resolve events before freezing typed Jev choices. New runs use a single current version registered with the engine and advertised by the worker. Derive UI and Jev displays from the same elapsed-time clock and expose recorded activity and progress.

**Tech Stack:** Django, MySQL, Python, Jev typed-choice API, React, TypeScript, Phaser, pytest and Vitest.

**Spec:** `.agents/specs/purposeful-waiting-and-personal-pressure.md`; roadmap `.agents/plans/people-routines-history/roadmap.md`; preserve applicable contracts in `.agents/specs/event-driven-simulation.md`.

**Execution Strategy:** `executing-plans` - the clock, activity ownership, knowledge, concern updates and frozen decision barrier share a snapshot and must be integrated in order; inline execution avoids repeated state-contract handoffs. Obtain fresh whole-branch review before updating PR #5.

## Global constraints

- Work in existing branch `fix/wait-loop` and update draft PR #5. Begin execution by checking the branch and PR head; preserve the family design and roadmap commits.
- The user authorizes clearing old test runs, including associated records, when needed. No backward compatibility for obsolete runs is required. Never reinterpret old recorded snapshots as new rules or reset unrelated database data.
- The engine generates typed, feasible choices and executes their physical outcomes. Jev selects a choice using the person's own profile, perceptions and history; no global hidden facts, forced choices or silent fallback.
- A numeric panic change is not itself a decision trigger. Relevant perceived events, urgent physical needs and meaningful wait review deadlines remain valid decision reasons. Do not create a recurring decision sweep.
- Use seeded, persisted state and deterministic elapsed-time math. Save required activity and scheduler state for worker restart, replay and fork; preserve frozen decision batches and same-time ordering. No paid calls in automated tests.
- New behavioural tests must cover real gaps, demonstrate the intended failure by breaking or exercising the unfixed behaviour, then restore it. Avoid tests that only mirror implementation. Do not commit test-result receipts.
- Multi-minute population end-to-end scenarios must be marked `integration` and excluded from the default backend suite; run them explicitly when needed.
- A newly selected intention must get a feasible approach decision before same-boundary replacement or abandonment; abandoning an established intention enters configured downtime before another goal decision, unless an event interrupts it.
- Start time is Day 1 18:00; duration is seven elapsed days. Waiting review bases are 600, 1200 and 3600 seconds for person, information and safety waits; multiply by `0.5 + patience / 10`, round to integer seconds.

## Review focus

1. A person is unseen, an information report is stale or duplicated, or a target never promised an update: no hidden state may make a choice appear or fulfil it (Tasks 2 and 4).
2. An interruption, expiry and expected arrival occur together: one decision contains all applicable reasons, and a stale owned event cannot fire after cancellation or restart (Tasks 2 and 5).
3. Panic changes over a long interval versus multiple shorter intervals: identical input and elapsed time produce identical state and no panic-only decision (Task 3).
4. Old runs are incompatible and a stale worker is active: no new snapshot is claimed by an old worker or replayed under changed rules (Tasks 1 and 5).
5. Clock midnight and the end boundary, history provenance, and playback interpolation remain correct (Tasks 1, 4 and 6).

## Task 1: Cutover and scenario clock

**Files:** `backend/simulation/domain/versions.py`, `backend/simulation/domain/v3/`, `backend/simulation/{services,replay,api,worker_status}.py`, `frontend/src/{types.ts,App.tsx,components/Timeline.tsx,components/HotelPlayback.tsx}`, new shared clock helpers as appropriate, backend and frontend version/clock tests.

**Interfaces:** New scenario configuration stores `start_time_seconds=64800`; simulation timestamps remain elapsed seconds. A shared clock formatter takes start time and elapsed time and returns day/time; API run detail and playback provide the recorded start time. The version registry selects its latest registered rules and drives worker capability reporting.

- [x] Inspect all version-specific dispatch and v1/v2 code reused by the current engine, plus replay, fork, intervention and tests. Choose the simplest clean cutover: introduce a new current snapshot version through the registry and retire old run dispatch if possible; retain only old modules still used as implementation dependencies, not compatibility promises. Do not create independent hardcoded version defaults in API, worker or frontend.
- [x] Add behavioral coverage for creation, worker dispatch and replay under the new registered version, and rejection or absence of obsolete snapshots. Demonstrate the failure before the implementation. Preserve the scenario's initial infection and seven-day duration.
- [x] Add clock tests at elapsed 0, 6 hours and seven days across run, timeline, playback and Jev context. Preserve correct duration and scheduling arithmetic, and represent pre-start history as signed elapsed times. Verify the old clock fails the new assertions.
- [x] Implement the recorded clock and consistent UI/API formatting. Verify new runs use the correct registered rules, the worker advertises them, and stale workers are reported accurately. Run focused checks and commit this coherent slice.

## Task 2: Grounded waits and activity lifecycle

**Files:** current-version `intentions.py`, `rules.py`, `schedule.py`, `scheduler.py`, `travel.py`, `interruptions.py`, `approaches.py`, new focused wait module if useful; `backend/tests/test_v3_activities.py` and new current-version wait tests.

**Interfaces:** `available_decisions(state, person_id)` offers typed options carrying kind, purpose, target/topic, place and expectation evidence. A chosen wait persists its ID, intention, original start, review deadline, recognisable condition, status and end reason; its scheduled review is owned by its activity ID.

- [x] Define a finite evidence table: reception is expected where a guest knows it is a public service point; a named companion requires a personal observation or explicit exchange that they will return to the current place; an information wait requires a recorded commitment by a known source about a matching topic. No such commitment means no information-wait option. Initial knowledge of a shared room alone is insufficient. Use structured known facts, not substring matching or hidden locations. Do not invent an update source.
- [x] Add behavior cases for offer and absence of each option, unattended reception, an unseen arrival, an observed eligible arrival, an irrelevant/duplicate report, a relevant delivered report, and a safety stay without a fabricated completion. Verify each new case fails for its intended reason before fixing.
- [x] Implement activities and configured review periods using the exact formula in the spec; preserve original wait start across continuation and start a new review interval from the continuation decision. Capture event observation, review and interruption together before the frozen batch. On condition observed offer actual follow-up choices; do not auto-ask or claim an outcome.
- [x] Prove continuation, choice to change intention, urgent need, danger, simultaneous arrival and review, cancellation, stale scheduled event and multi-leg movement preserve location and ownership. Keep retry cooldown separate from wait duration, scoped to an identical failed target/approach, and permit early retry after relevant new information. Run focused tests and commit.

## Task 3: Concerns and panic

**Files:** current-version `scenario.py`, `travel.py`, `interruptions.py`, `approaches.py`, `schedule.py`, `rules.py`; new `pressure.py` in current version; new `backend/tests/test_personal_pressure.py`.

**Interfaces:** Person stores seeded `traits.patience` and `traits.composure` in 1-10, `panic` in 0-100, active and resolved concern records with stable IDs and evidence, and persisted fixed-point accrual remainder. `advance_pressure(state, elapsed_seconds)` is deterministic and does not schedule a decision.

- [x] Seed independent uniform patience and composure values 1-10 and initial panic 0. For initial tuning configure concern severities `missing_companion=3`, `local_threat=3`, `important_information=1`; each active concern contributes severity multiplied by `(11-composure)` panic hundredths per minute. Cap combined increase at 2 panic points per minute. With no active concern, recover 1 panic point per 10 minutes. Store configuration and use integer fixed-point accumulation with signed remainder and clamping at 0 and 100. These are tunable simulation assumptions, not psychological claims.
- [x] Define observable concern lifecycle in code and tests: missing companion requires an observed absence plus an explicit expectation or request; threat requires a personally perceived threat whose explanation is not known; information concern requires a current information intention and no relevant answer in personal knowledge. Matching observations resolve or update only that person's concern; preserve evidence/source/time and deduplicate by kind and subject. Resolve information concern on a relevant received answer, including an explicitly unhelpful answer as a known answer while retaining any unresolved need to find better information. Do not resolve via hidden global truth.
- [x] Cover long versus partitioned accrual, composure differences, clamping, recovery, deduplication, source-specific resolution, meaningful event versus unseen event, and no decision solely from pressure. Show each intended failing behavior and restore. Keep pressure updates independent of arbitrary intermediate event count and accurately handle changes at boundaries.
- [x] Wire pressure into elapsed advancement and relevant event handling before decision freeze, with explicit events or history for causes and resolutions. No automatic movement or Jev call for a panic change. Run focused and scheduler tests, then commit.

## Task 4: History and Jev context

**Files:** current-version `perception.py`, `scenario.py`, `rules.py`, `approaches.py`, `interruptions.py`; `backend/simulation/{services,jev,api}.py`; new `backend/tests/test_decision_context.py`.

**Interfaces:** History entries include stable ID, elapsed time or interval, kind, participants, known location, outcome, provenance (`generated_background` or `simulation`) and supporting event IDs. Decision context contains clock, person profile (including age, optional gender, traits, needs, health, panic), relevant directional relationships, current intention/activity, wait and concern context, personal knowledge, and relevant history and attempts.

- [x] Inventory existing `person.history`, event payloads and Jev's `state` and `criteria` serialization. Define a deterministic projection for existing event records rather than claiming unobserved activity as personal history; preserve original records required by existing perception. Do not generate pre-start shifts or breaks in this stage. Unknown last break is explicitly unknown.
- [x] Select all active concerns and all decision reasons, then up to 20 most recent relevant history entries and up to 20 attempt summaries, ordered by event time and stable ID; relevance means current intention or wait, actor/target involved in offered choices, or a decision-triggering event. Record selected IDs and provenance in the frozen request. Keep the existing byte limit and fail visibly if mandatory context and options cannot fit, rather than drop a reason or active concern. Apply a deterministic budget to optional history and report truncation.
- [x] Add meaningful tests for age and directional trust in the actual Jev request, current wait and panic, source and provenance, absent hidden facts, unknown background, relevant old history selection and context-limit failure. Prove failures before implementing. Ensure no knowledge leaks through choice generation, summaries or labels.
- [x] Persist history at the relevant activity/observation transitions without double-recording on retry. Expose provenance and source in person history for operator inspection. Validate the typed choice response against the frozen offered IDs. Run focused tests and commit.

## Task 5: Durability and live cutover

**Files:** `backend/simulation/{services,worker,replay,api}.py`, worker command and status helper as needed; `backend/tests/test_worker.py`, `test_replay.py`, current-version worker/replay tests.

- [x] Cover open-batch restart with saved sibling answers, wait interruption and stale review after restart, same-time observed arrival and review, seeded pressure and schedule state through replay/fork, and pause/stop while Jev calls are pending. Prove tests fail when the relevant behavior is broken, then restore.
- [x] Before clearing, inspect all simulator run statuses and stop or pause processing at a safe boundary. Stop the old worker before starting the replacement. Delete disposable runs and their dependent records via application model relationships only; report counts in the PR or chat, never a committed receipt. If protected fork relationships require ordering, delete children first. Do not delete other DB data.
- [x] Apply any migration, start exactly one API and one worker from the same current checkout, verify health and dynamic version capabilities, and verify a newly created run uses the current registry version. Confirm old versions cannot be silently processed. Do not start a second frontend or worker alongside the existing one.
- [x] Run focused durability tests and commit. Preserve an explicit failure for inconsistent recorded history; do not call Jev during replay.

## Task 6: Viewer, diagnostics and evaluation

**Files:** `backend/simulation/api.py`, `frontend/src/{types.ts,api.ts,App.tsx,style.css}`, `frontend/src/components/{PersonDetail,Timeline,HotelPlayback,RunControls}.tsx`, API and frontend behavioral tests, `README.md`.

- [x] Show scenario clock and elapsed duration, waiting purpose/start/elapsed/review/outcome, pressure traits and active concern causes, and personal history with provenance. Do not present a scheduled expectation as a guaranteed event. Replay and seek use recorded data, including waits that end between sparse checkpoints.
- [x] Expose existing pending/answered batch counts and add an inexpensive window of the last 20 committed boundaries with wall-time and game-time progress, decisions per boundary, and person/time/reason for repeated short waits. Record actual timestamps in durable storage if needed; no wall clock feeds simulation or replay. Distinguish an open batch from a committed boundary. Define first/empty samples and avoid expensive full-history queries.
- [x] Add behavior tests for clock rollover, recorded wait and history display, source visibility, pending batch and repeated short waits, and seeking across a wait interruption. Prove intended failures and restore. Run backend focused tests, `npm test -- --run`, `npm run build`, and Django checks. Preserve accurate recorded movement.
- [x] Run a bounded scripted 100-person scenario covering no-news wait, perceived arrival, safety stay and interruption, with a provider-free replay. With existing provider configuration, run an exploratory sample long enough to cross the old 15-minute failure point, stop at a safe boundary, and inspect several people, decision counts, repeated choices, wall and game-time progress. Report if a particular scenario did not arise and do not generalize from one run.
- [x] Review the complete branch against the spec, plan and actual diff; resolve material findings. Update README, roadmap and PR #5 description; commit, push and verify the PR head and status. Leave the app with one aligned API/worker/frontend instance available for the user.

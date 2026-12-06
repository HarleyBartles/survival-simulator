# Hotel Outbreak First Version Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Build an inspectable seven-day hotel outbreak simulation with 100 individual people, Jev decisions, recorded history and a usable local UI.

**Architecture:** A Django API and separate Django management-command worker share a MySQL database. A framework-independent Python simulation package owns state transitions; an adapter invokes Jev. The worker persists decision barriers and checkpoints, and a React client polls the API.

**Tech Stack:** Python, Django, Django REST Framework, MySQL in Docker, React and TypeScript, Vite, pytest and pytest-django.

**Spec:** `.agents/specs/hotel-outbreak-simulation.md` (read it before execution).

**Execution Strategy:** `executing-plans` - the sequential tasks share a state model, run lifecycle and decision barrier; continuity reduces repeated reconstruction. Request a fresh whole-branch review after implementation.

## Global Constraints

- Seven simulated days; 80 guests, 20 staff, one initially bitten guest with a companion.
- Five-minute routine steps, shorter event moments, 4-30 hour bite-to-turn delay.
- Deterministic physical rules and Jev person decisions; no silent fallback on invalid or failed decisions.
- Decisions in a moment share a frozen starting view; commit the moment only once all required decisions are valid.
- Messages and observations respect perception and communication boundaries. No organised rescue arrives.
- Preserve initial setup, random state, inputs, decisions, events, intervention and checkpoints for replay and comparison.
- The UI is functional and inspectable; the region outside the hotel is represented by changing conditions.
- Demonstrate each new behavioural test can fail by breaking its covered behaviour, running the test and restoring the implementation. Do not commit test results.
- Before editing, use the default branch and fast-forward it to its remote where possible; the repository was empty at planning time. Preserve existing work.

## Review Focus

- Hidden infection and inaccessible rooms must never leak into a person's Jev context (Task 3 and Task 5).
- Simultaneous decisions and failed retries must not partially apply or duplicate a moment (Tasks 4 and 6).
- Replay must reuse recorded decisions and random state up to the fork, including after a restart (Tasks 4 and 7).
- Doors, attack timing and escape must allow a companion to react without guaranteeing an outbreak (Task 3).
- A powered-off or unreachable speaker must not deliver an announcement (Task 7).

## File boundaries and shared contracts

- `backend/config/`: Django settings, URLs and startup; `backend/manage.py` entry point.
- `backend/simulation/domain/`: serializable state, scenario generator, perception, actions, rules and scheduler. It must not import Django or the Jev client.
- `backend/simulation/models.py`, `services.py`, `api.py`: persistence, transactional lifecycle and HTTP interfaces.
- `backend/simulation/jev.py`: provider request/response translation and bounded retries.
- `backend/simulation/management/commands/simulation_worker.py`: single worker loop.
- `backend/tests/`: domain, persistence, provider and API behavioural tests.
- `frontend/src/`: React pages, typed API client and UI components; `frontend/src/*.test.tsx` for user-facing behaviour.
- `compose.yaml`, `.env.example`, `README.md`: MySQL startup, configuration and local operating instructions.

Shared interfaces, defined in Task 2: `WorldState` is a versioned JSON-serializable snapshot; `DecisionRequest` has `id`, `person_id`, `moment`, `context` and unique offered `options` (`id`, `label`); `DecisionAnswer` has `request_id`, selected `option_id` and optional provider evidence. `Event` has stable `id`, `moment`, `kind`, actors, location and structured data. Domain functions return new state and ordered events without database writes. All timestamps are integer simulation seconds. Use integer values and scenario configuration for physical calculations. Persist deterministic random generator state with each checkpoint.

## Task 1: Running application foundation

**Files:** Create `compose.yaml`, `.env.example`, `.gitignore`, `README.md`, `backend/pyproject.toml`, `backend/manage.py`, `backend/config/{settings,urls}.py`, `backend/simulation/apps.py`, `frontend/package.json`, `frontend/tsconfig.json`, `frontend/vite.config.ts`, `frontend/index.html`, `frontend/src/{main,App}.tsx` and `backend/tests/test_health.py`.

**Consumes:** Approved spec and global constraints. **Produces:** A Django API at `/api/health/`, React application, configured MySQL service and documented local commands.

- [x] Initialise Django, DRF, pytest-django, React/Vite and TypeScript; pin compatible dependency versions and commit lockfiles. Use environment variables for database configuration and provider credentials; never commit credentials. Compose starts MySQL with a persistent named volume and health check. Bind development services locally.
- [x] Add a health endpoint that checks database connectivity and returns 200 only when the database is reachable. Document setup, migrations, worker, UI and shutdown commands in README.
- [x] Add a behavioural health test: with a reachable test database the endpoint returns 200; simulate a database connection failure and assert a non-success response. Run `cd backend; python -m pytest tests/test_health.py -q`; prove the negative case fails when the endpoint incorrectly ignores the database failure, then restore it.
- [x] Run `docker compose up -d`, `cd backend; python manage.py migrate`, `python -m pytest tests/test_health.py -q`, and `cd ../frontend; npm run build`. Commit the resulting foundation.

## Task 2: World and population generation

**Files:** Create `backend/simulation/domain/{types,scenario,randomness}.py`, `backend/tests/test_scenario.py`.

**Consumes:** Task 1. **Produces:** `generate_scenario(seed: int) -> WorldState`, and the shared contracts above.

- [x] Define versioned state containing locations and directed connections, doors and access, resources, people, knowledge, relationships, current activities, scheduled events, simulated time and random state. Define units and defaults in `scenario.py`; keep them in saved scenario configuration.
- [x] Generate 80 guests and the 20 exact staff roles from the spec; create coherent households, individual bedrooms, accessible public and staff areas, stairs, exits, car park and road. Give each person a role, traits, needs, knowledge and location. Place one bitten guest and a cared-for companion in a shared bedroom; schedule their turning independently of their later movement. Generate repeatably from the seed.
- [x] Cover exact population and staff counts, coherent bidirectional relationships and bedroom assignments, single initial infection, valid location graph and seed repeatability. Demonstrate failure by breaking a population or relationship invariant. Run `cd backend; python -m pytest tests/test_scenario.py -q`; commit.

## Task 3: Physical rules, perception and encounters

**Files:** Create `backend/simulation/domain/{perception,actions,rules}.py`, `backend/tests/test_world_rules.py`.

**Consumes:** Task 2 `WorldState`, `Event`. **Produces:** `perceive(state, person_id) -> dict`, `available_actions(state, person_id) -> list`, `resolve_actions(state, answers, rng) -> (WorldState, list[Event])`, and `advance_world(state, until, rng) -> (WorldState, list[Event])`.

- [x] Implement connected movement, action durations, locked doors including inside opening, barricades, supplies, needs, power, sound/light propagation, infection, turning, zombie movement and attacks. Encounters schedule shorter moments so witnesses may react between turning and subsequent attacks. Schedule zombie inactivity and outside storm, communications, road and escape conditions in scenario configuration. Return from outside areas is possible until the boundary is crossed.
- [x] Implement structured observations and messages, source-attributed beliefs, relationship changes and actions from the spec. Only expose visible facts and heard messages in `perceive`; private infection timers and unseen rooms stay hidden. Actual conditions may prevent an offered action from succeeding. People can infer and share hypotheses about sound and light without receiving the rule as fact.
- [x] Resolve concurrent actions using start positions and durations, with a saved random draw for ties. Add examples covering a companion fleeing after a turn, a closed room containing an outbreak, a locked door opening from inside, two people competing at a door, sound attenuated by a door, and escape/return. Assert both the outcome and the event path where relevant. Break each covered behaviour and confirm its test fails before restoring it.
- [x] Run `cd backend; python -m pytest tests/test_world_rules.py -q`; commit.

## Task 4: Durable run and barrier

**Files:** Create `backend/simulation/models.py`, migrations, `backend/simulation/services.py`, `backend/tests/test_run_lifecycle.py`.

**Consumes:** Tasks 2-3 domain contracts. **Produces:** `create_run(seed) -> run_id`, `prepare_moment(run_id)`, `record_answer(run_id, answer)`, `commit_moment(run_id)`, `pause_run(run_id)`, `resume_run(run_id)` and `stop_run(run_id)`.

- [x] Persist initial configuration, checkpoint and RNG state, ordered events, frozen requests, answers, intervention records and lifecycle. Use run statuses `ready`, `running`, `paused`, `decision_failed`, `completed`, `stopped`; retain error details. Add unique run/moment/request and run/event sequence constraints.
- [x] Freeze one snapshot and its decision requests before dispatch. Save answers individually and idempotently. Lock the run row in a database transaction and commit a moment exactly once only when every required answer is valid; atomically append events and save next checkpoint and random state. Pause and stop take effect at a moment boundary. Recover pending work from saved state after worker restart.
- [x] Cover partial answers across restart, duplicate answer submission, failed or missing answer preventing state advancement, concurrent commit attempts and pause at a boundary using real MySQL. Demonstrate each test's sensitivity by breaking the relevant guard. Run `cd backend; python -m pytest tests/test_run_lifecycle.py -q`; commit.

## Task 5: Jev decision adapter

**Files:** Create `backend/simulation/jev.py`, `backend/tests/test_jev.py`; update `.env.example` and README.

**Consumes:** Task 2 `DecisionRequest`, `DecisionAnswer`. **Produces:** `JevClient.decide(request: DecisionRequest) -> DecisionAnswer`, with typed transient and permanent errors.

- [x] Inspect installed Sheg provider implementation and current TypeSafe and OpenRouter documentation; implement authenticated JSON POST for both configured routes using the same typed choice contract. Configure endpoint, model, credential, timeout and at most three attempts. Retry transport failures, 429 and transient 5xx with bounded backoff; do not retry authentication errors or malformed answers. Never log credentials.
- [x] Send only the person's permitted context and offered actions. Validate that the returned choice matches an offered ID and preserve raw response, model, usage, attempts and error details as available. Avoid claiming provider outputs are deterministic.
- [x] Mock HTTP at the boundary to cover a valid choice, unknown option, malformed response, timeout followed by success, exhausted transient retries and 401 with no retry. Prove the unknown-option and privacy checks can fail when validation is removed. Run `cd backend; python -m pytest tests/test_jev.py -q`; commit.

## Task 6: Scheduler and worker

**Files:** Create `backend/simulation/domain/scheduler.py`, `backend/simulation/management/commands/simulation_worker.py`, `backend/tests/test_worker.py`.

**Consumes:** Tasks 3-5. **Produces:** `prepare_decisions(state) -> list[DecisionRequest]`; management command `python manage.py simulation_worker`.

- [x] Schedule a new decision on activity completion, material situation change or relevant incoming information; use five-minute routine boundaries and exact scheduled encounter times. Construct all requests for a moment from the same snapshot. Encode routine actions and durations so a hands-off run can progress; apply seven-day and no-remaining-actor termination rules.
- [x] The worker claims one runnable run using a MySQL row lock and lease, processes its frozen requests with bounded provider concurrency, saves each answer, then commits the barrier. On exhausted or invalid decisions set `decision_failed` with error details; retry resumes only failed requests, stop terminates. Expired leases permit restart without duplicate event application. Do not hold a database transaction open across a network call.
- [x] Test two people deciding from the same snapshot even when one response is delayed, retry preserving successful sibling responses, restart after an answer and before commit, pause and stop, and early/end-of-seven-day termination. Use a scripted fake Jev client and a real test database. Break the barrier or reuse guard to demonstrate failures. Run `cd backend; python -m pytest tests/test_worker.py -q`; commit.

## Task 7: Intervention and replay

**Files:** Create `backend/simulation/replay.py`, `backend/tests/test_replay.py`; modify `backend/simulation/services.py` and domain rules.

**Consumes:** Tasks 3-6. **Produces:** `announce(run_id, message)` on a paused run and `fork_run(run_id, moment) -> run_id`.

- [x] At a paused moment, validate a structured announcement and record sender, message, time and recipients determined by working speakers and power. Deliver as information, schedule recipients' decisions, and do not force compliance. Reject intervention if the announcement system cannot operate.
- [x] Fork from a saved checkpoint and replay recorded events/decisions and RNG to the chosen committed boundary without calling Jev, preserving the parent run. Save an independent child checkpoint and lineage; subsequent decisions use Jev. Restrict forks to committed moment boundaries and surface unsupported snapshot versions clearly.
- [x] Test no delivery without power or to unreachable locations, separate responses by recipients, identical reconstructed state and event history at fork, no Jev calls during replay, and independent divergence after an intervention. Prove replay detects a missing recorded input and the powered-off test fails if delivery ignores power. Run `cd backend; python -m pytest tests/test_replay.py -q`; commit.

## Task 8: API and UI

**Files:** Create `backend/simulation/api.py`, `backend/tests/test_api.py`, `frontend/src/{api,types}.ts`, `frontend/src/components/{RunControls,HotelView,Timeline,PersonDetail}.tsx`, and `frontend/src/App.test.tsx`; modify Django URLs and React entry.

**Consumes:** Tasks 4, 6 and 7. **Produces:** Pollable API and usable local interface.

- [x] Implement `POST /api/runs` (seed), `GET /api/runs/{id}` (status, time, summary, error), `GET /api/runs/{id}/locations`, `/people/{person_id}`, `/events` (cursor), `POST /api/runs/{id}/{start|pause|resume|retry|stop}`, `POST /api/runs/{id}/announcements`, and `POST /api/runs/{id}/fork` (committed moment). Validate legal lifecycle transitions; return actionable 4xx responses and never expose provider credentials.
- [x] Implement creation, start, polling, pause/resume/stop, error and retry controls, location and occupant view, paginated timeline, person details, announcement form, fork control and final statuses. Show loading, empty and error states. Keep the display simple and usable without graphics.
- [x] Test API state transitions and invalid requests; use frontend component tests with mocked API to exercise creating a run, inspecting a person, paused failure/retry and announcement rejection. Prove tests fail when the exercised behaviour is broken. Run `cd backend; python -m pytest tests/test_api.py -q`, `cd ../frontend; npm test -- --run`, and `npm run build`; commit.

## Task 9: End-to-end acceptance and operations

**Files:** Modify `README.md`, `.env.example`; create `backend/tests/test_end_to_end.py`.

**Consumes:** Tasks 1-8. **Produces:** Repeatable local setup and evidence the complete slice works.

- [x] Add an end-to-end test with a scripted decision provider and real MySQL: generate 100 people, start and advance through a turning and encounter, pause, broadcast, resume, fork, and reach a terminal state. Assert the event trail and recipient knowledge, no duplicate commits, and replay without provider calls. Break one observable transition to demonstrate the test fails, then restore it.
- [x] Document setup and exact commands, Jev route/credential configuration, worker lifecycle, run controls, retry, replay, costs and limitations. Verify migrations on a fresh database; run the focused backend tests, frontend tests and build. If credentials are available, perform a small live Jev smoke run and report model, status and usage; otherwise explicitly report that live integration remains unverified. Do not put results in the repository.
- [x] Review the complete branch against the spec, correct findings and commit. The repository's pre-commit hook, when installed, runs its full gate; do not bypass it.

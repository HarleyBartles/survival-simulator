# Child Agency and Guardian-Led Travel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `subagent-driven-development` (recommended) or `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let children respond according to age when a present guardian proposes travel, let the guardian reconsider after hesitation or refusal, and move willing family members together through recorded routes.

**Architecture:** Move the current versioned domain to v8 and keep the family protocol in that versioned domain while reusing existing timed-travel mechanics for physical route edges. Add durable proposal and group-journey state, typed child responses, and a guardian review boundary; make group movement share one route and the slowest member's edge timing. Record each response, decision and interruption so snapshots and replay preserve the same outcome.

**Tech Stack:** Python 3.12, Django, MySQL, pytest, React and TypeScript. Current simulation version is 7; this iteration advances it to version 8 without an old-snapshot reader.

**Spec:** `.agents/specs/families-children-and-identity.md`, increment 2 (Child agency and shared journeys).

**Execution Strategy:** `executing-plans` because family decisions, timed travel and replay are one tightly coupled state transition. Keep the whole change in one PR and request a fresh exact-head subagent review.

## Global Constraints

- Keep 100 people, stable person IDs, 80 guests, 20 adult staff, 40 assigned guest rooms and 15 children across the three established age bands.
- Preserve owner-directed relationships, guardian responsibility, stored generated identities and histories, and the version-7 direct Choice and relationship-weight behavior.
- New runs use one current snapshot/context version. Do not migrate or read old snapshots; clear incompatible disposable local runs after version 8 is ready.
- Jev selects only from typed engine-generated choices. The engine owns eligibility, travel, timing, danger, care status and outcomes.
- Children ages 0-6 do not make an independent travel decision. Children ages 7-12 and teenagers choose from the age-appropriate protocol in the spec. Teenagers retain the ability to decline and make their own subsequent choices.
- Do not implement temporary-care offers or reunification (stage 5c), guest room permissions (stage 5d), staff duties or internal communications (stage 6).
- Keep slow integration tests outside the regular backend test path.

## Review Focus

- A guardian's ordinary travel choice starts moving before present dependent children can respond. Add an actual-resolution test proving movement is held until the family protocol resolves.
- A refusing child is silently moved, loses guardian responsibility, or is given a hidden-location disclosure. Assert location and care state are unchanged until an explicit later decision, and assert only observed destination information enters context.
- Group members diverge across route edges or move faster than the slowest member. Assert one route, equal edge start/end boundaries and correct positions at intermediate boundaries.
- An interrupted journey leaves stale group membership, scheduled events or child travel after the guardian stops. Assert cancellation/replay state and emitted event data agree.
- The group protocol changes simulation RNG outcomes or depends on dictionary iteration order. Assert identical snapshots/events for replayed answers and shuffled input ordering.

---

## Task 1: Model family travel proposals and age-specific responses

**Files:**
- Create: `backend/simulation/domain/v7/family_travel.py` (renamed to v8 in Task 5)
- Test: `backend/tests/test_v7_family_travel.py` (renamed to v8 in Task 5)
- Modify: `backend/tests/test_v7_scenario.py` (renamed to v8 in Task 5)

**Interfaces:**
- `present_dependents(state, guardian_id)` returns the guardian's living, unescaped dependent children who share the guardian's current location and can perceive the request, in stable ID order.
- `begin_family_travel_request(state, guardian_id, destination, selected_approach)` creates a stored request with a stable ID, guardian, destination, selected approach, present participants, and response status. It must not move anyone.
- `child_travel_options(person, request)` returns legal typed option IDs by age band. Ages 0-6 have no Jev response; ages 7-12 can follow, ask the guardian to reconsider, or refuse; teenagers can follow, propose an alternate destination from the engine-generated feasible set, hesitate, refuse, or decline the proposal and retain independent agency.

- [ ] Add seeded tests for the request participant set: include present dependents; exclude absent, dead, escaped, unrelated and non-dependent children.
- [ ] Add option-contract tests for ages 0-6, 7-12 and 13-17, including that demographic fields other than age do not change eligibility.
- [ ] Add tests proving request creation preserves every participant's location, guardian links, intention and RNG state.
- [ ] Run the new tests and confirm failures identify the missing proposal/response behavior.
- [ ] Implement the serializable request schema and deterministic option builder. Store pending requests in the snapshot, not in process memory; include the guardian's selected destination and proposal only when that fact is available to the child.
- [ ] Run the focused family travel tests and inspect the serialized request for stable ordering and replay-safe values.

## Task 2: Add child decisions and guardian reconsideration to v8

**Files:**
- Create: `backend/simulation/domain/v7/intentions.py`
- Modify: `backend/simulation/domain/versions.py`
- Modify: `backend/simulation/domain/v7/scheduler.py`
- Modify: `backend/simulation/domain/v7/perception.py`
- Modify: `backend/simulation/domain/v7/person_state.py`
- Test: `backend/tests/test_v7_person_state.py`
- Test: `backend/tests/test_v7_family_travel.py`

**Interfaces:**
- `available_decisions_v8(state, person_id)` retains current v7 choices and adds only the family response or guardian review choices due to that person's recorded request state.
- `prepare_decisions_v8(state)` emits the existing direct Choice packet with age-specific family options and a clear decision reason; it must not disclose the true locations or intentions of absent people.
- The versioned semantics identifier advances with simulation version 8 and describes each family travel response, its effect and its limits.

- [ ] Add tests that a child receives a decision only for a current, perceivable request and that one child cannot respond to another guardian's proposal.
- [ ] Add tests that the guardian receives no follow-up until every invited child has responded or has been automatically included, then receives a review after hesitation, negotiation or refusal with the actual responses and no hidden facts.
- [ ] Define negotiation as selecting one alternate destination from the teen's legal, known locations already offered by the engine; if accepted by the guardian and feasible for all willing members, the group request changes destination. A decline does not erase the teen's independent next decision.
- [ ] Define guardian review choices as `proceed_with_willing_members`, `stay_with_dependents` and, when proposed, `accept_alternate_destination`. Proceeding without an unwilling dependent records the explicit choice and leaves that child at the origin; it never changes guardian responsibility. Staying cancels this request and returns the guardian to ordinary intention choices.
- [ ] Add tests for staleness: a cancelled request, changed guardian location, child death/turning, or newly immediate danger invalidates the old response options.
- [ ] Make the new tests fail against the current v7 registry and decision scheduler.
- [ ] Implement the v8 decision wrapper and versioned context meanings while preserving all current v7 person-state fields and normalized scales.
- [ ] Run focused person-state and family decision tests; verify requests remain compact and all options are engine-generated.

## Task 3: Resolve family choices and execute a shared timed journey

**Files:**
- Modify: `backend/simulation/domain/v7/family_travel.py`
- Modify: `backend/simulation/domain/v7/simulation.py`
- Modify: `backend/simulation/domain/v4/rules.py`
- Modify: `backend/simulation/domain/v4/travel.py`
- Test: `backend/tests/test_v7_family_travel.py`
- Test: `backend/tests/test_timed_travel.py`

**Interfaces:**
- `resolve_family_travel_answers(snapshot, answers)` validates each selected option against the frozen family choices and returns updated state plus deterministic events.
- `start_group_journey(state, request_id, willing_member_ids)` verifies current permission, shared origin, every route edge and participant health before starting movement. It stores one group journey and one route; each participant's travel activity references the group ID and shares each edge's start and completion time.
- A failed or interrupted group journey ends or splits only through a recorded engine outcome. No participant is teleported, forced through a blocked edge, or left with an active stale journey.

- [ ] Add a behavior test proving a selected guardian travel approach creates pending child responses instead of immediately starting guardian movement.
- [ ] Add tests that ages 0-6 travel with a willing guardian automatically unless immediate danger or physical state makes travel impossible; in that case the engine records the interruption and does not move them silently.
- [ ] Add tests that a refusal leaves the child at the current location and care links intact until the guardian chooses a follow-up, and that a teenager can refuse and then make an independent feasible choice.
- [ ] Add multi-edge route tests asserting shared path, slowest-member pace, intermediate corridor/stair occupancy, and arrival for exactly the willing participants.
- [ ] Add interruption tests for a blocked door, new danger, injury and a member becoming unable to travel. Confirm events identify the affected members and request/group outcome.
- [ ] Demonstrate at least one new behavior test fails when the family request interception is bypassed, for the expected immediate-movement reason.
- [ ] Implement the resolver integration with an explicit v7 extension seam so the v4 timed-travel engine remains generic; avoid duplicating the full v4 resolver.
- [ ] Run focused family, timed-travel and legacy v4 behavior tests. Confirm the group state advances through normal scheduled boundaries and survives snapshot serialization.

## Task 4: Preserve replay and expose group events

**Files:**
- Modify: `backend/simulation/domain/v7/family_travel.py`
- Modify: `backend/simulation/domain/v7/simulation.py`
- Modify: `backend/simulation/api.py`
- Modify: `frontend/src/types.ts`
- Modify: `frontend/src/components/Timeline.tsx`
- Test: `backend/tests/test_v2_worker_replay.py`
- Test: `backend/tests/test_api.py`
- Test: `frontend/src/App.test.tsx`

**Interfaces:**
- Family protocol events include stable `request_id` or `journey_id`, actor IDs, destination, response, time, and outcome; they contain no unobserved world facts.
- Playback API returns these persisted events as recorded. The timeline labels the group proposal, responses, guardian decision, travel start, interruption and arrival without synthesizing state.

- [ ] Add replay tests that reapplying recorded decisions reproduces family request state, child responses, travel activities, events and final locations without Jev calls.
- [ ] Add an API test that group event details come from the selected run's persisted event stream and do not resolve unrelated participant state.
- [ ] Add a UI test that family travel events identify who agreed and who stayed, while retaining individual map dots and positions.
- [ ] Implement event serialization and the minimal timeline labels; keep the Phaser map rendering and interpolation unchanged unless the event contract requires a data-shape fix.
- [ ] Run focused backend and frontend tests and `npm run build`.

## Task 5: Align v8, clean disposable data, verify and publish

**Files:**
- Rename: `backend/simulation/domain/v7/` to `backend/simulation/domain/v8/`
- Rename: `backend/tests/test_v7_person_state.py` to `backend/tests/test_v8_person_state.py`
- Rename: `backend/tests/test_v7_scenario.py` to `backend/tests/test_v8_scenario.py`
- Rename: `backend/tests/test_v7_family_travel.py` to `backend/tests/test_v8_family_travel.py`
- Modify: `backend/simulation/domain/v7/__init__.py`
- Modify: `backend/simulation/domain/versions.py`
- Modify: `backend/simulation/worker.py`
- Modify: `backend/simulation/jev.py`
- Modify: `backend/tests/test_versioned_rules.py`
- Modify: `README.md`
- Modify: `.agents/specs/families-children-and-identity.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Create: `docs/decisions/0006-age-aware-child-agency-and-guardian-travel.md`

**Interfaces:**
- New run creation, worker start, replay, API playback and Jev validation agree on snapshot version 8 and its context semantics.
- A scripted API/worker smoke run exercises a guardian request, one child agreement and one refusal/reconsideration path; no paid Jev calls are required.

- [ ] Add a negative version test proving a v7 snapshot is rejected before provider transport and a v8 run reports one matching version to API and worker.
- [ ] Rename the current version directory and version-specific tests to v8, then update registry, worker, API and Jev contract imports together; search for stale live v7-only imports.
- [ ] Run the test proving the slow population integration test is absent from the ordinary full test path; do not run it unless a concrete failure hypothesis requires it.
- [ ] Update ADR/spec/roadmap/README for the settled increment, including the child response choices, shared-route pace, danger interruption and explicit stage 5c boundary.
- [ ] Clear incompatible local test runs after v8 guards and generator are ready, as authorized. Start one scripted v8 API/worker run and stop it cleanly; inspect the persisted request, responses, group journey and replay state.
- [ ] Run `python manage.py check`, focused backend tests, the regular backend suite (`pytest` under `backend/pytest.ini`, whose default excludes `integration`), `npm test -- --run`, `npm run build` and `git diff --check`. Run `pytest -m integration` only if a concrete failure hypothesis needs the slow integration test.
- [ ] Review the whole diff against the family spec; commit and push the plan plus implementation together in the iteration PR; attach the PR to this chat and obtain a fresh exact-head subagent review.
- [ ] Merge only after fresh review finds no actionable issue and available checks are green; fast-forward main and start one aligned local API/worker/frontend instance.

## Scope exits

- A refusal is not a permanent ban on a shared room or future group movement; it applies to this proposal and the child keeps their own agency.
- A guest's assigned room remains their normal room; invitations, staff room access and temporary refuge stay in stage 5d.
- Temporary caregivers, last-known-location search and reunion behavior stay in stage 5c.
- Multi-adult coordination, hotel duty hierarchy and staff internal communications stay in stage 6.

# Reception, Guest Requests and Manager Delegation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a staffed reception post, one grounded guest service request, and manager-delegated housekeeping work with explicit worker choice and replayable outcomes.

**Architecture:** Fork the current v13 rules into snapshot v14. Keep the existing department work list and room-cleaning mechanics, adding a versioned request lifecycle that links guest request, receptionist delivery, manager decision, task offer, worker response and physical outcome. The department channel is the only reliable remote staff channel in this increment; face-to-face forwarding and guest replies require co-presence.

**Tech Stack:** Django, Python, MySQL, React, Phaser, Jev Choice, pytest.

**Spec:** `.agents/specs/staff-duties-and-tasks.md`, sections `Shared task model`, `Work information and manager`, `Reception and requests`, `Stage 6d scope and readiness`, `Conversation and repeated information`, and `Decision-to-outcome trace`; ADR-0002, ADR-0010 and ADR-0012.

**Execution Strategy:** `executing-plans` - request delivery, task ownership, shared-boundary resolution, versioning and replay are coupled at the same decision boundary; inline execution keeps their contracts aligned.

## Global Constraints

- Snapshot v14 is the only current ruleset. Clear disposable old runs before exercising the new version; do not build migration/back-compat behavior for snapshots.
- Engine code generates feasible typed options and resolves travel, post/task lifecycle, access and completion. Jev chooses among those options using the person's own profile, knowledge, needs and perceived danger.
- The known road closure stays a sourced starting report. A guest receives it only through the existing inquiry and response path; no update is invented.
- A room-cleaning request is visible to the receptionist only after in-person delivery. The manager learns it only after the receptionist forwards it face-to-face. An undelivered report cannot create a manager task.
- The initial manager roster contains staff IDs, names and roles, not current location, needs, intentions or hidden availability. An assigned task is an offer; only worker acceptance sets `owner_id`.
- Model the reception station as a task with `type='reception_post'`, `department='reception'`, `location_id='reception'`, `status='available'`, and no owner at run start. A receptionist can claim it only while at reception. One receptionist owns it at a time. Choosing another feasible activity releases the post to the pool with an event so another receptionist can claim it; the post is not silently kept while its owner leaves.
- Request actions require an eligible guest aged 13 or older, a known assigned room, actual co-presence at reception and an on-duty receptionist. Younger children rely on an adult/guardian request under their existing agency rules.
- Guest orientation records that room cleaning can be requested at reception, with its source and time. A pending front-desk request expires after the existing four-hour `TASK_REVIEW_DELAY_SECONDS` interval if no manager response or offer is recorded.
- Limit the request type to `room_cleaning` for the guest's assigned room. Deduplicate pending requests and open cleaning tasks for that room. One manager-created offer may be pending at a time.
- If any cleaning occurrence already exists for the requested room, the manager may link the request to it; if it is not yet due, explicitly expedite that same task and record the due-time change rather than creating duplicate work. Otherwise create exactly one task sourced to the request.
- Keep request, task, conversation, observation and decision visibility person-scoped. The shared staff work list exposes only recorded task details to staff; it does not grant global guest knowledge.
- Do not add hierarchy, shift rotation, internal-channel failure, new hotel roles, illness progression or broader social-memory mechanics. Do not add a long scenario to the default test suite.
- Use ADR-0010 for task ownership and assignment semantics; no new ADR is expected unless execution discovers a genuinely durable architecture choice outside that decision.

## Review Focus

1. A guest request must not reach reception or the manager when the named recipient is absent or the interaction is not delivered; test absent receptionist and absent manager.
2. Duplicate pending requests or an existing room task must not produce duplicate tasks/offers; prove the task count and causal source from the actual path.
3. Assignment must not grant task ownership before acceptance; decline/defer must preserve the task and request source while releasing or rescheduling the offer.
4. The manager sees only a request delivered by reception, and the requester learns a result only through an observed or delivered response; test the undelivered and unobserved cases.
5. Existing v13 room cleaning, sourced road inquiry, family knowledge and replay remain intact under v14; run focused parity and version-contract coverage.

---

### Task 1: Fork v13 as the sole current v14 ruleset

**Files:**
- Create: `backend/simulation/domain/v14/__init__.py`
- Create: `backend/simulation/domain/v14/intentions.py`
- Create: `backend/simulation/domain/v14/offerings.py`
- Create: `backend/simulation/domain/v14/perception.py`
- Create: `backend/simulation/domain/v14/person_state.py`
- Create: `backend/simulation/domain/v14/relationships.py`
- Create: `backend/simulation/domain/v14/scenario.py`
- Create: `backend/simulation/domain/v14/scheduler.py`
- Create: `backend/simulation/domain/v14/simulation.py`
- Create: `backend/simulation/domain/v14/tasks.py`
- Create: `backend/simulation/domain/v14/work_delta.py`
- Modify: `backend/simulation/domain/versions.py`
- Modify: current-version contract tests in `backend/tests/test_6c_staff_tasks.py`, `backend/tests/test_api.py` and `backend/tests/test_versioned_rules.py` only where they assert the registered current version
- Test: create `backend/tests/test_6d_reception_delegation.py`

**Interfaces:**
- Consumes: merged v13 snapshot and its current scenario, work-task, intention, perception, scheduler and replay contracts.
- Produces: `generate_scenario_v14`, `available_decisions_v14`, `perceive_v14`, `prepare_decisions_v14` and `evolve_moment_v14`, registered as the only current version.

- [x] First write a current-version test proving the registered scenario is v14 and rejects v13 as a run snapshot; run it against v13 to observe the intended failure.
- [x] Copy the versioned v13 rule modules into `v14`; change version and context-semantics identifiers and register only v14.
- [x] Initialize `guest_service_requests`, request sequence, one available reception-post task (`type`, `department`, `location_id`, status, owner and timestamps), one-offer-per-manager state and a manager-scoped staff roster containing only IDs, names and roles. Add `room_cleaning_at_reception` to each guest's sourced service knowledge, not to global decision options.
- [x] Assign a receptionist duty intention and ensure the initial post can be claimed by one receptionist at the reception desk. Keep actual post ownership separate from location and role.
- [x] Keep scenario RNG isolated from new request/post state so the existing generated household, names and needs remain unchanged for the same seed.
- [x] Update current-version assertions and run focused version, scenario and API creation tests.

### Task 2: Implement receptionist post and delivered guest request

**Files:**
- Modify: `backend/simulation/domain/v14/intentions.py`
- Modify: `backend/simulation/domain/v14/perception.py`
- Modify: `backend/simulation/domain/v14/tasks.py`
- Modify: `backend/simulation/domain/v14/simulation.py`
- Test: `backend/tests/test_6d_reception_delegation.py`

**Interfaces:**
- Consumes: v14 reception-post state, guest location/assigned room, same-location visible people and existing sourced road-inquiry flow.
- Produces: typed `reception_post_claim`, `guest_service_request`, receptionist response/forward choices and immutable source-linked request events.

- [x] Add a failing test proving a receptionist can claim the available reception post and a competing same-boundary claim resolves once in stable order.
- [x] Generate a `room_cleaning` request option only for an eligible guest physically at reception, with a known assigned room and a visible, on-duty receptionist. Keep road inquiries as their existing separate option.
- [x] Resolve the request only if sender and named receptionist are still co-present and eligible. Create one stable request ID, record sender/recipient/type/room/time/source decision, wake only the receptionist, and record both participants' observations and causal event IDs.
- [x] Add a receptionist response choice to forward the request only when the manager is physically present. If the manager is absent, retain the request at reception and expose no knowledge or task to the manager.
- [x] Deduplicate the request by sender/room/type while pending; expire an unresolved request after four simulation hours using `TASK_REVIEW_DELAY_SECONDS`; record decline, acknowledgement or expiry with a bounded outcome and do not immediately reoffer an unchanged request.
- [x] Add person-scoped request context with the manager seeing only directly forwarded reports and the receptionist seeing only requests received at their post. Do not include the request in other guests' context.
- [x] Add negative tests for absent/turned receptionist, stale co-presence, no assigned room, duplicate request, absent manager, failed forwarding and a request being hidden from unrelated people.
- [x] Run the focused tests and prove at least one delivery/privacy test fails when the co-presence or forwarding guard is removed.

### Task 3: Let the manager create or link one housekeeping task

**Files:**
- Modify: `backend/simulation/domain/v14/intentions.py`
- Modify: `backend/simulation/domain/v14/perception.py`
- Modify: `backend/simulation/domain/v14/tasks.py`
- Modify: `backend/simulation/domain/v14/simulation.py`
- Modify: `backend/simulation/domain/v14/work_delta.py`
- Test: `backend/tests/test_6d_reception_delegation.py`

**Interfaces:**
- Consumes: a room-cleaning request directly forwarded by a receptionist and manager-known staff roster.
- Produces: one sourced housekeeping task, assigned to one named worker with `owner_id=None`, or a link to a pre-existing open room-cleaning task.

- [x] Add a failing test proving the manager cannot see or act on a request until the receptionist has forwarded it.
- [x] Give the manager choices to create a cleaning task for the request's assigned room, link to an existing task for that room, or decline/defer with a reason. If the linked task is scheduled for the future, expedite that same occurrence by setting it due now and record the previous and new due times.
- [x] Let the manager choose one named housekeeper from the manager's role roster as the initial offer recipient; do not use their hidden current location, needs, intention or health to choose.
- [x] Persist one pending offer at a time. The task records `source_request_id`, `assignee_id`, and assignment event; leave `owner_id` unset until acceptance.
- [x] On accept, atomically set owner and reuse the current travel, room-knock, access and timed-cleaning mechanics. On decline, clear the assignee and return the task to the housekeeping work list with a per-worker decline event. On defer, use the existing four-hour task review delay and preserve request linkage.
- [x] Prevent duplicate task creation for repeated manager decisions and concurrent requests by checking the request's existing task link and any open task for the room at the shared boundary. Resolve same-time manager/task claims deterministically.
- [x] Record task creation/link, offer, acceptance, decline, deferral and completion with stable IDs and source event/decision links. Do not mark the guest informed merely because a task changed state.
- [x] Add negative tests for duplicate creation, stale offer response, wrong assignee, acceptance by a different worker, unforwarded source, busy worker, and an urgent personal need or perceived danger making refusal/deferral feasible.
- [x] Prove the owner remains unset before acceptance and becomes exactly the selected worker only after the accepted option is applied.

### Task 4: Preserve request results, history, playback and UI clarity

**Files:**
- Modify: `backend/simulation/domain/v14/simulation.py` and `perception.py`
- Modify: `backend/simulation/api.py` and `backend/simulation/replay.py`
- Modify: `frontend/src/components/Timeline.tsx`
- Modify: `frontend/src/components/HotelPlayback.tsx` and/or `PersonDetail.tsx` only if an existing state projection cannot show the selected person's request/task result
- Test: focused backend replay/API and frontend Timeline/PersonDetail tests

**Interfaces:**
- Consumes: persisted v14 request/task state, person-specific observations and source-linked events.
- Produces: selected-moment request state, readable timeline events, person-scoped outcomes and deterministic fork/replay.

- [x] Record request completion when the linked room task completes, but add the result to the requester's knowledge/history only if the requester observed the work or received an explicit reply.
- [x] Preserve source, sender, recipient, manager forwarding, task assignment, worker answer and task outcome in the event chain; no future 6e trace should need to infer missing links.
- [x] Add human-readable Timeline summaries for request received/forwarded, manager task created/linked/offered, worker response and task completion; retain raw IDs and payloads in event detail.
- [x] Expose only the selected person's request/task projection in playback/person detail; do not expose requests belonging to other guests. Reuse current map/task presentation if it renders the task type and source accurately.
- [x] Fetch ordered moment identifiers before materializing replay snapshots so MySQL does not sort full checkpoint-sized JSON rows in memory.
- [x] Add replay/fork coverage proving recorded request, offer and task choices reconstruct exactly without Jev, and a requester who did not observe completion does not learn it through a hidden state update.
- [x] Keep long hotel runs behind the existing `integration` marker; no paid provider calls in automated tests.

### Task 5: Run bounded end-to-end behavior and close 6d

- [x] Run focused backend request/task, v13 task behavior, replay and API tests; run frontend Timeline/PersonDetail tests and production build.
- [x] Check the repository for an installed or declared pre-commit gate. None is configured in this checkout; the focused backend/frontend tests and frontend production build above passed, and no full-suite run was added.
- [x] Run one bounded real-Jev scenario with a 180-simulated-second cap to exercise request/forward/manager/worker choices. The post was already claimed in the seeded opening state, so this run did not prove a Jev-selected post claim. Preserve provider failures as recorded failures, and retain no credentials or raw provider packets in Git.
- [x] Inspect the request and task events from run creation through manager forwarding and a worker response; confirm behavior is explainable and no unrelated person receives the report.
- [x] Update this plan and roadmap checkboxes after merge. The 6c.10 closeout was already complete on merged main; stage 6g now contains the checkpoint-reconstruction evaluation and its limits. Mark 6d complete only after implementation is merged and fresh-reviewed.
- [x] Obtain a fresh exact-head subagent review against `REVIEW.md` and ADR-0010; fix the duplicate offered-choice finding and obtain clean review of the resulting head; publish a draft PR, mark ready after green focused checks and review, merge PR #40, and fast-forward the checkout to `main`.

## Closeout

PR #40 merged on 2026-12-09 as `00a58a66ac362377a2c4b46dd8b3a86057f8e878`. Exact-head review first found an assigned-request duplicate choice that was already blocked at delivery; option generation now suppresses assigned requests too. The new option-level test failed before the fix. The final reviewed head was `2662bc2fdb85be6740d1734b03f6225b49a4c65c`; review reported no material findings. Focused backend coverage passed (119 tests), and the focused frontend tests and production build passed. No repository pre-commit hook was configured. The main checkout is fast-forwarded to the merge commit.

## Acceptance

- A guest with a real choice and visible staff can request cleaning of only their assigned room; the request is recorded and delivered only to the actual receptionist present.
- The receptionist can forward the request only to the manager when they are co-present. Without delivery, the manager receives neither request nor task choice.
- The manager creates exactly one source-linked task or links an existing open cleaning task, and can offer it to one housekeeper without granting ownership.
- The offered worker chooses to accept, decline or defer. Acceptance sets one owner and enters existing travel/door/cleaning mechanics; decline/defer is recorded and preserves the task/request relationship.
- The manager's duty, worker's needs/danger and request urgency remain competing information, not mechanical commands.
- The road remains closed and any road answer remains sourced from the receptionist's starting report. No new generic `ask_reception` option is added.
- Request and outcome knowledge is person-scoped, existing v13 behavior is preserved under v14, and replay reconstructs exact outcomes from saved choices.
- The UI shows who requested what, who received/forwarded it, task status/owner and the resulting event sequence without implying any hidden knowledge.

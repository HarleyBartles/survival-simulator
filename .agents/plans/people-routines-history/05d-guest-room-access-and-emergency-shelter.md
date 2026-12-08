# Guest Room Access and Emergency Shelter Implementation Plan

> **For agentic workers:** Refresh the code seams and verification commands against the current checkout before implementation. Execute task by task in one PR and request a fresh exact-head subagent review before merge.

**Goal:** Let guests request access to private rooms, let residents decide whether to admit them, and support role-appropriate staff access and emergency shelter without leaking occupancy or bypassing refusal.

**Architecture:** Advance the single supported simulation and Jev person-state versions from v9 to v10 and v7 to v8. Keep room-location knowledge, route knowledge, physical door state, host consent and staff authority as separate facts. Jev chooses among typed visitor/host choices; the engine executes timed travel, access checks, events and replay.

**Tech Stack:** Python 3.12, Django, MySQL, React, TypeScript, Phaser and the existing Jev SDK/provider contract.

**Spec:** `.agents/specs/guest-room-access-and-emergency-shelter.md` and Accepted ADR-0009.

**Execution Strategy:** Inline execution. Access control and timed movement are one coupled state transition; keep them in one PR, clear disposable v9 runs after the v10 cutover, and verify with the real Jev provider when configured.

## Accepted behavior contract

- One capable adult resident may consent for a named visit into a shared room. A guardian decides for children younger than 13; teenagers aged 13-17 decide whether they personally participate, and adult consent cannot compel their interaction.
- Security's non-invitation entry requires a directly observed immediate safety threat. An explicit refusal by a capable resident always blocks entry.
- Access is scoped to named visitors for one visit, and ends when they leave. Re-entry requires a new decision.
- Host non-response expires after a bounded request period. The visitor then decides what to do using available feasible choices.

These user-accepted rules are recorded in Accepted ADR-0009 and the spec. Before coding, refresh the call sites and contracts below against current main and turn the plan into executable tasks with concrete commands.

## Global constraints

- Keep simulation facts deterministic, persisted and replayable. No reissued Jev calls in playback or forks.
- Knowing where a room is does not mean a person can enter. Never derive a guest's room knowledge or another person's consent from hidden world state.
- A refusal, timeout, missing host, stale request or inaccessible door cannot become access. Emergency shelter never silently overrides refusal.
- Housekeeping and manager receive work access. Security's no-invitation entry requires a directly observed immediate safety threat and is blocked by an explicit capable-resident refusal. Kitchen, restaurant, maintenance and first-aid roles have no routine guest-room access; exceptional entry requires a separately valid invitation or emergency authority.
- Requests, answers, scoped grants, crossings and exits identify their actors, room, purpose, source and time. Do not disclose unrelated room occupancy or visitor history.
- Keep the existing Phaser marker encoding: dot fill identifies guest versus staff; outer ring identifies infection/health status. Put access details in the timeline and selected-person pane, with clear event wording.
- Keep slow integration tests outside the regular backend test path. New behavior tests must fail for the relevant missing access check before its fix is restored.

## Refreshed implementation seams (main at `9c64d43`)

- `backend/simulation/domain/versions.py` currently dispatches only v9. The versioned person contract is `backend/simulation/domain/v9/person_state.py`; v9 composes v8 family travel/care with v4 timed movement and event scheduling.
- `backend/simulation/domain/v1/scenario.py` creates the 40 locked bedroom doors, party room keys and role-based `master_key` possessions. v10 generation must remove global master keys and preserve resident keys.
- Every travel leg is checked at arrival by `backend/simulation/domain/v4/travel.py::_blocked_edge` and `_resolve_arrival`. Family travel starts through `backend/simulation/domain/v8/family_travel.py::_start_group_journey`; v10 must authorize each member at the bedroom edge, including children who followed a guardian.
- Choices and resolution are composed by `backend/simulation/domain/v9/intentions.py`, `backend/simulation/domain/v9/simulation.py` and `backend/simulation/domain/v4/rules.py`. v10 must add door-request and host-response options without changing v9 handlers.
- `backend/simulation/domain/v4/scheduler.py` turns pending observations into choice reasons. `backend/simulation/domain/v4/interruptions.py` owns observable arrivals and message delivery; host decisions must be delivered only to residents physically present and able to perceive a knock.
- The API persists emitted domain events through `backend/simulation/services.py`; replay uses recorded moments. `frontend/src/components/Timeline.tsx` formats domain events, while `PersonDetail.tsx` displays recorded person history.
- Existing coverage lives in `backend/tests/test_timed_travel.py`, `test_v8_family_travel.py`, `test_v9_family_care.py`, `test_v2_worker_replay.py` and `test_v3_scenario.py`. New access tests belong in a dedicated `backend/tests/test_v10_room_access.py`, with integration-marked provider/run coverage kept outside the regular suite.

Before coding, verify the plan still matches the current target branch and run `git diff --check`. For each behavior test, first run the test against the missing behavior and capture its failing assertion, then implement the smallest change and rerun the focused test. Run the normal fast backend and frontend suites; do not run the slow full-population provider exercise in the regular suite.

## Implementation tasks

### Task 1: Establish the v10 contract

- [x] Confirm main is current, accepted policy and this plan agree, and only one simulation version is supported.
- [x] Add v10 snapshot behavior and v8 Jev person-state semantics. Keep engine-owned permissions out of Jev's authority; send only the deciding person's knowledge and the request they can perceive.
- [x] Define serializable room-location knowledge, pending request state, recorded response, scoped visit grant and door state. Preserve IDs and source/time fields through checkpoint and event serialization.
- [x] Demonstrate with a falsifiable version/contract test that v9 snapshots are rejected after the cutover.
- [x] Clear incompatible disposable old runs as authorized; left one stopped v10 real-provider smoke run for playback inspection.

### Task 2: Separate room knowledge from permission

- [x] Let a person route to a known room door using party knowledge, observation or a sourced report without granting entry.
- [x] Make every outside-to-room crossing validate an explicit live visit grant, an assigned resident's own room key, or the accepted staff role-and-purpose rule. Preserve normal egress from an occupied bedroom, including when its exterior door is locked. Ensure no travel route or arrival path bypasses these checks.
- [x] Add a failing-before-fix test: a guest who knows another room's location reaches the door but cannot cross without consent. Add negative cases for refusal, missing host and stale request.
- [x] Add positive tests that an assigned resident can return to their own room and an occupant can leave it, alongside negative cases proving those authorities do not grant access to another person's room.

### Task 3: Implement visitor requests and host consent

- [x] Generate a request only when a visitor can reach and perceive the door. Record named visitors, room, purpose and source; do not assume a resident is inside. A bounded request uses the existing purposeful-wait review timing for the visitor's patience and expires without granting access.
- [x] Deliver the request only to a capable, perceiving resident. Include the visitors' stated reason and observed danger, not hidden occupancy or their unobserved motives.
- [x] Apply the accepted shared-room decision rule and age/guardian rule; scope a grant exactly as accepted in ADR-0009.
- [x] On refusal or timeout, leave the door and visitor movement unchanged and return feasible next choices using purposeful waiting. Expire requests when a participant leaves or becomes unable to respond.
- [x] Record and replay requests, responses, travel, entry and exit without new Jev calls. Prove grants cannot be reused, widened to unnamed visitors or carried into a fork after expiry.

### Task 4: Apply the staff-access matrix and emergency shelter rules

- [x] Remove any global master-key shortcut. Apply housekeeping, manager, security and no-routine-access rules for kitchen, restaurant, maintenance and first-aid roles independently of guest room knowledge.
- [x] Require the observed purpose and refusal behavior accepted for security access. Do not infer an emergency from infection or occupancy hidden from the entrant.
- [x] Offer emergency shelter only from the visitor's perceived evidence; expose only the evidence the host can perceive or receive.
- [x] Preserve family travel responses: the group at the door must be the group that consented to travel; do not move a refusing child through an admitted adult's grant.

### Task 5: Expose the result in API and UI

- [x] Include request, response, entry, refusal and exit events in the current event/timeline contract with readable actors, purpose and outcome.
- [x] Keep private occupancy and visitor history out of simulated characters' knowledge and Jev packets unless they observe or receive a sourced report. The human operator's existing playback/map remains a world-state view and may show actual locations and recorded access events, clearly distinguished from character knowledge.
- [x] Keep existing role fill/status ring semantics and legend intact. The selected-person pane and timeline distinguish permission from physical door state.

### Task 6: Validate, run and close out

- [x] Run focused falsifiable domain and API tests, version/provider checks and the regular fast test suite. Keep any slow population integration test under the existing integration marker.
- [x] Start one aligned API, worker and frontend instance; health reports compatible v10 rules. The run advanced with real Jev calls from time 0 to 175 seconds, then stopped at a committed boundary.
- [x] Create a fresh seeded real-provider run to verify the v10 Choice path and time advancement. Validate guest request, refusal, admission, staff access and shelter branches through focused deterministic tests, since a random live run does not guarantee those events. Leave the stopped v10 run for playback inspection.
- [x] Update ADR status/index, spec, this plan, roadmap and README for the implemented boundary. No new review invariant was needed.
- [ ] Obtain a fresh subagent review of the exact final head. Merge only when required checks are green and the review has no unresolved findings, then fast-forward the main checkout.

## Completion evidence

Do not claim completion from a passing route test alone. Verify every way a traveler can cross a room door, every access source and expiry, owner-visible history, replay/fork consistency, worker/version alignment and the rendered timeline/detail UI. The accepted ADR, implementation, tests and docs must agree on who may enter and when.

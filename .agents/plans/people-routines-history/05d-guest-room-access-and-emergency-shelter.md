# Guest Room Access and Emergency Shelter Implementation Plan

> **For agentic workers:** This plan is deliberately gated and incomplete. Do not start implementation until the unresolved ADR-0009 choices have explicit user answers, the ADR is Accepted, and this plan is refreshed against the then-current code. When cleared, execute task by task in one PR and request a fresh exact-head subagent review before merge.

**Goal:** Let guests request access to private rooms, let residents decide whether to admit them, and support role-appropriate staff access and emergency shelter without leaking occupancy or bypassing refusal.

**Architecture:** Advance the single supported simulation and Jev person-state versions from v9 to v10 and v7 to v8. Keep room-location knowledge, route knowledge, physical door state, host consent and staff authority as separate facts. Jev chooses among typed visitor/host choices; the engine executes timed travel, access checks, events and replay.

**Tech Stack:** Python 3.12, Django, MySQL, React, TypeScript, Phaser and the existing Jev SDK/provider contract.

**Spec:** `.agents/specs/guest-room-access-and-emergency-shelter.md` and Proposed ADR-0009.

**Execution Strategy:** Inline execution. Access control and timed movement are one coupled state transition; keep them in one PR, clear disposable v9 runs after the v10 cutover, and verify with the real Jev provider when configured.

## Execution gate

ADR-0009 remains Proposed. Obtain and record explicit decisions for:

1. Who can consent for a shared room, including the guardian and teenager boundary.
2. Which directly observable event permits security entry and whether any access can override a resident's refusal.
3. Whether consent lasts for one named visit and ends when visitors leave, or follows another bounded rule.

The design recommends one capable adult resident may consent, security access requires a directly observed immediate safety threat and never overrides refusal, and an admission is scoped to one named visit. Do not treat a generic acknowledgement as answers to these separate policy questions. After the user decides, update ADR-0009, its index, the spec, this plan and roadmap together; then rebase and refresh the call sites and contracts below before implementation.

## Global constraints

- Keep simulation facts deterministic, persisted and replayable. No reissued Jev calls in playback or forks.
- Knowing where a room is does not mean a person can enter. Never derive a guest's room knowledge or another person's consent from hidden world state.
- A refusal, timeout, missing host, stale request or inaccessible door cannot become access. Emergency shelter never silently overrides refusal.
- Staff access depends on the agreed role and purpose matrix; kitchen/restaurant staff do not receive routine room access.
- Requests, answers, scoped grants, crossings and exits identify their actors, room, purpose, source and time. Do not disclose unrelated room occupancy or visitor history.
- Keep the existing Phaser marker encoding: dot fill identifies guest versus staff; outer ring identifies infection/health status. Put access details in the timeline and selected-person pane, with clear event wording.
- Keep slow integration tests outside the regular backend test path. New behavior tests must fail for the relevant missing access check before its fix is restored.

## Current code seams to refresh at execution

- Version registry and serializers: `backend/simulation/domain/versions.py`, `backend/simulation/domain/v9/scenario.py`, and the v9 person-state contract.
- Timed movement/door checks: `backend/simulation/domain/v4/travel.py`; family-group requests and travel: `backend/simulation/domain/v8/family_travel.py` and `backend/simulation/domain/v9/family_care.py`.
- Current intention/choice generation and execution: `backend/simulation/domain/v9/intentions.py` and `backend/simulation/domain/v9/simulation.py`, plus the versioned wrappers discovered at execution.
- Persisted event, checkpoint and replay contracts: `backend/simulation/services.py`, `backend/simulation/api.py`, and existing run/event models.
- Presentation: `frontend/src/components/Timeline.tsx`, `frontend/src/components/PersonDetail.tsx`, and `frontend/src/components/HotelPlayback.tsx`.
- Tests: current domain tests under `backend/tests/`; refresh the exact modules during planning rather than preserving obsolete v9 assumptions.

## Planned implementation tasks (blocked by the execution gate)

### 1. Establish the v10 contract

- [ ] Confirm main is current, the accepted policy and this plan agree, and only one simulation version is supported.
- [ ] Add v10 snapshot behavior and v8 Jev person-state semantics. Keep engine-owned permissions out of Jev's authority; send only the deciding person's knowledge and the request they can perceive.
- [ ] Define serializable room-location knowledge, pending request state, recorded response, scoped visit grant and door state. Preserve IDs and source/time fields through checkpoint and event serialization.
- [ ] Demonstrate with a falsifiable version/contract test that v9 snapshots are rejected after the cutover; clear disposable old runs as authorized.

### 2. Separate room knowledge from permission

- [ ] Let a person route to a known room door using party knowledge, observation or a sourced report without granting entry.
- [ ] Make every outside-to-room crossing validate an explicit live visit grant, an assigned resident's own room key, or the accepted staff role-and-purpose rule. Preserve normal egress from an occupied bedroom, including when its exterior door is locked. Ensure no travel route or arrival path bypasses these checks.
- [ ] Add a failing-before-fix test: a guest who knows another room's location reaches the door but cannot cross without consent. Add negative cases for refusal, missing host and stale request.
- [ ] Add positive tests that an assigned resident can return to their own room and an occupant can leave it, alongside negative cases proving those authorities do not grant access to another person's room.

### 3. Implement visitor requests and host consent

- [ ] Generate a request only when a visitor can reach and perceive the door. Record named visitors, room, purpose and source; do not assume a resident is inside.
- [ ] Deliver the request only to a capable, perceiving resident. Include the visitors' stated reason and observed danger, not hidden occupancy or their unobserved motives.
- [ ] Apply the accepted shared-room decision rule and age/guardian rule; scope a grant exactly as accepted in ADR-0009.
- [ ] On refusal or timeout, leave the door and visitor movement unchanged and return feasible next choices using purposeful waiting. Expire requests when a participant leaves or becomes unable to respond.
- [ ] Record and replay requests, responses, travel, entry and exit without new Jev calls. Prove grants cannot be reused, widened to unnamed visitors or carried into a fork after expiry.

### 4. Apply the staff-access matrix and emergency shelter rules

- [ ] Remove any global master-key shortcut. Apply housekeeping, manager, security and no-routine-kitchen access independently of guest room knowledge.
- [ ] Require the observed purpose and refusal behavior accepted for security access. Do not infer an emergency from infection or occupancy hidden from the entrant.
- [ ] Offer emergency shelter only from the visitor's perceived evidence; expose only the evidence the host can perceive or receive.
- [ ] Preserve family travel responses: the group at the door must be the group that consented to travel; do not move a refusing child through an admitted adult's grant.

### 5. Expose the result in API and UI

- [ ] Include request, response, entry, refusal and exit events in the current event/timeline contract with readable actors, purpose and outcome.
- [ ] Keep private occupancy and visitor history out of simulated characters' knowledge and Jev packets unless they observe or receive a sourced report. The human operator's existing playback/map remains a world-state view and may show actual locations and recorded access events, clearly distinguished from character knowledge.
- [ ] Keep existing role fill/status ring semantics and legend intact. Check the selected-person pane and timeline distinguish permission from physical door state.

### 6. Validate, run and close out

- [ ] Run focused falsifiable domain and API tests, version/provider checks and the regular fast test suite. Keep any slow population integration test under the existing integration marker.
- [ ] Start one aligned API, worker and frontend instance; verify health reports matching snapshot/context versions.
- [ ] Create a fresh seeded run and exercise a guest request, host refusal, host admission, staff-role access and an emergency-shelter decision using real Jev calls when available. Inspect events and playback, then stop and clear disposable runs if needed.
- [ ] Update ADR status/index, spec, this plan, roadmap, README only if user-facing behavior/setup changed, and review guidance if a new architectural invariant merits it.
- [ ] Obtain a fresh subagent review of the exact final head. Merge only when required checks are green and the review has no unresolved findings, then fast-forward the main checkout.

## Completion evidence

Do not claim completion from a passing route test alone. Verify every way a traveler can cross a room door, every access source and expiry, owner-visible history, replay/fork consistency, worker/version alignment and the rendered timeline/detail UI. The accepted ADR, implementation, tests and docs must agree on who may enter and when.

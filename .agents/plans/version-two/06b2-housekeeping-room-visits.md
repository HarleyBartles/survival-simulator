# Stage 6b.2: Housekeeping visits and room access

Status: implementation and automated verification complete on `codex/v2-housekeeping-room-visits`; final browser inspection and independent review remain.

JIT baseline: `codex/version-2-simpy@ccb34db` (PR #62 merged). The reviewed scope and defaults below were refreshed against that source before implementation.

Roadmap: [Version-two roadmap](../../../docs/v2/roadmap.md), Stage 6b

Feature map: [V2 simulation feature map](../../../docs/v2/feature-map.md), housekeeping and room access

Governing constraints: [V2 simulation invariants](../../../docs/v2/simulation-invariants.md), especially 1-8 and 10-16

Accepted decisions: [ADR-0010](../../../docs/decisions/0010-shared-staff-tasks-and-housekeeping-entry.md), [ADR-0015](../../../docs/decisions/0015-explicit-staff-reporting-and-role-work.md), and [ADR-0023](../../../docs/decisions/0023-persist-scoped-room-visit-requests.md)

## Goal

Prove that the shared staff-work lifecycle can run housekeeping without a separate housekeeper behavior loop. Create one due cleaning task per guest room, let the housekeeper choose among feasible work and personal opportunities, and use a persisted, person-specific room request when a guest is present. The engine owns movement, access, waiting, timing and outcomes. Jev decides whether an occupant answers and whether the housekeeper uses a work key after no answer.

## JIT source findings

- PR #60 supplies a typed work catalog, scheduled `StaffTask` occurrences, one-owner constraints, per-person deferrals, timed SimPy work and causal completion. The only definition currently targets one fixed location (`kitchen`); task instances already have a concrete `Location` target.
- `create_storm_hotel_run` creates guest rooms with `party_code`, `access_roles` containing guest and staff, and staff knowledge of those locations. Current room assignments and physical locations are separate from what the housekeeper is told about room occupancy.
- `freeze_decisions` excludes people with an active activity. A knock that should allow an active occupant to respond must therefore have an explicit, tested interruption rule.
- The engine reconstructs SimPy from serializable state at every boundary. A SimPy `Event`, `Timeout`, `Process` or `AnyOf` must not become durable application state; persist the request status and deadline, then recreate the transient SimPy events from that state. SimPy processes same-time scheduled events in sequence, so the application still needs explicit phases and stable ordering.
- `DecisionPacket` allows up to 255 options. A 100-person scenario has at most 89 guests, so a single housekeeping option per guest room remains bounded, but verify actual maximum room and option counts from generated populations.
- The local `backend/` directory is ignored v1 residue and is not the tracked v2 source. Implement only against `world/`, `config/` and `frontend/`.

## Recommended behavior

1. Define a typed `clean_guest_room` work template eligible only for `HOUSEKEEPER`. Use a declared guest-room target scope to create one task occurrence per guest room, rather than adding a per-room behavior script. Keep the first iteration bounded to one cleaning round on the morning after the 18:00 start. Do not add shifts or recurring weekly rounds here.
2. The housekeeper's packet contains only currently eligible room tasks, based on job, task status, known/reachable target, access and existing one-task ownership rules. Need and danger choices remain in the same packet. Do not reveal actual room occupants to the housekeeper before an observation at the door.
3. Travel to an empty room and start timed cleaning through the shared activity lifecycle. At a room with a present guest, emit a knock/request that names the cleaning purpose and its source. Only actual room occupants receive the response opportunity; passive co-location elsewhere does not wake people.
4. Persist a room-visit request separately from the immutable narrative event. It identifies the visitor, target room, purpose, request time, deadline, response state and causal work activity/task. A frozen occupant packet contains the request they actually receive, not hidden occupancy facts about other rooms.
5. The occupant may allow entry, refuse, or ignore the knock. Permission is explicit; a refusal blocks entry. SimPy carries a bounded response window. If the deadline passes without permission from every occupant, the housekeeper may choose to use the work key or leave this room for now. The packet says permission was not granted, without exposing whether or how each guest responded. No answer does not prove the room is vacant.
6. A work key changes physical access, not consent or knowledge. If the housekeeper uses it and observes a silent occupant on entry, record the observation and do not begin cleaning without permission. If the room is empty, begin the timed cleaning activity. Do not expose the actual occupant state to the prior key-use choice.
7. A refusal or an explicit choice to leave ends this room attempt without recording cleaning completion. Release or defer the task using the shared lifecycle so the housekeeper can choose another room; do not immediately offer the unchanged task again. Record a typed, causal outcome such as `access_refused` or `visit_skipped`, distinct from `cleaning_completed`.
8. Every transition links the task occurrence, accepting decision, travel, request, individual recipients and responses, entry/skip result and eventual cleaning outcome. Keep each guest's observation/evidence owner-scoped. Store only decision-relevant outcomes; passive notice does not imply a Jev call.

## Scope

### Included

- A typed target-scope declaration that can instantiate the shared work template against the generated guest-room locations without checking a role name in the engine loop.
- A bounded housekeeping schedule and per-room task occurrences, with deterministic stable identifiers and explicit expiry/review semantics.
- A durable room-visit request and response state suitable for reconstructing the SimPy wait after a boundary or process restart.
- Door knock, permission/refusal/ignore, timed response deadline and the housekeeper's grounded choice when full entry permission was not obtained.
- A work-key physical access rule for the housekeeper after full entry permission was not obtained, with actual occupancy becoming visible only at the door and no cleaning without explicit permission when a guest is observed.
- Timed room cleaning, interruption or access outcomes, owner release/deferral and causal API/timeline inspection.
- Person-specific packets and decisions that preserve the active-activity response policy and the resolved rule for multiple occupants.

### Excluded

- Guest-to-guest visits, emergency entry, security access, children/guardians, relationships or trust changes.
- Shift rotations, radios, internal phones, manager assignment, cross-role work, room-service requests, reception queues or a general request bus.
- Random illness, room contamination, cleaning quality, inventory, room state degradation, or task failure without a concrete engine rule.
- New attention or salience algorithms. This direct request is a meaningful interaction; it does not justify waking bystanders.
- Replacing SimPy, the Django/MySQL/React stack, or the current run-state persistence model.

## Architecture and ordering constraints

- Keep a pending room request as durable semantic state; `WorldEvent` remains an immutable record of what happened, not the mutable source of truth for whether permission is still pending.
- Provider latency must not advance the response timer. Freeze each person's packet before the provider call, persist the answer, validate the boundary revision, then apply the response and schedule the consequence atomically.
- Define same-time order for arrival, knock observation, request response, timeout, entry and activity completion. A response recorded at the exact deadline must have an explicit winner rule; the test must prove that rule by changing the event order.
- Do not tell a housekeeper that a room is empty because nobody answered. Do not expose actual occupancy as a Jev reason, option label, task projection or route hint before the housekeeper observes it.
- Keep an occupant's response scoped to that occupant. In a shared room, every present guest receives a private response choice; any refusal blocks access; the engine grants entry only after all present guests consent. Do not disclose another guest's answer in a person's packet.
- Reuse `StaffTask`, `Activity`, `WorldEvent` and the typed codex where their semantics fit. Do not encode a full workflow DSL or general communication layer for one household task. If the implementation introduces durable access-request state, update or supersede the relevant ADR and index in the same PR.

## Acceptance evidence

- A fixed seed produces the same housekeeping occurrence IDs, targets and schedule; other seeds may alter unrelated guest/bootstrap facts without perturbing the task schedule.
- A task is not offered before its due time, to a guest or ineligible job, when its target is unknown/unreachable, after claim/completion, or to a worker who already owns a paused task. Work choices and eligible personal needs coexist in the same packet.
- A housekeeper can travel to and clean a truly empty room; cleaning duration advances simulation time and completion applies exactly one causal typed outcome.
- Only people physically in the target room receive the knock response packet. Their packets contain the request and known information, never global occupancy or another guest's private state.
- Allow results in authorized entry and timed cleaning. Refusal blocks entry and is recorded as an unsuccessful visit, never as completed cleaning. Ignore, partial response or no answer proceeds to the housekeeper's use-key-or-leave decision. The packet says entry permission was not granted, but does not reveal individual answers or whether anyone responded; it does not reveal whether the room is empty.
- Use-key on an empty room permits entry. If a silent occupant is physically present, the housekeeper first observes them, and cleaning does not begin without explicit consent. The pre-entry request and option packet do not leak that fact.
- No answer, refusal, defer and skip do not cause immediate repeated decisions at unchanged state. The housekeeper can move on to a different room without retaining a blocked task as an active owner.
- Interruption, simultaneous requests, exact-deadline response ordering, request expiry, restart from serialized state and atomic boundary rollback preserve one owner, one outcome and the correct causal links.
- The person map/API reports recorded current location and activity, not guessed travel or hidden occupancy. Browser inspection checks representative occupied, empty and unanswered rooms at small and 100-person populations when practical.
- Test a negative privacy/access assertion by removing its guard and demonstrating the test fails for the intended exposure; restore the guard. Avoid shape-only or change-detector tests.
- Run focused model, task, interaction, engine, service, migration, API/UI and full backend checks; run frontend lint/build and `git diff --check`. Do not commit test receipts.
- Refresh this plan's checkboxes and the feature map/roadmap from reviewed evidence; obtain a fresh independent Luna review of the exact PR head and merge into `codex/version-2-simpy` only after a green review and available checks.

## Implementation tasks

### Task 1: Generate typed per-room work

- [x] Add typed work target scope for a fixed hotel location and the generated set of guest rooms; resolve it in scenario task generation without checking the current staff role in a behavior loop.
- [x] Generate one deterministic cleaning occurrence per guest room for the first morning round; keep it distinct from the existing daily kitchen occurrences.
- [x] Verify housekeeper-only eligibility, known/reachable/access-allowed target filtering, option-count bounds, mixed need/task choices and same-seed task schedule.
- [x] Write tests first and demonstrate a target-scope negative fails for the intended reason before implementing.

### Task 2: Persist visits and person-specific responses

- [x] Add a typed durable room-visit request linked to its task/activity, target, request time, deadline, recipients, status and decision cause; add model constraints for same-run and single-active-request invariants where enforceable.
- [x] Generate private response choices for each guest physically present when the knock occurs; interrupt ordinary in-room activities so each occupant can answer, refuse or ignore.
- [x] Keep guest packets limited to the request message and the owner's own state; keep the housekeeper's packet free of hidden occupancy and other guests' responses.
- [x] Add migration, frozen-boundary, privacy, multiple-occupant and interruption tests, including demonstrated red/green behavior.
- [x] Bump the frozen Jev packet contract once at its single authoritative declaration for room-access packet semantics; old frozen packet compatibility is not retained.

### Task 3: Resolve access, timeouts and cleaning outcomes

- [x] Persist the response deadline and reconstruct SimPy timeouts/response conditions from database state; process exact-deadline answer and timeout deterministically.
- [x] Allow entry only after all present guests consent or after the housekeeper explicitly chooses the work key following no answer; an observed refusal blocks access.
- [x] Resolve physical occupancy only at entry. If work-key entry reveals a silent occupant, record the observation and do not clean without explicit consent.
- [x] Run cleaning as timed shared staff work. Record completed, refused, skipped or no-answer outcomes with causal links; defer unchanged visits so they cannot immediately repeat for the same worker.
- [x] Test empty, allowed, refused, ignored-empty, ignored-occupied, multi-occupant, reconstructed deadline and same-time boundary cases. Demonstrate a negative access test fails for the intended reason.

### Task 4: Inspect, validate and close

- [x] Refuse API access while database migrations are pending, surface run-load errors in the picker, and add a prompted command for authorized incompatible-run cleanup; verify using a freshly migrated database and a newly created selectable run.
- [x] Arrange the ground-floor lounge, restaurant, kitchen, staff room and reception as adjacent physical spaces that match the approved staff/service topology; verify doors, non-overlap and capacity in the 100-person map projection.
- [x] Expose the active visit/request and latest typed outcome through person/run API projections and the React inspection surface without leaking other guests' private responses.
- [x] After clearing the incompatible contract-version run, create and select fresh 100-person Run 8 at 18:00; confirm its floor map, people, initial decisions and work queue load from the current schema.
- [x] Assess the live browser sequence check. Run 8 is paused at Day 1 18:02 after its initial scripted decisions; reaching the next-day housekeeping window through live playback remains unverified, so defer that representative UI inspection to the multi-seed Stage 6c checkpoint. Automated engine/API tests cover persisted request, privacy and outcome behavior.
- [x] Run focused behavior suites, migration checks, Django checks, the complete backend suite, frontend lint/build and `git diff --check`.
- [x] Refresh the feature map, roadmap, ADR-0023 and this plan from implementation and inspection evidence. Fresh exact-head subagent review and merge readiness are tracked by PR #63.

## Recommended defaults for the first implementation

The user was asked to steer the following defaults; proceed with these recommendations unless they choose differently:

1. **Knock during an in-room activity:** Recommended: interrupt the ordinary timed activity so the guest can allow, refuse or ignore the request; then have the guest make a new grounded choice. If a higher-risk or non-interruptible activity is added later, model its response policy explicitly.
2. **Shared rooms:** All guests physically present receive their own response choice; any refusal blocks entry; cleaning proceeds only when all present guests allow. An ignored or unanswered guest remains unresolved until the request deadline and cannot be treated as consent. A guest packet contains only that guest's own response status.

## Research

- SimPy's `Timeout` and `AnyOf` are event objects scheduled in the current environment, while its environment orders scheduled work by time and an increasing event identifier. This supports temporary response/timeout races, but not persisting SimPy objects across this application's boundary reconstruction. See [SimPy events](https://simpy.readthedocs.io/en/stable/topical_guides/events.html), [time and scheduling](https://simpy.readthedocs.io/en/stable/topical_guides/time_and_scheduling.html), and [environments](https://simpy.readthedocs.io/en/stable/topical_guides/environments.html).
- The docs establish library mechanics only; they do not decide hotel consent, timeout or same-time precedence. Those remain application rules and must be tested in the persisted boundary flow.

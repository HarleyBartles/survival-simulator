# V3 Guest-to-Receptionist Meal-Schedule Communication Plan

> **Status: Active follow-up.** PR #419 delivered the request, response, and owner-scoped Evidence lifecycle. A current-main audit found that the selected-person history UI does not show the named sender for that Evidence, so the accepted personal-history contract is not yet fully visible. This plan remains authoritative for that bounded closeout.

**Goal:** Let an arriving guest who does not know the saved restaurant meal hours ask a co-present receptionist, and let that receptionist choose whether to report the exact Run schedule.

**Architecture:** Reuse the Run's existing owner-scoped meal-service schedule fact. The guest explicitly asks a named, co-present receptionist before check-in; the receptionist makes a separate explicit answer/decline choice. Only an answer records the schedule as reported Evidence for that guest, linked to the request, sender, time and response event. The automatic room and meal-schedule communication at completed check-in stays as it is.

**Tech Stack:** Django ORM, existing v3 fenced Run-owned SimPy worker, typed `PersonState` decision contracts, `Evidence`, `WorldEvent`, person-history projection, API person detail and React history panel.

**Execution Strategy:** `manual` - this is one direct sender-recipient journey with owner state, a pending response and recovery behavior; maintain a single owner through the privacy and lifecycle seams.

**Spec:** This plan implements the user-directed slice and amends [ADR-0071](../../docs/decisions/0071-v3-scheduled-guest-arrival-and-check-in.md) with the new pre-check-in communication journey. It builds on [ADR-0012](../../docs/decisions/0012-record-observed-co-presence-as-causal-events.md), [ADR-0019](../../docs/decisions/0019-time-bounded-person-evidence.md), [ADR-0027](../../docs/decisions/0027-event-scoped-personal-evidence-identity.md), [ADR-0048](../../docs/decisions/0048-bounded-person-state-history-projection.md), [ADR-0060](../../docs/decisions/0060-v3-durable-run-runtime-and-guest-pressure.md), and [ADR-0078](../../docs/decisions/0078-v3-manager-directed-demand-work.md).

## Global Constraints

- Version-gate new request, response and knowledge behavior to first-hotel definition 10/ruleset `v3.declared_hotel.v8`. Preserve earlier definitions and historical Runs.
- Use the Run's saved effective meal-service windows, never catalog defaults, narration or newly inferred facts.
- Ask/answer are two person-owned decisions. A guest request alone does not reveal the schedule or force the receptionist to respond.
- Require the guest and selected receptionist to be physically present together in the lobby when the request is made. The remote manager/deputy work-offer contact path remains unchanged.
- A decline, unavailable receptionist, missing schedule fact or failed request creates no guest meal-schedule Evidence.
- Persist each request and response atomically and idempotently under the Run fence. Commit the answer event and recipient Evidence together; recover without duplicate answers or lost owner provenance.
- Expose the communicated schedule only in the recipient's relevant later meal choices and own history. Do not expose it to other guests, staff, or run-wide payloads.
- Keep the fact structured and exact; no free-form wording, provider-generated claims, board, phone, broadcast, rumor, or invented meal facts.
- No meal order, check-in request, room assignment, staff task, relationship change, or other service starts as a side effect of asking or answering.

## Current-main source trace

- `world/v3/persistence.py::_seed_initial_meal_schedule_knowledge` seeds the configured meal schedule as generated owner Evidence for initial in-house guests and receptionists.
- `world/v3/checkin.py::complete_service` already copies that receptionist's exact schedule Evidence to the arriving guest as reported Evidence, linked to `v3.guest.checkin_completed`. This automatic post-check-in path stays unchanged.
- `world/v3/choices.py::_relevant_meal_schedule_evidence` passes a guest's own schedule fact only to relevant later choices. Meal-service waits also require that owned fact.
- `V3StaffWorkOffer` and ADR-0078 preserve manager/deputy remote contact of a named staff recipient with bounded facts; this slice does not alter that exception or its privacy contract.
- Before completed check-in, a newly materialized arriving guest has no meal-service schedule Evidence. That is the eligible gap addressed here.

## Bounded product contract

The opportunity exists only for an arrived, unassigned guest in the lobby who has no current owned `meal_service_schedule` Evidence and has at least one receptionist physically at the lobby, free of an active activity or check-in service, and holding the exact current Run schedule Evidence. The guest's typed option identifies the selected visible receptionist and asks about the restaurant meal hours. With no eligible receptionist, a missing or mismatched schedule fact, or an already known schedule, there is no ask option.

Selecting the ask creates one durable, event-linked request to that receptionist. The receptionist then receives a separate owner-scoped response choice at the same simulation time, while still co-present and available. The choices are to answer with the exact saved breakfast/lunch/dinner schedule or decline. Acceptance copies the receptionist's source-linked fact into the guest's Evidence as `reported`, with the response event as the communication source and exact sender/recipient in the event actors. Decline leaves the request closed and the guest without new schedule knowledge; the guest returns to ordinary lobby choices. If the recipient becomes unavailable before response, record an unavailable outcome and do not transfer the request to a different person automatically.

This slice models the fact transfer, not conversation text. It does not attempt to measure how often a real decision provider asks or answers.

## Review Focus

- Guest packet leaks the schedule before a completed answer or existing check-in report.
- Receptionist response is offered without lobby co-presence, available state, or source schedule Evidence.
- Multiple arriving guests or worker replacement duplicate a pending request, answer, or Evidence row.
- A declined or unavailable request later grants schedule knowledge.
- A request/response leaves a half-written event, request status, or owner Evidence record.
- Older definition 9 behavior changes or the existing automatic check-in communication is duplicated.

## Tasks

### Task 1: Version the journey and record the durable contract

**Files:** `world/scenarios/manifest.py`, `world/v3/persistence.py`, version-gate tests, `docs/decisions/0080-v3-direct-guest-reception-communication.md`, ADR index, Stage 7 roadmap.

- [x] Verify first-hotel definition 10/ruleset `v3.declared_hotel.v8` and document the direct request/response contract in a successor ADR amending 0071 and 0012.
- [x] Add a failing version-gate test proving definition 10/ruleset v8 admits the journey and definition 9/v7 does not.
- [x] Prove the new gate test fails when the capability function is removed, then restore it and verify the test passes.
- [x] Extend current first-hotel gates to preserve all definition-9/v7 capabilities; verify older gates remain unchanged.

### Task 2: Create an eligible guest question

**Files:** `world/codex.py`, `world/v3/choices.py`, packet validation, a domain-owned v3 reception-information module, `world/v3` tests.

- [x] Add a writer-path test for an arrived guest with no schedule Evidence and a co-present eligible receptionist who owns the Run schedule; include no-present, busy, missing/mismatched schedule and already-informed negatives.
- [x] Prove the positive guest-question test fails when the ask option is removed, then restore the behavior and verify it passes.
- [x] Add a typed guest option naming the visible recipient and one explicit question action. Applying it stores a stable Run-scoped request/event without changing meal orders, room assignment or check-in state.
- [x] Revalidate Run, owner, recipient, location, availability and schedule provenance under the same fenced transaction; reject stale or cross-Run selections without partial writes.

### Task 3: Give the named receptionist a separate choice

**Files:** the reception-information domain module, `world/v3/choices.py`, `world/v3/worker.py`, runtime due-choice discovery/rebuild, request model/migration, tests.

- [x] Write a reachable worker-path test proving the requested receptionist receives a response choice after the guest asks.
- [x] Persist a pending response with exact request/guest/receptionist identity and saved schedule source. Offer only `answer` or `decline`; answer returns the saved schedule, not a provider-created value.
- [x] Keep the response owner-scoped and available at the same logical time without running while the receptionist is serving another guest or has left the lobby. On unavailability, close the request with no knowledge transfer.
- [x] Make retries/replacement workers preserve one response request and one terminal outcome. A late answer after decline/unavailability fails closed.

### Task 4: Transfer only the answered schedule to the guest

**Files:** reception-information domain module, knowledge contracts/validation only if needed, `world/v3/choices.py`, history/API projectors, tests.

- [x] On answer, create one reported `meal_service_schedule` Evidence row for the guest with the exact saved windows, `learned_at` and `effective_at` equal to the response time, and the response event as source. Keep both question and response history owner-scoped; a decline remains private and creates no response event or Evidence.
- [x] Ensure the response event identifies sender and recipient and links causally to the guest request. Do not copy unrelated schedule/person facts.
- [x] Verify only the recipient's relevant later meal choice receives this fact; another guest's Evidence and the general event stream cannot inspect the value.
- [x] Verify the guest's person history attributes the fact to the named receptionist and response time. A decline/unavailability leaves no schedule knowledge.
- [x] Exercise owner and run-wide event projection scopes; full API projection checks remain in the final MySQL gate.

### Task 5: Verify the full journey and integrate

**Files:** versioned scenario gate, domain tests, integration tests, ADR, Stage 7 roadmap; frontend only if the current person history/detail view cannot display its source.

- [x] Cover guest ask, receptionist decline and absent knowledge; separately cover answer, owner history and a later relevant meal choice.
- [x] Inject a failure between answer event and Evidence write; prove the Run transaction rolls back and retry creates one complete answer.
- [x] Test a persisted pending response, repeat worker dispatch and a committed answer. Compare source, actor, time and Evidence uniqueness.
- [x] Verify the forward migration and root API integration after merge: migration 0114 is applied, the MCP reports schema current, and the typed API creates a definition-10 Run with saved defaults.
- [x] Update Stage 7 with the bounded result and limits. The completed scheduled-arrival plan's full scope is merged and its attention policy is promoted to ADR-0012.
- [x] Obtain fresh independent exact-head review, resolve findings, pass all four required exact-head CI checks, merge PR #419 to main, and fast-forward the root checkout.

## Acceptance

- An arriving guest without meal-hours knowledge can choose to ask a specific eligible receptionist physically co-present in the lobby before check-in.
- The receptionist makes a separate choice. Only an answer transfers the exact saved Run schedule as recipient-owned reported Evidence.
- A decline or pre-response loss of eligibility transfers no information; no receptionist is automatically substituted.
- Sender, recipient, fact, source and simulated time are traceable in durable source-linked history, and the fact reaches only the recipient's later relevant meal choices.
- Worker replacement and duplicate command processing preserve one request and at most one terminal response/Evidence chain.
- Definition 9/v7 and the automatic completed-check-in delivery remain unchanged; remote manager work offers remain unchanged.
- Controlled tests prove mechanics and privacy. They do not claim natural request/answer frequency.

## Task 6: Show delivered communication provenance in the recipient's personal history

**Current-main finding:** The answer writes a recipient-owned `reported` `meal_service_schedule` Evidence row linked to `v3.guest.meal_schedule_communicated`. The bounded person-history projection returns generic event kind/time and Evidence source/time/sequence, but omits event actors and payload. `PersonHistoryDetails` therefore cannot identify the receptionist or render the communicated schedule as a readable message. The run-wide event stream correctly excludes these person-scoped events and must continue to do so.

**Files:** `world/people/history_projections.py`, `world/v3/test_reception_communication.py`, `docs/api/openapi.yaml`, `frontend/src/app/simulationTypes.ts`, `frontend/src/features/simulation/PersonHistoryDetails.tsx`, `frontend/src/pages/SimulationPage.test.tsx`, this plan, Stage 7 roadmap and the v2 feature map.

- [x] Add a falsifiable API detail test for an answered question: only the recipient's person detail includes one communication history record with the saved meal windows, named receptionist, recipient, response time and source event sequence. The record is absent for a decline, another guest, the sender's detail and the run-wide event projection.
- [x] Prove the API test fails before adding the projection.
- [x] Add a narrowly scoped typed person-detail projection from the recipient's answered question and its recipient-owned Evidence. Validate the answer event and source identity; do not expose generic event payloads or add data to run-wide history.
- [x] Add a frontend assertion that displays the named sender, communicated meal windows and simulated communication time from the typed history record; prove the assertion fails before rendering is added.
- [x] Keep earlier definition/ruleset behavior unchanged and add no migration or new communication mechanics.
- [x] Declare the conditional response shape in OpenAPI as an optional PersonDetail field.
- [ ] Run focused and required repository checks. Obtain fresh independent exact-head review and merge through the standard PR lane.

### Additional acceptance

- The recipient's selected-person history states who told them, what meal-hour fact they received, when it was communicated, and which source event supports it.
- An unrelated person's detail and public run history do not contain the communication value or sender/recipient interaction.

## Stop Conditions

- If current packet flow cannot represent a named co-present recipient without exposing unrelated person state, stop and refine the typed boundary before coding.
- If the exact saved schedule fact cannot be sourced from the selected receptionist, do not substitute Run configuration directly into the guest packet.
- If a choice requires interrupting an active check-in service or waking an absent receptionist, stop; that behavior is outside this slice.
- If the worker cannot durably close a request on answer, decline or unavailability under the Run fence, do not expose a knowledge transfer.

# Decision Trace and Boundary Overview Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a viewer inspect what happened at a selected simulation boundary and follow a person's recorded trigger, private decision packet, answer and explicitly linked mechanical outcomes.

**Architecture:** Reuse the recorded `Moment`, `Decision`, `WorldEvent` and `Checkpoint` records. Add run-scoped, selected-boundary read projections and a compact UI overview with lazy person-level trace details. Record missing causal links at the event-producing code path where the cause is known; never infer causality from shared actors or timestamps. No alternate history store or new general social-story layer.

**Tech Stack:** Django, MySQL, React, Phaser, pytest, Vitest.

**Spec:** `.agents/specs/staff-duties-and-tasks.md`, `Decision-to-outcome trace`; ADR-0003, ADR-0012 and ADR-0013. No new durable architecture decision is expected; add or update an ADR only if the implementation changes the accepted persistence, replay or privacy contract.

**Execution Strategy:** `executing-plans` - boundary persistence, causal links, API projection and selected-moment presentation must agree on stable IDs and pre/post state semantics.

## Current Code and Evidence

- `Moment` stores `run`, `sequence`, simulated `time`, status, the pre-decision frozen `snapshot`, expected request IDs, `created_at` and `committed_at`. A committed `Checkpoint` is one-to-one with the moment and contains the post-evolution snapshot.
- `Decision.request` contains the frozen person ID, clock, context, offered options and semantics; `Decision.answer` stores the selected option and provider evidence. There is no stored private Jev chain of thought.
- `WorldEvent` stores a run-scoped sequence, optional moment relation and event payload. Event payloads use source event and option identifiers in several flows, while direct decision-request provenance is not uniform. Passive observers are recorded on movement events and in owner-scoped history/observation records.
- `run_detail` already reports the last 20 boundaries, creation-to-commit wall duration and decision counts. Its simulated `game_seconds` currently measures the gap forward to the next boundary, not the gap since the previous boundary. Correct this semantic for the selected-boundary view and test first-boundary behavior.
- `playback` loads the committed checkpoint by run and moment sequence, then events for that same moment. `PersonDetail` shows the latest run checkpoint and a paginated decision history; it does not yet provide a selected-moment trace. `Timeline` lists individual events with expandable raw payloads.
- The active ruleset was v14 on merged main `00a58a6`; this implementation introduces v15 as the current ruleset while retaining v14's existing handler for recorded runs. Only v15 decision-emitted events add direct decision IDs. The person-state context semantics remain v14 because that contract did not change. `Decision-to-outcome` data must remain person-scoped. Stage 6g separately owns long-run performance and broader query/index work; do not use 6e to redesign storage or add speculative indexes.
- Real v14 data confirms both the opportunity and the gap. Run `a647bbba-9915-4881-99d3-c5a680aee83b` has 11 committed boundaries and a complete guest-request/forward/manager-offer/worker-response/room-access chain. Its decision requests retain each person's reason, observation and offered choices; event payloads retain some `source_option_id` and `source_event_id` values, but not a uniform decision-request link. Run `3a3c5859-5109-4617-8c9b-893f68f85cf0` includes interrupted travel and completed activities. A decision to change approach at boundary 2 emits a `travel_interrupted` event with activity ID but no direct decision request/option IDs. Observer lists live on the event, while the frozen request separately carries the deciding person's observations. The two sources should be presented as related evidence without conflating them.
- A broad local run-list query sorted full `SimulationRun` rows and reproduced MySQL error 1038. The 6e API must select bounded identifiers and moment-scoped data; general run-list/checkpoint query cleanup remains in 6g.

## Global Constraints

- Show only persisted context, decisions, events, observations and outcomes. Never present Jev private reasoning or invent a causal link.
- Separate a decision's frozen pre-decision state from the post-commit checkpoint shown by playback. Label both when both are visible.
- Passive observation is not a Jev wakeup. Show who actually observed an event only from recorded observer/recipient data; do not derive witnesses from room occupancy.
- Keep requests person-scoped and run-scoped. A sequence from another run, an unknown person or an uncommitted moment must not return another record.
- Represent incomplete, refused, failed, interrupted, deferred and completed work distinctly. A movement intention is not an arrival, and an activity start is not its completion.
- Measure boundary wall time as `committed_at - created_at`; it includes Jev/provider waits and persistence. Do not label it engine CPU time.
- Preserve deterministic replay and same-boundary ordering. Use existing run/sequence and moment IDs; do not make client-side joins across unrelated runs.
- Clear disposable runs if a snapshot ruleset change becomes necessary. Add a version only when persisted simulation state or deterministic recorded event semantics change; a read-only projection alone does not require a snapshot bump.
- Keep any long-duration population test behind the existing `integration` marker.

## Task 1: Audit the trace contract and representative records

**Files:**
- Inspect: `backend/simulation/models.py`, `services.py`, `replay.py`, `worker.py`
- Inspect: `backend/simulation/domain/v14/`, especially event creation, observation capture and task/communication outcomes
- Inspect: playback, person-detail, run-detail and event API tests

**Produces:** An implemented-record map for boundary, decision, observation, event and outcome edges. Update the spec or this plan only if the code audit finds a real contract gap.

- [x] Trace one current v14 recorded flow from trigger/observation through a frozen decision request, answer, engine event and resulting checkpoint. The 180-second real-Jev run proves the chain; event IDs and source fields are recorded above. The missing decision-request/selected-option edge on direct action outcomes is the concrete gap.
- [x] Inspect one passive observation and one event that wakes a decision. The frozen request stores observations and decision reasons separately; movement/event payloads store actual observer IDs. Person history retains owner-specific observation evidence.
- [x] Inspect an interrupted or unfinished activity and a completed activity. The 60-minute run includes completed activities; both runs include interrupted travel/activity and deferred work. Activity ID/progress/outcome exist, but a decision-caused interruption lacks direct decision provenance.
- [x] Fork a v15 ruleset as the sole current version. Uniformly recording decision request/option IDs on events emitted while resolving a selected decision changes the deterministic event record, so replay under v14 must remain unchanged. API-only reads remain compatible with older optional event fields.
- [x] Keep ADR-0003 and ADR-0012 as the architectural basis. This implements their existing replay and sourced-observation choices; it does not select a new persistence/privacy architecture.

## Task 2: Add the selected-boundary summary API

**Files:**
- Modify: `backend/simulation/api.py` and URL registration
- Test: `backend/tests/test_api.py` and focused boundary-trace API tests

**Projection:** Provide one run-scoped endpoint for a selected committed boundary. Include sequence, scenario clock, elapsed seconds since the previous committed boundary (initial boundary measured from the run's initial state), end-to-end wall seconds, number of decision packets, reason-grouped participant summaries, and events recorded for that exact moment. Provide stored observers/recipients and causal IDs from event payloads without embedding all decision contexts in the overview response.

- [x] Resolve the moment by `(run, sequence)` and require committed status. Return a clear not-found/conflict result for unknown or uncommitted boundaries; never resolve by sequence alone.
- [x] Compute elapsed simulated time from the preceding committed boundary; verify the initial boundary against `run.initial_state['time']`. Keep event timestamps exact.
- [x] Compute processing duration from the selected moment's `created_at` and `committed_at`, preserving null for an unfinished boundary.
- [x] Group recorded decisions by their frozen reason metadata and expose only participant identity, request ID and summary counts. Keep full context/options for a selected-person detail call.
- [x] Load events by selected moment ID and stable sequence. Expose actual actors, recorded observers/recipients and exact causal identifier fields; distinguish events without direct decision links.
- [x] Derive observations from stored observer/recipient records and the person's history delta; link decision wakeups only when the next frozen packet names the same observation event ID.
- [x] Avoid materializing checkpoint JSON in a sort. Keep queries bounded to the selected moment, its adjacent prior/next boundary and that moment's decisions/events.
- [x] Add negative tests for cross-run sequence access and uncommitted/open boundaries. Missing decision answer and causal-edge behavior are verified in the person trace task. Do not fabricate an event link when actors and timestamps happen to match.

## Task 3: Add a person trace projection for a selected boundary

**Files:**
- Modify: `backend/simulation/api.py` and URL registration
- Modify only if needed: versioned v14/v15 event-emission paths identified in Task 1
- Test: backend boundary/decision trace tests and replay/fork tests

**Projection:** A person-specific detail resource returns that person's pre-decision frozen context, feasible options and recorded answer for the selected boundary, plus their historical before/after view and directly linked observations, activities, tasks, movements, messages and events. It must not return another person's private decision context.

- [x] Return the request's actual offered options and saved answer; represent unanswered requests as pending and expose only a provider failure recorded against that exact request ID.
- [x] Connect an event to a decision only through explicit request/option IDs stored by the resolver. Include same-person events with absent IDs as unlinked; never infer a decision cause from actor/time overlap.
- [x] Follow `source_event_id`, source activity/task IDs and task/activity IDs through a bounded set of selected and immediately adjacent boundaries in stable order.
- [x] Preserve passive observations with their owner and source event, separately from wakeup reasons. The overview marks a wakeup only when the next packet has the same observation ID and `perceived_event` reason.
- [x] Add direct decision IDs at the selected-option resolver boundary and register v15 as current. The simulation version comes from one v15 constant and feeds scenario state, registry key, request envelope and Jev decision contract; context semantics remain v14. v14's stored event shape remains unchanged.
- [x] Cover direct decisions with and without events, pending and failed open requests, owner-scoped packet privacy, passive observations, an interrupted activity, adjacent explicit event links and simultaneous people in one boundary.
- [x] Prove the direct-edge assertion fails when the resolver omits the provenance fields, then restore it. The API privacy assertion excludes a sibling decision packet from the selected person's trace.

## Task 4: Build the boundary overview and person trace UI

**Files:**
- Add or modify: `frontend/src/components/BoundaryOverview.tsx`
- Modify: `frontend/src/components/HotelPlayback.tsx`, `Timeline.tsx`, `PersonDetail.tsx` only where the selected-boundary interaction requires it
- Modify: `frontend/src/types.ts` and styles
- Test: boundary overview and playback/person detail component tests

- [x] Show boundary sequence, exact scenario time, elapsed game seconds since the preceding boundary and measured wall processing seconds. Label the initial state, open boundaries and post-commit checkpoint explicitly.
- [x] Show decision groups by recorded reason and person, keeping context/options collapsed until a person/decision is selected.
- [x] Expand events to show actors, recorded observers/recipients, source links and downstream outcomes. Distinguish passive observation, decision wakeup and unlinked events.
- [x] Present the frozen decision context as evidence, choices as offered options and the selected answer as the recorded choice. Display recorded provider failure evidence only when it identifies the request.
- [x] Link selected people from a boundary to the Phaser map selection and display that boundary's historical trace beside the map without silently substituting current state.
- [x] Test the initial state, passive observations, open requests, recorded provider failure, multiple people with different reasons, unavailable causal links, adjacent linked outcomes and interrupted activity. Retain raw request and event payloads in expandable details.

## Task 5: Validate with saved and bounded live behavior

- [x] Run focused backend trace/API/replay tests and existing decision/observation/event tests; run frontend boundary/playback/person tests and production build. No full-suite run unless a focused test exposes a dependency outside the selected set.
- [x] Inspect a bounded, saved 100-person v14 run with request/task and observed movement records. It includes an interrupted travel activity and passive observations. The saved v14 records do not have direct decision IDs; the v15 deterministic worker/replay test supplies the direct-link evidence. No new Jev request was needed for these validations.
- [x] Confirm multiple distinct triggers, passive observation, a real recorded Jev packet, a direct outcome chain and an interrupted activity without hidden knowledge or inferred causality. The live run is legacy v14 evidence; direct decision links are separately verified from v15 persisted events.
- [x] Confirm the new tests use local deterministic records/mocked providers and do not add a population integration test or paid Jev call to normal test discovery.
- [x] Update this plan, the 6e roadmap row and dashboard checkboxes after merge and fresh review. PR #41 merged as `21b90d2`.
- [x] Obtain fresh exact-head subagent review against `REVIEW.md`, ADR-0003, ADR-0012 and any applicable new version decision; fix material findings, publish the PR, mark ready after focused validation and review, merge, then fast-forward the checkout to `main`. PR #41's final reviewed head was `bae097c`; merged main is `21b90d2`.

## Acceptance

- A viewer can select a recorded boundary and understand its order, clock, elapsed simulated interval, measured end-to-end wall duration, events, decisions by reason, observations, interruptions and activity outcomes.
- For a selected person, the UI shows the actual frozen context, choices and answer and follows recorded causal links to resulting events or activities.
- Passive observations remain separate from decision wakeups, and personal context/knowledge remains scoped to its owner.
- Missing causal links are visible as missing. The UI does not infer motives or claim causation from same actors, room occupancy or timing.
- Historical pre-decision and post-commit state are distinguished, and failed, pending, deferred, interrupted and completed outcomes remain accurate.
- API reads are bounded to the selected boundary and direct causal neighbors, ownership/run checks are enforced, and replay/version behavior remains deterministic.

## Review Focus

- Verify v15 is the only current ruleset and that API, worker capability, scenario creation, replay and tests agree on the version.
- Confirm decision IDs are attached only to events emitted by that exact recorded decision, while deterministic time-advance events keep their activity/task/event sources and are not attributed by actor/time coincidence.
- Check run and person scoping, pre-decision versus post-commit semantics, observer privacy, empty/uncommitted boundaries, ordering and the user-visible distinction between passive observation, decision wakeup and actual engine outcome.
- Ensure the boundary read path does not sort or load full checkpoint JSON, and that any displayed causal chain uses persisted identifiers only.

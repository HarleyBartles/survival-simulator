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
- The active ruleset is v14 on merged main `00a58a6`. `Decision-to-outcome` data must remain person-scoped. Stage 6g separately owns long-run performance and broader query/index work; do not use 6e to redesign storage or add speculative indexes.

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

- [ ] Trace one current v14 recorded flow from trigger/observation through a frozen decision request, answer, engine event and resulting checkpoint. Identify exact stored IDs for every edge; explicitly list any edge that is currently absent.
- [ ] Inspect one passive observation and one event that wakes a decision. Confirm the stored records distinguish an observation from a wakeup and preserve only the observer's own knowledge.
- [ ] Inspect an interrupted or unfinished activity and a completed activity. Confirm progress, outcome and causal source are stored separately.
- [ ] Decide from the audit whether event-emission changes are needed. If a new persisted state or deterministic event field changes replay semantics, fork a v15 ruleset and register it as the sole current version; otherwise keep v14. Do not bump versions for API-only projection changes.
- [ ] Keep ADR-0003 and ADR-0012 as the architectural basis unless the audit identifies a genuinely new persistence or privacy decision.

## Task 2: Add the selected-boundary summary API

**Files:**
- Modify: `backend/simulation/api.py` and URL registration
- Test: `backend/tests/test_api.py` and focused boundary-trace API tests

**Projection:** Provide one run-scoped endpoint for a selected committed boundary. Include sequence, scenario clock, elapsed seconds since the previous committed boundary (initial boundary measured from the run's initial state), end-to-end wall seconds, number of decision packets, reason-grouped participant summaries, and events recorded for that exact moment. Provide stored observers/recipients and causal IDs from event payloads without embedding all decision contexts in the overview response.

- [ ] Resolve the moment by `(run, sequence)` and require committed status. Return a clear not-found/conflict result for unknown or uncommitted boundaries; never resolve by sequence alone.
- [ ] Compute elapsed simulated time from the preceding committed boundary; verify the initial boundary against `run.initial_state['time']`. Keep event timestamps exact.
- [ ] Compute processing duration from the selected moment's `created_at` and `committed_at`, preserving null for an unfinished boundary.
- [ ] Group recorded decisions by their frozen reason metadata and expose only participant identity, request ID and summary counts. Keep full context/options for a selected-person detail call.
- [ ] Load events by selected moment ID and stable sequence. Expose actual actors, recorded observers/recipients and exact causal identifier fields; distinguish events without direct decision links.
- [ ] Avoid materializing checkpoint JSON in a sort. Keep queries bounded to the selected moment, its adjacent prior boundary and that moment's decisions/events.
- [ ] Add negative tests for cross-run sequence access, unknown person, uncommitted/open boundary, missing answer and missing causal identifiers. Do not fabricate an event link when actors and timestamps happen to match.

## Task 3: Add a person trace projection for a selected boundary

**Files:**
- Modify: `backend/simulation/api.py` and URL registration
- Modify only if needed: versioned v14/v15 event-emission paths identified in Task 1
- Test: backend boundary/decision trace tests and replay/fork tests

**Projection:** A person-specific detail resource returns that person's pre-decision frozen context, feasible options and recorded answer for the selected boundary, plus their historical before/after view and directly linked observations, activities, tasks, movements, messages and events. It must not return another person's private decision context.

- [ ] Return the request's actual offered options and saved answer; mark unanswered requests as pending and failed provider attempts using recorded status/evidence.
- [ ] Connect an event to a decision only through an explicit request/option ID stored by the resolver. Where a direct link is unavailable, return it as unlinked instead of guessing from actor/time overlap.
- [ ] Follow `source_event_id`, activity/task IDs and explicit outcome IDs in stable order, with a bounded graph for the selected boundary and directly adjacent causal records.
- [ ] Preserve passive observations with their owner, source event and observed time, separately from wakeup reasons. Do not send passive notices to the decision list unless they were actually decision-triggering.
- [ ] If Task 1 establishes a missing engine-side edge, add it at the action/event-producing point, store both the decision request ID and selected option ID where available, and ensure deterministic outcomes remain replayable. If required, implement the v15 single-current-version fork, update API/worker/version assertions together and clear incompatible test runs.
- [ ] Test a completed request/task chain, a passive observation, an interrupted or unfinished activity, a no-event decision and a same-boundary conflict. Each case must use persisted or deterministic domain records, not a tautological projection fixture.
- [ ] Prove the test for a missing decision edge fails when the resolver omits that edge, then restore it. Prove owner-scoped trace output excludes another person's private packet.

## Task 4: Build the boundary overview and person trace UI

**Files:**
- Add or modify: `frontend/src/components/BoundaryOverview.tsx`
- Modify: `frontend/src/components/HotelPlayback.tsx`, `Timeline.tsx`, `PersonDetail.tsx` only where the selected-boundary interaction requires it
- Modify: `frontend/src/types.ts` and styles
- Test: boundary overview and playback/person detail component tests

- [ ] Show boundary sequence, exact scenario time, elapsed game seconds since the preceding boundary and measured wall processing seconds. Clearly label incomplete/open boundaries and the post-commit checkpoint state.
- [ ] Show decision groups by recorded reason and person, keeping context/options collapsed until a person/decision is selected.
- [ ] Expand events to show exact actors, actually recorded observers/recipients, source links and downstream outcome links. Clearly label passive observation, decision wakeup and unlinked event cases.
- [ ] Present the frozen decision context as evidence, choices as the offered options and the selected answer as the recorded choice. Do not display invented motives.
- [ ] Link a selected person/event to the Phaser map and historical person panel without replacing the selected moment with current checkpoint state silently.
- [ ] Test empty boundaries, passive-only boundaries, unanswered/open boundaries, multiple people with different reasons, unavailable links and interrupted/unfinished activity display. Keep raw event/request detail available for inspection.

## Task 5: Validate with saved and bounded live behavior

- [ ] Run focused backend trace/API/replay tests and existing decision/observation/event tests; run frontend boundary/playback/person tests and production build. No full-suite run unless a focused test exposes a dependency outside the selected set.
- [ ] Inspect an existing bounded v14 run with multiple people and a request/task or observed movement flow. If no run contains an interrupted/unfinished activity plus passive observation, create a bounded run or deterministic recorded fixture that does, and label which evidence is provider-driven versus constructed.
- [ ] Confirm multiple distinct triggers, at least one passive observation, one real decision packet, one direct outcome chain and one interrupted or unfinished activity are shown without hidden knowledge or inferred causality.
- [ ] Confirm normal test discovery excludes any long population/integration run; no paid Jev call occurs in automated tests.
- [ ] Update this plan, the 6e roadmap row and dashboard checkboxes. Mark complete only after implementation is merged and fresh-reviewed.
- [ ] Obtain fresh exact-head subagent review against `REVIEW.md`, ADR-0003, ADR-0012 and any applicable new version decision; fix material findings, publish a draft PR, mark ready only after green focused validation and review, merge, then fast-forward the checkout to `main`.

## Acceptance

- A viewer can select a recorded boundary and understand its order, clock, elapsed simulated interval, measured end-to-end wall duration, events, decisions by reason, observations, interruptions and activity outcomes.
- For a selected person, the UI shows the actual frozen context, choices and answer and follows recorded causal links to resulting events or activities.
- Passive observations remain separate from decision wakeups, and personal context/knowledge remains scoped to its owner.
- Missing causal links are visible as missing. The UI does not infer motives or claim causation from same actors, room occupancy or timing.
- Historical pre-decision and post-commit state are distinguished, and failed, pending, deferred, interrupted and completed outcomes remain accurate.
- API reads are bounded to the selected boundary and direct causal neighbors, ownership/run checks are enforced, and replay/version behavior remains deterministic.

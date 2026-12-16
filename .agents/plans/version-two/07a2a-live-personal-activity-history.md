# Stage 7a.2a: Live personal activity history

Status: JIT plan refreshed against merged v2 commit `00563f4ac00697ffb07c0b538641b3040646e896` after PR #75. The plan implements the accepted bounded scope in [Live personal history and perception](../../../docs/v2/live-personal-history-and-perception.md). Same-time bystander perception, doors, spatial attention and relationship inference are explicitly later work.

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to complete this plan task by task.

**Goal:** Give each person compact, private, source-linked evidence of their own completed, failed or interrupted activities and already-modeled room-visit interactions actually delivered to them. Make that evidence available to later eligible frozen decisions without waking people for passive knowledge changes.

**Architecture:** Reuse the existing `WorldEvent` plus owner-scoped `Evidence` model. Persist each owner experience in the same run transaction as its source event and before any same-boundary decision is frozen. Enforce a stable event/owner/fact identity in MySQL. Project only the owner's latest bounded evidence through the existing typed packet. Existing current-understanding claims remain separate from raw experiences. No observer simulation, event bus, out-of-band materializer or Jev context-ranking layer is added.

**Tech Stack:** Django 6.1, MySQL, Pydantic evidence/decision contracts, SimPy activity events, React person inspection, and the verified local System One provider with hosted Jev fallback for live acceptance.

**Spec:** [Stage 7a.2a roadmap](../../roadmaps/version-two/roadmap.md#current-sequence), [live personal history and perception design](../../../docs/v2/live-personal-history-and-perception.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [feature map](../../roadmaps/version-two/feature-map.md), [ADR-0012](../../../docs/decisions/0012-record-observed-co-presence-as-causal-events.md), [ADR-0019](../../../docs/decisions/0019-time-bounded-person-evidence.md), [ADR-0020](../../../docs/decisions/0020-person-specific-current-understanding.md), [ADR-0023](../../../docs/decisions/0023-persist-scoped-room-visit-requests.md), [ADR-0026](../../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md), and [ADR-0027](../../../docs/decisions/0027-event-scoped-personal-evidence-identity.md).

**Execution Strategy:** `executing-plans` - the evidence vocabulary, activity and interaction event persistence, run transaction, frozen packet, privacy projection and playback-facing person detail share one contract. Keeping one implementation context avoids handoffs between event owners; the closest alternative, subagent-driven development, would split tightly coupled privacy and transaction semantics without independent delivery value. The active goal already authorizes inline execution.

## Global Constraints

- A `WorldEvent` records what happened. `Evidence` records only what its named owner experienced, observed directly as a modeled participant, or was actually told. Keep world state, personal evidence and current understanding separate.
- Activity outcomes create evidence for the activity owner only. Do not create evidence for co-located people, route observers, indirect witnesses, or people merely present in a room.
- Record only the existing room-visit request delivered to its requester/actual occupants, each person's own recorded response, and a refusal/deadline outcome actually delivered to the housekeeper. A selected `ignore` is that guest's explicit private response, not permission. A still-pending response at deadline is unanswered and creates no guest response fact. Silence is not an answer and never proves a room is vacant.
- Use the existing event simulation time as both learned and effective time for a contemporaneous personal experience. Preserve the source event foreign key and causal links. Evidence must be written before same-time decisions freeze.
- Event and evidence creation must be inside the same run boundary transaction. A failed transaction leaves neither state nor event nor evidence. No mutable-location reconstruction after the event.
- Give event-scoped evidence a database-enforced stable identity on `(event, owner, subject kind, subject code, predicate)`. A repeat with identical meaning is idempotent; a conflicting repeat must fail visibly rather than rewrite history.
- Keep the current latest-30 owner evidence projection and separately sourced current-understanding projection unless measurements prove a concrete defect. Measure history and packet size after adding live evidence. Do not silently change a frozen packet, truncate, summarize, or drop fields to satisfy System One. Context refusal uses the existing same-packet Jev fallback or visible failure path.
- Evidence updates never cause a decision by themselves. Existing event/activity triggers decide who is already eligible for a decision; owner evidence is context only.
- Do not add a general sensory/attention model, bystander observations, global door-state model, relationship scoring, shared narratives, outbreak behavior, SLM summaries, or relevance ranking.
- Keep extended performance and restart diagnostics out of the regular full test path. Preserve run/provider identity and owner privacy in any UI or scratch report.

## Review Focus

- A completed, failed, or interrupted activity gives exactly its owner one source-linked experience, while an arrival, travel segment, unrelated event or another person's activity creates none. Cover in Tasks 2 and 4.
- Only the requester's actual room-visit participants receive request evidence; response evidence is scoped to the responder, and the housekeeper learns only an explicitly delivered aggregate result. A deliberate `ignore` is recorded as that person's response, while an unanswered timeout creates no guest response fact. No silence-to-vacancy inference. Cover in Task 3.
- Evidence insertion failure after event generation rolls the complete boundary back. A repeated source event/fact cannot create a duplicate or rewrite an existing value. Cover in Tasks 1, 2 and 4.
- New evidence is available to a decision frozen at that same simulation time, but cannot alter a prior frozen packet or appear in another person's packet. Cover in Task 4.
- Added history remains bounded and fits the measured local context where eligible; any hosted fallback is recorded distinctly from successful local admission. Measure in Task 5.

## Current Code Seams

- `world/engine.py` emits `activity_completed`, `activity_failed`, `activity_interrupted`, and `staff_task_completed` at logical boundaries. Activity outcomes include the activity ID/code and location; this is a source event, not yet owner evidence.
- `world/services.py::advance_run` updates state and bulk-creates all boundary events inside one revision-checked transaction, then creates room-visit requests and freezes decisions before commit. This is the atomic insertion point for ordinary activity outcomes.
- `create_room_visit_request` creates one request event with actors for the requester and occupants found in the room at the event time. `RoomVisitResponse` records individual decisions; explicit refusals and deadlines can be delivered to the housekeeper. Silence and bystanders have no positive evidence.
- `Evidence`, `EvidenceRecord`, and `KnownEvidence` in `world/models.py` and `world/knowledge.py` already carry owner, subject, predicate, value, kind, source, learned/effective time, source event and correction provenance. `_knowledge_for_people` freezes the latest 30 owner records; `_current_evidence_for_people` projects only current world-status claims separately.
- `world/rules.py::project_knowledge` and `DecisionPacket.known_evidence` already provide a typed, person-scoped packet. `frontend/src/App.jsx` displays the selected person's evidence, but currently omits subject kind/id from the evidence card.
- `world/test_services.py`, `world/test_rules.py` and `world/test_api.py` own the service transaction, projection and API privacy tests. The schema has no event/owner/fact uniqueness constraint yet.

## Tasks

### Task 1: Define evidence vocabulary and immutable event identity

**Files:**
- Modify: `world/knowledge.py`
- Modify: `world/codex.py`
- Modify: `world/models.py`
- Create: `world/migrations/0028_unique_event_owner_evidence.py` (use the next actual migration number after refreshing the tree)
- Test: `world/test_rules.py` or a focused `world/test_knowledge.py`

**Interfaces:**
- Consumes: existing Evidence model, typed knowledge packet and source-linked WorldEvent.
- Produces: canonical predicates for activity outcomes and room-visit experiences, plus a database uniqueness constraint for event-scoped owner facts.

- [x] Add focused tests first for the canonical evidence predicates, existing subject/kind contract, and duplicate `(event, owner, subject_kind, subject_code, predicate)` rejection. Include two distinct predicates for the same event/owner to prove the constraint does not collapse distinct facts. The negative test first failed with `IntegrityError not raised` before the constraint was implemented, then passed after the migration.
- [x] Confirm the live MySQL database has no conflicting historical duplicate keys before applying the migration; do not edit migration history or delete runs to evade a constraint. Verified the grouped duplicate query returned no rows.
- [x] Add typed names and codex descriptions for the bounded experience facts and their value meanings. Do not scatter predicate strings across event handlers or invent person facts from the world payload.
- [x] Add a composite unique constraint for `(event, owner, subject_kind, subject_code, predicate)`. Keep `event` nullable: MySQL permits multiple rows with `NULL` in a unique key, so source-less generated/bootstrap evidence and corrections remain representable while event-scoped facts are unique. Ensure distinct activity or interaction predicates remain representable.
- [x] Generate the forward Django migration, inspect it, apply it to the local schema and verify `/api/health/` reports `schema: current`. Do not add a second hand-maintained schema version.

### Task 2: Persist each person's terminal activity experience atomically

**Files:**
- Modify: `world/services.py`
- Test: `world/test_services.py`

**Interfaces:**
- Consumes: typed terminal activity events and the uniqueness rule from Task 1.
- Produces: one compact `EXPERIENCED` Evidence row for the activity owner, linked to the actual terminal event and written before decision freezing.

- [x] Add a focused failing test for owner-only evidence from a completed ordinary activity, with exact `learned_at == effective_at == event.simulation_time`, source event identity and the semantic activity/outcome/known target fields. Confirm it fails before the evidence writer exists, then restore the behavior.
- [x] Cover failure and interruption, including staff work completion and interruption during a delivered room-visit sequence. Use the typed reason only when the event already establishes what its owner knew; do not serialize raw hidden engine state or unbounded exception text.
- [x] Persist terminal activity evidence in `advance_run`'s revision-checked transaction after source events are persisted and before `freeze_decisions`. Skip travel and arrival events. Do not create evidence from current co-location or from status alone without its matching source event.
- [x] Prove a failure during evidence insertion rolls back run time/revision, activity transition, event and Evidence together. Prove retry/replay after a committed boundary leaves one source-linked owner fact.
- [x] Verify the owner is already in the relevant decision wake set for these terminal outcomes; adding evidence does not create extra wakeups or decisions.

### Task 3: Record only delivered room-visit participant experience

**Files:**
- Modify: `world/services.py`
- Test: `world/test_services.py`

**Interfaces:**
- Consumes: current RoomVisitRequest participants, RoomVisitResponse records and explicit delivered refusal/deadline outcomes.
- Produces: owner-scoped request and response evidence without inventing conversation or awareness.

- [x] Add negative tests showing an off-room guest, a bystander, and a guest in another room receive no request evidence; an unanswered deadline creates no response fact or room-vacancy claim. Record explicit `ignore` as the guest's own response without treating it as permission. Temporarily broaden recipient selection to include an off-room guest and prove the privacy negative test catches it; restore the owner/recipient restriction.
- [x] Record the request for the actual requester and occupants represented by the persisted request/response records, linked to the request event. Record each guest's own allow, refuse, or ignore response against their `room_visit_response_recorded` event.
- [x] Record an aggregate `permission_not_granted` result for the housekeeper only when the refusal/deadline event lists the housekeeper as an actor; do not reveal individual response identities or expose another occupant's private state.
- [x] Record the housekeeper's `room_cleaning_started` as an all-occupants-allowed result only because the existing source event explicitly says `all_occupants_allowed`; do not infer which individual allowed entry from this aggregate outcome.
- [x] Keep the response choice and same-boundary event/evidence transaction atomic. Ensure evidence is present before any consequent requester decision freezes, and that it creates no new wakeup beyond the current response/deadline rules.

### Task 4: Preserve packet, privacy and inspection behavior

**Files:**
- Modify: `frontend/src/App.jsx` only if needed to make the existing selected-person evidence readable; keep person evidence owner-scoped.
- Test: `world/test_services.py`, `world/test_api.py`, `world/test_rules.py`

**Interfaces:**
- Consumes: persisted personal activity and interaction evidence from Tasks 2-3.
- Produces: future frozen decisions with bounded owner history and a clear person-detail evidence trace.

- [x] Test that same-time owner evidence is in the next frozen packet and visible in that owner's `known_evidence`; a request frozen before the experience retains its exact prior JSON packet after later evidence is added.
- [x] Test that another person's request and person-detail endpoint cannot retrieve the owner evidence, even when both share a party, room, or interaction event.
- [x] Test that event/owner/fact uniqueness rejects a duplicate without mutating the original value/source, while a different fact on the same event remains allowed. The same negative test must fail when the database constraint is removed, not only when a helper validates its own input.
- [x] Preserve the separate current-understanding projection and its road/status claims when activity experiences fill the 30-item evidence window. If a relevant claim is lost or the local packet fails admission, record the exact failure and resolve it within this slice only if the accepted design provides a non-lossy bounded path; never truncate a frozen packet.
- [x] Make the UI evidence card identify subject kind/id and predicate in plain language. Do not show an owner's private packet on another person's detail.
- [x] Keep an already-saved answer reusable and do not send it back to local System One or Jev when continuing a partially answered boundary.

### Task 5: Measure bounded history growth and run live acceptance

**Files:**
- Modify: `docs/v2/live-personal-history-and-perception.md` only to record clarified implementation limits, if the current design text is inaccurate.
- Modify: `.agents/roadmaps/version-two/feature-map.md`
- Modify: `.agents/roadmaps/version-two/roadmap.md`
- Modify: this plan's checkboxes with verified evidence
- Keep run aggregates in: `Z:\_agent-scratch\survival-simulator\`

**Interfaces:**
- Consumes: committed activity/participant evidence, provider admission and person inspection.
- Produces: finite evidence-backed 7a.2a disposition, and a reviewed PR that unblocks the JIT plan for 7a.2b singleton handling.

- [x] Run three fresh 100-person scripted seeds from 18:00 through 19:00. Runs 174-176 reached target; decisions, outcomes, owner Evidence counts, packet size, max history/person, engine/advance time and duplicate/foreign-owner audits are recorded in the off-repo acceptance report. This is diagnostic, not calibration.
- [x] Run real local-System-One acceptance through a completed activity and the owner's next decision using that evidence. Run 178 showed Andrea Tyler's completed water activity in her next frozen packet and person panel. Record provider/fallback counts, exact token measurements, context proximity and a causal chain in the off-repo report. No live failure/interruption/room-visit case occurred; targeted engine/API coverage exercises those paths. Do not claim full-day behavior or provider quality.
- [x] Demonstrate recovery on committed evidence: Run 179 preserved 58 timed activities and 37 unique committed evidence/event pairs during a partially answered decision batch. After restarting Django and waiting for the 180-second claim lease, 19 saved answers retained one attempt and were reused; all 33 decisions applied. External provider response-before-persist remains uncertain; this does not establish exactly-once delivery.
- [x] Inspect available completed cases and owner privacy. Confirm from focused service/API coverage that failed/interrupted and room-visit request/refusal/timeout cases are constrained as specified. Those cases did not appear in the short live runs; no bystander inference or passive wakeup was added, and current understanding remains a separate projection.
- [x] Save aggregate evidence and limitations to `Z:\_agent-scratch\survival-simulator-4b5047d9\codex-v2-7a2a-live-personal-history-b9137fd4\07a2a-live-personal-activity-history\task-5-acceptance-results.md`. Update the feature map and roadmap with actual findings and follow-up. No population calibration or local/hosted quality equivalence is claimed.
- [x] Run focused Django coverage (`world.test_rules`, `world.test_services`, `world.test_api`, and any new focused evidence module), `manage.py check`, migration drift check, frontend lint/build and `git diff --check`. Results: 123 tests passed; Django check clean; no migration changes; frontend lint/build clean; diff check clean. Extended multi-seed and restart runs remain outside the regular test path.
- [x] Obtain a fresh exact-head independent Luna review and merge PR #76 to `codex/version-2-simpy` at `28d43ac`; fast-forward the v2 checkout before planning Stage 7a.2b. Focused backend checks, migration checks, Django check and frontend lint/build were green; review findings were resolved and the exact head re-reviewed green.

## Exit Conditions

Stage 7a.2a is complete in PR #76, merged to `codex/version-2-simpy` at `28d43ac` with a fresh exact-head green review and a fast-forwarded checkout. The database identifies event-scoped personal facts without duplicates; activity outcome facts are owner-only; room-visit evidence is limited to modeled delivered participants and their own responses; evidence and source events commit atomically before affected choices freeze; latest-30 retrieval and current-understanding separation fit measured System One context; packet history remains private and frozen; recovery resumes committed evidence and saved answers without re-evaluating saved answers; and scripted plus live-provider results are recorded with limitations. This stage does not implement bystander attention, calibrated perception, relationships, door state, SLM context ranking, meal service, full-day acceptance or population calibration.

# Stage 3 JIT: Owner-scoped notice-board candidate exposure

> **For agentic workers:** Use `executing-plans` for this tightly ordered implementation; its exact plan and source-order gates have passed.

**Goal:** Record, once per guest and the latest eligible reception-board guest notice at advance start, a source-linked candidate opportunity when a later persisted arrival places that guest at the board location, without making the guest aware of the notice or creating a decision.

**Status:** Source implementation and focused validation are complete on the Stage3 branch from `main@5781f5b41cf350562a11069597d71870ccb09793`. The exact plan review passed, the Stage 2 02j overlap map was sent, and the manager assigned Stage3 implementation before Stage2's packet seam work; Stage2 must refresh/re-review 02j after this slice merges. The first exact-head source review found a missing ADR/index entry and stale gate wording. ADR-0046 and this status refresh are now included; fresh exact-head review, PR admission and merge remain pending. This is not a completion claim for attention, observation, reading, belief or notice effects.

**Architecture:** At each `advance_run` start, capture the sequence watermark and select the latest eligible guest-audience post already persisted for the configured reception board, matching the current board-reading path. Pair that post with later same-run guest arrivals at the reception board location. Persist an idempotent, owner-attributed candidate record linking both source events. Candidate exposure is an engine opportunity record under [ADR-0046](../../../docs/decisions/0046-owner-scoped-board-candidate-opportunities.md), not personal Evidence: attention, observation, reading, interpretation and decision remain separate future facts.

**Tech Stack:** Django ORM, MySQL, existing `WorldEvent` and `Evidence` provenance, current typed notice catalog and engine boundary transaction.

**Spec:** `docs/v2/codex-and-personal-knowledge-design.md`, `docs/v2/simulation-invariants.md`, Stage 3 in `.agents/roadmaps/version-two/roadmap.md`.

**Execution Strategy:** `executing-plans` because candidate extraction, persistence and boundary ordering are one transactionally coupled path.

## Global Constraints

- Preserve person-specific knowledge: a global event or candidate row alone does not become `KnownEvidence`.
- Keep candidate exposure, attention, observation, reading, belief and decision distinct.
- Use only facts available by simulation time and preserve source/event provenance.
- Do not add a decision wakeup, affected person, activity interruption, `notice_read` activity or provider request for candidate exposure.
- Candidate detection is limited to guest-audience notices already persisted at the start of the advance and later persisted guest arrivals at the existing reception board location.
- No full-run claim, notice-effect claim, calibration claim or population-frequency claim is made by this slice.
- No Stage 2 private room-relay, Stage 1 schedule, Stage 4 attention or Stage 7 UI behavior is changed.

## Cross-stage ownership and sequencing

The Session Manager's 2026-12-14 ownership ruling assigns Stage 3 notice selection/exposure and knowledge semantics, and Stage 2 its consent-relay lifecycle and minimal typed relay context. Stage 4 is out of scope unless the work adds bed identity or spatial-access behavior. This JIT uses an existing persisted reception arrival only to record a candidate opportunity from a guest notice already present at advance start. It does not model line of sight, attention, observation, personal Evidence, reading, interpretation, belief or decision wakeups; those remain separate reviewed work.

Stage 2 owns consent-relay state, delivery, responses and aggregate outcomes. PR #178 merged its lifecycle and private holder packet context at `cc216fa81caa7bf46e676ce9898e1427911f195b`; the current migration leaf is `0052_staffroomcoallocationupdate`, after `0051_staff_room_coallocation`. This candidate is not a relay field and is never added to `DecisionPacket`, `Evidence` or personal knowledge. Its implementation should touch `advance_run` only at the pre-advance watermark and at candidate persistence after source events are persisted and before the existing final `freeze_decisions` call. It must not edit `freeze_decisions`, `build_packet`, packet schemas or Stage 2 co-allocation handlers. If Stage 2's current 02j claims the same `advance_run` persistence hunk, stop and sequence that exact overlap with the manager before editing. No Stage 2 relay lifecycle rows or Stage 4 attention behavior are part of the Stage 3 candidate representation.

## Review Focus

- A notice posted during the same advance as an arrival must not be treated as existing at advance start.
- A replay or repeated arrival must not create a second candidate for the same run, guest, board and posted notice.
- Candidate creation must not update owner knowledge or cause a new decision when no decision was otherwise due.
- A candidate for one guest must not appear as personal knowledge or exposure for another guest.
- Same-time event ordering must preserve the source notice and arrival provenance without implying the guest read or understood the content.

---

## Scope and current evidence

The Stage 3 unforced `storm_hotel` baseline is complete at pinned runtime source `4c4043b9a228846d9e0b4b0800947fe3c88e8c5d`. It settled `64800..151200`; its run-scoped notice query matched zero notice events. This is a route-feasibility result and supplies no exposure observation. The exact reviewed aggregate handoff remains in `Z:/_agent-scratch/survival-simulator/stage3-route-baseline-20261213c/route-baseline-evidence-handoff.md`.

Current source already persists `guest_notice_posted` after notice-posting task completion. The reception information board is identified as `reception-information-board`; its current location is reception. A person's chosen board-reading activity creates a separate `guest_notice_read` event and, when interpretation succeeds, owner-scoped `notice_interpretation` Evidence. At packet freeze, only owner-scoped Evidence learned by the current simulation time is projected to that owner. No passive candidate-exposure record or attention/allocation model currently exists.

Relevant source seams on base `5781f5b41cf350562a11069597d71870ccb09793`:

- `world/codex.py`: `NoticeEventName`, `NOTICE_BOARD_ID`.
- `world/engine.py`: `person_arrived` generation as route segments are completed.
- `world/services.py`: `advance_run` snapshots before `advance_to_next_boundary`, persists route arrivals and notice events in the run-locked boundary transaction, then calls `freeze_decisions`. Stage 2 relay packet assembly occurs in `freeze_decisions`; this JIT does not modify that packet-building seam.
- `world/models.py`: `WorldEvent` is a run-wide sequenced record; `Evidence` is owner-scoped and links to a source event.
- `world/services.py::_knowledge_for_people` and `world/rules.py::project_knowledge`: owner and `learned_at` filtering for decision packets.
- `world/services.py::serialize_run` and `serialize_person`: operator event history and actor-scoped person history are separate from a simulated person's decision packet.

## Proposed behavior contract

1. At the start of `advance_run`, capture the sequence watermark and latest eligible guest-audience notice post per board already persisted at that point. Match current `freeze_decisions` behavior, which offers only the latest guest notice for a board. A posting completed and persisted by that same advance is never a source for an arrival in that advance.
2. After the engine's route-arrival and applicable notice events for that advance have been persisted, pair only that pre-advance latest notice per board with subsequent same-run `person_arrived` events whose location is the board's current reception location and whose person is a guest. Require source-post sequence to precede arrival-event sequence. Ignore superseded older posts even if they remain in event history. Keep the exact recipient, board and latest source-post identity.
3. Persist one candidate per `(run, recipient, board, notice-post event)`, retaining the arrival event that first qualified. Enforce idempotency in durable storage; a Python-only set or event-payload scan without a concurrency/transaction argument is insufficient. Replays cannot replace the first qualifying arrival or create duplicates.
4. A candidate is not actual notice knowledge. Do not add `Evidence`, `known_evidence`, notice text/claims, `notice_read`, attention, observation, interpretation or belief. Do not include the candidate record in a decision packet. A future attention/observation slice may consume it and create owner Evidence only after its own reviewed criteria pass.
5. Candidate persistence is passive: do not add the recipient to `affected`, independently affected, activity-review or decision-freeze inputs. Preserve all decisions that already occur for unrelated or pre-existing reasons; candidate-only passage creates no `Boundary`, `DecisionRequest`, wake, interruption or provider call.
6. Keep the existing explicit board-reading option and its `guest_notice_read`/`notice_interpretation` path unchanged. A candidate does not mark a post as read or suppress an explicit read.
7. Keep the candidate record and any diagnostic projection out of other people's knowledge. Operator-level run event views may remain omniscient; do not represent the candidate as a personal observation event or put private interpretation in a shared event payload.

The durable representation is a dedicated `NoticeExposureCandidate` row with run, recipient, board, posted-notice event, qualifying-arrival event and candidate simulation time, plus a unique constraint on `(run, recipient, board, posted_notice_event)`. This direction is recorded in accepted [ADR-0046](../../../docs/decisions/0046-owner-scoped-board-candidate-opportunities.md). Validate that all foreign keys belong to the same run, the notice event is `guest_notice_posted` for the configured board and guest audience, the arrival event is `person_arrived` at that board location, and the notice sequence is lower than the arrival sequence. Exact-base review confirmed no existing persisted representation satisfies these semantics.

## Files and ownership

**Expected changes after gate:**

- `world/models.py` and a new migration after the latest migration on refreshed main, if the dedicated candidate row remains the reviewed representation.
- `world/services.py` in the existing `advance_run` transaction, after boundary events are persisted and before decision freezing.
- Focused service and API/history tests as required to prove candidate provenance, no packet leakage and no decision wakeup.
- `docs/decisions/0046-owner-scoped-board-candidate-opportunities.md` and its index row in `docs/decisions/README.md` because the separate durable candidate representation constrains future knowledge and replay behavior.
- `docs/v2/codex-and-personal-knowledge-design.md`, `.agents/roadmaps/version-two/roadmap.md` (only the Stage 3 row), and the relevant personal-knowledge/observation row in `.agents/roadmaps/version-two/feature-map.md` in the same substantive implementation PR.
- No changes to `world/knowledge.py`, `world/rules.py`, decision prompts, notice generation, frontend or run-creation UI unless review discovers a necessary contract change; send any shared-interface change to the manager first.

**Out of scope:** attention budgeting/selection, visual line-of-sight, sound, actual exposure/observation, reading, interpretation quality, belief updates, stale-claim correction, reports, board relocation, notice writing/generation, user-interface changes, local-model calls, new run creation and route remeasurement.

## Tasks and falsifiable evidence

### Task 1: Reconfirm the live source order and candidate identity

- Refresh against current `origin/main` and re-read simulation invariants, Stage 3 roadmap and design, this plan, notice/arrival source, migration graph and Stage 4 owner card.
- Verify the notice sequence watermark is captured before the engine advance and candidate persistence is in the same locked/atomic state transition as its source arrival events.
- Stop and return to the manager if the event ordering, board location, source ownership or Stage 4 attention boundary has changed. Do not infer line-of-sight from shared location.

### Task 2: Persist candidate provenance without knowledge

- Add the reviewed candidate record and database uniqueness if no current equivalent exists.
- Populate it only from an eligible pre-advance post and later arrival event, after those source events are persisted and before decision freezing.
- Handle stale revision, transaction rollback and repeated-advance replay so candidate facts cannot survive a rolled-back source boundary or duplicate on retry.
- Add a test that a guest arriving at reception after the latest already-persisted eligible post creates one candidate linked to the exact latest notice and arrival.
- Add negative tests proving a superseded older post is ignored when a later eligible post exists at advance start, same-advance post/arrival, wrong board, non-guest audience/person, cross-run sources and arrival before post create none.
- Mutation-proof uniqueness by removing the candidate uniqueness/replay guard and showing a repeated eligible arrival/replay produces a duplicate and fails the test.

### Task 3: Prove no personal knowledge or wake

- In a persisted boundary fixture, arrange a candidate-only arrival for one person while they have no other due decision. Assert no new boundary or decision is created by the candidate path.
- Where an independent decision is due at the same simulation time, assert the frozen packet contains no candidate, notice text, claim, interpretation or `notice_interpretation` Evidence solely due to candidate presence.
- Assert another person's packet and owner-scoped evidence never include this candidate. Assert explicit `notice_read` still produces its existing owner-scoped interpretation path.
- Mutation-proof the wake/knowledge guards: removing passive-only exclusion or projecting candidates as Evidence must make the respective behavior assertion fail.

### Task 4: Integrate after reviewed ownership and evidence gates

- Keep Stage 2 staff relay work and Stage 4 attention work outside this slice. If either needs the same service transaction, agree an exact handoff with the manager before editing shared functions.
- Run the focused MySQL service/API tests, migration autodetection, `compileall` and diff-check. Use an owned disposable MySQL project only if focused persistence tests require it; remove that exact project immediately after the cycle and record verified cleanup.
- Do not run a full simulation or make inference calls. The current slice is deterministic candidate bookkeeping.
- Update the Stage 3 design, Stage 3 roadmap row and relevant feature-map row in the substantive implementation PR. Record that owner-scoped candidate opportunities are now stored, while attention, observation, reading, interpretation, belief and personal knowledge remain unimplemented by this slice. Preserve other stages' roadmap and feature-map rows and coordinate the shared-doc merge slot with the manager.
- Obtain fresh independent exact-head review and required checks. Wait for the manager's integration slot; do not merge concurrently.

## Review and stop gates

- This JIT was refreshed and exact-reviewed against `main@5781f5b41cf350562a11069597d71870ccb09793`; Stage 2 PRs #178 and #179 are merged. The Stage 2 02j overlap map was sent to the manager, who assigned Stage3 first. Stage2 must refresh and re-review 02j against the eventual 03c merge before editing shared model/migration/service seams.
- The plan-review gate and source-order gate have passed. This implementation PR still requires a fresh independent exact-head review and required checks before admission and the manager's merge slot.
- The manager's current ownership ruling assigns Stage 3 notice selection/exposure and knowledge semantics, Stage 2 consent-relay state/context, and keeps Stage 4 out unless bed identity or spatial-access behavior is added. This candidate introduces none of that Stage 4 behavior. No attention or observation behavior is authorized by this JIT.
- If the system cannot distinguish candidate opportunity from an actual witnessed/attended event at the chosen representation, stop and return to design. Never use a global arrival event as personal knowledge.
- Keep this JIT separate from Stage 2's private holder relay implementation. The merged Stage 2 context remains unchanged. Candidate persistence shares `advance_run`'s transaction but does not change `freeze_decisions`, packet assembly or decision eligibility. The current source-order assignment is complete; route any future change that enters the Stage2 relay or packet seam back through the manager before editing.

## Review focus

- Is the pre-advance notice watermark sufficient to exclude a post emitted later in the same engine advance?
- Does the chosen persisted representation preserve both source events and a database-backed idempotency key?
- Can the candidate path alter freeze eligibility, a provider packet, evidence, or person state through an existing event consumer?
- Does the record remain distinguishable from attention, actual exposure, reading and understanding in storage, APIs and terminology?
- Are all transaction, rollback and replay paths covered without using live inference or a full run?

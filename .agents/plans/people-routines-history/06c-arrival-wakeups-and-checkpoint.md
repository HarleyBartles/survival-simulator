# 6c checkpoint follow-up: Arrival observations and run pacing

> **Status:** Superseded as an active work plan by the finite 6c.9 closeout and measured 6c.10 lookup fix. Remaining long-duration questions belong to 6g; this file is retained as investigation history, not a release or dashboard gate.

> **For agentic workers:** Execute inline with test-driven development. Keep long-running coverage outside the regular test suite.

**Goal:** Stop routine hotel arrivals from interrupting everyone already in the same room, while preserving personal observation history and meaningful wakeups. Re-run the calm-hotel checkpoint and record whether 6c can close.

**Architecture:** Separate exposure, attention, observation and decision relevance. For low-salience arrivals and departures, a deterministic seeded attention check divides scenario-configured event salience across the people present, so crowd density lowers each person's chance to notice. Active work also lowers available attention. Record selected observers on the event and in their source-linked histories. Noticing alone does not enqueue a decision or interrupt active work. A noticed guardian/dependent departure can establish a new separation concern; an arrival prompts only when it resolves a separation recorded before that arrival or matches another active concern. Family relationship alone does not make an arrival decision-worthy. Resolve all same-boundary observer sets and relevance from one frozen pre-capture state before applying any observation or interruption. The engine still decides feasibility and physical state; Jev is called when the person has a meaningful decision to make.

**Specification:** ADR-0012, `.agents/specs/staff-duties-and-tasks.md`, and stage 6c of `.agents/plans/people-routines-history/roadmap.md`.

## Evidence and root cause

Stopped run `0ffb7077-440f-421e-9157-ccc412113600` (seed `61308`) reached 105 simulated seconds in 15 moments. Its last moment had 55 decisions and 29 `activity_interrupted` events. Across the run, 312 decisions were recorded. In `backend/simulation/domain/v4/interruptions.py`, each `travel_arrived` event currently adds `person_arrived` to every non-travelling, visible person at the destination, sets `next_decision_at` to now, and interrupts their active activity. In addition, `make_event` records motion as if every co-located person noticed it. A crowd arriving at a restaurant therefore wakes diners and can cancel meals. This conflicts with ADR-0012's separation of passive co-presence from a Jev wakeup and treats physical visibility as guaranteed attention.

A post-edit trial (run `54e036f2-9a77-40e0-b829-c14650e80e0c`, seed `61309`) reached 115 seconds in 21 moments and recorded 361 decisions. It is not a valid before/after comparison: it used a different seed, and inspection showed the already-running worker had loaded code before this edit (its recorded arrival payloads did not include the new `observed_by` field). An in-place worker restart was rejected by the shell safety policy, so no duplicate worker was started. Do not treat this trial as validation of the attention change.

## Constraints

- Do not infer observation from physical presence alone. Use a replayable attention result and preserve source-linked records only for people who noticed.
- Crowd density lowers each observer's chance of noticing a low-salience arrival or departure. Existing active focus may reduce it further. Keep the calculation small, deterministic and tunable; no Jev call rates attention.
- A matching active wait still becomes observable and wakes the waiting person; an unrelated arrival does not satisfy it.
- A noticed guardian/dependent departure can establish a separation concern and wake the affected family member. An arrival only resolves that concern if the separation existed before the arrival; family relationship by itself does not wake an observer.
- A matching explicit companionship intention/expectation can prompt that person.
- Resolve attention and relevance for all same-boundary motion events before processing effects, so event order cannot change who notices or wakes.
- Routine arrivals do not interrupt eating, rest, travel, work, or another active activity for unrelated bystanders.
- Keep current snapshot version 13. No legacy snapshot compatibility is needed.
- Keep any useful multi-day engine integration test under the `integration` marker; do not add it to the default test path.
- Compare a bounded normal-provider run against the seed 61308 evidence. Record moments, simulated time, decision count, arrival count, activity interruption count and task/need behavior. A single comparison establishes a finding for that seed, not a population-wide rate.

## Tasks

### 1. Define and test arrival wake eligibility

- [x] Add a falsifiable regression test showing a noticed but unrelated arrival is recorded in an observer's source-linked history but does not add a pending observation, reset the next decision time, or interrupt an active meal.
- [x] Test that a low-salience arrival in a crowded room produces a deterministic subset of observers, and that a less crowded room gives each observer a higher chance to notice.
- [x] Test that an unobserved room-entry outcome does not automatically appear in every occupant's personal history.
- [x] Add/adjust tests proving a matching receptionist/person wait still wakes and only a matching arrival fulfills its condition.
- [x] Add/adjust tests proving a recorded family reunion or explicit companionship target still wakes its participant.
- [x] Demonstrate the new passive-arrival and room-entry tests fail against the current implementation for the expected behavior.
- [x] Demonstrate that a family arrival without a prior separation still wakes, then cover the passive observation behavior.
- [x] Demonstrate same-boundary event order can change observer selection, then add a permutation test for invariant results.

### 2. Implement the smallest behavior change

- [x] Resolve observer sets and relevance for all same-time motion events from the pre-capture state before applying effects. Exclude motion bystanders from `make_event`'s default automatic history.
- [x] Keep personal history only for observers selected by the attention result.
- [x] Link room entry/exit outcome events to their movement event and do not broadcast them as extra observations.
- [x] Add a small predicate for whether a noticed motion event matches the observer's active wait, expectation, companionship target, or separation concern. Family relationship alone does not make an arrival decision-worthy.
- [x] Enqueue a pending observation and interrupt only for a meaningful matching arrival; leave ordinary co-presence passive.
- [x] Run focused arrival, family, wait, offerings, travel and replay/API tests; 211 passed in 41.79 seconds after the review fixes.

### 3. Re-measure the calm hotel

- [ ] Restart the existing worker from the current checkout, then start a fresh normal-provider run with seed `61308`; stop at a clean boundary after a bounded useful interval. The prior trial used a stale worker and cannot validate this code.
- [ ] Compare to the prior seed 61308 run: decisions and activity interruptions per simulated minute, meals and rest completing, travel arrivals, and whether interactions still occur when someone has an explicit reason to respond.
- [ ] Attempt the 48-72 simulated-hour calm-hotel checkpoint only if the bounded result makes it feasible. Keep long integration coverage opt-in.
- [ ] If the full checkpoint remains impractical, leave stage 6c in progress and 6d gated; write the evidence and a JIT next-step plan instead of claiming closure.

After this attention fix merges, the next separate evaluation is stage 6c.2 in the roadmap: compare event-driven, fixed-step and hybrid timing with the same bounded scenario and scripted choices. Refresh that spike JIT; do not mix clock semantics into this arrival-perception fix.

### 4. Review and closeout

- [x] Update the 6c plan and roadmap from available run evidence, preserving the open live-checkpoint tasks and dashboard accuracy.
- [x] Review the diff against ADR-0012, ADR-0006 and `REVIEW.md`; refine ADR-0012 because the family-separation and same-boundary rules clarify its durable contract.
- [ ] Run `git diff --check`, commit and push the branch, create a PR, request a fresh exact-head subagent review, address findings and merge only after a clean review and green focused validation.

# Passive observation and decision wakeups Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ensure a person can retain a source-linked passive observation without interrupting their activity or becoming decision-due, while meaningful danger and changed personal concerns still wake them.

**Architecture:** Keep personal history as the record of what was observed and `pending_observations` as the decision-relevant interruption queue. At the event-capture boundary, classify witnessed events against ADR-0012 and the person's active concerns; only queue and interrupt on relevant observations. Keep the scheduler contract unchanged: pending observations are actionable, and the engine still owns event ordering and physical outcomes.

**Tech Stack:** Python 3.12, Django simulation domain v13 with shared v4 scheduling and perception, pytest.

**Spec:** ADR-0012 (`docs/decisions/0012-record-visible-co-presence-as-person-specific-event-observations.md`), `.agents/specs/event-driven-simulation.md` sections `Decision eligibility and activities` and `Perception and interruptions`, `.agents/plans/people-routines-history/roadmap.md` stage 6c.5.

**Execution Strategy:** `executing-plans` - the event-capture classifier, queue semantics, and interruption effects are one tightly coupled boundary. A single sequential implementation keeps the event table and the behavior tests aligned; separate implementer handoffs would duplicate context without creating an independently shippable seam.

## Global Constraints

- Only perceived events affect a person's knowledge or make them decision-due.
- A passive observation alone does not create a decision or interrupt travel, rest, waiting, or another active activity.
- Immediate personal danger, a relevant threat, meaningful information, and changes to an active concern can prompt reconsideration.
- Preserve source event IDs, observer identity, deterministic same-boundary attention, stable decision ordering, replay and seeded outcomes.
- Do not add a fixed tick, provider call, Celery worker, broker, new persistent queue, or event-sourcing layer in this plan.
- Old simulation runs are disposable; do not add compatibility code for obsolete snapshots.
- Keep any long population run opt-in under `pytest`'s `integration` marker and out of the regular suite.

## Review Focus

- A witnessed but irrelevant material event is retained in personal history without entering the pending queue, interrupting activity, or requesting Jev; cover in Task 1 and Task 2.
- A witnessed immediate threat still wakes an occupied person with its source event and feasible response choices; cover in Task 1 and Task 2.
- An event that resolves a pre-existing local threat concern wakes the concerned observer, while the same outcome is passive for someone without that concern; cover in Task 1 and Task 2.
- Power loss stops and records only a currently active offering that declares `requires_power`; an observer without that dependent activity remains passive; cover in Task 1 and Task 2.
- Existing expected companion arrival, routine movement, and public announcement behavior remains intact; cover in Task 3.

---

### Task 1: Add failing behavior tests for passive and concern-changing events

**Files:**

- Test: `backend/tests/test_6b_offerings.py`

**Interfaces:**

- Consumes: `simulation.domain.v4.interruptions.capture_observations(state, events)`, `simulation.domain.v13.scheduler.prepare_decisions_v13(state)`, and the current event constructors.
- Produces: observable test contracts for passive witnessed events, immediate threats, and resolution of an active local threat concern.

- [x] Add a test that gives a resting observer a witnessed `power_lost` event and a matching history source, calls `capture_observations`, and asserts: the event remains in history, no matching pending observation exists, the rest remains active, `next_decision_at` remains unchanged, and v13 prepares no request for that observer.
- [x] Run the new passive-event test and confirm it fails because the current capture path queues the event and interrupts the activity.
- [x] Add a paired test for a witnessed `turned` event that asserts the event is queued, rest is interrupted, `next_decision_at` is the event time, and the prepared request contains the source-linked event plus feasible threat choices.
- [x] Add a paired test for a person actively watching the power-dependent lounge television. A `power_lost` event must stop the offering, preserve its accrued progress in an `offering_interrupted` event linked to the power event, wake the person for a new choice, and keep power loss passive for an observer without a dependent activity.
- [x] Add a paired concern test: `attacker_stopped` is decision-relevant when the observer has an active `local_threat` concern for its target, and passive when an observer has no such concern. Assert history and scheduler behavior for both.
- [x] Run only the new tests and record the failure reasons before changing production code.

### Task 2: Classify witnessed events at the observation boundary

**Files:**

- Modify: `backend/simulation/domain/v4/interruptions.py`
- Test: `backend/tests/test_6b_offerings.py`

**Interfaces:**

- Consumes: Task 1's failing behavior tests; `MATERIAL_EVENTS`; each person's `concerns`, `history`, `pending_observations`, and current `activity`.
- Produces: a private pure helper in `interruptions.py` that answers whether an already witnessed event changes immediate danger or a recorded personal concern; `capture_observations` queues and interrupts only when that helper says it is decision-relevant.

- [x] Implement the smallest explicit classifier at the capture boundary. Treat witnessed `turned`, `bitten`, `zombie_moved`, `died`, `restraint_released`, `defence_failed`, and `restraint_failed` as immediate danger. Treat `attacker_stopped` and `attacker_restrained` as decision-relevant only when the observer has an active `local_threat` concern whose subject matches the event target. Treat `power_lost` as decision-relevant only when the person's active offering explicitly has `requires_power`; stop that offering, clear its activity and approach, preserve progress and applied effects in a source-linked outcome event, and wake the person to select a feasible next action. Keep power loss passive for other observers.
- [x] Preserve source-linked personal history for every witnessed event. For a passive event, do not append to `pending_observations`, set a decision deadline, or change activity status.
- [x] For decision-relevant events, preserve the existing pending-observation payload and interruption behavior, including group travel interruption and wait interruption metadata.
- [x] Run the Task 1 tests and confirm all expected paths pass.
- [x] Re-run each new test with its classifier condition temporarily inverted; confirm the test fails for the behavior it covers, then restore the implementation.

### Task 3: Protect established motion and announcement behavior

**Files:**

- Modify: `backend/tests/test_6b_offerings.py`
- Modify: `backend/tests/test_intention_lifecycle.py`
- Modify: `backend/tests/test_worker.py`

**Interfaces:**

- Consumes: Task 2's explicit distinction between observation history and decision-relevant interruption.
- Produces: coverage proving that established explicit relevance paths remain active while unrelated history records stay passive.

- [x] Keep and run the existing family-separation, expected-arrival, non-separated-family-arrival, and routine-neighbor-motion tests; strengthen assertions only where they establish history-versus-pending behavior rather than implementation shape.
- [x] Keep and run the public-announcement and person-to-person message delivery tests, confirming these explicit information events still produce owner-scoped knowledge and a decision wakeup.
- [x] Add no duplicate regression test if existing tests already prove the behavior and fail when its path is removed.
- [x] Run the focused selection: `pytest -q tests/test_intention_lifecycle.py tests/test_6b_offerings.py tests/test_worker.py` from `backend/`.
- [x] Inspect failures for changed archived-version behavior; current production runs use v13, and do not add old-snapshot compatibility paths.

### Task 4: Record the corrected contract and re-plan queue optimization from evidence

**Files:**

- Modify: `.agents/specs/event-driven-simulation.md`
- Modify: `.agents/plans/people-routines-history/roadmap.md`
- Modify: this plan

**Interfaces:**

- Consumes: Task 2's implemented behavior and Task 3's focused validation.
- Produces: a clear separation of completed observation correctness work from the still-open incremental scheduling investigation.

- [x] Update the event-driven simulation specification to state that witnessed history and pending decision observations are distinct; only explicit danger, relevant concern changes, and meaningful information enter the interruption queue.
- [x] Add roadmap stage 6c.6, `Incremental due-work scheduling`, as pending after 6c.5. Its JIT plan must profile the merged v13 path after owned-state adoption, compare targeted discovery with scanning on identical state transitions, preserve same-time phases and stable application order, and avoid claiming a speedup from rebuilding an index.
- [x] Keep 6d dependent on completion of 6c.6 and the calm-hotel checkpoint; do not expand staff delegation in this iteration.
- [x] Mark stage 6c.5 complete only after the focused checks pass and the PR merges. PR #33 merged as `ac04de2`; `main` is fast-forwarded to that commit.
- [x] Run `git diff --check`; do not run the repository's full gate locally because the commit hook owns it.

## Acceptance

- Witnessed events remain person-scoped and source-linked in history.
- Passive witnessed events do not queue decisions, change deadlines, or interrupt active work.
- Immediate danger and concern-relevant changes still wake the person and preserve feasible responses.
- Power loss stops a power-dependent active offering, records the source-linked interruption and accrued benefit, and makes its owner decision-due; it does not interrupt unrelated people.
- Existing movement, family, announcement, message, worker, replay, and same-boundary behavior remains covered and unchanged where the event is explicitly relevant.
- The next scheduler optimization is a separate measured stage, not an assumed benefit from a full-snapshot queue rebuild.


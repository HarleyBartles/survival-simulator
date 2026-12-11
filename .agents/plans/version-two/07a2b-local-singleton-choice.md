# Stage 7a.2b Local Singleton Choice Handling Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace hosted Jev fallbacks for the observed one-option pressure decisions with a meaningful, recoverable choice that local System One can evaluate.

**Architecture:** Preserve the eligible pressure activity and pair it with a typed purpose-specific deferral to a scheduled review. Store owner-scoped deferral state, let SimPy schedule due reviews, and commit/replay the resulting decision and events through the existing frozen-boundary path. Do not change singleton staff-task, consent or access semantics.

**Tech Stack:** Django, MySQL, Pydantic codex, SimPy, React, local Ollama System One with the existing hosted Jev fallback.

**Spec:** [Singleton pressure decisions](../../../docs/v2/singleton-pressure-decisions.md), [simulation invariants](../../../docs/v2/simulation-invariants.md), [roadmap](../../../docs/v2/roadmap.md), [feature map](../../../docs/v2/feature-map.md), [ADR-0026](../../../docs/decisions/0026-local-system-one-with-hosted-jev-fallback.md), and [ADR-0028](../../../docs/decisions/0028-purposeful-pressure-deferral-for-singleton-choices.md).

**Execution Strategy:** `executing-plans` - the schema, codex, engine and boundary lifecycle are tightly coupled and should be reviewed as one implementation slice.

## Global Constraints

- The engine alone determines eligibility, simulation-time scheduling, and effects.
- Every choice is grounded in the person's pressures, profile and known situation; no generic wait or no-op is allowed.
- A normalized pressure threshold makes an activity eligible but does not force it.
- Frozen requests are person-specific and immutable during provider calls; outcomes, deferrals, events and changed state commit atomically.
- Logical time is independent of provider latency and wall-clock/database delay.
- Repeatable replay reuses stored answers and does not call a provider again.
- Bootstrap remains deterministic, Jev-free, and aligned with live schedules where relevant; this deferral is only live behavior after the 18:00 cutover.

## Review Focus

- Deferral is only offered for the measured one-option pressure-activity case, not as an ungrounded extra option for staff tasks, consent or access.
- An active deferral suppresses the pressure activity across unrelated boundaries until its own review event, without suppressing other independently eligible choices.
- Repeated deferral backoff is bounded and causal; pressure falling below the offer threshold clears the deferral without a bogus decision.
- Restart during an answered boundary preserves the selected deferral and review deadline; no second provider call or duplicate event is introduced.
- The UI distinguishes a local System One deferral choice from the mechanical event that later reopens it.

## File Map

- `world/codex.py`: typed deferral policy, owner state and option; packet semantics and canonical labels.
- `world/models.py` and a Django migration: persist per-person pressure deferrals.
- `world/rules.py`: suppress activity during an active deferral and add the one grounded deferral alternative for a singleton pressure activity.
- `world/engine.py`: schedule due owner review work and emit a typed due event.
- `world/services.py`: freeze the right person, apply or clear deferrals atomically, preserve decision causality, and pass state to packets.
- `world/test_rules.py`, `world/test_engine.py`, `world/test_services.py`, `world/test_decision.py`: falsifiable eligibility, timing, provider and recovery tests.
- `frontend/src/App.jsx`: show the chosen option's label and distinguish decision outcome from review trigger.
- `docs/decisions/0028-purposeful-pressure-deferral-for-singleton-choices.md` and `docs/decisions/README.md`: durable decision and index.
- `docs/v2/roadmap.md`, `docs/v2/feature-map.md`, and this plan: stage sequencing and evidence.

## Tasks

- [ ] **1. Close 7a.2a and baseline provider evidence.** Update its plan with merged PR #76, exact target merge `28d43ac`, fresh green review and fast-forward; mark task 7 and exit complete. Verify the baseline documents identify every 7a.2a singleton fallback as pressure activity, and retain live run counts 15/141 and 23/128 with their short-run limits.
- [ ] **2. Add typed pressure-deferral vocabulary and contract.** Define active deferral state, review policy, option and decision-packet meanings in the canonical codex. Validate normalized values, known pressure codes, due-time ordering and nonnegative repeat counts. Add explicit schema coverage for serialized frozen packets.
- [ ] **3. Generate only the grounded alternative.** Add a falsifiable rules test that the previously observed one-option pressure activity produces exactly that activity plus one deferral with an explicit pressure and future review time. Prove no deferral is offered when there are multiple activity options or when the sole option is staff work, supervisor offer, consent or access. Prove active deferral suppresses only its pressure activity while unrelated options remain eligible.
- [ ] **4. Persist and schedule owner review.** Add the Person field and migration. Pass it through snapshots and packet construction. Extend the event engine to schedule review deadlines alongside existing events, clear due times deterministically and emit a typed person-specific review event. Add unit tests for stable same-time order, two owners due together, pressure receding, review backoff and unaffected people.
- [ ] **5. Apply decisions and outcomes atomically.** Apply a deferral to the decision owner, preserve their current activity/location and clear the matching deferral when they choose to pursue the pressure activity. Clear recovered deferrals when pressure falls below `offers_at`. Ensure due review events wake only their owner. Test answered replay, rollback and restart paths; provider calls remain outside transactions.
- [ ] **6. Make the trace readable.** Serialize selected option labels and resolution source in decision inspection, and render the selected label. Show local provider attempts/winner on the decision, and the later review event as a separate mechanical trigger with its owner and cause.
- [ ] **7. Verify local System One behavior and boundaries.** Run focused backend and frontend checks, migrations and Django validation. Use a real local System One run whose frozen packet has activity plus deferral; record provider winner, fallback count, option count, pressure, deferral outcomes, elapsed simulation/wall time, and decision counts. Demonstrate act and defer/review on controlled cases using recorded answers or a narrowly scoped run. Compare with the short-run baselines without claiming model quality or calibration.
- [ ] **8. Close the stage and publish.** Update this plan, roadmap and feature map with actual code/tests/live evidence and limitations. Clear incompatible disposable runs only via `clear_simulation_runs` after applying the schema migration. Keep meal service pending until this PR is reviewed/merged. Commit, push and open the PR into `codex/version-2-simpy`; obtain fresh independent exact-head review and green checks, then merge and fast-forward.

## Acceptance

The observed pressure singleton no longer causes a local choice-limit fallback because the frozen Choice packet has two semantically distinct choices. Deferral does not move the person, claim resources, interrupt ongoing work or create a generic waiting activity. The scheduled review happens at simulation time, can survive process restart and recorded-choice replay, and only reopens the appropriate person. Existing multi-choice provider requests, task offers, room-visit consent and room access are unchanged. A bounded real local-provider run records the actual outcome and limitations. Stage 7a.3 remains next.

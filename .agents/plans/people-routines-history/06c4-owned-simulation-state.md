# 6c.4 Owned simulation state

## Goal

Replace proven-redundant full-world copies in the live simulation path with one exclusively owned mutable working state per run. Keep all Jev request packets, recorded snapshots, checkpoints, replay inputs and cross-run starting states detached from that mutable owner. Preserve the existing event ordering and decisions exactly.

This implements ADR-0013. It does not change persistence technology, Jev's role, the simulation clock or the serialized run contract.

## Evidence and boundary

The 6c.3 evaluator measured a 100-person, 90-second run at 4.779 seconds with repeated copies and 0.642 seconds with the owned-state prototype (170 full-world copy elisions). Decisions, events, outcomes and RNG state matched exactly for that one seed and scripted policy. The prototype's global `__deepcopy__` override is evidence for the seam, not the production implementation. The work must locate each hot copy and mutation boundary in the real engine and replace implicit suppression with an explicit ownership contract.

## Constraints

- Start every run from an isolated clone of its input. No live run may retain or mutate caller-owned scenario data or another run's state.
- A run has one state writer. It may mutate only the live state it owns. Concurrent Jev requests receive detached, immutable packets all built from the same pre-application boundary.
- Store Jev answers independently of the live state. Wait for the full valid batch, then apply answers in the engine's existing stable request order. Provider latency does not advance game time.
- Persisted events, checkpoints, replay records, UI/API projections and fork starting points must remain detached from subsequent live mutations. Replay consumes recorded packets, answers and randomness without Jev calls.
- Keep full copying where a real ownership boundary requires it. Do not replace every `deepcopy` mechanically or add mutable aliasing to convenience.
- Keep the production MySQL schema, event store and worker queue unchanged. The 6c.3 prototypes remain evaluator-only.

## Implementation plan

- [ ] 1. **Audit the copy path.** Profile the representative run and identify each full-world copy, its caller, which objects it protects and whether the receiver mutates the result. Trace through v13 orchestration into v8 family behavior and v4 rules. Separate working-state transitions from external snapshots and individual entity/payload copies. Record the concrete ownership contract beside the state entrypoint.
- [ ] 2. **Prove the boundaries before removing copies.** Add behavior tests that establish the current snapshot and decision contracts, then demonstrate those tests fail if packets or recorded outputs alias mutable state. Cover at least two decisions frozen at one boundary, opposite answer arrival order, stable application order, same-resource contention and seeded ties. Keep the test inputs grounded in existing domain behavior.
- [ ] 3. **Implement explicit owned-state operations.** Replace only the measured full-world copies that occur inside the sequential run owner. Use named clone/freeze/snapshot operations at actual isolation boundaries; do not rely on a type-wide `__deepcopy__` override in production. Preserve ordinary copy behavior for nested values when they cross a boundary.
- [ ] 4. **Preserve the frozen decision wave.** Ensure every person request and offered option is fully materialized before provider work starts and does not change if live state later mutates. Apply answers only after the complete batch is valid, in stable engine order. Verify result-to-person mapping is independent of answer completion order.
- [ ] 5. **Preserve persistence and replay.** Keep event capture, checkpoint serialization and run-fork state detached. Stop/restart at an open and a committed boundary, replay using persisted decisions and RNG, and compare with an uninterrupted baseline.
- [ ] 6. **Compare and close out.** Run three repeated 100-person, seed-61308, 30-minute scripted comparisons against the existing snapshot path. Report median wall time, measured full-world copies, peak Python memory, decision/event counts and exact outcome/RNG parity. Recheck the initial 90-second case for consistency, but use the 30-minute scenario for the adoption gate. Update the roadmap only after the focused and full pre-commit gates pass.

## Falsifiable verification

- Prove a packet is detached by mutating the owned world after the frozen batch is built; the packet's context and options must remain byte-for-byte unchanged. Temporarily remove the detach/freeze operation and show the assertion fails.
- Prove two people at the same boundary see the same pre-application shared-resource state even when one returned answer would consume that resource. Reverse mocked answer completion order and verify the same stable application order and seeded result.
- Prove two runs made from the same setup do not share nested mutable people, activity, relationship, observation or work-schedule objects. Mutating one run must leave the other and the setup unchanged.
- Prove a persisted event/checkpoint remains unchanged after later live mutation, and a restarted/replayed run uses the recorded answer without invoking the decision provider again.
- Compare full ordered decision, event, causal-link, activity/task outcome, relationship and RNG data against the snapshot implementation; do not rely on counts alone.
- Keep the existing caller-input preservation check and add a genuinely independent cross-trial isolation check. Do not test implementation shape or only assert that a helper was called.
- The production path must show a measurable reduction in full-world copies and a repeatable median runtime improvement beyond normal run variance. If correctness parity fails, or the measured improvement disappears at 30 minutes, retain the snapshot path and report the specific boundary that needs redesign.

## Acceptance

- Each live run owns its working state and cannot mutate a caller, sibling run, frozen decision packet or persisted snapshot.
- Simultaneous decisions use one frozen context; answer timing does not change mapping, application order, RNG behavior or same-time physical outcomes.
- Recovery and replay reproduce the uninterrupted run without repeating Jev calls or applying an outcome twice.
- The 30-minute, 100-person comparison demonstrates exact behavior parity and a repeatable improvement in full-world copy count and wall time.
- Existing API, playback and recorded-run behavior stays compatible within the current snapshot version. If ownership changes the persisted representation or replay contract, stop and write the required ADR/design revision before merging.

## Follow-on

After this plan merges, write the JIT 6c.5 plan against the resulting engine. That plan will implement and measure an incrementally maintained future-work queue, affected-person wakeups and cancellation generations against the scan path. It will also fix the passive-observation mismatch exposed by 6c.3, using ADR-0012 as the contract: a person may retain a passive notice in history without putting it in the pending-interruption queue, interrupting rest/travel or waking Jev. First inventory all observation writers; keep urgent danger, changed concerns and explicit wait-condition fulfillment decision-relevant. Do not convert a broad `bool(pending_observations)` into another broad condition.
